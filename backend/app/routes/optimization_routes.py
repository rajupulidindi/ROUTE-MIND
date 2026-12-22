from flask import Blueprint, request, jsonify, g
from app.extensions import get_db
from app.middleware.auth import require_roles, get_allowed_warehouse_ids
from app.services.optimization_service import (
    validate_optimization_inputs,
    run_company_optimization,
    verify_and_dispatch_routes,
    handle_vehicle_breakdown,
    evaluate_emergency_order,
    PlanValidationError,
)
from app.utils.helpers import serialize_doc, to_object_id, is_valid_coord, safe_float

opt_bp = Blueprint("optimization", __name__, url_prefix="/api")


@opt_bp.post("/optimize/validate")
@require_roles("admin", "warehouse_manager", require_company=True)
def validate_optimization():
    data = request.get_json(silent=True) or {}
    allowed_wh = get_allowed_warehouse_ids()
    opts = {**data}
    if allowed_wh is not None:
        opts["allowed_warehouse_ids"] = list(allowed_wh)
    report = validate_optimization_inputs(company_id=g.current_company_id, options=opts)
    return jsonify(report), (200 if report["valid"] else 400)


@opt_bp.post("/optimize")
@require_roles("admin", "warehouse_manager", require_company=True)
def optimize_routes():
    data = request.get_json(silent=True) or {}
    allowed_wh = get_allowed_warehouse_ids()
    opts = {**data}
    if allowed_wh is not None:
        opts["allowed_warehouse_ids"] = list(allowed_wh)
    try:
        result = run_company_optimization(
            company_id=g.current_company_id,
            options=opts,
            user=g.current_user,
            persist=bool(data.get("persist", True)),
        )
        return jsonify(result)
    except PlanValidationError as exc:
        return jsonify({"error": exc.message, **exc.details}), exc.status_code


@opt_bp.get("/optimization-runs")
@require_roles("admin", "warehouse_manager", require_company=True)
def list_optimization_runs():
    db = get_db()
    runs = list(db.optimization_runs.find({"company_id": g.current_company_id}).sort("created_at", -1).limit(25))
    return jsonify({"runs": serialize_doc(runs)})


@opt_bp.get("/optimization-runs/latest")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def latest_optimization_run():
    db = get_db()
    cid = g.current_company_id
    run_id = request.args.get("run_id")
    if run_id and to_object_id(run_id):
        run = db.optimization_runs.find_one({"_id": to_object_id(run_id), "company_id": cid})
    else:
        run = db.optimization_runs.find_one({"company_id": cid}, sort=[("created_at", -1)])
    if not run:
        return jsonify({"run": None, "routes": []})

    rq: dict = {"company_id": cid, "optimization_run_id": str(run["_id"])}
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None:
        rq["warehouse_id"] = {"$in": list(allowed_wh)}
    if g.current_role == "driver" and g.current_user.get("driver_id"):
        rq["driver_id"] = g.current_user["driver_id"]

    routes = list(db.routes.find(rq).sort("vehicle_code", 1))
    return jsonify({"run": serialize_doc(run), "routes": serialize_doc(routes)})


@opt_bp.get("/routes")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def list_routes():
    db = get_db()
    cid = g.current_company_id
    status_filter = request.args.get("status")
    run_id = request.args.get("run_id")
    trip_id = request.args.get("trip_id")
    q: dict = {"company_id": cid}
    if status_filter:
        q["status"] = status_filter
    else:
        q["status"] = {"$in": ["planned", "dispatched", "in_transit", "resting", "returning_to_warehouse"]}
    if run_id:
        q["optimization_run_id"] = run_id
    if trip_id:
        q["trip_id"] = trip_id

    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None:
        q["warehouse_id"] = {"$in": list(allowed_wh)}
    if g.current_role == "driver":
        did = g.current_user.get("driver_id")
        if not did:
            return jsonify({"routes": []})
        q["driver_id"] = str(did)

    routes = list(db.routes.find(q).sort("vehicle_code", 1))
    return jsonify({"routes": serialize_doc(routes)})


@opt_bp.post("/routes/dispatch-all")
@require_roles("admin", "warehouse_manager", require_company=True)
def dispatch_all():
    data = request.get_json(silent=True) or {}
    try:
        res = verify_and_dispatch_routes(
            company_id=g.current_company_id,
            expected_run_id=data.get("optimization_run_id"),
            expected_version=data.get("expected_version"),
            allowed_warehouse_ids=get_allowed_warehouse_ids(),
            user=g.current_user,
        )
        return jsonify(res)
    except PlanValidationError as exc:
        return jsonify({"error": exc.message, **exc.details}), exc.status_code


@opt_bp.post("/routes/<route_id>/dispatch")
@require_roles("admin", "warehouse_manager", require_company=True)
def dispatch_single(route_id):
    data = request.get_json(silent=True) or {}
    try:
        res = verify_and_dispatch_routes(
            company_id=g.current_company_id,
            route_ids=[route_id],
            expected_version=data.get("expected_version"),
            allowed_warehouse_ids=get_allowed_warehouse_ids(),
            user=g.current_user,
        )
        return jsonify(res)
    except PlanValidationError as exc:
        return jsonify({"error": exc.message, **exc.details}), exc.status_code


@opt_bp.post("/breakdowns/simulate")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def simulate_breakdown():
    data = request.get_json(silent=True) or {}
    vehicle_id = str(data.get("vehicle_id", "")).strip()
    if not vehicle_id:
        return jsonify({"error": "vehicle_id is required."}), 400
    stage = str(data.get("stage", "after_dispatch")).lower()
    if stage not in ("before_dispatch", "after_dispatch"):
        stage = "after_dispatch"
    apply_changes = bool(data.get("apply_changes", False))
    handover_confirmed = bool(data.get("handover_confirmed", False))
    notes = str(data.get("notes", "")).strip()

    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None:
        db = get_db()
        v_oid = to_object_id(vehicle_id)
        v = db.vehicles.find_one({"_id": v_oid, "company_id": g.current_company_id}) if v_oid else db.vehicles.find_one({"vehicle_code": vehicle_id, "company_id": g.current_company_id})
        if not v or str(v.get("warehouse_id", "")) not in allowed_wh:
            return jsonify({"error": "You do not have access to this vehicle's warehouse."}), 403

    try:
        res = handle_vehicle_breakdown(
            company_id=g.current_company_id,
            vehicle_id=vehicle_id,
            stage=stage,
            notes=notes,
            apply_changes=apply_changes,
            handover_confirmed=handover_confirmed,
            user=g.current_user,
        )
    except PlanValidationError as exc:
        return jsonify({"error": exc.message, **exc.details}), exc.status_code

    if "error" in res:
        return jsonify(res), 404
    return jsonify(res)


@opt_bp.get("/breakdowns")
@require_roles("admin", "warehouse_manager", require_company=True)
def list_breakdowns():
    db = get_db()
    q: dict = {"company_id": g.current_company_id}
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None:
        allowed_vids = [
            str(v["_id"]) for v in db.vehicles.find(
                {"company_id": g.current_company_id, "warehouse_id": {"$in": list(allowed_wh)}},
                {"_id": 1},
            )
        ]
        q["vehicle_id"] = {"$in": allowed_vids}
    items = list(db.breakdowns.find(q).sort("created_at", -1).limit(50))
    return jsonify({"breakdowns": serialize_doc(items)})


@opt_bp.post("/emergency-orders/evaluate")
@require_roles("admin", "warehouse_manager", require_company=True)
def emergency_order_evaluate():
    data = request.get_json(silent=True) or {}
    lat = safe_float(data.get("lat"))
    lng = safe_float(data.get("lng"))
    weight = safe_float(data.get("weight_kg"))
    order_id = str(data.get("order_id", "")).strip()
    if not order_id or not is_valid_coord(lat, lng) or weight is None or weight <= 0:
        return jsonify({"error": "order_id, valid coordinates, and positive weight_kg are required."}), 400

    res = evaluate_emergency_order(
        company_id=g.current_company_id,
        order_data={
            "order_id": order_id,
            "customer_name": str(data.get("customer_name", "Urgent Customer")).strip(),
            "contact_number": str(data.get("contact_number", "")).strip(),
            "delivery_address": str(data.get("delivery_address", "")).strip(),
            "locality": str(data.get("locality") or data.get("delivery_address", "")).strip(),
            "lat": lat,
            "lng": lng,
            "weight_kg": weight,
            "category": str(data.get("category", "General goods")).strip(),
            "temperature_required": bool(data.get("temperature_required", False)),
            "required_vehicle_type": str(data.get("required_vehicle_type", "any")).lower(),
        },
        apply_changes=bool(data.get("apply_changes", False)),
        user=g.current_user,
    )
    if "error" in res:
        return jsonify(res), 400
    return jsonify(res)
