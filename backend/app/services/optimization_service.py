import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
from app.extensions import get_db
from app.config import Config, ORDER_CATEGORY_MAP
from app.utils.helpers import (
    utc_now,
    to_object_id,
    safe_pct_change,
    serialize_doc,
    haversine_km,
    is_valid_coord,
    IST,
)
from app.optimization.osrm_service import build_distance_matrix, fetch_route_geometry
from app.optimization.baseline import run_nearest_neighbour_baseline, is_order_compatible_with_vehicle
from app.optimization.ortools_engine import solve_mdcvrp
from app.optimization.cost_model import calculate_vehicle_route_metrics, aggregate_route_metrics, cost_assumptions_doc
from app.middleware.auth import log_activity, push_notification

PLANNING_ALLOWED_ORDER_STATUSES = {"pending", "approved", "ready_for_dispatch", "unassigned", "assigned"}
ACTIVE_TRIP_STATUSES = {"dispatched", "in_transit"}


class PlanValidationError(Exception):
    """Raised when an optimization request or produced plan fails operational verification."""
    def __init__(self, message: str, status_code: int = 400, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}


def _get_current_plan_version(db, company_id: str) -> int:
    comp_oid = to_object_id(company_id)
    comp = db.companies.find_one({"_id": comp_oid}, {"plan_version": 1}) if comp_oid else None
    return int((comp or {}).get("plan_version", 0) or 0)


def _active_trip_order_ids(db, company_id: str) -> set[str]:
    active_routes = db.routes.find(
        {"company_id": company_id, "status": {"$in": list(ACTIVE_TRIP_STATUSES)}},
        {"order_ids": 1},
    )
    locked = set()
    for r in active_routes:
        for oid in r.get("order_ids", []):
            locked.add(oid)
    return locked


def _active_trip_vehicle_ids(db, company_id: str) -> set[str]:
    active_routes = db.routes.find(
        {"company_id": company_id, "status": {"$in": list(ACTIVE_TRIP_STATUSES)}},
        {"vehicle_id": 1},
    )
    return {str(r["vehicle_id"]) for r in active_routes if r.get("vehicle_id")}


def verify_solution_integrity(
    company_id: str,
    routes: list[dict],
    unassigned_orders: list[dict],
    requested_orders: list[dict],
    vehicles_by_id: dict[str, dict],
    warehouses_by_id: dict[str, dict],
    require_virtual_allowed: bool = False,
) -> dict:
    """
    Independently verify EVERY operational constraint before persisting a plan:
    - tenant match (company_id)
    - active warehouse & depot return endpoints
    - vehicle availability & compatibility
    - hard weight capacity limits
    - valid order status & no prohibited/unapproved restricted cargo
    - zero duplicate assignments
    - exact partition: every requested order appears ONCE either on a route OR in unassigned
    """
    seen_route_orders = set()
    duplicates = []
    overloaded = []
    incompatibilities = []
    depot_errors = []
    tenant_errors = []
    order_status_errors = []

    requested_by_id = {str(o.get("order_id")): o for o in requested_orders}
    requested_ids = set(requested_by_id.keys())

    for r in routes:
        if not r.get("stops"):
            continue
        vid = str(r.get("vehicle_id", ""))
        v = vehicles_by_id.get(vid)
        if not v:
            incompatibilities.append({"vehicle_code": r.get("vehicle_code"), "reason": "Vehicle record missing or unavailable."})
            continue

        is_virtual = vid.startswith("virtual-")
        if not is_virtual:
            if str(v.get("company_id", "")) != str(company_id):
                tenant_errors.append({"entity": "vehicle", "id": r.get("vehicle_code")})
            if v.get("status") not in ("available", "assigned"):
                incompatibilities.append({"vehicle_code": r.get("vehicle_code"), "reason": f"Vehicle status is '{v.get('status')}'."})
        elif not require_virtual_allowed:
            incompatibilities.append({"vehicle_code": r.get("vehicle_code"), "reason": "Virtual vehicles cannot be saved operationally."})

        wh_id = str(r.get("warehouse_id", ""))
        wh = warehouses_by_id.get(wh_id)
        if not wh or (str(wh.get("company_id", "")) != str(company_id) and not is_virtual):
            depot_errors.append({"vehicle_code": r.get("vehicle_code"), "reason": "Assigned warehouse not active or tenant mismatch."})
        elif not r.get("depot_return", False):
            depot_errors.append({"vehicle_code": r.get("vehicle_code"), "reason": "Return to assigned depot is mandatory."})
        elif str(r.get("start_warehouse_id", wh_id)) != wh_id or str(r.get("end_warehouse_id", wh_id)) != wh_id:
            depot_errors.append({"vehicle_code": r.get("vehicle_code"), "reason": "Route start/end depots do not match assigned warehouse."})

        max_cap = float(v.get("max_weight_kg", 0) or 0)
        stop_weight = 0.0
        for s in r.get("stops", []):
            oid = str(s.get("order_id", ""))
            if oid in seen_route_orders:
                duplicates.append(oid)
            seen_route_orders.add(oid)

            order_doc = requested_by_id.get(oid)
            if not order_doc:
                order_status_errors.append({"order_id": oid, "reason": "Order was not in requested eligible batch."})
                continue

            if not is_virtual and str(order_doc.get("company_id", company_id)) != str(company_id):
                tenant_errors.append({"entity": "order", "id": oid})

            if order_doc.get("status") not in PLANNING_ALLOWED_ORDER_STATUSES:
                order_status_errors.append({"order_id": oid, "reason": f"Invalid order state '{order_doc.get('status')}' for planning."})

            stop_weight += float(order_doc.get("weight_kg", s.get("weight_kg", 0)) or 0)

            ok, reason = is_order_compatible_with_vehicle(order_doc, v, wh_id)
            if not ok:
                incompatibilities.append({"order_id": oid, "vehicle_code": r.get("vehicle_code"), "reason": reason})

        if stop_weight > max_cap + 1e-5:
            overloaded.append({
                "vehicle_code": r.get("vehicle_code"),
                "weight_kg": round(stop_weight, 2),
                "max_weight_kg": max_cap,
            })

    unassigned_ids = [str(u.get("order_id", "")) for u in unassigned_orders]
    unassigned_set = set(unassigned_ids)
    overlap_ids = sorted(seen_route_orders & unassigned_set)
    missing_ids = sorted(requested_ids - (seen_route_orders | unassigned_set))
    extra_ids = sorted((seen_route_orders | unassigned_set) - requested_ids)
    dup_unassigned = [oid for oid in unassigned_set if unassigned_ids.count(oid) > 1]

    partition_ok = not overlap_ids and not missing_ids and not extra_ids and not dup_unassigned

    all_verified = (
        not duplicates
        and not overloaded
        and not incompatibilities
        and not depot_errors
        and not tenant_errors
        and not order_status_errors
        and partition_ok
    )

    return {
        "all_verified": all_verified,
        "duplicate_order_ids": sorted(set(duplicates)),
        "overloaded_vehicles": overloaded,
        "incompatibilities": incompatibilities,
        "depot_errors": depot_errors,
        "tenant_errors": tenant_errors,
        "order_status_errors": order_status_errors,
        "partition_errors": {
            "overlap_assigned_and_unassigned": overlap_ids,
            "missing_orders": missing_ids,
            "unexpected_orders": extra_ids,
            "duplicate_unassigned": dup_unassigned,
        } if not partition_ok else {},
        "capacity_violations": len(overloaded),
        "duplicate_assignments": len(duplicates),
    }


def _eligible_orders_query(company_id: str, extra_filter: dict | None = None, excluded_order_ids: set[str] | None = None):
    db = get_db()
    query = {
        "company_id": company_id,
        "status": {"$in": list(PLANNING_ALLOWED_ORDER_STATUSES)},
    }
    if extra_filter:
        query.update(extra_filter)
    raw_orders = list(db.orders.find(query).sort("order_id", 1))
    eligible = []
    skipped = []
    excluded = excluded_order_ids or set()
    for o in raw_orders:
        if o["order_id"] in excluded:
            skipped.append({"order_id": o["order_id"], "reason": "Order is locked on an active dispatched/in-transit trip."})
            continue
        cat_info = ORDER_CATEGORY_MAP.get(str(o.get("category", "general goods")).lower())
        if cat_info and cat_info["restriction"] == "prohibited":
            skipped.append({"order_id": o["order_id"], "reason": "Prohibited goods cannot enter optimization."})
            continue
        if cat_info and cat_info["restriction"] == "restricted":
            comp = db.companies.find_one({"_id": to_object_id(company_id)}, {"allow_restricted_cargo": 1}) if to_object_id(company_id) else None
            if not (comp or {}).get("allow_restricted_cargo") or not o.get("restricted_approved", False):
                skipped.append({"order_id": o["order_id"], "reason": "Restricted goods require company authorization and Admin manual approval."})
                continue
        eligible.append(o)
    return eligible, skipped


def _compute_honest_comparison(
    baseline_routes: list[dict],
    baseline_summary: dict,
    opt_routes: list[dict],
    opt_summary: dict,
    total_orders: int,
    distance_source: str,
) -> dict:
    """
    Compare baseline vs OR-Tools strictly on IDENTICAL exact order-ID sets, fleet assumptions,
    distance source, and cost model. Suppress savings when sets differ!
    """
    base_ids = {str(oid) for r in baseline_routes for oid in (r.get("order_ids") or [])}
    opt_ids = {str(oid) for r in opt_routes for oid in (r.get("order_ids") or [])}
    exact_set_match = (base_ids == opt_ids) and (len(base_ids) > 0)
    counts_match = (len(base_ids) == len(opt_ids))

    if exact_set_match:
        dist_saved = round(baseline_summary["total_distance_km"] - opt_summary["total_distance_km"], 2)
        fuel_saved = round(baseline_summary["total_fuel_l"] - opt_summary["total_fuel_l"], 2)
        cost_saved = round(baseline_summary["total_cost"] - opt_summary["total_cost"], 2)
        dist_pct = safe_pct_change(baseline_summary["total_distance_km"], opt_summary["total_distance_km"])
        fuel_pct = safe_pct_change(baseline_summary["total_fuel_l"], opt_summary["total_fuel_l"])
        cost_pct = safe_pct_change(baseline_summary["total_cost"], opt_summary["total_cost"])
        if dist_saved < 0:
            note = "Exact same order IDs covered. OR-Tools distance was slightly longer on this run; actual result displayed."
        else:
            note = f"Both plans cover the exact same {len(opt_ids)}/{total_orders} order IDs under identical fleet, constraints, and distance source ({distance_source})."
    else:
        dist_saved = None
        fuel_saved = None
        cost_saved = None
        dist_pct = None
        fuel_pct = None
        cost_pct = None
        if len(base_ids) == 0 and len(opt_ids) == 0:
            note = "No orders assigned in either plan; savings suppressed."
        elif counts_match:
            note = (
                f"Both plans assigned {len(opt_ids)} orders, but to different order IDs "
                f"(baseline-only: {len(base_ids - opt_ids)}, optimized-only: {len(opt_ids - base_ids)}). "
                "Savings suppressed because covered order sets differ."
            )
        else:
            note = (
                f"Coverage differs: Baseline assigned {len(base_ids)}/{total_orders} orders, "
                f"OR-Tools assigned {len(opt_ids)}/{total_orders} orders. "
                "Savings suppressed because covered order sets differ."
            )

    return {
        "distance_saved_km": dist_saved,
        "distance_reduction_pct": dist_pct,
        "fuel_saved_l": fuel_saved,
        "fuel_reduction_pct": fuel_pct,
        "cost_saved": cost_saved,
        "cost_reduction_pct": cost_pct,
        "baseline_vehicles_used": baseline_summary["vehicles_used"],
        "optimized_vehicles_used": opt_summary["vehicles_used"],
        "baseline_orders_covered": len(base_ids),
        "optimized_orders_covered": len(opt_ids),
        "total_orders": total_orders,
        "exact_order_set_match": exact_set_match,
        "coverage_comparable": exact_set_match,
        "savings_suppressed": not exact_set_match,
        "distance_source": distance_source,
        "coverage_note": note,
    }


def validate_optimization_inputs(company_id: str, options: dict | None = None) -> dict:
    """
    Fast pre-flight validation executed before matrix/solver work.
    Catches missing warehouses, bad coordinates, missing vehicles/orders, capacity overflow,
    and unavailable drivers immediately with actionable messages.
    """
    options = options or {}
    db = get_db()
    errors: list[str] = []
    warnings: list[str] = []

    excluded_wh_ids = {str(x) for x in (options.get("excluded_warehouse_ids") or [])}
    excluded_veh_ids = {str(x) for x in (options.get("excluded_vehicle_ids") or [])}
    allowed_wh_scope = options.get("allowed_warehouse_ids")
    allowed_wh_set = {str(x) for x in allowed_wh_scope} if allowed_wh_scope is not None else None
    allow_partial = bool(options.get("allow_partial_recovery", True))

    warehouses = [
        w for w in db.warehouses.find({"company_id": company_id, "status": "active"}).sort("warehouse_code", 1)
        if str(w["_id"]) not in excluded_wh_ids
        and w.get("warehouse_code") not in excluded_wh_ids
        and (allowed_wh_set is None or str(w["_id"]) in allowed_wh_set)
    ]
    if not warehouses:
        errors.append("No active warehouse is selected or available.")
    else:
        for w in warehouses:
            if not is_valid_coord(w.get("lat"), w.get("lng")):
                errors.append(f"Coordinates missing or invalid for warehouse {w.get('name') or w.get('warehouse_code')}.")

    active_wh_ids = {str(w["_id"]) for w in warehouses}
    drivers_by_id = {str(d["_id"]): d for d in db.drivers.find({"company_id": company_id})}
    vehicles = [
        v for v in db.vehicles.find({"company_id": company_id, "status": {"$in": ["available", "assigned"]}})
        if str(v["_id"]) not in excluded_veh_ids
        and v.get("vehicle_code") not in excluded_veh_ids
        and str(v.get("warehouse_id", "")) in active_wh_ids
    ]
    if warehouses and not vehicles:
        errors.append("No available vehicles for the selected warehouse(s).")

    unavailable_driver_notes = []
    for v in vehicles:
        did = str(v.get("driver_id") or "")
        if not did:
            unavailable_driver_notes.append(f"{v.get('vehicle_code')}: no driver assigned")
            continue
        drv = drivers_by_id.get(did)
        if not drv:
            unavailable_driver_notes.append(f"{v.get('vehicle_code')}: driver record missing")
        elif drv.get("availability") not in ("available", "assigned", "on_duty"):
            unavailable_driver_notes.append(f"{v.get('vehicle_code')}: driver {drv.get('name')} is '{drv.get('availability')}'")
    if unavailable_driver_notes:
        warnings.append("Driver availability notice — " + "; ".join(unavailable_driver_notes[:4]))

    extra_filter: dict = {}
    if options.get("order_ids"):
        extra_filter["order_id"] = {"$in": options["order_ids"]}
    orders, skipped = _eligible_orders_query(company_id, extra_filter or None)
    if not orders:
        errors.append("No eligible pending orders available to optimize.")
    else:
        for o in orders:
            if not is_valid_coord(o.get("lat"), o.get("lng")):
                errors.append(f"Delivery coordinates missing or invalid for Order {o.get('order_id')}.")
            wh_ref = o.get("warehouse_id")
            if wh_ref and active_wh_ids and str(wh_ref) not in active_wh_ids:
                errors.append(f"Order {o.get('order_id')} belongs to an inactive or unauthorized warehouse.")

    total_demand = sum(float(o.get("weight_kg", 0) or 0) for o in orders)
    total_cap = sum(float(v.get("max_weight_kg", 0) or 0) for v in vehicles)
    if orders and vehicles and total_demand > total_cap + 1e-6:
        msg = f"Selected goods ({round(total_demand, 1)} kg) exceed available vehicle capacity ({round(total_cap, 1)} kg)."
        if allow_partial:
            warnings.append(msg + " Partial-delivery recovery will maximize feasible coverage.")
        else:
            errors.append(msg)

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "counts": {
            "warehouses": len(warehouses),
            "vehicles": len(vehicles),
            "orders": len(orders),
            "skipped_orders": len(skipped),
            "total_demand_kg": round(total_demand, 2),
            "total_capacity_kg": round(total_cap, 2),
        },
    }


def run_company_optimization(
    company_id: str,
    options: dict | None = None,
    user: dict | None = None,
    persist: bool = True,
) -> dict:
    """
    Execute MD-CVRP optimization + baseline comparison + risk analysis + independent verification.
    Raises PlanValidationError on unsafe parameters, stale version conflicts, or failed verification.
    """
    options = options or {}
    db = get_db()

    # Priority 1.1: Capacity limits and return-to-depot are MANDATORY for operational routes
    respect_capacity = options.get("respect_capacity", True)
    return_to_depot = options.get("return_to_depot", True)
    if respect_capacity is False or str(respect_capacity).lower() == "false":
        raise PlanValidationError(
            "Vehicle weight capacity limits are mandatory and cannot be disabled for operational routes.",
            status_code=400,
        )
    if return_to_depot is False or str(return_to_depot).lower() == "false":
        raise PlanValidationError(
            "Return to assigned home depot is mandatory and cannot be disabled for operational routes.",
            status_code=400,
        )

    # Check optimistic concurrency version when persisting
    current_version = _get_current_plan_version(db, company_id)
    expected_version = options.get("expected_version")
    if persist and expected_version is not None:
        if int(expected_version) != current_version:
            raise PlanValidationError(
                f"Plan conflict: expected version {expected_version}, but current plan version is {current_version}. Refresh and preview again.",
                status_code=409,
                details={"current_version": current_version, "expected_version": int(expected_version)},
            )

    t_total_start = time.perf_counter()
    objective = str(options.get("objective", "min_distance") or "min_distance").lower().strip()
    if objective not in ("min_distance", "min_cost", "lowest_fuel_cost", "lowest_total_cost", "avoid_tolls", "safety", "balanced"):
        objective = "min_distance"
    time_limit_s = max(2, min(30, int(options.get("time_limit_s") or Config.OPTIMIZATION_TIME_LIMIT)))
    allow_partial_recovery = bool(options.get("allow_partial_recovery", True))
    use_osrm = bool(options.get("use_osrm", True))
    run_label = options.get("label", "Route Optimization Run")

    excluded_wh_ids = {str(x) for x in (options.get("excluded_warehouse_ids") or [])}
    excluded_veh_ids = {str(x) for x in (options.get("excluded_vehicle_ids") or [])}
    included_order_ids = options.get("order_ids")
    demand_multiplier = max(0.1, float(options.get("demand_multiplier", 1.0) or 1.0))
    fuel_price_multiplier = max(0.1, float(options.get("fuel_price_multiplier", 1.0) or 1.0))
    virtual_vehicles = options.get("virtual_vehicles") or []

    # Protect active trips (dispatched / in_transit) when replanning
    locked_order_ids = _active_trip_order_ids(db, company_id) if persist else set()
    locked_vehicle_ids = _active_trip_vehicle_ids(db, company_id) if persist else set()

    # Optional warehouse manager scoping
    allowed_wh_scope = options.get("allowed_warehouse_ids")
    if allowed_wh_scope is not None:
        allowed_wh_set = {str(x) for x in allowed_wh_scope}
    else:
        allowed_wh_set = None

    # 1. Load warehouses
    warehouses = [
        w for w in db.warehouses.find({"company_id": company_id, "status": "active"}).sort("warehouse_code", 1)
        if str(w["_id"]) not in excluded_wh_ids
        and w.get("warehouse_code") not in excluded_wh_ids
        and (allowed_wh_set is None or str(w["_id"]) in allowed_wh_set)
    ]
    active_wh_ids = {str(w["_id"]) for w in warehouses}
    warehouses_by_id = {str(w["_id"]): w for w in warehouses}

    # 2. Load vehicles
    drivers_by_id = {str(d["_id"]): d for d in db.drivers.find({"company_id": company_id})}
    raw_vehicles = list(
        db.vehicles.find({
            "company_id": company_id,
            "status": {"$in": ["available", "assigned"]},
        }).sort("vehicle_code", 1)
    )
    vehicles = []
    for v in raw_vehicles:
        vid_str = str(v["_id"])
        if vid_str in excluded_veh_ids or v.get("vehicle_code") in excluded_veh_ids:
            continue
        if vid_str in locked_vehicle_ids:
            continue
        if str(v.get("warehouse_id", "")) not in active_wh_ids:
            continue
        vc = deepcopy(v)
        if fuel_price_multiplier != 1.0:
            fp = float(vc.get("fuel_price") or Config.DEFAULT_FUEL_PRICE.get(str(vc.get("fuel_type", "diesel")).lower(), 95.0))
            vc["fuel_price"] = round(fp * fuel_price_multiplier, 2)
        drv = drivers_by_id.get(str(vc.get("driver_id", "")))
        vc["driver_name"] = drv.get("name", "Unassigned") if drv else vc.get("driver_name", "Unassigned")
        vehicles.append(vc)

    # Virtual vehicles ONLY permitted in non-persisted What-If simulations
    if virtual_vehicles and not persist:
        for idx, vv in enumerate(virtual_vehicles):
            target_wh_id = str(vv.get("warehouse_id") or (str(warehouses[0]["_id"]) if warehouses else ""))
            if target_wh_id not in active_wh_ids:
                continue
            target_wh = warehouses_by_id[target_wh_id]
            vehicles.append({
                "_id": f"virtual-{idx+1}",
                "company_id": company_id,
                "vehicle_code": vv.get("vehicle_code") or f"SPOT-{idx+1}",
                "vehicle_name": vv.get("vehicle_name") or f"Virtual Spot Truck {idx+1}",
                "registration_number": vv.get("registration_number") or "TEMP-SPOT",
                "vehicle_type": vv.get("vehicle_type") or "general",
                "ownership_type": vv.get("ownership_type") or "spot",
                "max_weight_kg": float(vv.get("max_weight_kg", 800) or 800),
                "mileage_km_per_l": float(vv.get("mileage_km_per_l", 9.0) or 9.0),
                "fuel_type": vv.get("fuel_type") or "diesel",
                "fuel_price": float(vv.get("fuel_price", 95.0) or 95.0) * fuel_price_multiplier,
                "operating_cost_per_km": float(vv.get("operating_cost_per_km", 2.5) or 2.5),
                "fixed_dispatch_cost": float(vv.get("fixed_dispatch_cost", 200.0) or 200.0),
                "spot_hiring_cost": float(vv.get("spot_hiring_cost", 1500.0) or 1500.0),
                "lease_cost": float(vv.get("lease_cost", 0.0) or 0.0),
                "warehouse_id": target_wh_id,
                "warehouse_code": target_wh.get("warehouse_code", ""),
                "driver_name": "Temporary Driver",
                "status": "available",
                "color": "#0D9488",
                "goods_compatibility": vv.get("goods_compatibility") or ["all"],
            })

    # 3. Load eligible orders (with optional delivery_date scoping)
    extra_filter: dict = {}
    if included_order_ids:
        extra_filter["order_id"] = {"$in": included_order_ids}
    if options.get("delivery_date") and not options.get("include_all_dates"):
        extra_filter["delivery_date"] = str(options["delivery_date"])[:10]
    raw_orders, skipped_orders = _eligible_orders_query(company_id, extra_filter or None, excluded_order_ids=locked_order_ids)
    if options.get("override_orders") is not None and not persist:
        raw_orders = options["override_orders"]
        skipped_orders = []

    orders = []
    for o in raw_orders:
        oc = deepcopy(o)
        if demand_multiplier != 1.0:
            oc["weight_kg"] = round(float(oc.get("weight_kg", 0) or 0) * demand_multiplier, 2)
        orders.append(oc)

    if not warehouses or not vehicles or not orders:
        reason = (
            "No active warehouses available." if not warehouses
            else "No operational vehicles available (all may be inactive, in maintenance, or on active trips)." if not vehicles
            else "No eligible pending orders to optimize."
        )
        empty_sum = aggregate_route_metrics([])
        return serialize_doc({
            "solver_status": "NO_WORK" if not orders else "INFEASIBLE",
            "message": reason,
            "plan_version": current_version,
            "distance_source": "none",
            "distance_source_label": "No routing requested",
            "routes": [],
            "unassigned_orders": [
                {"order_id": o.get("order_id"), "reason": reason, "weight_kg": o.get("weight_kg", 0)}
                for o in orders
            ],
            "skipped_orders": skipped_orders,
            "summary": empty_sum,
            "baseline_summary": empty_sum,
            "comparison": _compute_honest_comparison([], empty_sum, [], empty_sum, len(orders), "none"),
            "integrity_check": {"all_verified": True, "capacity_violations": 0, "duplicate_assignments": 0},
            "is_persisted": False,
            "is_preview": not persist,
        })

    # 5. Validate coordinates BEFORE matrix construction (never crash with TypeError 500!)
    t_val_end = time.perf_counter()
    for w in warehouses:
        if not is_valid_coord(w.get("lat"), w.get("lng")):
            raise PlanValidationError(
                f"Warehouse coordinates missing or invalid for {w.get('name') or w.get('warehouse_code')}.",
                status_code=400,
            )
    bad_order_coords = [o.get("order_id") for o in orders if not is_valid_coord(o.get("lat"), o.get("lng"))]
    if bad_order_coords:
        raise PlanValidationError(
            f"Delivery coordinates missing or invalid for Order {bad_order_coords[0]}"
            + (f" (and {len(bad_order_coords) - 1} more)." if len(bad_order_coords) > 1 else "."),
            status_code=400,
            details={"invalid_order_ids": bad_order_coords},
        )

    # Surface driver availability notices without breaking unassigned-driver planning previews
    driver_warnings = []
    for v in vehicles:
        did = str(v.get("driver_id") or "")
        if not did:
            driver_warnings.append(f"{v.get('vehicle_code')}: no driver assigned")
        else:
            d = drivers_by_id.get(did)
            if not d:
                driver_warnings.append(f"{v.get('vehicle_code')}: driver record missing")
            elif d.get("availability") not in ("available", "assigned", "on_duty"):
                driver_warnings.append(f"{v.get('vehicle_code')}: driver {d.get('name')} is '{d.get('availability')}'")

    # Build coordinate table: [warehouses..., orders...]
    coords = []
    wh_node_map = {}
    for idx, w in enumerate(warehouses):
        wh_node_map[str(w["_id"])] = idx
        coords.append((float(w["lat"]), float(w["lng"])))
    order_node_start = len(warehouses)
    for o in orders:
        coords.append((float(o["lat"]), float(o["lng"])))

    t_mat_start = time.perf_counter()
    matrix_data = build_distance_matrix(coords, use_osrm=use_osrm)
    dist_km = matrix_data["distance_matrix_km"]
    dur_min = matrix_data["duration_matrix_min"]
    t_mat_end = time.perf_counter()

    # 6. Nearest-Neighbour baseline (identical inputs/constraints)
    baseline = run_nearest_neighbour_baseline(
        warehouses=warehouses,
        vehicles=vehicles,
        orders=orders,
        distance_matrix_km=dist_km,
        duration_matrix_min=dur_min,
        wh_node_map=wh_node_map,
        order_node_start=order_node_start,
    )

    # 7. Google OR-Tools MD-CVRP
    t_solve_start = time.perf_counter()
    solved = solve_mdcvrp(
        warehouses=warehouses,
        vehicles=vehicles,
        orders=orders,
        distance_matrix_km=dist_km,
        duration_matrix_min=dur_min,
        wh_node_map=wh_node_map,
        order_node_start=order_node_start,
        coords=coords,
        objective=objective,
        time_limit_s=time_limit_s,
        allow_partial_recovery=allow_partial_recovery,
        respect_capacity=True,
        return_to_depot=True,
    )
    t_solve_end = time.perf_counter()

    # 8. Road geometry (short-circuit immediately if OSRM table just fell back; parallelize if reachable!)
    t_geom_start = time.perf_counter()
    vehicles_by_id = {str(v["_id"]): v for v in vehicles}
    osrm_for_geom = bool(use_osrm and matrix_data["distance_source"] != "haversine_fallback")

    active_routes_for_geom = []
    for r in solved["routes"]:
        if r["stops"]:
            route_pts = [(r["warehouse_lat"], r["warehouse_lng"])]
            for s in r["stops"]:
                route_pts.append((s["lat"], s["lng"]))
            route_pts.append((r["warehouse_lat"], r["warehouse_lng"]))
            active_routes_for_geom.append((r, route_pts))
        else:
            r["geometry"] = []
            r["geometry_source"] = "none"
            r["is_approximate_geometry"] = False

    if active_routes_for_geom:
        if osrm_for_geom and len(active_routes_for_geom) > 1:
            with ThreadPoolExecutor(max_workers=min(4, len(active_routes_for_geom))) as pool:
                geoms = list(pool.map(lambda pair: fetch_route_geometry(pair[1], use_osrm=True), active_routes_for_geom))
        else:
            geoms = [fetch_route_geometry(pts, use_osrm=osrm_for_geom) for _, pts in active_routes_for_geom]
        for (r, _), geom in zip(active_routes_for_geom, geoms):
            r["geometry"] = geom["geometry"]
            r["geometry_source"] = geom["geometry_source"]
            r["is_approximate_geometry"] = geom["is_approximate"]

    # Add IST estimated arrival times per stop
    now_ist = datetime.now(IST)
    for r in solved["routes"]:
        for s in r.get("stops", []):
            eta_min = float(s.get("eta_minutes", 0) or 0)
            s["estimated_arrival_ist"] = (now_ist + timedelta(minutes=eta_min)).strftime("%I:%M %p IST")
    t_geom_end = time.perf_counter()

    # 9. Independent verification BEFORE persisting
    integrity = verify_solution_integrity(
        company_id=company_id,
        routes=solved["routes"],
        unassigned_orders=solved["unassigned_orders"],
        requested_orders=orders,
        vehicles_by_id=vehicles_by_id,
        warehouses_by_id=warehouses_by_id,
        require_virtual_allowed=not persist,
    )

    comparison = _compute_honest_comparison(
        baseline_routes=baseline["routes"],
        baseline_summary=baseline["summary"],
        opt_routes=solved["routes"],
        opt_summary=solved["summary"],
        total_orders=len(orders),
        distance_source=matrix_data["distance_source"],
    )

    # If strict mode returned infeasible with 0 routes when persisting, DO NOT wipe previous valid plan!
    if persist and not integrity["all_verified"]:
        raise PlanValidationError(
            "Optimization solution failed independent integrity verification; previous valid plan was preserved.",
            status_code=422,
            details={"integrity_check": integrity},
        )

    t_total_end = time.perf_counter()
    result_payload = {
        "label": run_label,
        "company_id": company_id,
        "objective": objective,
        "solver_status": solved["solver_status"],
        "is_partial_recovery": solved["is_partial_recovery"],
        "is_proven_optimal": False,
        "calculation_time_s": round(t_total_end - t_total_start, 3),
        "solver_time_s": solved["calculation_time_s"],
        "timings": {
            "validate_ms": round((t_val_end - t_total_start) * 1000, 1),
            "matrix_ms": round((t_mat_end - t_mat_start) * 1000, 1),
            "solve_ms": round((t_solve_end - t_solve_start) * 1000, 1),
            "geometry_ms": round((t_geom_end - t_geom_start) * 1000, 1),
            "total_ms": round((t_total_end - t_total_start) * 1000, 1),
        },
        "driver_warnings": driver_warnings,
        "distance_source": matrix_data["distance_source"],
        "distance_source_label": matrix_data["distance_source_label"],
        "cache_hit": matrix_data["cache_hit"],
        "total_warehouses": len(warehouses),
        "total_vehicles": len(vehicles),
        "total_orders": len(orders),
        "total_capacity_kg": round(sum(float(v.get("max_weight_kg", 0) or 0) for v in vehicles), 2),
        "total_demand_kg": round(sum(float(o.get("weight_kg", 0) or 0) for o in orders), 2),
        "routes": solved["routes"],
        "unassigned_orders": solved["unassigned_orders"],
        "skipped_orders": skipped_orders,
        "summary": solved["summary"],
        "baseline_summary": baseline["summary"],
        "baseline_routes": baseline["routes"],
        "comparison": comparison,
        "integrity_check": integrity,
        "assumptions": cost_assumptions_doc(),
        "is_persisted": False,
        "is_preview": not persist,
        "plan_version": current_version,
        "created_at": utc_now(),
    }

    if persist:
        # Strict mode infeasible: preserve existing valid plan rather than wiping it with 0 routes
        if not allow_partial_recovery and not solved["routes"] and solved["unassigned_orders"]:
            raise PlanValidationError(
                f"No complete feasible plan found ({solved['solver_status']}). Previous valid plan preserved.",
                status_code=422,
                details={
                    "solver_status": solved["solver_status"],
                    "unassigned_orders": solved["unassigned_orders"],
                },
            )

        # Atomic version bump (conditional write prevents race overwrites!)
        comp_oid = to_object_id(company_id)
        if comp_oid:
            if expected_version is not None:
                updated_comp = db.companies.find_one_and_update(
                    {"_id": comp_oid, "$or": [{"plan_version": current_version}, {"plan_version": {"$exists": False}}]},
                    {"$set": {"plan_version": current_version + 1, "updated_at": utc_now()}},
                )
                if not updated_comp:
                    raise PlanValidationError(
                        "Another user updated the route plan concurrently. Refresh and try again.",
                        status_code=409,
                    )
            else:
                db.companies.update_one(
                    {"_id": comp_oid},
                    {"$inc": {"plan_version": 1}, "$set": {"updated_at": utc_now()}},
                )
        new_version = current_version + 1
        result_payload["plan_version"] = new_version
        result_payload["is_persisted"] = True
        result_payload["is_preview"] = False

        run_doc = {
            **{k: v for k, v in result_payload.items() if k not in ("routes", "baseline_routes")},
            "created_by": str(user["_id"]) if user and "_id" in user else None,
            "created_by_name": user.get("name", "System") if user else "System",
        }
        inserted = db.optimization_runs.insert_one(run_doc)
        run_id = str(inserted.inserted_id)
        result_payload["id"] = run_id

        # Only supersede PLANNED routes (never overwrite dispatched / in_transit active trips!)
        db.routes.update_many(
            {"company_id": company_id, "status": "planned"},
            {"$set": {"status": "superseded", "superseded_by_run_id": run_id, "updated_at": utc_now()}},
        )

        # Save new planned routes linked to this optimization_run_id & plan_version
        # Also link any overlapping open draft/planned trip non-destructively so Driver Navigation stays synced.
        open_trips = list(
            db.trips.find({
                "company_id": company_id,
                "status": {"$in": ["draft", "planned", "awaiting_inspection", "approved"]},
            })
        )
        for r in solved["routes"]:
            if not r["stops"]:
                continue
            r_order_set = {s["order_id"] for s in r["stops"]}
            matched_trip = None
            best_overlap = 0
            for t in open_trips:
                t_orders = set(t.get("order_ids") or [])
                overlap = len(r_order_set & t_orders)
                if overlap > best_overlap:
                    best_overlap = overlap
                    matched_trip = t
                elif matched_trip is None and str(t.get("vehicle_id") or "") == str(r.get("vehicle_id") or ""):
                    matched_trip = t

            if matched_trip:
                r["trip_id"] = str(matched_trip["_id"])
                r["trip_code"] = matched_trip.get("trip_code", "")
                if not r.get("driver_id") and matched_trip.get("driver_id"):
                    r["driver_id"] = str(matched_trip["driver_id"])
                    drv = drivers_by_id.get(str(matched_trip["driver_id"]))
                    r["driver_name"] = drv.get("name", r.get("driver_name", "Unassigned")) if drv else r.get("driver_name", "Unassigned")

            route_doc = {
                **r,
                "company_id": company_id,
                "optimization_run_id": run_id,
                "plan_version": new_version,
                "status": "planned",
                "created_at": utc_now(),
                "updated_at": utc_now(),
            }
            ri = db.routes.insert_one(route_doc)
            route_id = str(ri.inserted_id)
            r["id"] = route_id
            r["optimization_run_id"] = run_id
            r["plan_version"] = new_version
            r["status"] = "planned"

            if matched_trip:
                trip_updates = {
                    "route_id": route_id,
                    "route_version": new_version,
                    "distance_km": r.get("distance_km"),
                    "duration_min": r.get("duration_min"),
                    "fuel_consumption_l": r.get("fuel_consumption_l"),
                    "fuel_cost": r.get("fuel_cost"),
                    "estimated_cost": r.get("incremental_trip_cost"),
                    "toll_charges": r.get("toll_charges"),
                    "toll_status": r.get("toll_status"),
                    "updated_at": utc_now(),
                }
                if matched_trip.get("status") == "draft":
                    trip_updates["status"] = "planned"
                if not matched_trip.get("vehicle_id") and r.get("vehicle_id") and not str(r["vehicle_id"]).startswith("virtual-"):
                    trip_updates["vehicle_id"] = str(r["vehicle_id"])
                if not matched_trip.get("driver_id") and r.get("driver_id"):
                    trip_updates["driver_id"] = str(r["driver_id"])
                db.trips.update_one({"_id": matched_trip["_id"], "company_id": company_id}, {"$set": trip_updates})

        # Update order statuses atomically (guarding against touching dispatched/in_transit/delivered)
        for r in solved["routes"]:
            for s in r["stops"]:
                db.orders.update_one(
                    {
                        "company_id": company_id,
                        "order_id": s["order_id"],
                        "status": {"$in": list(PLANNING_ALLOWED_ORDER_STATUSES)},
                    },
                    {
                        "$set": {
                            "status": "assigned",
                            "assigned_vehicle_id": r["vehicle_id"],
                            "assigned_vehicle_code": r["vehicle_code"],
                            "assigned_driver_id": r["driver_id"],
                            "assigned_warehouse_id": r["warehouse_id"],
                            "optimization_run_id": run_id,
                            "updated_at": utc_now(),
                        },
                        "$unset": {"unassigned_reason": ""},
                    },
                )

        for uo in solved["unassigned_orders"]:
            db.orders.update_one(
                {
                    "company_id": company_id,
                    "order_id": uo["order_id"],
                    "status": {"$in": list(PLANNING_ALLOWED_ORDER_STATUSES)},
                },
                {
                    "$set": {
                        "status": "unassigned",
                        "unassigned_reason": uo["reason"],
                        "assigned_vehicle_id": None,
                        "assigned_vehicle_code": None,
                        "assigned_driver_id": None,
                        "optimization_run_id": run_id,
                        "updated_at": utc_now(),
                    }
                },
            )

        # Reset ONLY non-active 'assigned' vehicles back to 'available', then reserve used ones
        db.vehicles.update_many(
            {"company_id": company_id, "status": "assigned", "_id": {"$nin": [to_object_id(vid) for vid in locked_vehicle_ids if to_object_id(vid)]}},
            {"$set": {"status": "available", "updated_at": utc_now()}},
        )
        for r in solved["routes"]:
            if r["stops"] and not str(r["vehicle_id"]).startswith("virtual-"):
                v_oid = to_object_id(r["vehicle_id"])
                if v_oid:
                    db.vehicles.update_one(
                        {"_id": v_oid, "company_id": company_id, "status": "available"},
                        {"$set": {"status": "assigned", "updated_at": utc_now()}},
                    )

        log_activity(
            action="optimize_routes",
            entity_type="optimization_run",
            entity_id=run_id,
            details=(
                f"v{new_version} | Objective={objective} | Status={solved['solver_status']} | "
                f"Assigned={solved['summary']['orders_assigned']}/{len(orders)} | "
                f"Distance={solved['summary']['total_distance_km']} km"
            ),
            company_id=company_id,
            user=user,
        )
        push_notification(
            company_id=company_id,
            title=f"Route plan v{new_version} saved",
            message=(
                f"{solved['summary']['orders_assigned']}/{len(orders)} orders assigned across "
                f"{solved['summary']['vehicles_used']} vehicles ({solved['summary']['total_distance_km']} km)."
            ),
            level="success" if not solved["unassigned_orders"] else "warning",
            category="optimization",
        )

    return serialize_doc(result_payload)


def verify_and_dispatch_routes(
    company_id: str,
    route_ids: list[str] | None = None,
    expected_run_id: str | None = None,
    expected_version: int | None = None,
    allowed_warehouse_ids: set[str] | None = None,
    user: dict | None = None,
) -> dict:
    """
    Re-verify planned routes against CURRENT DB state before atomic dispatch.
    Prevents dispatching stale runs, overloaded trucks, unavailable vehicles, or duplicate drivers.
    """
    db = get_db()
    current_version = _get_current_plan_version(db, company_id)
    if expected_version is not None and int(expected_version) != current_version:
        raise PlanValidationError(
            f"Stale dispatch rejected: plan version is now v{current_version} (expected v{expected_version}).",
            status_code=409,
        )

    q: dict = {"company_id": company_id, "status": "planned"}
    if route_ids:
        oids = [to_object_id(rid) for rid in route_ids if to_object_id(rid)]
        if not oids:
            raise PlanValidationError("No valid route IDs provided.", status_code=400)
        q["_id"] = {"$in": oids}
    if expected_run_id:
        q["optimization_run_id"] = expected_run_id
    if allowed_warehouse_ids is not None:
        q["warehouse_id"] = {"$in": list(allowed_warehouse_ids)}

    planned = list(db.routes.find(q))
    if not planned:
        raise PlanValidationError("No matching planned routes available to dispatch.", status_code=400)

    errors = []
    seen_orders = set()
    seen_vehicles = set()
    seen_drivers = set()

    for r in planned:
        vcode = r.get("vehicle_code", str(r["_id"]))
        vid = str(r.get("vehicle_id", ""))
        v_oid = to_object_id(vid)
        v = db.vehicles.find_one({"_id": v_oid, "company_id": company_id}) if v_oid else None
        if not v:
            errors.append(f"{vcode}: Vehicle no longer exists in your company.")
            continue
        if v.get("status") not in ("available", "assigned"):
            errors.append(f"{vcode}: Vehicle status is '{v.get('status')}' and cannot be dispatched.")
        if vid in seen_vehicles:
            errors.append(f"{vcode}: Duplicate route reservation for the same vehicle.")
        seen_vehicles.add(vid)

        wh_oid = to_object_id(r.get("warehouse_id"))
        wh = db.warehouses.find_one({"_id": wh_oid, "company_id": company_id}) if wh_oid else None
        if not wh or wh.get("status") != "active":
            errors.append(f"{vcode}: Assigned warehouse is inactive or missing.")

        # Driver eligibility check (manual verification, licence expiry, rest status, no conflicts)
        did = r.get("driver_id") or v.get("driver_id")
        if did:
            d_oid = to_object_id(did)
            drv = db.drivers.find_one({"_id": d_oid, "company_id": company_id}) if d_oid else None
            if not drv:
                errors.append(f"{vcode}: Assigned driver record not found.")
            else:
                from app.middleware.auth import get_platform_settings
                from app.routes.driver_routes import is_driver_licence_expired
                policies = get_platform_settings()
                if drv.get("availability") not in ("available", "assigned", "on_duty"):
                    errors.append(f"{vcode}: Driver {drv.get('name')} is '{drv.get('availability')}' (cannot dispatch).")
                if policies["require_verified_driver_for_dispatch"]:
                    if drv.get("verification_status") != "verified":
                        errors.append(f"{vcode}: Driver {drv.get('name')} is awaiting manual verification.")
                    if is_driver_licence_expired(drv):
                        errors.append(f"{vcode}: Driver {drv.get('name')}'s driving licence is expired.")
                if str(drv.get("vehicle_id", "")) not in ("", "None", vid):
                    errors.append(f"{vcode}: Driver {drv.get('name')} is currently linked to a different vehicle.")
            if str(did) in seen_drivers:
                errors.append(f"{vcode}: Driver conflict — same driver assigned to multiple routes.")
            seen_drivers.add(str(did))

        # Re-check load & order states against live DB
        total_w = 0.0
        for s in r.get("stops", []):
            oid_str = s.get("order_id")
            if oid_str in seen_orders:
                errors.append(f"{vcode}: Duplicate order {oid_str} across routes.")
            seen_orders.add(oid_str)
            o_doc = db.orders.find_one({"company_id": company_id, "order_id": oid_str})
            if not o_doc:
                errors.append(f"{vcode}: Order {oid_str} no longer exists.")
                continue
            if o_doc.get("status") not in ("assigned", "approved", "ready_for_dispatch", "pending"):
                errors.append(f"{vcode}: Order {oid_str} is '{o_doc.get('status')}' and cannot be dispatched.")
            ok, reason = is_order_compatible_with_vehicle(o_doc, v, str(r.get("warehouse_id", "")))
            if not ok:
                errors.append(f"{vcode} / {oid_str}: {reason}")
            total_w += float(o_doc.get("weight_kg", 0) or 0)

        max_cap = float(v.get("max_weight_kg", 0) or 0)
        if total_w > max_cap + 1e-5:
            errors.append(f"{vcode}: Load ({round(total_w, 1)} kg) exceeds vehicle capacity ({max_cap} kg).")

    if errors:
        raise PlanValidationError(
            "Dispatch verification failed. Resolve issues before dispatching.",
            status_code=409,
            details={"errors": errors},
        )

    # Atomic conditional transitions: planned -> dispatched
    dispatched_count = 0
    for r in planned:
        dispatch_now = utc_now()
        route_set = {
            "status": "dispatched",
            "dispatched_at": dispatch_now,
            "dispatched_by": str(user["_id"]) if user else None,
            "updated_at": dispatch_now,
        }
        # Find any linked or overlapping draft/planned trip to keep Trip lifecycle in sync
        linked_trip = None
        if r.get("trip_id") and to_object_id(r["trip_id"]):
            linked_trip = db.trips.find_one({"_id": to_object_id(r["trip_id"]), "company_id": company_id})
        if not linked_trip:
            linked_trip = db.trips.find_one({"company_id": company_id, "route_id": str(r["_id"])})
        if not linked_trip and r.get("order_ids"):
            linked_trip = db.trips.find_one({
                "company_id": company_id,
                "order_ids": {"$in": list(r.get("order_ids") or [])},
                "status": {"$in": ["draft", "planned", "awaiting_inspection", "approved"]},
            })
        if linked_trip:
            if not r.get("trip_id"):
                route_set["trip_id"] = str(linked_trip["_id"])
                route_set["trip_code"] = linked_trip.get("trip_code", "")
            if not r.get("driver_id") and linked_trip.get("driver_id"):
                route_set["driver_id"] = str(linked_trip["driver_id"])
                drv_doc = db.drivers.find_one({"_id": to_object_id(linked_trip["driver_id"]), "company_id": company_id}) if to_object_id(linked_trip["driver_id"]) else None
                if drv_doc:
                    route_set["driver_name"] = drv_doc.get("name", r.get("driver_name", "Unassigned"))

        res = db.routes.update_one(
            {"_id": r["_id"], "company_id": company_id, "status": "planned"},
            {"$set": route_set},
        )
        if res.modified_count == 0:
            continue
        dispatched_count += 1
        if linked_trip and linked_trip.get("status") in ("draft", "planned", "awaiting_inspection", "approved"):
            trip_sync = {
                "status": "dispatched",
                "route_id": str(r["_id"]),
                "dispatched_at": dispatch_now,
                "dispatched_by": (user or {}).get("name", ""),
                "updated_at": dispatch_now,
            }
            if not linked_trip.get("driver_id") and r.get("driver_id"):
                trip_sync["driver_id"] = str(r["driver_id"])
            db.trips.update_one({"_id": linked_trip["_id"], "company_id": company_id}, {"$set": trip_sync})
        v_oid = to_object_id(r.get("vehicle_id"))
        if v_oid:
            db.vehicles.update_one(
                {"_id": v_oid, "company_id": company_id},
                {"$set": {"status": "on_delivery", "updated_at": dispatch_now}},
            )
        for oid_str in r.get("order_ids", []):
            db.orders.update_one(
                {"company_id": company_id, "order_id": oid_str, "status": {"$in": ["assigned", "approved", "ready_for_dispatch", "pending"]}},
                {"$set": {"status": "dispatched", "updated_at": dispatch_now}},
            )

    if dispatched_count == 0:
        raise PlanValidationError("Routes were already dispatched or modified concurrently.", status_code=409)

    push_notification(
        company_id=company_id,
        title="Fleet dispatched",
        message=f"Verified and dispatched {dispatched_count} route(s).",
        level="success",
        category="dispatch",
    )
    log_activity("dispatch_verified", "route", "batch", f"Dispatched {dispatched_count} route(s)", company_id, user)
    return {"dispatched_count": dispatched_count, "message": f"Verified and dispatched {dispatched_count} route(s)."}


def handle_vehicle_breakdown(
    company_id: str,
    vehicle_id: str,
    stage: str = "before_dispatch",
    notes: str = "",
    apply_changes: bool = False,
    handover_confirmed: bool = False,
    user: dict | None = None,
) -> dict:
    """
    Dynamic Vehicle Breakdown Recovery.
    - Preserves delivered/failed stops permanently.
    - For active cargo already on a dispatched/in_transit truck, REQUIRES explicit
      handover_confirmed=True before reassigning to another vehicle.
    """
    db = get_db()
    v_oid = to_object_id(vehicle_id)
    vehicle = db.vehicles.find_one({"_id": v_oid, "company_id": company_id}) if v_oid else None
    if not vehicle:
        vehicle = db.vehicles.find_one({"vehicle_code": vehicle_id, "company_id": company_id})
    if not vehicle:
        return {"error": "Vehicle not found."}

    vid_str = str(vehicle["_id"])
    vcode = vehicle.get("vehicle_code", "")

    latest_run = db.optimization_runs.find_one({"company_id": company_id}, sort=[("created_at", -1)])
    active_routes = list(
        db.routes.find({
            "company_id": company_id,
            "status": {"$in": ["planned", "dispatched", "in_transit"]},
        })
    )
    prev_summary = latest_run.get("summary", {}) if latest_run else aggregate_route_metrics(active_routes)

    prev_assignment = {}
    affected_orders = []
    vehicle_active_route = None
    for r in active_routes:
        if str(r.get("vehicle_id")) == vid_str:
            vehicle_active_route = r
        for s in r.get("stops", []):
            prev_assignment[s["order_id"]] = r.get("vehicle_code")
            if str(r.get("vehicle_id")) == vid_str:
                affected_orders.append(s)

    # Auto-upgrade stage if the truck is actually dispatched or in_transit
    if vehicle_active_route and vehicle_active_route.get("status") in ACTIVE_TRIP_STATUSES:
        stage = "after_dispatch"

    if stage == "after_dispatch":
        preserved = [s for s in affected_orders if s.get("status") in ("delivered", "failed")]
        onboard = [s for s in affected_orders if s.get("status") not in ("delivered", "failed")]

        if apply_changes and onboard and not handover_confirmed:
            # Record breakdown safely, HOLD cargo until physical handover is confirmed!
            db.vehicles.update_one(
                {"_id": vehicle["_id"], "company_id": company_id},
                {"$set": {"status": "breakdown", "updated_at": utc_now()}},
            )
            db.breakdowns.insert_one({
                "company_id": company_id,
                "vehicle_id": vid_str,
                "vehicle_code": vcode,
                "stage": "after_dispatch",
                "notes": notes or "Post-dispatch breakdown reported.",
                "affected_order_ids": [s["order_id"] for s in onboard],
                "delivered_preserved_ids": [s["order_id"] for s in preserved],
                "replacement_vehicles": [],
                "handover_confirmed": False,
                "recovery_status": "AWAITING_PHYSICAL_HANDOVER",
                "resolved": False,
                "created_at": utc_now(),
            })
            push_notification(
                company_id=company_id,
                title=f"Post-dispatch breakdown: {vcode}",
                message=f"{len(onboard)} onboard orders await physical handover confirmation.",
                level="error",
                category="breakdown",
            )
            return {
                "stage": "after_dispatch",
                "requires_physical_handover": True,
                "handover_confirmed": False,
                "broken_vehicle": {"id": vid_str, "vehicle_code": vcode, "warehouse_id": vehicle.get("warehouse_id")},
                "preserved_delivered_orders": preserved,
                "onboard_cargo_requiring_handover": onboard,
                "handover_protocol": [
                    "Dispatch a recovery vehicle to the breakdown location OR return cargo to home depot.",
                    "Perform physical cargo scan & inspect fragile/refrigerated items.",
                    "Confirm physical handover below to unlock reassignment of remaining pending orders.",
                ],
                "recovery_status": "AWAITING_PHYSICAL_HANDOVER",
                "original_routes": serialize_doc(active_routes),
                "applied": True,
            }

        if not handover_confirmed:
            return {
                "stage": "after_dispatch",
                "requires_physical_handover": True,
                "handover_confirmed": False,
                "broken_vehicle": {"id": vid_str, "vehicle_code": vcode, "warehouse_id": vehicle.get("warehouse_id")},
                "preserved_delivered_orders": preserved,
                "onboard_cargo_requiring_handover": onboard,
                "handover_protocol": [
                    "Dispatch a recovery vehicle to the breakdown location OR return cargo to home depot.",
                    "Perform physical cargo scan & inspect fragile/refrigerated items.",
                    "Confirm physical handover to unlock reassignment of remaining pending orders.",
                ],
                "additional_distance_km": 0.0,
                "additional_cost": 0.0,
                "recovery_status": "AWAITING_PHYSICAL_HANDOVER" if onboard else "COMPLETED_NO_ONBOARD_CARGO",
                "original_routes": serialize_doc(active_routes),
                "applied": False,
            }

        # Physical handover confirmed: release onboard pending orders back to pending & replan ONLY those!
        onboard_ids = [s["order_id"] for s in onboard]
        if apply_changes and vehicle_active_route:
            db.routes.update_one(
                {"_id": vehicle_active_route["_id"]},
                {"$set": {"status": "aborted_breakdown", "updated_at": utc_now()}},
            )
            db.orders.update_many(
                {"company_id": company_id, "order_id": {"$in": onboard_ids}, "status": {"$nin": ["delivered", "failed"]}},
                {"$set": {"status": "pending", "assigned_vehicle_id": None, "assigned_vehicle_code": None, "updated_at": utc_now()}},
            )

    # Re-optimize pending freight excluding the broken vehicle
    opt_result = run_company_optimization(
        company_id=company_id,
        options={
            "objective": latest_run.get("objective", "min_distance") if latest_run else "min_distance",
            "excluded_vehicle_ids": [vid_str],
            "allow_partial_recovery": True,
            "label": f"Breakdown recovery ({vcode} unavailable)",
            "use_osrm": True,
        },
        user=user,
        persist=apply_changes,
    )

    reassignments = []
    replacement_vehicles = set()
    for r in opt_result.get("routes", []):
        for s in r.get("stops", []):
            oid = s["order_id"]
            if prev_assignment.get(oid) == vcode:
                reassignments.append({
                    "order_id": oid,
                    "locality": s.get("locality", s.get("delivery_address", "")),
                    "weight_kg": s.get("weight_kg", 0),
                    "from_vehicle": vcode,
                    "to_vehicle": r.get("vehicle_code"),
                    "to_warehouse": r.get("warehouse_name", ""),
                })
                replacement_vehicles.add(r.get("vehicle_code"))

    new_sum = opt_result.get("summary", {})
    add_dist = round(new_sum.get("total_distance_km", 0.0) - prev_summary.get("total_distance_km", 0.0), 2)
    add_cost = round(new_sum.get("total_cost", 0.0) - prev_summary.get("total_cost", 0.0), 2)
    unassigned = opt_result.get("unassigned_orders", [])
    status = "RECOVERED_FULL" if not unassigned else ("RECOVERED_PARTIAL" if reassignments else "FAILED")

    if apply_changes:
        db.vehicles.update_one(
            {"_id": vehicle["_id"], "company_id": company_id},
            {"$set": {"status": "breakdown", "updated_at": utc_now()}},
        )
        # Create persistent cargo handover record(s) when recovering post-dispatch cargo
        if stage == "after_dispatch" and reassignments:
            grouped: dict[str, list[dict]] = {}
            for ra in reassignments:
                grouped.setdefault(ra["to_vehicle"], []).append(ra)
            for to_vcode, items_list in grouped.items():
                to_v = db.vehicles.find_one({"company_id": company_id, "vehicle_code": to_vcode})
                db.cargo_handovers.insert_one({
                    "company_id": company_id,
                    "from_vehicle_id": vid_str,
                    "from_vehicle_code": vcode,
                    "from_driver_id": vehicle.get("driver_id"),
                    "to_vehicle_id": str(to_v["_id"]) if to_v else None,
                    "to_vehicle_code": to_vcode,
                    "to_driver_id": to_v.get("driver_id") if to_v else None,
                    "order_ids": [x["order_id"] for x in items_list],
                    "status": "confirmed" if handover_confirmed else "pending",
                    "confirmed_at": utc_now() if handover_confirmed else None,
                    "confirmed_by": user.get("name", "") if (handover_confirmed and user) else None,
                    "created_at": utc_now(),
                    "updated_at": utc_now(),
                })
        db.breakdowns.insert_one({
            "company_id": company_id,
            "vehicle_id": vid_str,
            "vehicle_code": vcode,
            "stage": stage,
            "handover_confirmed": handover_confirmed,
            "notes": notes or f"Breakdown recovery on {vcode}.",
            "affected_order_ids": [s["order_id"] for s in affected_orders if s.get("status") not in ("delivered", "failed")],
            "reassignments": reassignments,
            "replacement_vehicles": sorted(replacement_vehicles),
            "unassigned_orders": unassigned,
            "additional_distance_km": add_dist,
            "additional_cost": add_cost,
            "recovery_status": status,
            "resolved": False,
            "created_at": utc_now(),
        })
        push_notification(
            company_id=company_id,
            title=f"Breakdown recovery applied: {vcode}",
            message=f"Reassigned {len(reassignments)} orders to {', '.join(sorted(replacement_vehicles)) or 'none'}. Unassigned: {len(unassigned)}.",
            level="warning" if not unassigned else "error",
            category="breakdown",
        )
        log_activity("breakdown_recovered", "vehicle", vid_str, f"Reassigned {len(reassignments)} orders", company_id, user)

    return {
        "stage": stage,
        "handover_confirmed": handover_confirmed,
        "broken_vehicle": {"id": vid_str, "vehicle_code": vcode, "warehouse_id": vehicle.get("warehouse_id")},
        "affected_orders": affected_orders,
        "reassignments": reassignments,
        "replacement_vehicles": sorted(replacement_vehicles),
        "unassigned_orders": unassigned,
        "additional_distance_km": add_dist,
        "additional_cost": add_cost,
        "previous_summary": prev_summary,
        "new_summary": new_sum,
        "original_routes": serialize_doc(active_routes),
        "new_routes": opt_result.get("routes", []),
        "integrity_check": opt_result.get("integrity_check", {}),
        "distance_source_label": opt_result.get("distance_source_label", ""),
        "recovery_status": status,
        "applied": apply_changes,
    }


def evaluate_emergency_order(
    company_id: str,
    order_data: dict,
    apply_changes: bool = False,
    user: dict | None = None,
) -> dict:
    """Evaluate best insertion position for an urgent order preserving completed/failed stops."""
    db = get_db()
    active_routes = list(
        db.routes.find({"company_id": company_id, "status": {"$in": ["planned", "dispatched", "in_transit"]}})
    )
    if not active_routes:
        return {"error": "No active or planned routes exist. Run route optimization first."}

    vehicles_by_id = {str(v["_id"]): v for v in db.vehicles.find({"company_id": company_id})}
    new_lat = float(order_data["lat"])
    new_lng = float(order_data["lng"])
    new_weight = float(order_data["weight_kg"])

    best = None
    for r in active_routes:
        v = vehicles_by_id.get(str(r.get("vehicle_id", "")))
        if not v or v.get("status") in ("breakdown", "maintenance", "inactive"):
            continue
        ok, _ = is_order_compatible_with_vehicle(order_data, v, str(r.get("warehouse_id", "")))
        if not ok:
            continue
        current_weight = float(r.get("assigned_weight_kg", 0) or 0)
        max_cap = float(v.get("max_weight_kg", 0) or 0)
        if current_weight + new_weight > max_cap + 1e-6:
            continue

        stops = r.get("stops", [])
        depot = (float(r["warehouse_lat"]), float(r["warehouse_lng"]))
        min_pos = 0
        for i, s in enumerate(stops):
            if s.get("status") in ("delivered", "failed"):
                min_pos = i + 1

        for insert_pos in range(min_pos, len(stops) + 1):
            prev_pt = depot if insert_pos == 0 else (stops[insert_pos - 1]["lat"], stops[insert_pos - 1]["lng"])
            next_pt = depot if insert_pos == len(stops) else (stops[insert_pos]["lat"], stops[insert_pos]["lng"])
            orig_leg = haversine_km(prev_pt[0], prev_pt[1], next_pt[0], next_pt[1]) * 1.28
            new_legs = (
                haversine_km(prev_pt[0], prev_pt[1], new_lat, new_lng) * 1.28
                + haversine_km(new_lat, new_lng, next_pt[0], next_pt[1]) * 1.28
            )
            delta_km = max(0.0, new_legs - orig_leg)
            old_metrics = calculate_vehicle_route_metrics(v, r.get("distance_km", 0), r.get("duration_min", 0), current_weight)
            new_metrics = calculate_vehicle_route_metrics(
                v,
                r.get("distance_km", 0) + delta_km,
                r.get("duration_min", 0) + (delta_km / 28.0) * 60.0,
                current_weight + new_weight,
            )
            delta_cost = round(new_metrics["incremental_trip_cost"] - old_metrics["incremental_trip_cost"], 2)

            if best is None or delta_km < best["additional_distance_km"]:
                best = {
                    "route_id": str(r["_id"]),
                    "vehicle_id": str(r["vehicle_id"]),
                    "vehicle_code": r["vehicle_code"],
                    "warehouse_name": r.get("warehouse_name", ""),
                    "insert_position": insert_pos + 1,
                    "additional_distance_km": round(delta_km, 2),
                    "additional_cost": delta_cost,
                    "available_capacity_before_kg": round(max_cap - current_weight, 2),
                    "available_capacity_after_kg": round(max_cap - current_weight - new_weight, 2),
                    "new_utilization_pct": new_metrics["utilization_pct"],
                    "new_metrics": new_metrics,
                    "route_doc": r,
                }

    if not best:
        return {
            "feasible": False,
            "message": "No compatible active vehicle has sufficient remaining capacity for this emergency order.",
        }

    r_doc = best.pop("route_doc")
    new_metrics = best.pop("new_metrics")
    revised_stops = list(r_doc.get("stops", []))
    new_stop = {
        "order_id": order_data.get("order_id"),
        "customer_name": order_data.get("customer_name", "Emergency Customer"),
        "delivery_address": order_data.get("delivery_address", ""),
        "locality": order_data.get("locality", order_data.get("delivery_address", "")),
        "lat": new_lat,
        "lng": new_lng,
        "weight_kg": new_weight,
        "category": order_data.get("category", "General goods"),
        "priority": "urgent",
        "eta_minutes": 0,
        "leg_distance_km": best["additional_distance_km"],
        "status": "assigned",
        "is_emergency": True,
    }
    revised_stops.insert(best["insert_position"] - 1, new_stop)
    for i, s in enumerate(revised_stops):
        s["sequence"] = i + 1

    comp_doc = db.companies.find_one({"_id": to_object_id(company_id)}) if to_object_id(company_id) else None
    urgency_surcharge = float(
        order_data.get("urgency_surcharge")
        if order_data.get("urgency_surcharge") is not None
        else (comp_doc or {}).get("urgency_surcharge", Config.DEFAULT_URGENCY_SURCHARGE)
    )
    response = {
        "feasible": True,
        **best,
        "urgency_surcharge": round(urgency_surcharge, 2),
        "total_incremental_with_surcharge": round(best["additional_cost"] + urgency_surcharge, 2),
        "revised_stops": revised_stops,
        "payment_note": "Surcharge recorded in cost breakdown/invoice only. No payment collected.",
        "applied": False,
    }

    if apply_changes:
        existing = db.orders.find_one({"company_id": company_id, "order_id": order_data["order_id"]})
        if not existing:
            ins = db.orders.insert_one({
                "company_id": company_id,
                **order_data,
                "priority": "urgent",
                "urgency_surcharge": round(urgency_surcharge, 2),
                "status": "assigned",
                "assigned_vehicle_id": best["vehicle_id"],
                "assigned_vehicle_code": best["vehicle_code"],
                "assigned_warehouse_id": r_doc.get("warehouse_id"),
                "optimization_run_id": r_doc.get("optimization_run_id"),
                "created_at": utc_now(),
                "updated_at": utc_now(),
            })
            new_stop["order_doc_id"] = str(ins.inserted_id)
        else:
            new_stop["order_doc_id"] = str(existing["_id"])
            db.orders.update_one(
                {"_id": existing["_id"]},
                {"$set": {
                    "priority": "urgent",
                    "urgency_surcharge": round(urgency_surcharge, 2),
                    "status": "assigned",
                    "assigned_vehicle_id": best["vehicle_id"],
                    "assigned_vehicle_code": best["vehicle_code"],
                    "optimization_run_id": r_doc.get("optimization_run_id"),
                    "updated_at": utc_now(),
                }},
            )

        pts = [(r_doc["warehouse_lat"], r_doc["warehouse_lng"])] + [(s["lat"], s["lng"]) for s in revised_stops]
        pts.append((r_doc["warehouse_lat"], r_doc["warehouse_lng"]))
        geom = fetch_route_geometry(pts, use_osrm=True)

        db.routes.update_one(
            {"_id": r_doc["_id"]},
            {
                "$set": {
                    "stops": revised_stops,
                    "stop_count": len(revised_stops),
                    "order_ids": [s["order_id"] for s in revised_stops],
                    "geometry": geom["geometry"],
                    "geometry_source": geom["geometry_source"],
                    "is_approximate_geometry": geom["is_approximate"],
                    **new_metrics,
                    "updated_at": utc_now(),
                },
                "$inc": {"route_version": 1},
            },
        )
        push_notification(
            company_id=company_id,
            title=f"Emergency order {order_data['order_id']} inserted",
            message=f"Added to {best['vehicle_code']} at stop #{best['insert_position']} (+{best['additional_distance_km']} km).",
            level="warning",
            category="emergency",
        )
        log_activity("emergency_order_inserted", "order", order_data["order_id"], f"Vehicle {best['vehicle_code']}", company_id, user)
        response["applied"] = True

    return response
