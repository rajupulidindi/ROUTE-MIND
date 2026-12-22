import io
import secrets
from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify, g, send_file
from pymongo.errors import DuplicateKeyError
from app.extensions import get_db, get_gridfs
from app.config import Config
from app.authentication.security import hash_password
from app.middleware.auth import require_roles, log_activity, push_notification, get_allowed_warehouse_ids, get_platform_settings
from app.utils.helpers import serialize_doc, to_object_id, utc_now, IST

driver_bp = Blueprint("drivers", __name__, url_prefix="/api/drivers")


def _today_ist_str() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d")


def is_driver_licence_expired(driver: dict) -> bool:
    exp = str(driver.get("licence_expiry_date") or "").strip()
    if not exp:
        return False
    return exp[:10] < _today_ist_str()


def _redact_sensitive(doc: dict, role: str) -> dict:
    if role == "driver":
        lic = doc.get("licence_number", "")
        if len(lic) > 4:
            doc["licence_number"] = "****" + lic[-4:]
    return doc


@driver_bp.get("")
@require_roles("admin", "warehouse_manager", require_company=True)
def list_drivers():
    db = get_db()
    cid = g.current_company_id
    q: dict = {"company_id": cid}
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None:
        q["warehouse_id"] = {"$in": list(allowed_wh)}

    drivers = list(db.drivers.find(q).sort("driver_code", 1))
    wh_map = {str(w["_id"]): w.get("name", "") for w in db.warehouses.find({"company_id": cid})}
    veh_map = {str(v["_id"]): v.get("vehicle_code", "") for v in db.vehicles.find({"company_id": cid})}
    user_by_did = {str(u.get("driver_id")): u.get("email") for u in db.users.find({"company_id": cid, "driver_id": {"$nin": [None, ""]}})}

    active_rest_dids = {
        str(r.get("driver_id"))
        for r in db.driver_rest_requests.find({"company_id": cid, "status": "approved"})
    }
    breakdown_vids = {
        str(b.get("vehicle_id"))
        for b in db.breakdowns.find({"company_id": cid, "resolved": False})
    }

    out = []
    for d in drivers:
        item = serialize_doc(d)
        item["warehouse_name"] = wh_map.get(str(d.get("warehouse_id", "")), "")
        item["vehicle_code"] = veh_map.get(str(d.get("vehicle_id", "")), "Unassigned")
        item["linked_login_email"] = user_by_did.get(str(d["_id"]))
        item["licence_expired"] = is_driver_licence_expired(d)
        item["on_approved_rest"] = str(d["_id"]) in active_rest_dids or d.get("availability") == "on_rest"
        item["reported_breakdown"] = str(d.get("vehicle_id", "")) in breakdown_vids
        item["is_official_govt_verified"] = False
        out.append(_redact_sensitive(item, g.current_role))
    return jsonify({"drivers": out})


@driver_bp.post("")
@require_roles("admin", "warehouse_manager", require_company=True)
def create_driver():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    emp_id = str(data.get("employee_id", "")).strip().upper()
    code = str(data.get("driver_code") or emp_id).strip().upper()
    if not name or not emp_id:
        return jsonify({"error": "Driver name and employee ID are required."}), 400

    db = get_db()
    cid = g.current_company_id
    wh_id = data.get("warehouse_id") or None
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and (not wh_id or str(wh_id) not in allowed_wh):
        return jsonify({"error": "You can only create drivers in your assigned warehouse(s)."}), 403

    vehicle_id = data.get("vehicle_id") or None
    if vehicle_id:
        conflict = db.drivers.find_one({"company_id": cid, "vehicle_id": vehicle_id, "availability": {"$ne": "inactive"}})
        if conflict:
            return jsonify({"error": f"Vehicle is already assigned to driver {conflict['name']}."}), 409

    # New drivers default to 'pending' verification until Admin reviews licence manually!
    doc = {
        "company_id": cid,
        "driver_code": code,
        "employee_id": emp_id,
        "name": name,
        "phone": str(data.get("phone", "")).strip(),
        "email": str(data.get("email", "")).strip().lower(),
        "licence_number": str(data.get("licence_number", "")).strip().upper(),
        "licence_expiry_date": str(data.get("licence_expiry_date", "")).strip(),
        "vehicle_categories": data.get("vehicle_categories") if isinstance(data.get("vehicle_categories"), list) else ["van", "mini_truck"],
        "experience_years": int(float(data.get("experience_years", 0) or 0)),
        "verification_status": "pending",
        "verification_note": "",
        "is_official_govt_verified": False,
        "verification_documents": [],
        "warehouse_id": wh_id,
        "vehicle_id": vehicle_id,
        "availability": str(data.get("availability", "available")).lower(),
        "completed_deliveries": 0,
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    try:
        res = db.drivers.insert_one(doc)
        doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        return jsonify({"error": "Driver code or employee ID already exists in this company."}), 409

    if vehicle_id and to_object_id(vehicle_id):
        db.vehicles.update_one(
            {"_id": to_object_id(vehicle_id), "company_id": cid},
            {"$set": {"driver_id": str(doc["_id"]), "driver_name": name, "updated_at": utc_now()}},
        )

    push_notification(
        cid,
        f"Driver awaiting verification: {name}",
        f"{name} ({emp_id}) was registered and awaits manual Admin licence verification.",
        level="info",
        category="driver",
        target_roles=["admin"],
        link_path="/drivers",
    )
    log_activity("driver_created", "driver", str(doc["_id"]), f"Added driver {name} ({emp_id})")
    return jsonify({"driver": serialize_doc(doc)}), 201


@driver_bp.put("/<driver_id>")
@require_roles("admin", "warehouse_manager", require_company=True)
def update_driver(driver_id):
    oid = to_object_id(driver_id)
    if not oid:
        return jsonify({"error": "Invalid driver ID."}), 400
    db = get_db()
    cid = g.current_company_id
    existing = db.drivers.find_one({"_id": oid, "company_id": cid})
    if not existing:
        return jsonify({"error": "Driver not found."}), 404

    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and str(existing.get("warehouse_id", "")) not in allowed_wh:
        return jsonify({"error": "You do not have access to this driver's warehouse."}), 403

    data = request.get_json(silent=True) or {}
    updates: dict = {"updated_at": utc_now()}
    for f in ["name", "phone", "email", "licence_number", "licence_expiry_date", "availability", "warehouse_id"]:
        if f in data:
            updates[f] = str(data[f]).strip() if data[f] is not None else None
    if "vehicle_categories" in data and isinstance(data["vehicle_categories"], list):
        updates["vehicle_categories"] = data["vehicle_categories"]
    if "experience_years" in data:
        updates["experience_years"] = int(float(data["experience_years"] or 0))
    # Changing licence details resets manual verification back to pending!
    if ("licence_number" in updates and updates["licence_number"] != existing.get("licence_number")) or (
        "licence_expiry_date" in updates and updates["licence_expiry_date"] != existing.get("licence_expiry_date")
    ):
        updates["verification_status"] = "pending"
        updates["verification_note"] = "Re-verification required after licence update."

    if "vehicle_id" in data:
        new_vid = data["vehicle_id"] or None
        if new_vid and new_vid != existing.get("vehicle_id"):
            conflict = db.drivers.find_one({
                "company_id": cid,
                "vehicle_id": new_vid,
                "_id": {"$ne": oid},
                "availability": {"$ne": "inactive"},
            })
            if conflict:
                return jsonify({"error": f"Conflicting assignment: Vehicle is already assigned to {conflict['name']}."}), 409
            if existing.get("vehicle_id") and to_object_id(existing["vehicle_id"]):
                db.vehicles.update_one(
                    {"_id": to_object_id(existing["vehicle_id"]), "company_id": cid},
                    {"$set": {"driver_id": None, "driver_name": "Unassigned"}},
                )
            if to_object_id(new_vid):
                db.vehicles.update_one(
                    {"_id": to_object_id(new_vid), "company_id": cid},
                    {"$set": {"driver_id": driver_id, "driver_name": updates.get("name", existing["name"])}},
                )
        elif not new_vid and existing.get("vehicle_id") and to_object_id(existing["vehicle_id"]):
            db.vehicles.update_one(
                {"_id": to_object_id(existing["vehicle_id"]), "company_id": cid},
                {"$set": {"driver_id": None, "driver_name": "Unassigned"}},
            )
        updates["vehicle_id"] = new_vid

    db.drivers.update_one({"_id": oid, "company_id": cid}, {"$set": updates})
    updated = db.drivers.find_one({"_id": oid})
    log_activity("driver_updated", "driver", driver_id, f"Updated driver {updated['name']}")
    return jsonify({"driver": serialize_doc(updated)})


@driver_bp.post("/<driver_id>/verify")
@require_roles("admin", require_company=True)
def verify_driver(driver_id):
    """Manual Admin verification (never claims government API verification)."""
    oid = to_object_id(driver_id)
    if not oid:
        return jsonify({"error": "Invalid driver ID."}), 400
    data = request.get_json(silent=True) or {}
    decision = str(data.get("status", "verified")).lower()
    note = str(data.get("reason") or data.get("note") or "").strip()
    if decision not in ("verified", "rejected", "pending"):
        return jsonify({"error": "Status must be 'verified', 'rejected', or 'pending'."}), 400
    if decision == "rejected" and not note:
        return jsonify({"error": "A reason is required when rejecting driver verification."}), 400

    db = get_db()
    cid = g.current_company_id
    driver = db.drivers.find_one({"_id": oid, "company_id": cid})
    if not driver:
        return jsonify({"error": "Driver not found."}), 404
    if decision == "verified" and is_driver_licence_expired(driver):
        return jsonify({"error": "Cannot verify driver with an expired driving licence."}), 400

    db.drivers.update_one(
        {"_id": oid, "company_id": cid},
        {
            "$set": {
                "verification_status": decision,
                "verification_note": note or "Manually verified by central Admin (not government API verified).",
                "is_official_govt_verified": False,
                "verified_by": g.current_user.get("name", "Admin"),
                "verified_at": utc_now(),
                "updated_at": utc_now(),
            }
        },
    )
    push_notification(
        cid,
        f"Driver verification {decision}",
        f"{driver['name']} manual licence review: {decision}. {note}".strip(),
        level="success" if decision == "verified" else "warning",
        category="driver",
        target_roles=["admin", "warehouse_manager", "driver"],
        target_warehouse_id=driver.get("warehouse_id"),
        link_path="/drivers",
    )
    log_activity(f"driver_verification_{decision}", "driver", driver_id, f"{driver['name']} -> {decision}")
    return jsonify({"message": f"Driver manually marked '{decision}' (not government API verified).", "verification_status": decision})


@driver_bp.post("/<driver_id>/invite")
@require_roles("admin", require_company=True)
def generate_driver_invite(driver_id):
    oid = to_object_id(driver_id)
    if not oid:
        return jsonify({"error": "Invalid driver ID."}), 400
    db = get_db()
    cid = g.current_company_id
    driver = db.drivers.find_one({"_id": oid, "company_id": cid})
    if not driver:
        return jsonify({"error": "Driver not found."}), 404
    if not driver.get("email"):
        return jsonify({"error": "Driver profile must have an email address before generating an invite."}), 400

    token = secrets.token_urlsafe(24)
    expires_at = utc_now() + timedelta(hours=72)
    db.drivers.update_one(
        {"_id": oid, "company_id": cid},
        {"$set": {"invite_token_hash": hash_password(token), "invite_expires_at": expires_at, "updated_at": utc_now()}},
    )
    log_activity("driver_invite_generated", "driver", driver_id, f"Generated invite for {driver['email']}")
    resp = {
        "message": "Single-use driver invitation token generated (valid 72 hours).",
        "email": driver["email"],
        "expires_at": expires_at.isoformat(),
    }
    if not Config.IS_PRODUCTION:
        resp["dev_invite_token"] = token
    return jsonify(resp)


@driver_bp.post("/<driver_id>/documents")
@require_roles("admin", "driver", require_company=True)
def upload_driver_document(driver_id):
    oid = to_object_id(driver_id)
    db = get_db()
    cid = g.current_company_id
    driver = db.drivers.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not driver:
        return jsonify({"error": "Driver not found."}), 404
    if g.current_role == "driver" and str(g.current_user.get("driver_id") or "") != driver_id:
        return jsonify({"error": "Drivers can only upload their own verification documents."}), 403
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "File is required."}), 400
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in Config.ALLOWED_DOC_EXTENSIONS:
        return jsonify({"error": f"Allowed types: {', '.join(sorted(Config.ALLOWED_DOC_EXTENSIONS))}."}), 400
    raw = file.read()
    if not raw or len(raw) > Config.MAX_UPLOAD_SIZE_BYTES:
        return jsonify({"error": "Invalid or oversized document file."}), 400

    fid = get_gridfs().put(raw, filename=file.filename, content_type=file.mimetype or "application/octet-stream", metadata={"company_id": cid, "driver_id": driver_id, "kind": "driver_doc"})
    doc_meta = {
        "file_id": str(fid),
        "filename": file.filename,
        "label": str(request.form.get("label", "Driving Licence")).strip(),
        "url": f"/api/drivers/documents/{fid}",
        "uploaded_at": utc_now().isoformat(),
    }
    db.drivers.update_one({"_id": oid, "company_id": cid}, {"$push": {"verification_documents": doc_meta}})
    log_activity("driver_doc_uploaded", "driver", driver_id, f"Uploaded {file.filename}")
    return jsonify({"document": doc_meta}), 201


@driver_bp.get("/documents/<file_id>")
@require_roles("admin", "driver", require_company=True)
def download_driver_document(file_id):
    oid = to_object_id(file_id)
    if not oid:
        return jsonify({"error": "Invalid file ID."}), 400
    try:
        grid_out = get_gridfs().get(oid)
    except Exception:
        return jsonify({"error": "Document not found."}), 404
    meta = grid_out.metadata or {}
    if str(meta.get("company_id")) != str(g.current_company_id):
        return jsonify({"error": "Access denied."}), 403
    if g.current_role == "driver" and str(meta.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Access denied."}), 403
    return send_file(io.BytesIO(grid_out.read()), download_name=grid_out.filename or "licence_doc")


@driver_bp.delete("/<driver_id>")
@require_roles("admin", require_company=True)
def delete_driver(driver_id):
    oid = to_object_id(driver_id)
    if not oid:
        return jsonify({"error": "Invalid driver ID."}), 400
    db = get_db()
    existing = db.drivers.find_one({"_id": oid, "company_id": g.current_company_id})
    if not existing:
        return jsonify({"error": "Driver not found."}), 404
    if existing.get("vehicle_id") and to_object_id(existing["vehicle_id"]):
        db.vehicles.update_one(
            {"_id": to_object_id(existing["vehicle_id"]), "company_id": g.current_company_id},
            {"$set": {"driver_id": None, "driver_name": "Unassigned"}},
        )
    db.drivers.delete_one({"_id": oid, "company_id": g.current_company_id})
    log_activity("driver_deleted", "driver", driver_id, f"Removed driver {existing['name']}")
    return jsonify({"message": "Driver removed successfully."})


# ---------- DRIVER SELF-SERVICE & STRICT TRIP LIFECYCLE ----------
@driver_bp.get("/my-trip")
@require_roles("driver", "admin", require_company=True)
def get_my_trip():
    db = get_db()
    cid = g.current_company_id
    read_only = False

    if g.current_role == "driver":
        driver_id = g.current_user.get("driver_id")
        if not driver_id:
            return jsonify({"driver": None, "vehicle": None, "route": None, "read_only_preview": False, "setup_issue": "Your login is not yet linked to a driver profile. Contact the Admin."})
    else:
        driver_id = request.args.get("driver_id")
        read_only = True
        if not driver_id:
            all_drivers = list(db.drivers.find({"company_id": cid}).sort("driver_code", 1))
            return jsonify({
                "driver": None,
                "vehicle": None,
                "route": None,
                "read_only_preview": True,
                "available_drivers": [{"id": str(d["_id"]), "name": d.get("name"), "driver_code": d.get("driver_code")} for d in all_drivers],
            })

    d_oid = to_object_id(driver_id)
    driver = db.drivers.find_one({"_id": d_oid, "company_id": cid}) if d_oid else None
    if not driver:
        return jsonify({"error": "Driver profile not found."}), 404

    vehicle = db.vehicles.find_one({"_id": to_object_id(driver.get("vehicle_id")), "company_id": cid}) if driver.get("vehicle_id") else None
    route = None
    if vehicle:
        route = db.routes.find_one(
            {"company_id": cid, "vehicle_id": str(vehicle["_id"]), "status": {"$in": ["planned", "dispatched", "in_transit", "completed"]}},
            sort=[("created_at", -1)],
        )

    pre_done = False
    pre_approved = False
    post_done = False
    if route:
        rid = str(route["_id"])
        pre_rec = db.vehicle_inspections.find_one({"company_id": cid, "route_id": rid, "stage": "pre_delivery"}, sort=[("created_at", -1)])
        post_rec = db.vehicle_inspections.find_one({"company_id": cid, "route_id": rid, "stage": "post_delivery"}, sort=[("created_at", -1)])
        pre_done = pre_rec is not None
        pre_approved = bool(pre_rec and pre_rec.get("verification_status") == "approved") or (vehicle and vehicle.get("inspection_status") == "approved")
        post_done = post_rec is not None
    elif vehicle:
        pre_approved = vehicle.get("inspection_status") == "approved"

    active_rest = db.driver_rest_requests.find_one(
        {"company_id": cid, "driver_id": str(driver["_id"]), "status": {"$in": ["pending", "approved"]}},
        sort=[("created_at", -1)],
    )
    pending_handovers = list(db.cargo_handovers.find({
        "company_id": cid,
        "status": "pending",
        "$or": [{"from_driver_id": str(driver["_id"])}, {"to_driver_id": str(driver["_id"])}, {"to_vehicle_id": str(vehicle["_id"]) if vehicle else ""}],
    }))
    history = list(db.routes.find({"company_id": cid, "driver_id": str(driver["_id"]), "status": "completed"}).sort("completed_at", -1).limit(10))

    all_drivers = (
        [{"id": str(d["_id"]), "name": d.get("name"), "driver_code": d.get("driver_code")} for d in db.drivers.find({"company_id": cid}).sort("driver_code", 1)]
        if g.current_role == "admin"
        else None
    )

    drv_out = _redact_sensitive(serialize_doc(driver), g.current_role)
    drv_out["licence_expired"] = is_driver_licence_expired(driver)

    return jsonify({
        "driver": drv_out,
        "vehicle": serialize_doc(vehicle),
        "route": serialize_doc(route),
        "read_only_preview": read_only,
        "available_drivers": all_drivers,
        "active_rest_request": serialize_doc(active_rest),
        "pending_handovers": serialize_doc(pending_handovers),
        "delivery_history": serialize_doc(history),
        "inspection_status": {
            "pre_delivery_done": pre_done,
            "pre_delivery_approved": pre_approved,
            "post_delivery_done": post_done,
        },
        "policies": get_platform_settings(),
    })


@driver_bp.get("/history")
@require_roles("driver", "admin", require_company=True)
def driver_delivery_history():
    db = get_db()
    cid = g.current_company_id
    did = request.args.get("driver_id") if g.current_role == "admin" else g.current_user.get("driver_id")
    if not did:
        return jsonify({"history": []})
    trips = list(db.routes.find({"company_id": cid, "driver_id": str(did), "status": {"$in": ["completed", "aborted_breakdown"]}}).sort("updated_at", -1).limit(30))
    return jsonify({"history": serialize_doc(trips)})


@driver_bp.post("/trip/<route_id>/start")
@require_roles("driver", "admin", "warehouse_manager", require_company=True)
def start_trip(route_id):
    oid = to_object_id(route_id)
    if not oid:
        return jsonify({"error": "Invalid route ID."}), 400
    db = get_db()
    cid = g.current_company_id
    route = db.routes.find_one({"_id": oid, "company_id": cid})
    if not route:
        return jsonify({"error": "Route not found."}), 404
    if g.current_role == "driver" and str(route.get("driver_id")) != str(g.current_user.get("driver_id")):
        return jsonify({"error": "You can only manage your assigned trip."}), 403
    if g.current_role == "warehouse_manager":
        allowed_wh = get_allowed_warehouse_ids()
        if allowed_wh is not None and str(route.get("warehouse_id", "")) not in allowed_wh:
            return jsonify({"error": "Route belongs to a warehouse outside your assignment."}), 403

    if route.get("status") == "in_transit":
        return jsonify({"message": "Trip is already in transit.", "status": "in_transit"})
    if route.get("status") != "dispatched":
        return jsonify({"error": f"Trip must be 'dispatched' before starting (current status: '{route.get('status')}')."}), 409

    policies = get_platform_settings()

    # Verify no pending cargo handover blocks this replacement route!
    unconfirmed_handover = db.cargo_handovers.find_one({
        "company_id": cid,
        "status": "pending",
        "$or": [{"to_vehicle_id": str(route.get("vehicle_id", ""))}, {"to_route_id": route_id}],
    })
    if unconfirmed_handover:
        return jsonify({"error": "Physical cargo handover must be confirmed before starting replacement delivery."}), 409

    # Verify driver eligibility & rest state
    if route.get("driver_id") and to_object_id(route["driver_id"]):
        drv = db.drivers.find_one({"_id": to_object_id(route["driver_id"]), "company_id": cid})
        if drv:
            if drv.get("availability") == "on_rest":
                return jsonify({"error": "Driver is currently on an approved rest period. Complete rest before resuming."}), 409
            if policies["require_verified_driver_for_dispatch"]:
                if drv.get("verification_status") != "verified" or is_driver_licence_expired(drv):
                    return jsonify({"error": "Driver must be manually verified with a non-expired licence before departure."}), 409

    # Verify pre-trip inspection approval
    if policies["require_inspection_for_start"] and route.get("vehicle_id"):
        veh = db.vehicles.find_one({"_id": to_object_id(route["vehicle_id"]), "company_id": cid})
        if veh and veh.get("inspection_status") != "approved":
            pre_ok = db.vehicle_inspections.find_one({"company_id": cid, "route_id": route_id, "stage": "pre_delivery", "verification_status": "approved"})
            if not pre_ok:
                return jsonify({"error": "Pre-trip vehicle inspection must be checked by Warehouse Manager and approved by Admin before starting."}), 409

    res = db.routes.update_one(
        {"_id": oid, "company_id": cid, "status": "dispatched"},
        {"$set": {"status": "in_transit", "started_at": utc_now(), "updated_at": utc_now()}},
    )
    if res.modified_count == 0:
        return jsonify({"error": "Trip state changed concurrently. Refresh and retry."}), 409

    if route.get("vehicle_id") and to_object_id(route["vehicle_id"]):
        db.vehicles.update_one({"_id": to_object_id(route["vehicle_id"]), "company_id": cid}, {"$set": {"status": "on_delivery", "updated_at": utc_now()}})
    for oid_str in route.get("order_ids", []):
        db.orders.update_one(
            {"company_id": cid, "order_id": oid_str, "status": {"$in": ["assigned", "dispatched"]}},
            {"$set": {"status": "in_transit", "updated_at": utc_now()}},
        )
    log_activity("trip_started", "route", route_id, f"Started trip for {route.get('vehicle_code')}")
    return jsonify({"message": "Trip started.", "status": "in_transit"})


@driver_bp.post("/trip/<route_id>/stops/<order_id>/status")
@require_roles("driver", "admin", "warehouse_manager", require_company=True)
def update_stop_status(route_id, order_id):
    data = request.get_json(silent=True) or {}
    new_status = str(data.get("status", "")).lower()
    reason = str(data.get("reason") or data.get("notes") or "").strip()
    if new_status not in ("delivered", "failed"):
        return jsonify({"error": "Status must be 'delivered' or 'failed'."}), 400
    if new_status == "failed" and not reason:
        return jsonify({"error": "A reason is required when marking a delivery as failed."}), 400

    oid = to_object_id(route_id)
    db = get_db()
    cid = g.current_company_id
    route = db.routes.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not route:
        return jsonify({"error": "Route not found."}), 404
    if g.current_role == "driver" and str(route.get("driver_id")) != str(g.current_user.get("driver_id")):
        return jsonify({"error": "You can only update stops on your assigned trip."}), 403
    if g.current_role == "warehouse_manager":
        allowed_wh = get_allowed_warehouse_ids()
        if allowed_wh is not None and str(route.get("warehouse_id", "")) not in allowed_wh:
            return jsonify({"error": "Route belongs to a warehouse outside your assignment."}), 403

    if route.get("status") != "in_transit":
        return jsonify({"error": f"Trip must be 'in_transit' before updating stop statuses (current status: '{route.get('status')}')."}), 409

    # Block replacement delivery if handover is still pending
    unconfirmed = db.cargo_handovers.find_one({
        "company_id": cid,
        "status": "pending",
        "order_ids": order_id,
    })
    if unconfirmed:
        return jsonify({"error": f"Order {order_id} cannot be delivered until physical cargo handover is confirmed."}), 409

    stops = route.get("stops", [])
    target = next((s for s in stops if s.get("order_id") == order_id), None)
    if not target:
        return jsonify({"error": "Order not found on this route."}), 404

    prev_status = target.get("status")
    if prev_status in ("delivered", "failed"):
        return jsonify({"message": f"Order {order_id} is already marked as {prev_status}.", "stops": serialize_doc(stops), "idempotent": True})

    now = utc_now()
    target["status"] = new_status
    target["completed_at"] = now.isoformat()
    target["delivery_notes"] = reason
    if new_status == "failed":
        target["failure_reason"] = reason

    db.routes.update_one(
        {"_id": oid, "company_id": cid, "status": "in_transit"},
        {"$set": {"stops": stops, "updated_at": now}},
    )
    order_update = {"status": new_status, "updated_at": now, "delivery_notes": reason}
    if new_status == "delivered":
        order_update["delivered_at"] = now
    else:
        order_update["failure_reason"] = reason
        order_update["needs_followup"] = True

    order_res = db.orders.update_one(
        {"company_id": cid, "order_id": order_id, "status": {"$nin": ["delivered", "failed"]}},
        {"$set": order_update},
    )
    if new_status == "delivered" and order_res.modified_count == 1 and route.get("driver_id") and to_object_id(route["driver_id"]):
        db.drivers.update_one({"_id": to_object_id(route["driver_id"]), "company_id": cid}, {"$inc": {"completed_deliveries": 1}})

    if new_status == "failed":
        push_notification(
            cid,
            f"Delivery failed: {order_id}",
            f"{route.get('vehicle_code')} failed delivery of {order_id}. Reason: {reason}",
            level="error",
            category="delivery",
            target_roles=["admin", "warehouse_manager"],
            target_warehouse_id=route.get("warehouse_id"),
            link_path="/orders",
        )
    log_activity(f"order_{new_status}", "order", order_id, f"Marked {new_status} on {route.get('vehicle_code')}: {reason}")
    return jsonify({"message": f"Order {order_id} marked as {new_status}.", "stops": serialize_doc(stops)})


@driver_bp.post("/trip/<route_id>/confirm-return")
@require_roles("driver", "admin", "warehouse_manager", require_company=True)
def confirm_return_to_warehouse(route_id):
    oid = to_object_id(route_id)
    db = get_db()
    cid = g.current_company_id
    route = db.routes.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not route:
        return jsonify({"error": "Route not found."}), 404
    if g.current_role == "driver" and str(route.get("driver_id")) != str(g.current_user.get("driver_id")):
        return jsonify({"error": "You can only confirm return for your assigned trip."}), 403
    if route.get("status") != "in_transit":
        return jsonify({"error": "Trip must be 'in_transit' to confirm return to warehouse."}), 409
    open_stops = [s.get("order_id") for s in (route.get("stops") or []) if s.get("status") not in ("delivered", "failed")]
    if open_stops:
        return jsonify({"error": f"Resolve all {len(open_stops)} remaining stop(s) before confirming return to depot."}), 409

    db.routes.update_one(
        {"_id": oid, "company_id": cid},
        {"$set": {"return_confirmed": True, "return_confirmed_at": utc_now(), "return_confirmed_by": g.current_user.get("name", ""), "updated_at": utc_now()}},
    )
    log_activity("depot_return_confirmed", "route", route_id, f"Confirmed return to {route.get('warehouse_name', 'depot')}")
    return jsonify({"message": "Return to assigned warehouse confirmed.", "return_confirmed": True})


@driver_bp.post("/trip/<route_id>/complete")
@require_roles("driver", "admin", "warehouse_manager", require_company=True)
def complete_trip(route_id):
    oid = to_object_id(route_id)
    db = get_db()
    cid = g.current_company_id
    route = db.routes.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not route:
        return jsonify({"error": "Route not found."}), 404
    if g.current_role == "driver" and str(route.get("driver_id")) != str(g.current_user.get("driver_id")):
        return jsonify({"error": "You can only complete your assigned trip."}), 403
    if g.current_role == "warehouse_manager":
        allowed_wh = get_allowed_warehouse_ids()
        if allowed_wh is not None and str(route.get("warehouse_id", "")) not in allowed_wh:
            return jsonify({"error": "Route belongs to a warehouse outside your assignment."}), 403

    if route.get("status") == "completed":
        return jsonify({"message": "Trip was already completed.", "status": "completed", "idempotent": True})
    if route.get("status") != "in_transit":
        return jsonify({"error": f"Trip must be 'in_transit' before completing (current status: '{route.get('status')}')."}), 409

    open_stops = [s.get("order_id") for s in (route.get("stops") or []) if s.get("status") not in ("delivered", "failed")]
    if open_stops:
        return jsonify({
            "error": f"Cannot complete trip while {len(open_stops)} stop(s) remain open: {', '.join(open_stops[:5])}.",
            "open_stops": open_stops,
        }), 409

    if not route.get("return_confirmed"):
        return jsonify({"error": "Confirm return to the assigned warehouse depot before closing this trip."}), 409

    policies = get_platform_settings()
    if policies["require_post_trip_inspection"]:
        post_insp = db.vehicle_inspections.find_one({"company_id": cid, "route_id": route_id, "stage": "post_delivery"})
        if not post_insp:
            return jsonify({"error": "Submit a post-trip vehicle inspection before closing this trip."}), 409

    res = db.routes.update_one(
        {"_id": oid, "company_id": cid, "status": "in_transit"},
        {"$set": {"status": "completed", "completed_at": utc_now(), "tracking_active": False, "updated_at": utc_now()}},
    )
    if res.modified_count == 0:
        return jsonify({"error": "Trip already completed or changed concurrently."}), 409

    if route.get("vehicle_id") and to_object_id(route["vehicle_id"]):
        db.vehicles.update_one(
            {"_id": to_object_id(route["vehicle_id"]), "company_id": cid, "status": "on_delivery"},
            {"$set": {"status": "available", "updated_at": utc_now()}},
        )

    push_notification(
        cid,
        f"Trip completed: {route.get('vehicle_code')}",
        f"{route.get('driver_name', 'Driver')} returned to {route.get('warehouse_name', 'depot')} and completed the trip.",
        level="success",
        category="delivery",
        target_roles=["admin", "warehouse_manager"],
        target_warehouse_id=route.get("warehouse_id"),
        link_path="/invoices",
    )
    log_activity("trip_completed", "route", route_id, f"Completed trip for {route.get('vehicle_code')}")
    return jsonify({"message": "Trip completed successfully.", "status": "completed"})
