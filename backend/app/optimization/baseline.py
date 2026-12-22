from app.optimization.cost_model import calculate_vehicle_route_metrics, aggregate_route_metrics


def is_order_compatible_with_vehicle(order: dict, vehicle: dict, warehouse_id_str: str | None = None) -> tuple[bool, str]:
    """Check vehicle type, refrigeration, fragility, and warehouse eligibility constraints."""
    req_type = str(order.get("required_vehicle_type", "any") or "any").lower().strip()
    veh_type = str(vehicle.get("vehicle_type", "general") or "general").lower().strip()
    compat_list = [str(c).lower().strip() for c in (vehicle.get("goods_compatibility") or [])]

    # Warehouse eligibility check (matches either warehouse ObjectId string or warehouse_code)
    eligible_wh = [str(w) for w in (order.get("eligible_warehouses") or []) if w]
    wh_code = str(vehicle.get("warehouse_code", ""))
    if eligible_wh and warehouse_id_str:
        if str(warehouse_id_str) not in eligible_wh and (not wh_code or wh_code not in eligible_wh):
            return False, f"Vehicle depot ({wh_code or warehouse_id_str}) is not in order's eligible warehouses."

    # Weight check
    order_weight = float(order.get("weight_kg", 0.0) or 0.0)
    veh_cap = float(vehicle.get("max_weight_kg", 0.0) or 0.0)
    if order_weight > veh_cap:
        return False, f"Order weight ({order_weight} kg) exceeds vehicle capacity ({veh_cap} kg)."

    # Temperature / refrigerated check
    if order.get("temperature_required") or str(order.get("category", "")).lower() == "refrigerated goods":
        if veh_type != "refrigerated" and "refrigerated" not in compat_list and "all" not in compat_list:
            # Allow van/truck in demo mode only if vehicle lists refrigerated goods explicitly
            if "refrigerated goods" not in compat_list:
                return False, "Order requires a refrigerated vehicle."

    # Vehicle type check
    if req_type not in ("", "any", "general"):
        if veh_type != req_type and req_type not in compat_list and "all" not in compat_list:
            return False, f"Order requires vehicle type '{req_type}', but vehicle is '{veh_type}'."

    return True, ""


def run_nearest_neighbour_baseline(
    warehouses: list[dict],
    vehicles: list[dict],
    orders: list[dict],
    distance_matrix_km: list[list[float]],
    duration_matrix_min: list[list[float]],
    wh_node_map: dict[str, int],
    order_node_start: int,
) -> dict:
    """
    Capacity-aware Nearest-Neighbour baseline heuristic.
    Uses IDENTICAL orders, vehicles, warehouses, distance matrix, capacity,
    compatibility, and warehouse eligibility constraints as the OR-Tools solver.
    """
    n_orders = len(orders)
    assigned_mask = [False] * n_orders
    vehicle_routes = []

    for v in vehicles:
        wh_id = str(v.get("warehouse_id", ""))
        depot_node = wh_node_map.get(wh_id)
        if depot_node is None:
            continue

        cap = float(v.get("max_weight_kg", 0.0) or 0.0)
        remaining_cap = cap
        current_node = depot_node
        stops = []
        total_dist = 0.0
        total_dur = 0.0
        total_weight = 0.0

        while True:
            best_idx = None
            best_dist = float("inf")
            for idx, order in enumerate(orders):
                if assigned_mask[idx]:
                    continue
                weight = float(order.get("weight_kg", 0.0) or 0.0)
                if weight > remaining_cap + 1e-6:
                    continue
                ok, _ = is_order_compatible_with_vehicle(order, v, wh_id)
                if not ok:
                    continue
                node = order_node_start + idx
                d = distance_matrix_km[current_node][node]
                if d < best_dist:
                    best_dist = d
                    best_idx = idx

            if best_idx is None:
                break

            order = orders[best_idx]
            node = order_node_start + best_idx
            leg_dist = distance_matrix_km[current_node][node]
            leg_dur = duration_matrix_min[current_node][node]
            total_dist += leg_dist
            total_dur += leg_dur
            weight = float(order.get("weight_kg", 0.0) or 0.0)
            total_weight += weight
            remaining_cap -= weight
            assigned_mask[best_idx] = True
            stops.append(order.get("order_id"))
            current_node = node

        if stops:
            total_dist += distance_matrix_km[current_node][depot_node]
            total_dur += duration_matrix_min[current_node][depot_node]

        metrics = calculate_vehicle_route_metrics(v, total_dist, total_dur, total_weight)
        vehicle_routes.append({
            "vehicle_id": str(v.get("_id", v.get("id", ""))),
            "vehicle_code": v.get("vehicle_code", ""),
            "warehouse_id": wh_id,
            "stop_count": len(stops),
            "order_ids": stops,
            **metrics,
        })

    unassigned = [orders[i].get("order_id") for i in range(n_orders) if not assigned_mask[i]]
    agg = aggregate_route_metrics(vehicle_routes)
    return {
        "method": "capacity_aware_nearest_neighbour",
        "routes": vehicle_routes,
        "unassigned_order_ids": unassigned,
        "unassigned_count": len(unassigned),
        "summary": agg,
    }
