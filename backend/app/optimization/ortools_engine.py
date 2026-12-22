import time
import logging
from ortools.constraint_solver import routing_enums_pb2, pywrapcp
from app.config import Config
from app.optimization.cost_model import calculate_vehicle_route_metrics, aggregate_route_metrics
from app.optimization.baseline import is_order_compatible_with_vehicle

logger = logging.getLogger("routemind.ortools")

SCALE_DIST = 1000  # km -> metres integer
SCALE_WEIGHT = 100  # kg -> 10g units integer for precise decimal weights
SCALE_COST = 100  # INR -> paise integer

PRIORITY_PENALTY_MULTIPLIER = {
    "urgent": 8.0,
    "emergency": 10.0,
    "high": 4.0,
    "medium": 2.0,
    "normal": 1.0,
    "low": 0.8,
}

# Named OR-Tools RoutingModel status constants (never rely on fragile magic numbers)
STATUS_SUCCESS = pywrapcp.RoutingModel.ROUTING_SUCCESS
STATUS_OPTIMAL = pywrapcp.RoutingModel.ROUTING_OPTIMAL
STATUS_FAIL = pywrapcp.RoutingModel.ROUTING_FAIL
STATUS_FAIL_TIMEOUT = pywrapcp.RoutingModel.ROUTING_FAIL_TIMEOUT
STATUS_INFEASIBLE = pywrapcp.RoutingModel.ROUTING_INFEASIBLE
STATUS_INVALID = pywrapcp.RoutingModel.ROUTING_INVALID
STATUS_PARTIAL = pywrapcp.RoutingModel.ROUTING_PARTIAL_SUCCESS_LOCAL_OPTIMUM_NOT_REACHED


def _explain_unassigned(order: dict, vehicles: list[dict], total_demand: float, total_capacity: float) -> str:
    weight = float(order.get("weight_kg", 0.0) or 0.0)
    if not vehicles:
        return "No operational vehicles available."

    # Check depot eligibility specifically first for crisp diagnostics
    eligible_wh = [str(w) for w in (order.get("eligible_warehouses") or []) if w]
    if eligible_wh:
        wh_matching = [
            v for v in vehicles
            if str(v.get("warehouse_id", "")) in eligible_wh or str(v.get("warehouse_code", "")) in eligible_wh
        ]
        if not wh_matching:
            return f"No available vehicle belongs to eligible warehouse(s): {', '.join(eligible_wh)}."
        pool = wh_matching
    else:
        pool = vehicles

    max_single_cap = max(float(v.get("max_weight_kg", 0.0) or 0.0) for v in pool)
    if weight > max_single_cap:
        return f"Package weight ({weight} kg) exceeds largest compatible vehicle capacity ({max_single_cap} kg)."

    compat_reasons = set()
    any_compat = False
    for v in pool:
        ok, reason = is_order_compatible_with_vehicle(order, v, str(v.get("warehouse_id", "")))
        if ok:
            any_compat = True
            break
        compat_reasons.add(reason)
    if not any_compat:
        return next(iter(compat_reasons), "No compatible vehicle found for this order.")
    if total_demand > total_capacity:
        return f"Insufficient total fleet capacity ({round(total_capacity, 1)} kg available vs {round(total_demand, 1)} kg demand)."
    return "Could not be fitted into remaining vehicle capacity under current constraints."


def _build_arc_cost_matrix(
    coords: list[tuple[float, float]],
    dist_km: list[list[float]],
    vehicle: dict,
    objective: str,
) -> list[list[int]]:
    n = len(coords)
    obj = objective.lower().strip()
    mileage = float(vehicle.get("mileage_km_per_l", 10.0) or 10.0)
    if mileage <= 0:
        mileage = 10.0
    fuel_type = str(vehicle.get("fuel_type", "diesel")).lower()
    fuel_price = float(
        vehicle.get("fuel_price")
        if vehicle.get("fuel_price") is not None
        else Config.DEFAULT_FUEL_PRICE.get(fuel_type, 95.0)
    )
    fuel_per_km = fuel_price / mileage
    op_per_km = max(0.0, float(vehicle.get("operating_cost_per_km", 0.0) or 0.0))
    total_per_km = fuel_per_km + op_per_km

    matrix = [[0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            d = dist_km[i][j]
            if obj in ("min_cost", "lowest_total_cost"):
                matrix[i][j] = max(1, int(round(d * total_per_km * SCALE_COST)))
            elif obj == "lowest_fuel_cost":
                matrix[i][j] = max(1, int(round(d * fuel_per_km * SCALE_COST)))
            elif obj == "balanced":
                norm_cost = d * (total_per_km / 12.0)
                matrix[i][j] = max(1, int(round((0.55 * d + 0.45 * norm_cost) * SCALE_DIST)))
            else:
                # min_distance / avoid_tolls (OSRM toll avoidance flag applied externally when supported)
                matrix[i][j] = max(1, int(round(d * SCALE_DIST)))
    return matrix


def _run_ortools_attempt(
    coords,
    dist_km,
    vehicles,
    servable_entries: list[dict],
    wh_node_map: dict[str, int],
    objective: str,
    time_limit_s: int,
    allow_drops: bool,
):
    """
    servable_entries: list of {"order": order_dict, "node": original_matrix_node, "allowed_vehicles": [v_idx, ...]}
    Each entry ALWAYS has at least one compatible vehicle, preserving exact matrix node indices.
    """
    num_nodes = len(coords)
    num_vehicles = len(vehicles)

    # Every vehicle starts AND ends at its assigned home warehouse (mandatory operational rule)
    starts = [wh_node_map[str(v["warehouse_id"])] for v in vehicles]
    ends = [wh_node_map[str(v["warehouse_id"])] for v in vehicles]

    manager = pywrapcp.RoutingIndexManager(num_nodes, num_vehicles, starts, ends)
    routing = pywrapcp.RoutingModel(manager)

    for v_idx, vehicle in enumerate(vehicles):
        mat = _build_arc_cost_matrix(coords, dist_km, vehicle, objective)

        def make_cb(m):
            def cb(from_index, to_index):
                fn = manager.IndexToNode(from_index)
                tn = manager.IndexToNode(to_index)
                return m[fn][tn]
            return cb

        cb_idx = routing.RegisterTransitCallback(make_cb(mat))
        routing.SetArcCostEvaluatorOfVehicle(cb_idx, v_idx)

        if objective in ("min_cost", "lowest_total_cost", "balanced"):
            ownership = str(vehicle.get("ownership_type", "company_owned")).lower()
            fixed = float(vehicle.get("fixed_dispatch_cost", 0.0) or 0.0)
            if ownership == "spot":
                fixed += float(vehicle.get("spot_hiring_cost", 0.0) or 0.0)
            scale = SCALE_COST if objective in ("min_cost", "lowest_total_cost") else SCALE_DIST
            if fixed > 0:
                routing.SetFixedCostOfVehicle(int(round(fixed * scale)), v_idx)

    # Hard capacity dimension (always enforced for operational routes)
    demands = [0] * num_nodes
    active_nodes = set()
    for entry in servable_entries:
        node = entry["node"]
        active_nodes.add(node)
        demands[node] = max(0, int(round(float(entry["order"].get("weight_kg", 0.0) or 0.0) * SCALE_WEIGHT)))

    def demand_callback(from_index):
        node = manager.IndexToNode(from_index)
        return demands[node]

    demand_cb_idx = routing.RegisterUnaryTransitCallback(demand_callback)
    capacities = [max(0, int(round(float(v.get("max_weight_kg", 0.0) or 0.0) * SCALE_WEIGHT))) for v in vehicles]
    routing.AddDimensionWithVehicleCapacity(
        demand_cb_idx,
        0,  # zero slack
        capacities,
        True,  # start cumul to zero
        "Capacity",
    )

    max_possible_route_cost = max(1, int(sum(max(row) for row in dist_km) * SCALE_DIST * 10))
    base_drop_penalty = max(10_000_000, max_possible_route_cost)
    if objective in ("min_cost", "lowest_total_cost", "lowest_fuel_cost"):
        base_drop_penalty = max(50_000_000, base_drop_penalty * 5)

    # Keep any unused matrix nodes (e.g. unservable orders) strictly optional at zero penalty
    # so their presence in the distance matrix NEVER forces them onto a route!
    depot_nodes = set(starts)
    for node in range(num_nodes):
        if node in depot_nodes or node in active_nodes:
            continue
        idx = manager.NodeToIndex(node)
        routing.AddDisjunction([idx], 0)

    # Apply compatibility / depot eligibility restrictions strictly for every servable node
    for entry in servable_entries:
        node = entry["node"]
        order = entry["order"]
        allowed = entry["allowed_vehicles"]
        index = manager.NodeToIndex(node)

        if not allowed:
            # Defensive guard: should never reach here because unservable orders are separated earlier
            return None, manager, routing, STATUS_INFEASIBLE

        if len(allowed) < num_vehicles:
            routing.SetAllowedVehiclesForIndex(allowed, index)

        if allow_drops:
            prio = str(order.get("priority", "normal") or "normal").lower()
            mult = PRIORITY_PENALTY_MULTIPLIER.get(prio, 1.0)
            routing.AddDisjunction([index], int(base_drop_penalty * mult))

    # Smart size-scaled solver schedule so small problems finish in milliseconds
    # instead of burning the full GLS time budget on trivially optimal routes.
    n_orders = len(servable_entries)
    user_cap = max(1, int(time_limit_s))
    search_params = pywrapcp.DefaultRoutingSearchParameters()
    search_params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    if n_orders <= 3:
        search_params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GREEDY_DESCENT
        effective_limit = min(user_cap, 1)
    elif n_orders <= 5:
        search_params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        effective_limit = min(user_cap, 1)
    elif n_orders <= 15:
        search_params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        effective_limit = min(user_cap, 3)
    elif n_orders <= 30:
        search_params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        effective_limit = min(user_cap, 5)
    else:
        search_params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        effective_limit = min(user_cap, 8)
    search_params.time_limit.FromSeconds(effective_limit)
    search_params.log_search = False

    solution = routing.SolveWithParameters(search_params)
    return solution, manager, routing, routing.status()


def solve_mdcvrp(
    warehouses: list[dict],
    vehicles: list[dict],
    orders: list[dict],
    distance_matrix_km: list[list[float]],
    duration_matrix_min: list[list[float]],
    wh_node_map: dict[str, int],
    order_node_start: int,
    coords: list[tuple[float, float]],
    objective: str = "min_distance",
    time_limit_s: int = 8,
    allow_partial_recovery: bool = True,
    respect_capacity: bool = True,
    return_to_depot: bool = True,
) -> dict:
    """
    Solve Multi-Depot Capacitated Vehicle Routing Problem using Google OR-Tools.
    Capacity limits and return-to-assigned-depot are mandatory for operational routes.
    """
    if not respect_capacity or not return_to_depot:
        raise ValueError("Capacity limits and return to assigned depot are mandatory for operational routes.")

    t0 = time.perf_counter()
    total_demand = sum(float(o.get("weight_kg", 0.0) or 0.0) for o in orders)
    total_capacity = sum(float(v.get("max_weight_kg", 0.0) or 0.0) for v in vehicles)

    valid_vehicles = [v for v in vehicles if str(v.get("warehouse_id", "")) in wh_node_map]

    if not valid_vehicles or not orders:
        elapsed = round(time.perf_counter() - t0, 3)
        return {
            "solver_status": "NO_WORK" if not orders else "INFEASIBLE_NO_VEHICLES",
            "is_partial_recovery": False,
            "is_proven_optimal": False,
            "calculation_time_s": elapsed,
            "objective": objective,
            "routes": [],
            "unassigned_orders": [
                {
                    "order_id": o.get("order_id"),
                    "id": str(o.get("_id", o.get("id", ""))),
                    "customer_name": o.get("customer_name", ""),
                    "delivery_address": o.get("delivery_address", ""),
                    "weight_kg": o.get("weight_kg", 0),
                    "reason": _explain_unassigned(o, valid_vehicles, total_demand, total_capacity),
                }
                for o in orders
            ],
            "unassigned_count": len(orders),
            "summary": aggregate_route_metrics([]),
        }

    # Partition orders into servable (preserving original matrix node index!) vs unservable
    servable_entries = []
    unservable_orders = []
    node_to_order = {}
    for o_idx, o in enumerate(orders):
        node = order_node_start + o_idx
        node_to_order[node] = o
        allowed = []
        for v_idx, v in enumerate(valid_vehicles):
            ok, _ = is_order_compatible_with_vehicle(o, v, str(v.get("warehouse_id", "")))
            if ok:
                allowed.append(v_idx)
        if allowed:
            servable_entries.append({"order": o, "node": node, "allowed_vehicles": allowed})
        else:
            unservable_orders.append({
                "order_id": o.get("order_id"),
                "id": str(o.get("_id", o.get("id", ""))),
                "customer_name": o.get("customer_name", ""),
                "delivery_address": o.get("delivery_address", ""),
                "weight_kg": o.get("weight_kg", 0),
                "reason": _explain_unassigned(o, valid_vehicles, total_demand, total_capacity),
            })

    structurally_infeasible = bool(unservable_orders) or (total_demand > total_capacity + 1e-6)

    # Strict mode rejects immediately when any order has no compatible/eligible vehicle
    if structurally_infeasible and not allow_partial_recovery:
        elapsed = round(time.perf_counter() - t0, 3)
        return {
            "solver_status": "INFEASIBLE_CAPACITY_OR_COMPATIBILITY",
            "is_partial_recovery": False,
            "is_proven_optimal": False,
            "calculation_time_s": elapsed,
            "objective": objective,
            "routes": [],
            "unassigned_orders": [
                {
                    "order_id": o.get("order_id"),
                    "id": str(o.get("_id", o.get("id", ""))),
                    "customer_name": o.get("customer_name", ""),
                    "delivery_address": o.get("delivery_address", ""),
                    "weight_kg": o.get("weight_kg", 0),
                    "reason": _explain_unassigned(o, valid_vehicles, total_demand, total_capacity),
                }
                for o in orders
            ],
            "unassigned_count": len(orders),
            "summary": aggregate_route_metrics([]),
        }

    solution = None
    manager = None
    routing = None
    solver_status = "UNKNOWN"
    is_partial = False

    # Phase 1: Attempt complete feasible delivery plan over servable_entries
    if not structurally_infeasible and servable_entries:
        solution, manager, routing, raw_status = _run_ortools_attempt(
            coords=coords,
            dist_km=distance_matrix_km,
            vehicles=valid_vehicles,
            servable_entries=servable_entries,
            wh_node_map=wh_node_map,
            objective=objective,
            time_limit_s=max(2, int(time_limit_s)),
            allow_drops=False,
        )
        if solution is not None and raw_status in (STATUS_SUCCESS, STATUS_OPTIMAL, STATUS_PARTIAL):
            solver_status = "FEASIBLE_GLS"
        elif raw_status == STATUS_FAIL_TIMEOUT:
            solver_status = "TIME_LIMIT_NO_COMPLETE_SOLUTION"
        elif raw_status in (STATUS_INFEASIBLE, STATUS_FAIL, STATUS_INVALID):
            solver_status = "INFEASIBLE_COMPLETE_PLAN"
        else:
            solver_status = f"SOLVER_STATUS_{raw_status}"
    else:
        solver_status = "INFEASIBLE_CAPACITY_OR_COMPATIBILITY"

    # Phase 2: Partial-delivery recovery mode (only servable orders; unservable stay explicitly unassigned)
    if solution is None and allow_partial_recovery and servable_entries:
        solution, manager, routing, raw_status = _run_ortools_attempt(
            coords=coords,
            dist_km=distance_matrix_km,
            vehicles=valid_vehicles,
            servable_entries=servable_entries,
            wh_node_map=wh_node_map,
            objective=objective,
            time_limit_s=max(2, int(time_limit_s)),
            allow_drops=True,
        )
        if solution is not None:
            is_partial = True
            solver_status = "PARTIAL_RECOVERY"
        elif raw_status == STATUS_FAIL_TIMEOUT:
            solver_status = "TIME_LIMIT_NO_SOLUTION"
        else:
            solver_status = "INFEASIBLE_NO_SOLUTION"

    elapsed = round(time.perf_counter() - t0, 3)

    if solution is None:
        return {
            "solver_status": solver_status,
            "is_partial_recovery": bool(allow_partial_recovery and unservable_orders and not servable_entries),
            "is_proven_optimal": False,
            "calculation_time_s": elapsed,
            "objective": objective,
            "routes": [],
            "unassigned_orders": [
                {
                    "order_id": o.get("order_id"),
                    "id": str(o.get("_id", o.get("id", ""))),
                    "customer_name": o.get("customer_name", ""),
                    "delivery_address": o.get("delivery_address", ""),
                    "weight_kg": o.get("weight_kg", 0),
                    "reason": _explain_unassigned(o, valid_vehicles, total_demand, total_capacity),
                }
                for o in orders
            ],
            "unassigned_count": len(orders),
            "summary": aggregate_route_metrics([]),
        }

    wh_by_id = {str(w.get("_id", w.get("id", ""))): w for w in warehouses}
    routes_out = []
    assigned_order_ids = set()
    servable_node_set = {e["node"] for e in servable_entries}

    for v_idx, vehicle in enumerate(valid_vehicles):
        index = routing.Start(v_idx)
        wh_id = str(vehicle.get("warehouse_id", ""))
        wh = wh_by_id.get(wh_id, {})
        depot_node = wh_node_map[wh_id]
        stop_sequence = []
        route_dist = 0.0
        route_dur = 0.0
        route_weight = 0.0
        cum_dur = 0.0
        prev_node = manager.IndexToNode(index)
        seq_num = 1

        while not routing.IsEnd(index):
            next_index = solution.Value(routing.NextVar(index))
            next_node = manager.IndexToNode(next_index)

            leg_d = distance_matrix_km[prev_node][next_node]
            leg_t = duration_matrix_min[prev_node][next_node]
            route_dist += leg_d
            route_dur += leg_t
            cum_dur += leg_t

            if next_node in servable_node_set:
                order = node_to_order[next_node]
                w = float(order.get("weight_kg", 0.0) or 0.0)
                route_weight += w
                assigned_order_ids.add(order.get("order_id"))
                stop_sequence.append({
                    "sequence": seq_num,
                    "order_doc_id": str(order.get("_id", order.get("id", ""))),
                    "order_id": order.get("order_id"),
                    "customer_name": order.get("customer_name", ""),
                    "delivery_address": order.get("delivery_address", ""),
                    "locality": order.get("locality", order.get("delivery_address", "")),
                    "lat": float(order["lat"]),
                    "lng": float(order["lng"]),
                    "weight_kg": w,
                    "category": order.get("category", "General goods"),
                    "priority": order.get("priority", "normal"),
                    "eta_minutes": round(cum_dur, 1),
                    "leg_distance_km": round(leg_d, 2),
                    "status": "assigned",
                })
                cum_dur += 5.0
                seq_num += 1

            prev_node = next_node
            index = next_index

        metrics = calculate_vehicle_route_metrics(vehicle, route_dist, route_dur, route_weight)
        routes_out.append({
            "vehicle_id": str(vehicle.get("_id", vehicle.get("id", ""))),
            "vehicle_code": vehicle.get("vehicle_code", ""),
            "vehicle_name": vehicle.get("vehicle_name", vehicle.get("vehicle_code", "")),
            "registration_number": vehicle.get("registration_number", ""),
            "color": vehicle.get("color", "#2563EB"),
            "driver_id": str(vehicle.get("driver_id")) if vehicle.get("driver_id") else None,
            "driver_name": vehicle.get("driver_name", "Unassigned"),
            "warehouse_id": wh_id,
            "warehouse_code": wh.get("warehouse_code", ""),
            "warehouse_name": wh.get("name", ""),
            "warehouse_lat": float(wh.get("lat", coords[depot_node][0])),
            "warehouse_lng": float(wh.get("lng", coords[depot_node][1])),
            "start_warehouse_id": wh_id,
            "end_warehouse_id": wh_id,
            "depot_return": True,
            "stops": stop_sequence,
            "stop_count": len(stop_sequence),
            "order_ids": [s["order_id"] for s in stop_sequence],
            **metrics,
        })

    # Combine unservable orders + any servable orders dropped by partial recovery
    unassigned_orders = list(unservable_orders)
    unassigned_ids_seen = {u["order_id"] for u in unassigned_orders}
    for e in servable_entries:
        o = e["order"]
        oid = o.get("order_id")
        if oid not in assigned_order_ids and oid not in unassigned_ids_seen:
            unassigned_orders.append({
                "order_id": oid,
                "id": str(o.get("_id", o.get("id", ""))),
                "customer_name": o.get("customer_name", ""),
                "delivery_address": o.get("delivery_address", ""),
                "weight_kg": o.get("weight_kg", 0),
                "reason": _explain_unassigned(o, valid_vehicles, total_demand, total_capacity),
            })

    summary = aggregate_route_metrics(routes_out)
    final_status = "FEASIBLE_GLS" if not unassigned_orders else ("PARTIAL_RECOVERY" if is_partial else solver_status)
    return {
        "solver_status": final_status,
        "is_partial_recovery": is_partial or bool(unassigned_orders),
        "is_proven_optimal": False,
        "calculation_time_s": elapsed,
        "objective": objective,
        "routes": routes_out,
        "unassigned_orders": unassigned_orders,
        "unassigned_count": len(unassigned_orders),
        "summary": summary,
    }
