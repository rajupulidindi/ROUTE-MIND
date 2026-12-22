# RouteMind Architecture & Optimization Notes

## Multi-Company Data Isolation
- Every tenant collection (`warehouses`, `vehicles`, `drivers`, `orders`, `routes`, `optimization_runs`, `risk_zones`, `breakdowns`, `notifications`, `activity_logs`, `simulations`, `vehicle_inspections`) carries a `company_id` field.
- All authenticated endpoints derive `company_id` strictly from the verified server-side session token (`g.current_company_id`), never from request query strings or JSON payloads.
- GridFS inspection images store `metadata.company_id` and validate ownership before streaming bytes.

## Authentication & CSRF Security
- Passwords hashed with Werkzeug `pbkdf2:sha256` (salted).
- Cookie-based authentication uses `HttpOnly` JWT cookies paired with a double-submit `routemind_csrf` cookie verified against `X-CSRF-Token` on all `POST/PUT/PATCH/DELETE` requests.
- Explicit `Authorization: Bearer` tokens are also supported for API clients and automated tests.
- Public registration always assigns `company_admin` and never permits `super_admin` escalation.

## Warehouse Eligibility & Inventory Assumption
- In the default Visakhapatnam demo model, goods are assumed available at all three warehouses (`eligible_warehouses: []`) so OR-Tools can jointly optimize depot-to-customer assignments.
- Individual orders can optionally specify `eligible_warehouses` (list of warehouse ObjectIds), which restricts OR-Tools vehicle selection via `routing.SetAllowedVehiclesForIndex`.

## Optimization Engine (`backend/app/optimization/ortools_engine.py`)
- Uses `pywrapcp.RoutingIndexManager(num_nodes, num_vehicles, starts, ends)` with vehicle-specific start and end depots.
- Demand callback and `AddDimensionWithVehicleCapacity` enforce hard capacity limits in scaled integer units (`kg × 100`).
- Supports four objectives:
  1. `min_distance` (default primary)
  2. `min_cost` (fuel/km + non-fuel operating/km + fixed dispatch + spot hiring; excludes committed lease cost)
  3. `safety` (adds risk-zone intersection penalties)
  4. `balanced` (weighted distance, cost, and risk)
- Uses `PATH_CHEAPEST_ARC` initial solution + `GUIDED_LOCAL_SEARCH` metaheuristic.
- **Two-phase feasibility:** Attempts full order coverage first, distinguishes structural infeasibility from solver timeout, and offers priority-weighted partial-delivery recovery when needed.
- Never claims proven global optimality (`is_proven_optimal: False`).

## Cost & Emission Model (`backend/app/optimization/cost_model.py`)
- `fuel_consumption_l = route_distance_km / mileage_km_per_l`
- `fuel_cost = fuel_consumption_l * fuel_price`
- `operating_cost = route_distance_km * operating_cost_per_km` (non-fuel wear/maintenance; prevents double-counting fuel)
- `incremental_trip_cost = fuel_cost + operating_cost + fixed_dispatch_cost + spot_hiring_cost`
- `committed_lease_cost` is tracked separately from incremental trip cost.
- CO₂ emissions use configurable fuel factors (`diesel: 2.68 kg/L`, `petrol: 2.31 kg/L`, `cng: 2.75 kg/kg`, `electric: 0.71 kg/kWh`).
