from app.config import Config
from app.utils.helpers import safe_ratio_pct


def calculate_vehicle_route_metrics(
    vehicle: dict,
    distance_km: float,
    duration_min: float,
    assigned_weight_kg: float,
    toll_charges: float | None = None,
) -> dict:
    """
    Calculate per-vehicle fuel, operating, hiring, lease, verified toll, and utilization metrics.
    Strict rules:
      - NEVER double-count fuel expenses.
      - Separate committed lease costs from incremental trip costs.
      - NEVER invent toll charges or treat unavailable tolls as 0.0 (keep None when unavailable).
      - CO2 / carbon emission comparisons have been removed per specification.
    """
    distance_km = max(0.0, float(distance_km or 0.0))
    duration_min = max(0.0, float(duration_min or 0.0))
    assigned_weight_kg = max(0.0, float(assigned_weight_kg or 0.0))
    max_capacity = max(0.0, float(vehicle.get("max_weight_kg", 0.0) or 0.0))

    fuel_type = str(vehicle.get("fuel_type", "diesel") or "diesel").lower()
    mileage = float(vehicle.get("mileage_km_per_l", 0.0) or 0.0)
    if mileage <= 0:
        mileage = 10.0

    fuel_price = float(
        vehicle.get("fuel_price")
        if vehicle.get("fuel_price") is not None
        else Config.DEFAULT_FUEL_PRICE.get(fuel_type, 95.0)
    )
    non_fuel_operating_per_km = max(0.0, float(vehicle.get("operating_cost_per_km", 0.0) or 0.0))
    ownership = str(vehicle.get("ownership_type", "company_owned") or "company_owned").lower()

    is_used = distance_km > 0 or assigned_weight_kg > 0

    fuel_consumption = (distance_km / mileage) if is_used else 0.0
    fuel_cost = fuel_consumption * fuel_price
    operating_cost = distance_km * non_fuel_operating_per_km

    fixed_dispatch_cost = float(vehicle.get("fixed_dispatch_cost", 0.0) or 0.0) if is_used else 0.0
    spot_hiring_cost = float(vehicle.get("spot_hiring_cost", 0.0) or 0.0) if (is_used and ownership == "spot") else 0.0
    committed_lease_cost = float(vehicle.get("lease_cost", 0.0) or 0.0) if ownership == "leased" else 0.0

    verified_toll = round(max(0.0, float(toll_charges)), 2) if toll_charges is not None else None
    toll_component = verified_toll if verified_toll is not None else 0.0

    incremental_trip_cost = fuel_cost + operating_cost + fixed_dispatch_cost + spot_hiring_cost + toll_component
    total_all_in_cost = incremental_trip_cost + committed_lease_cost

    utilization_pct = safe_ratio_pct(assigned_weight_kg, max_capacity)
    remaining_capacity_kg = max(0.0, round(max_capacity - assigned_weight_kg, 2))
    capacity_violated = assigned_weight_kg > (max_capacity + 1e-6)

    return {
        "distance_km": round(distance_km, 2),
        "duration_min": round(duration_min, 1),
        "assigned_weight_kg": round(assigned_weight_kg, 2),
        "max_weight_kg": round(max_capacity, 2),
        "remaining_capacity_kg": remaining_capacity_kg,
        "utilization_pct": utilization_pct,
        "capacity_violated": capacity_violated,
        "fuel_type": fuel_type,
        "mileage_km_per_l": round(mileage, 2),
        "fuel_price": round(fuel_price, 2),
        "fuel_consumption_l": round(fuel_consumption, 2),
        "fuel_cost": round(fuel_cost, 2),
        "operating_cost": round(operating_cost, 2),
        "fixed_dispatch_cost": round(fixed_dispatch_cost, 2),
        "spot_hiring_cost": round(spot_hiring_cost, 2),
        "committed_lease_cost": round(committed_lease_cost, 2),
        "toll_charges": verified_toll,
        "toll_status": "verified" if verified_toll is not None else "unavailable",
        "incremental_trip_cost": round(incremental_trip_cost, 2),
        "estimated_cost": round(incremental_trip_cost, 2),
        "total_all_in_cost": round(total_all_in_cost, 2),
        "ownership_type": ownership,
    }


def aggregate_route_metrics(routes: list[dict]) -> dict:
    total_distance = sum(r.get("distance_km", 0.0) for r in routes)
    total_duration = sum(r.get("duration_min", 0.0) for r in routes)
    total_weight = sum(r.get("assigned_weight_kg", 0.0) for r in routes)
    total_capacity = sum(r.get("max_weight_kg", 0.0) for r in routes if r.get("stop_count", 0) > 0)
    total_fuel_l = sum(r.get("fuel_consumption_l", 0.0) for r in routes)
    total_fuel_cost = sum(r.get("fuel_cost", 0.0) for r in routes)
    total_operating = sum(r.get("operating_cost", 0.0) for r in routes)
    total_fixed = sum(r.get("fixed_dispatch_cost", 0.0) for r in routes)
    total_spot = sum(r.get("spot_hiring_cost", 0.0) for r in routes)
    total_lease = sum(r.get("committed_lease_cost", 0.0) for r in routes)
    total_incremental = sum(r.get("incremental_trip_cost", 0.0) for r in routes)
    total_all_in = sum(r.get("total_all_in_cost", 0.0) for r in routes)

    verified_tolls = [r.get("toll_charges") for r in routes if r.get("toll_charges") is not None]
    total_tolls = round(sum(verified_tolls), 2) if verified_tolls else None
    toll_status = "verified" if (verified_tolls and len(verified_tolls) == len([r for r in routes if r.get("stop_count", 0) > 0])) else ("partial" if verified_tolls else "unavailable")

    violations = sum(1 for r in routes if r.get("capacity_violated"))
    vehicles_used = sum(1 for r in routes if r.get("stop_count", 0) > 0)
    orders_assigned = sum(r.get("stop_count", 0) for r in routes)

    return {
        "total_distance_km": round(total_distance, 2),
        "total_duration_min": round(total_duration, 1),
        "total_weight_kg": round(total_weight, 2),
        "active_capacity_kg": round(total_capacity, 2),
        "fleet_utilization_pct": safe_ratio_pct(total_weight, total_capacity),
        "total_fuel_l": round(total_fuel_l, 2),
        "total_fuel_cost": round(total_fuel_cost, 2),
        "total_operating_cost": round(total_operating, 2),
        "total_fixed_cost": round(total_fixed, 2),
        "total_spot_cost": round(total_spot, 2),
        "total_committed_lease_cost": round(total_lease, 2),
        "total_toll_charges": total_tolls,
        "toll_status": toll_status,
        "total_cost": round(total_incremental, 2),
        "total_all_in_cost": round(total_all_in, 2),
        "capacity_violations": violations,
        "vehicles_used": vehicles_used,
        "orders_assigned": orders_assigned,
    }


def cost_assumptions_doc() -> dict:
    return {
        "fuel_consumption_formula": "Route distance (km) / Vehicle mileage (km/litre)",
        "fuel_cost_formula": "Fuel consumption × Vehicle fuel price (INR/litre)",
        "non_fuel_operating_cost": "Maintenance, tyres, and road wear per km (excludes fuel to prevent double-counting)",
        "lease_vs_incremental": "Committed lease costs are tracked separately from incremental trip costs (fuel + operating + dispatch + spot hiring + verified tolls)",
        "toll_policy": "Toll charges are included only when verified toll data is supplied. Unavailable toll data is labelled 'Toll information unavailable' and never assumed to be zero.",
    }
