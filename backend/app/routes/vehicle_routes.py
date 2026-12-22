from flask import Blueprint, request, jsonify, g
from pymongo.errors import DuplicateKeyError
from app.extensions import get_db
from app.config import VEHICLE_OWNERSHIP_TYPES, VEHICLE_STATUSES
from app.middleware.auth import require_roles, log_activity, get_allowed_warehouse_ids
from app.utils.helpers import serialize_doc, to_object_id, utc_now, safe_float, safe_ratio_pct

vehicle_bp = Blueprint("vehicles", __name__, url_prefix="/api/vehicles")


def get_driver_assigned_vehicle_ids(db, cid: str, driver_id: str) -> tuple[set[str], set[str], dict[str, list[dict]]]:
    """
    Resolve all vehicles assigned to a driver via:
      1. vehicles.driver_id == driver_id
      2. drivers.vehicle_id (reverse link)
      3. open/non-cancelled trips assigned to driver_id
      4. active/planned/dispatched routes assigned to driver_id
    Returns (vehicle_id_set, vehicle_code_set, eligible_trips_by_vehicle_id).
    """
    v_ids: set[str] = set()
    v_codes: set[str] = set()
    trips_by_vid: dict[str, list[dict]] = {}
    if not driver_id:
        return v_ids, v_codes, trips_by_vid

    for v in db.vehicles.find({"company_id": cid, "driver_id": driver_id}, {"_id": 1, "vehicle_code": 1}):
        v_ids.add(str(v["_id"]))
        if v.get("vehicle_code"):
            v_codes.add(str(v["vehicle_code"]))

    d_oid = to_object_id(driver_id)
    drv = db.drivers.find_one({"_id": d_oid, "company_id": cid}, {"vehicle_id": 1}) if d_oid else None
    if drv and drv.get("vehicle_id"):
        v_ids.add(str(drv["vehicle_id"]))

    wh_map = {str(w["_id"]): w.get("name", "") for w in db.warehouses.find({"company_id": cid}, {"name": 1})}
    for t in db.trips.find({"company_id": cid, "driver_id": driver_id, "status": {"$ne": "cancelled"}}).sort("created_at", -1):
        tvid = str(t.get("vehicle_id") or "")
        if not tvid:
            continue
        v_ids.add(tvid)
        trips_by_vid.setdefault(tvid, []).append({
            "id": str(t["_id"]),
            "trip_code": t.get("trip_code", ""),
            "status": t.get("status", ""),
            "warehouse_id": str(t.get("warehouse_id") or ""),
            "warehouse_name": wh_map.get(str(t.get("warehouse_id") or ""), ""),
            "route_id": str(t.get("route_id") or "") or None,
            "scheduled_date": t.get("scheduled_date", ""),
            "order_count": len(t.get("order_ids") or []),
            "total_weight_kg": t.get("total_weight_kg", 0),
        })

    for r in db.routes.find({
        "company_id": cid,
        "driver_id": driver_id,
        "status": {"$nin": ["superseded", "aborted_breakdown", "cancelled"]},
    }):
        rvid = str(r.get("vehicle_id") or "")
        if rvid:
            v_ids.add(rvid)
        if r.get("vehicle_code"):
            v_codes.add(str(r["vehicle_code"]))

    return v_ids, v_codes, trips_by_vid


def _enrich_vehicle(db, v: dict, cid: str, extra_trips: list[dict] | None = None) -> dict:
    vid = str(v["_id"])
    doc = serialize_doc(v)
    wh = db.warehouses.find_one({"_id": to_object_id(v.get("warehouse_id")), "company_id": cid}) if v.get("warehouse_id") else None
    drv = db.drivers.find_one({"_id": to_object_id(v.get("driver_id")), "company_id": cid}) if v.get("driver_id") else None
    active_route = db.routes.find_one(
        {"company_id": cid, "vehicle_id": vid, "status": {"$in": ["planned", "dispatched", "in_transit"]}},
        sort=[("created_at", -1)],
    )
    assigned_weight = float(active_route.get("assigned_weight_kg", 0) or 0) if active_route else 0.0
    max_cap = float(v.get("max_weight_kg", 0) or 0)
    doc.update({
        "warehouse_name": wh.get("name", "") if wh else "",
        "warehouse_locality": wh.get("locality", "") if wh else "",
        "warehouse_code": wh.get("warehouse_code", v.get("warehouse_code", "")) if wh else v.get("warehouse_code", ""),
        "driver_name": drv.get("name", "Unassigned") if drv else v.get("driver_name", "Unassigned"),
        "driver_verification_status": drv.get("verification_status", "pending") if drv else None,
        "inspection_status": v.get("inspection_status", "pending"),
        "assigned_weight_kg": round(assigned_weight, 2),
        "utilization_pct": safe_ratio_pct(assigned_weight, max_cap),
        "active_order_count": active_route.get("stop_count", 0) if active_route else 0,
        "active_route_status": active_route.get("status") if active_route else None,
    })
    if extra_trips is not None:
        doc["eligible_trips"] = extra_trips
    return doc


@vehicle_bp.get("")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def list_vehicles():
    db = get_db()
    cid = g.current_company_id
    q: dict = {"company_id": cid}
    trips_by_vid: dict[str, list[dict]] = {}
    if g.current_role == "driver":
        my_did = str(g.current_user.get("driver_id") or "")
        if not my_did:
            return jsonify({"vehicles": []})
        v_ids, v_codes, trips_by_vid = get_driver_assigned_vehicle_ids(db, cid, my_did)
        if not v_ids and not v_codes:
            return jsonify({"vehicles": []})
        match_clauses = []
        v_oids = [to_object_id(x) for x in v_ids if to_object_id(x)]
        if v_oids:
            match_clauses.append({"_id": {"$in": v_oids}})
        if v_codes:
            match_clauses.append({"vehicle_code": {"$in": list(v_codes)}})
        match_clauses.append({"driver_id": my_did})
        q["$or"] = match_clauses
    elif g.current_role == "warehouse_manager":
        allowed_wh = get_allowed_warehouse_ids()
        if allowed_wh is not None:
            q["warehouse_id"] = {"$in": list(allowed_wh)}
    if request.args.get("status"):
        q["status"] = request.args.get("status").lower()
    if request.args.get("ownership_type"):
        q["ownership_type"] = request.args.get("ownership_type").lower()
    if request.args.get("warehouse_id"):
        req_wh = request.args.get("warehouse_id")
        if g.current_role == "warehouse_manager":
            allowed_wh = get_allowed_warehouse_ids()
            if allowed_wh is not None and req_wh not in allowed_wh:
                return jsonify({"error": "You do not have access to this warehouse."}), 403
        q["warehouse_id"] = req_wh
    search = request.args.get("search", "").strip()
    if search:
        search_clause = [
            {"vehicle_code": {"$regex": search, "$options": "i"}},
            {"vehicle_name": {"$regex": search, "$options": "i"}},
            {"registration_number": {"$regex": search, "$options": "i"}},
        ]
        if "$or" in q:
            q["$and"] = [{"$or": q.pop("$or")}, {"$or": search_clause}]
        else:
            q["$or"] = search_clause
    vehicles = list(db.vehicles.find(q).sort("vehicle_code", 1))
    return jsonify({
        "vehicles": [
            _enrich_vehicle(db, v, cid, extra_trips=trips_by_vid.get(str(v["_id"]), []) if g.current_role == "driver" else None)
            for v in vehicles
        ]
    })


@vehicle_bp.get("/<vehicle_id>")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def get_vehicle(vehicle_id):
    db = get_db()
    oid = to_object_id(vehicle_id)
    v = db.vehicles.find_one({"_id": oid, "company_id": g.current_company_id}) if oid else None
    if not v:
        return jsonify({"error": "Vehicle not found."}), 404
    extra_trips = None
    if g.current_role == "driver":
        my_did = str(g.current_user.get("driver_id") or "")
        v_ids, v_codes, trips_by_vid = get_driver_assigned_vehicle_ids(db, g.current_company_id, my_did)
        if str(v["_id"]) not in v_ids and str(v.get("vehicle_code") or "") not in v_codes and str(v.get("driver_id") or "") != my_did:
            return jsonify({"error": "You can only view your assigned vehicle."}), 403
        extra_trips = trips_by_vid.get(str(v["_id"]), [])
    if g.current_role == "warehouse_manager":
        allowed_wh = get_allowed_warehouse_ids()
        if allowed_wh is not None and str(v.get("warehouse_id", "")) not in allowed_wh:
            return jsonify({"error": "You do not have access to this vehicle's warehouse."}), 403
    return jsonify({"vehicle": _enrich_vehicle(db, v, g.current_company_id, extra_trips=extra_trips)})


@vehicle_bp.post("")
@require_roles("admin", "warehouse_manager", require_company=True)
def create_vehicle():
    data = request.get_json(silent=True) or {}
    code = str(data.get("vehicle_code", "")).strip().upper()
    reg_no = str(data.get("registration_number", "")).strip().upper()
    max_weight = safe_float(data.get("max_weight_kg"))
    warehouse_id = str(data.get("warehouse_id", "")).strip()
    ownership = str(data.get("ownership_type", "company_owned")).lower()

    if not code or not reg_no:
        return jsonify({"error": "Vehicle code and registration number are required."}), 400
    if max_weight is None or max_weight <= 0:
        return jsonify({"error": "Maximum weight capacity must be greater than 0 kg."}), 400
    if ownership not in VEHICLE_OWNERSHIP_TYPES:
        return jsonify({"error": f"Ownership type must be one of {VEHICLE_OWNERSHIP_TYPES}."}), 400

    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and warehouse_id not in allowed_wh:
        return jsonify({"error": "You can only register vehicles in your assigned warehouse(s)."}), 403

    db = get_db()
    wh = db.warehouses.find_one({"_id": to_object_id(warehouse_id), "company_id": g.current_company_id}) if warehouse_id else None
    if not wh:
        return jsonify({"error": "Assigned warehouse not found."}), 400

    status = str(data.get("status", "available")).lower()
    if status not in VEHICLE_STATUSES:
        status = "available"

    doc = {
        "company_id": g.current_company_id,
        "vehicle_code": code,
        "vehicle_name": str(data.get("vehicle_name") or f"Truck {code}").strip(),
        "registration_number": reg_no,
        "vehicle_type": str(data.get("vehicle_type", "general")).lower().strip(),
        "ownership_type": ownership,
        "max_weight_kg": float(max_weight),
        "max_volume_m3": max(0.0, safe_float(data.get("max_volume_m3"), 0.0)),
        "mileage_km_per_l": max(0.5, safe_float(data.get("mileage_km_per_l"), 10.0)),
        "fuel_type": str(data.get("fuel_type", "diesel")).lower(),
        "fuel_price": max(0.0, safe_float(data.get("fuel_price"), 95.0)),
        "operating_cost_per_km": max(0.0, safe_float(data.get("operating_cost_per_km"), 2.5)),
        "fixed_dispatch_cost": max(0.0, safe_float(data.get("fixed_dispatch_cost"), 180.0)),
        "lease_cost": max(0.0, safe_float(data.get("lease_cost"), 0.0)),
        "spot_hiring_cost": max(0.0, safe_float(data.get("spot_hiring_cost"), 0.0)),
        "warehouse_id": str(wh["_id"]),
        "warehouse_code": wh.get("warehouse_code", ""),
        "driver_id": data.get("driver_id") or None,
        "driver_name": str(data.get("driver_name", "Unassigned")),
        "status": status,
        "inspection_status": str(data.get("inspection_status", "pending")).lower(),
        "color": str(data.get("color", "#203B32")),
        "goods_compatibility": data.get("goods_compatibility") or ["all"],
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    try:
        res = db.vehicles.insert_one(doc)
        doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        return jsonify({"error": "Vehicle code or registration number already exists in this company."}), 409

    if ownership in ("leased", "spot"):
        db.vehicle_contracts.insert_one({
            "company_id": g.current_company_id,
            "vehicle_id": str(doc["_id"]),
            "vehicle_code": code,
            "ownership_type": ownership,
            "lease_cost": doc["lease_cost"],
            "spot_hiring_cost": doc["spot_hiring_cost"],
            "status": "active",
            "created_at": utc_now(),
        })

    log_activity("vehicle_created", "vehicle", str(doc["_id"]), f"Added {code} ({ownership}, {max_weight} kg)")
    return jsonify({"vehicle": _enrich_vehicle(db, doc, g.current_company_id)}), 201


@vehicle_bp.put("/<vehicle_id>")
@require_roles("admin", "warehouse_manager", require_company=True)
def update_vehicle(vehicle_id):
    oid = to_object_id(vehicle_id)
    if not oid:
        return jsonify({"error": "Invalid vehicle ID."}), 400
    db = get_db()
    existing = db.vehicles.find_one({"_id": oid, "company_id": g.current_company_id})
    if not existing:
        return jsonify({"error": "Vehicle not found."}), 404
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and str(existing.get("warehouse_id", "")) not in allowed_wh:
        return jsonify({"error": "You do not have access to modify this vehicle."}), 403

    data = request.get_json(silent=True) or {}
    updates = {"updated_at": utc_now()}
    for f in ["vehicle_name", "vehicle_type", "fuel_type", "color"]:
        if f in data:
            updates[f] = str(data[f]).strip()
    if "ownership_type" in data and str(data["ownership_type"]).lower() in VEHICLE_OWNERSHIP_TYPES:
        updates["ownership_type"] = str(data["ownership_type"]).lower()
    if "status" in data and str(data["status"]).lower() in VEHICLE_STATUSES:
        updates["status"] = str(data["status"]).lower()
    for nf in ["max_weight_kg", "max_volume_m3", "mileage_km_per_l", "fuel_price", "operating_cost_per_km", "fixed_dispatch_cost", "lease_cost", "spot_hiring_cost"]:
        if nf in data:
            val = safe_float(data[nf])
            if val is not None and val >= 0:
                if nf == "max_weight_kg" and val <= 0:
                    return jsonify({"error": "Maximum weight capacity must be positive."}), 400
                updates[nf] = val
    if "warehouse_id" in data:
        if allowed_wh is not None and str(data["warehouse_id"]) not in allowed_wh:
            return jsonify({"error": "Cannot move vehicle to an unassigned warehouse."}), 403
        wh = db.warehouses.find_one({"_id": to_object_id(data["warehouse_id"]), "company_id": g.current_company_id})
        if not wh:
            return jsonify({"error": "Warehouse not found."}), 400
        updates["warehouse_id"] = str(wh["_id"])
        updates["warehouse_code"] = wh.get("warehouse_code", "")
    if "goods_compatibility" in data and isinstance(data["goods_compatibility"], list):
        updates["goods_compatibility"] = data["goods_compatibility"]

    db.vehicles.update_one({"_id": oid, "company_id": g.current_company_id}, {"$set": updates})
    updated = db.vehicles.find_one({"_id": oid})
    log_activity("vehicle_updated", "vehicle", vehicle_id, f"Updated {updated['vehicle_code']}")
    return jsonify({"vehicle": _enrich_vehicle(db, updated, g.current_company_id)})


@vehicle_bp.post("/<vehicle_id>/restore")
@require_roles("admin", "warehouse_manager", require_company=True)
def restore_vehicle(vehicle_id):
    oid = to_object_id(vehicle_id)
    if not oid:
        return jsonify({"error": "Invalid vehicle ID."}), 400
    db = get_db()
    existing = db.vehicles.find_one({"_id": oid, "company_id": g.current_company_id})
    if not existing:
        return jsonify({"error": "Vehicle not found."}), 404
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and str(existing.get("warehouse_id", "")) not in allowed_wh:
        return jsonify({"error": "You do not have access to this vehicle's warehouse."}), 403

    data = request.get_json(silent=True) or {}
    maintenance_note = str(data.get("maintenance_note", "")).strip()
    if existing.get("status") in ("breakdown", "maintenance") and data.get("require_reinspection"):
        new_insp = "pending"
    else:
        new_insp = existing.get("inspection_status", "approved")

    db.vehicles.update_one(
        {"_id": oid, "company_id": g.current_company_id},
        {"$set": {"status": "available", "inspection_status": new_insp, "last_restored_note": maintenance_note, "updated_at": utc_now()}},
    )
    db.breakdowns.update_many(
        {"company_id": g.current_company_id, "vehicle_id": vehicle_id, "resolved": False},
        {"$set": {"resolved": True, "resolved_at": utc_now(), "resolution_note": maintenance_note}},
    )
    log_activity("vehicle_restored", "vehicle", vehicle_id, f"Restored {existing['vehicle_code']} to available")
    updated = db.vehicles.find_one({"_id": oid})
    return jsonify({"vehicle": _enrich_vehicle(db, updated, g.current_company_id), "message": f"{existing['vehicle_code']} restored to available."})


@vehicle_bp.delete("/<vehicle_id>")
@require_roles("admin", require_company=True)
def deactivate_vehicle(vehicle_id):
    oid = to_object_id(vehicle_id)
    if not oid:
        return jsonify({"error": "Invalid vehicle ID."}), 400
    db = get_db()
    res = db.vehicles.update_one(
        {"_id": oid, "company_id": g.current_company_id},
        {"$set": {"status": "inactive", "updated_at": utc_now()}},
    )
    if res.matched_count == 0:
        return jsonify({"error": "Vehicle not found."}), 404
    log_activity("vehicle_deactivated", "vehicle", vehicle_id, "Vehicle marked inactive")
    return jsonify({"message": "Vehicle deactivated."})
