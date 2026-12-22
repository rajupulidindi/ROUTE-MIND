import io
from flask import Blueprint, request, jsonify, g, send_file
from pymongo.errors import DuplicateKeyError
from app.extensions import get_db, get_gridfs, is_mock_db
from app.config import Config, COMPANY_STATUSES
from app.middleware.auth import require_roles, log_activity, push_notification, get_platform_settings
from app.authentication.security import hash_password
from app.utils.helpers import serialize_doc, to_object_id, utc_now, validate_email, sanitize_code, safe_float, safe_int

admin_bp = Blueprint("admin", __name__, url_prefix="/api")


def _company_metrics(db, cid: str) -> dict:
    return {
        "warehouse_count": db.warehouses.count_documents({"company_id": cid}),
        "vehicle_count": db.vehicles.count_documents({"company_id": cid}),
        "driver_count": db.drivers.count_documents({"company_id": cid}),
        "order_count": db.orders.count_documents({"company_id": cid}),
        "user_count": db.users.count_documents({"company_id": cid}),
        "active_trip_count": db.routes.count_documents({"company_id": cid, "status": {"$in": ["dispatched", "in_transit"]}}),
        "delivered_count": db.orders.count_documents({"company_id": cid, "status": "delivered"}),
        "breakdown_count": db.breakdowns.count_documents({"company_id": cid, "resolved": False}),
    }


# ---------- CENTRAL ADMIN PLATFORM CONTROLS ----------
@admin_bp.get("/admin/overview")
@require_roles("admin")
def admin_platform_overview():
    db = get_db()
    db_ok = True
    db_mode = "mock_memory" if is_mock_db() else "mongodb_connected"
    if not is_mock_db():
        try:
            db.command("ping")
        except Exception:
            db_ok = False
            db_mode = "disconnected"

    return jsonify({
        "total_companies": db.companies.count_documents({}),
        "pending_companies": db.companies.count_documents({"status": "pending"}),
        "approved_companies": db.companies.count_documents({"status": "approved"}),
        "needs_info_companies": db.companies.count_documents({"status": "needs_info"}),
        "rejected_companies": db.companies.count_documents({"status": "rejected"}),
        "suspended_companies": db.companies.count_documents({"status": "suspended"}),
        "total_users": db.users.count_documents({}),
        "admin_count": db.users.count_documents({"role": "admin"}),
        "total_warehouses": db.warehouses.count_documents({}),
        "total_vehicles": db.vehicles.count_documents({}),
        "total_drivers": db.drivers.count_documents({}),
        "total_orders": db.orders.count_documents({}),
        "total_optimization_runs": db.optimization_runs.count_documents({}),
        "active_trips": db.routes.count_documents({"status": {"$in": ["dispatched", "in_transit"]}}),
        "pending_driver_verifications": db.drivers.count_documents({"verification_status": {"$ne": "verified"}}),
        "pending_registrations": db.registration_requests.count_documents({"status": "pending_verification"}),
        "approved_managers": db.users.count_documents({"role": "warehouse_manager", "is_active": True}),
        "pending_inspections": db.vehicle_inspections.count_documents({"verification_status": "pending"}),
        "pending_rest_requests": db.driver_rest_requests.count_documents({"status": "pending"}),
        "open_breakdowns": db.breakdowns.count_documents({"resolved": False}),
        "system_health": {
            "database_ok": db_ok,
            "database_mode": db_mode,
            "demo_mode": Config.DEMO_MODE,
            "environment": Config.FLASK_ENV,
        },
    })


@admin_bp.get("/admin/companies")
@require_roles("admin")
def list_companies():
    db = get_db()
    q: dict = {}
    if request.args.get("status"):
        q["status"] = request.args.get("status").lower()
    companies = list(db.companies.find(q).sort("created_at", -1))
    result = []
    for c in companies:
        cid = str(c["_id"])
        item = serialize_doc(c)
        item.update(_company_metrics(db, cid))
        result.append(item)
    return jsonify({"companies": result})


@admin_bp.post("/admin/companies")
@require_roles("admin")
def create_company_by_admin():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or data.get("company_name") or "").strip()
    email = str(data.get("email") or data.get("company_email") or "").strip().lower()
    status = str(data.get("status", "approved")).lower()
    if not name or not validate_email(email):
        return jsonify({"error": "Company name and valid email are required."}), 400
    if status not in COMPANY_STATUSES:
        status = "pending"

    db = get_db()
    if db.companies.find_one({"email": email}):
        return jsonify({"error": "A company with this email already exists."}), 409

    base_code = sanitize_code("RM", name)
    code = base_code
    idx = 1
    while db.companies.find_one({"company_code": code}):
        idx += 1
        code = f"{base_code}{idx}"

    doc = {
        "company_code": code,
        "name": name,
        "email": email,
        "contact_name": str(data.get("contact_name", "")).strip(),
        "phone": str(data.get("phone", "")).strip(),
        "address": str(data.get("address", "")).strip(),
        "city": str(data.get("city", "")).strip(),
        "registration_number": str(data.get("registration_number", "")).strip(),
        "gstin": str(data.get("gstin", "")).strip(),
        "status": status,
        "verification_status": status,
        "allow_restricted_cargo": bool(data.get("allow_restricted_cargo", False)),
        "urgency_surcharge": max(0.0, safe_float(data.get("urgency_surcharge"), Config.DEFAULT_URGENCY_SURCHARGE)),
        "supporting_documents": [],
        "is_demo": False,
        "plan_version": 0,
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    try:
        res = db.companies.insert_one(doc)
        doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        return jsonify({"error": "Company conflict."}), 409
    log_activity("company_created_by_admin", "company", str(doc["_id"]), f"Created company {name} ({status})", str(doc["_id"]))
    item = serialize_doc(doc)
    item.update(_company_metrics(db, str(doc["_id"])))
    return jsonify({"company": item}), 201


@admin_bp.get("/admin/companies/<company_id>")
@require_roles("admin")
def get_company_detail(company_id):
    oid = to_object_id(company_id)
    if not oid:
        return jsonify({"error": "Invalid company ID."}), 400
    db = get_db()
    c = db.companies.find_one({"_id": oid})
    if not c:
        return jsonify({"error": "Company not found."}), 404
    item = serialize_doc(c)
    item.update(_company_metrics(db, company_id))
    return jsonify({"company": item})


@admin_bp.patch("/admin/companies/<company_id>/status")
@require_roles("admin")
def update_company_status(company_id):
    data = request.get_json(silent=True) or {}
    new_status = str(data.get("status", "")).lower()
    reason = str(data.get("reason") or data.get("notes") or "").strip()
    if new_status not in COMPANY_STATUSES:
        return jsonify({"error": f"Status must be one of {COMPANY_STATUSES}."}), 400
    if new_status in ("rejected", "needs_info", "suspended") and not reason:
        return jsonify({"error": f"A reason is required when setting status to '{new_status}'."}), 400
    oid = to_object_id(company_id)
    if not oid:
        return jsonify({"error": "Invalid company ID."}), 400
    db = get_db()
    existing = db.companies.find_one({"_id": oid})
    if not existing:
        return jsonify({"error": "Company not found."}), 404

    db.companies.update_one(
        {"_id": oid},
        {
            "$set": {
                "status": new_status,
                "verification_status": new_status,
                "status_reason": reason,
                "reviewed_by": g.current_user.get("name", "Admin"),
                "reviewed_at": utc_now(),
                "updated_at": utc_now(),
            }
        },
    )
    # Immediately revoke active sessions when suspending or rejecting a company
    if new_status in ("suspended", "rejected"):
        db.users.update_many({"company_id": company_id}, {"$inc": {"token_version": 1}})

    push_notification(
        company_id=company_id,
        title=f"Company status: {new_status.replace('_', ' ').title()}",
        message=reason or f"{existing['name']} status updated to {new_status}.",
        level="error" if new_status in ("suspended", "rejected") else "success" if new_status == "approved" else "warning",
        category="verification",
        target_roles=["admin", "warehouse_manager"],
        link_path="/admin",
    )
    log_activity(f"company_{new_status}", "company", company_id, f"{existing['name']} -> {new_status}. {reason}", company_id=company_id)
    updated = db.companies.find_one({"_id": oid})
    return jsonify({"message": f"Company status updated to {new_status}.", "company": serialize_doc(updated)})


@admin_bp.post("/admin/companies/<company_id>/documents")
@require_roles("admin")
def upload_company_document(company_id):
    oid = to_object_id(company_id)
    db = get_db()
    if not oid or not db.companies.find_one({"_id": oid}):
        return jsonify({"error": "Company not found."}), 404
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "Document file required."}), 400
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in Config.ALLOWED_DOC_EXTENSIONS:
        return jsonify({"error": f"Allowed extensions: {', '.join(sorted(Config.ALLOWED_DOC_EXTENSIONS))}."}), 400
    raw = file.read()
    if not raw or len(raw) > Config.MAX_UPLOAD_SIZE_BYTES:
        return jsonify({"error": "Invalid or oversized document file."}), 400
    fs = get_gridfs()
    fid = fs.put(raw, filename=file.filename, content_type=file.mimetype or "application/octet-stream", metadata={"company_id": company_id, "kind": "company_doc"})
    doc_meta = {
        "file_id": str(fid),
        "filename": file.filename,
        "label": str(request.form.get("label", "Verification Document")).strip(),
        "url": f"/api/admin/companies/{company_id}/documents/{fid}",
        "uploaded_at": utc_now().isoformat(),
    }
    db.companies.update_one({"_id": oid}, {"$push": {"supporting_documents": doc_meta}})
    log_activity("company_doc_uploaded", "company", company_id, f"Uploaded {file.filename}", company_id=company_id)
    return jsonify({"document": doc_meta}), 201


@admin_bp.get("/admin/companies/<company_id>/documents/<file_id>")
@require_roles("admin")
def download_company_document(company_id, file_id):
    oid = to_object_id(file_id)
    if not oid:
        return jsonify({"error": "Invalid file ID."}), 400
    try:
        grid_out = get_gridfs().get(oid)
    except Exception:
        return jsonify({"error": "Document not found."}), 404
    meta = grid_out.metadata or {}
    if str(meta.get("company_id")) != company_id:
        return jsonify({"error": "Access denied."}), 403
    return send_file(io.BytesIO(grid_out.read()), download_name=grid_out.filename or "document")


@admin_bp.get("/admin/reports/consolidated")
@require_roles("admin")
def consolidated_platform_report():
    """Admin-only consolidated report keeping every company's metrics strictly separated."""
    db = get_db()
    companies = list(db.companies.find({}).sort("name", 1))
    rows = []
    totals = {"companies": len(companies), "warehouses": 0, "vehicles": 0, "orders": 0, "delivered": 0, "distance_km": 0.0, "incremental_cost": 0.0}
    for c in companies:
        cid = str(c["_id"])
        latest_run = db.optimization_runs.find_one({"company_id": cid}, sort=[("created_at", -1)])
        s = latest_run.get("summary", {}) if latest_run else {}
        wh_c = db.warehouses.count_documents({"company_id": cid})
        veh_c = db.vehicles.count_documents({"company_id": cid})
        ord_c = db.orders.count_documents({"company_id": cid})
        del_c = db.orders.count_documents({"company_id": cid, "status": "delivered"})
        dist = float(s.get("total_distance_km", 0.0) or 0.0)
        cost = float(s.get("total_cost", 0.0) or 0.0)
        inv_total = sum(float(i.get("total_amount", 0) or 0) for i in db.invoices.find({"company_id": cid}))
        trip_c = db.trips.count_documents({"company_id": cid})
        rows.append({
            "company_id": cid,
            "company_code": c.get("company_code"),
            "company_name": c.get("name"),
            "status": c.get("status"),
            "warehouses": wh_c,
            "vehicles": veh_c,
            "orders": ord_c,
            "trips": trip_c,
            "delivered": del_c,
            "planned_distance_km": round(dist, 2),
            "planned_incremental_cost": round(cost, 2),
            "invoiced_amount": round(inv_total, 2),
        })
        totals["warehouses"] += wh_c
        totals["vehicles"] += veh_c
        totals["orders"] += ord_c
        totals["delivered"] += del_c
        totals["distance_km"] = round(totals["distance_km"] + dist, 2)
        totals["incremental_cost"] = round(totals["incremental_cost"] + cost, 2)
    return jsonify({"companies": rows, "totals": totals})


@admin_bp.get("/admin/settings")
@require_roles("admin")
def get_admin_settings():
    return jsonify({"settings": get_platform_settings()})


@admin_bp.put("/admin/settings")
@require_roles("admin")
def update_admin_settings():
    data = request.get_json(silent=True) or {}
    db = get_db()
    updates = {"updated_at": utc_now(), "updated_by": g.current_user.get("email", "")}
    if "default_urgency_surcharge" in data:
        updates["default_urgency_surcharge"] = max(0.0, safe_float(data["default_urgency_surcharge"], 250.0))
    if "location_stale_seconds" in data:
        updates["location_stale_seconds"] = max(30, safe_int(data["location_stale_seconds"], 120))
    if "max_planned_rest_minutes" in data:
        updates["max_planned_rest_minutes"] = max(10, min(240, safe_int(data["max_planned_rest_minutes"], 60)))
    for bkey in ("require_inspection_for_start", "require_verified_driver_for_dispatch", "require_post_trip_inspection"):
        if bkey in data:
            updates[bkey] = bool(data[bkey])
    db.platform_settings.update_one({"_id": "global"}, {"$set": updates}, upsert=True)
    log_activity("platform_settings_updated", "settings", "global", "Updated platform operational policies")
    return jsonify({"settings": get_platform_settings(), "message": "Platform settings saved."})


@admin_bp.get("/admin/audit-logs")
@require_roles("admin")
def platform_audit_logs():
    db = get_db()
    q: dict = {}
    if request.args.get("company_id"):
        q["company_id"] = request.args.get("company_id")
    if request.args.get("outcome"):
        q["outcome"] = request.args.get("outcome").lower()
    if request.args.get("event_type"):
        q["event_type"] = {"$regex": request.args.get("event_type").strip(), "$options": "i"}
    logs = list(db.activity_logs.find(q).sort("created_at", -1).limit(200))
    return jsonify({"logs": serialize_doc(logs)})


# ---------- SELECTED COMPANY PROFILE & USERS (CENTRAL ADMIN ONLY) ----------
@admin_bp.get("/company/profile")
@require_roles("admin", "warehouse_manager", require_company=True)
def get_company_profile():
    return jsonify({"company": serialize_doc(g.current_company)})


@admin_bp.put("/company/profile")
@require_roles("admin", require_company=True)
def update_company_profile():
    data = request.get_json(silent=True) or {}
    allowed = ["name", "phone", "address", "registration_number", "gstin", "logo_url", "city", "contact_name"]
    updates = {k: str(data[k]).strip() for k in allowed if k in data}
    if "allow_restricted_cargo" in data:
        updates["allow_restricted_cargo"] = bool(data["allow_restricted_cargo"])
    if "urgency_surcharge" in data:
        updates["urgency_surcharge"] = max(0.0, safe_float(data["urgency_surcharge"], Config.DEFAULT_URGENCY_SURCHARGE))
    updates["updated_at"] = utc_now()
    db = get_db()
    db.companies.update_one({"_id": to_object_id(g.current_company_id)}, {"$set": updates})
    updated = db.companies.find_one({"_id": to_object_id(g.current_company_id)})
    log_activity("company_updated", "company", g.current_company_id, "Updated company profile & policies")
    return jsonify({"company": serialize_doc(updated)})


@admin_bp.get("/company/setup-status")
@require_roles("admin", "warehouse_manager", require_company=True)
def get_setup_status():
    db = get_db()
    cid = g.current_company_id
    wh_count = db.warehouses.count_documents({"company_id": cid, "status": "active"})
    veh_count = db.vehicles.count_documents({"company_id": cid, "status": {"$ne": "inactive"}})
    drv_count = db.drivers.count_documents({"company_id": cid})
    verified_drv = db.drivers.count_documents({"company_id": cid, "verification_status": "verified"})
    ord_count = db.orders.count_documents({"company_id": cid})
    run_count = db.optimization_runs.count_documents({"company_id": cid})
    dispatched_count = db.routes.count_documents({"company_id": cid, "status": {"$in": ["dispatched", "in_transit", "completed"]}})
    linked_drv_users = db.users.count_documents({"company_id": cid, "role": "driver", "driver_id": {"$nin": [None, ""]}})
    mgr_count = db.users.count_documents({"company_id": cid, "role": "warehouse_manager"})

    steps = [
        {"key": "warehouses", "label": "Add active warehouse", "done": wh_count > 0, "count": wh_count, "path": "/warehouses"},
        {"key": "managers", "label": "Assign warehouse manager", "done": mgr_count > 0, "count": mgr_count, "path": "/users"},
        {"key": "vehicles", "label": "Add operational vehicle", "done": veh_count > 0, "count": veh_count, "path": "/fleet"},
        {"key": "drivers", "label": "Verify driver profile", "done": verified_drv > 0, "count": drv_count, "path": "/drivers"},
        {"key": "users", "label": "Link driver login", "done": linked_drv_users > 0, "count": linked_drv_users, "path": "/users"},
        {"key": "orders", "label": "Create or import orders", "done": ord_count > 0, "count": ord_count, "path": "/orders/import"},
        {"key": "plan", "label": "Run route optimization", "done": run_count > 0, "count": run_count, "path": "/routes"},
        {"key": "dispatch", "label": "Dispatch verified routes", "done": dispatched_count > 0, "count": dispatched_count, "path": "/dispatch"},
    ]
    return jsonify({"steps": steps, "complete_count": sum(1 for s in steps if s["done"]), "total_steps": len(steps)})


@admin_bp.get("/company/users")
@require_roles("admin", require_company=True)
def list_company_users():
    db = get_db()
    cid = g.current_company_id
    users = list(db.users.find({"company_id": cid}).sort("created_at", -1))
    drv_map = {str(d["_id"]): d for d in db.drivers.find({"company_id": cid})}
    wh_map = {str(w["_id"]): w.get("warehouse_code", w.get("name", "")) for w in db.warehouses.find({"company_id": cid})}
    out = []
    for u in users:
        item = serialize_doc(u)
        d = drv_map.get(str(u.get("driver_id", "")))
        item["driver_name"] = d.get("name") if d else None
        item["driver_code"] = d.get("driver_code") if d else None
        item["warehouse_codes"] = [wh_map.get(str(wid), str(wid)) for wid in (u.get("assigned_warehouses") or []) if wid in wh_map]
        out.append(item)
    return jsonify({"users": out})


@admin_bp.post("/company/users")
@require_roles("admin", require_company=True)
def create_company_user():
    data = request.get_json(silent=True) or {}
    role = str(data.get("role", "warehouse_manager")).lower()
    # STRICTLY enforce single central Admin: NEVER allow creating admin or super_admin here!
    if role not in ("warehouse_manager", "driver"):
        log_activity("second_admin_blocked", "user", str(data.get("email", "")), f"Blocked attempt to create role '{role}'", outcome="denied")
        return jsonify({"error": "Only 'warehouse_manager' or 'driver' accounts can be created. Only ONE central Admin exists."}), 403

    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    if not name or not validate_email(email) or len(password) < 8:
        return jsonify({"error": "Name, valid email, and password (min 8 chars) are required."}), 400

    db = get_db()
    cid = g.current_company_id
    if db.users.find_one({"email": email}):
        return jsonify({"error": "Email is already registered."}), 409

    raw_wh = data.get("assigned_warehouses") or []
    valid_wh_ids = []
    for wid in raw_wh:
        w_oid = to_object_id(wid)
        if not w_oid or not db.warehouses.find_one({"_id": w_oid, "company_id": cid}):
            return jsonify({"error": f"Invalid or unauthorized warehouse ID: {wid}"}), 400
        valid_wh_ids.append(str(w_oid))

    driver_id = data.get("driver_id") or None
    if role == "driver" and driver_id:
        d_oid = to_object_id(driver_id)
        if not d_oid or not db.drivers.find_one({"_id": d_oid, "company_id": cid}):
            return jsonify({"error": "Driver profile not found in this company."}), 400
        dup = db.users.find_one({"company_id": cid, "driver_id": str(d_oid)})
        if dup:
            return jsonify({"error": f"This driver is already linked to login {dup['email']}."}), 409
        driver_id = str(d_oid)
    elif role != "driver":
        driver_id = None

    doc = {
        "company_id": cid,
        "name": name,
        "email": email,
        "password_hash": hash_password(password),
        "role": role,
        "assigned_warehouses": valid_wh_ids,
        "driver_id": driver_id,
        "token_version": 1,
        "is_active": True,
        "created_at": utc_now(),
    }
    res = db.users.insert_one(doc)
    doc["_id"] = res.inserted_id
    log_activity("user_created", "user", str(res.inserted_id), f"Created {role}: {email}")
    return jsonify({"user": serialize_doc(doc)}), 201


@admin_bp.put("/company/users/<user_id>")
@require_roles("admin", require_company=True)
def update_company_user(user_id):
    oid = to_object_id(user_id)
    if not oid:
        return jsonify({"error": "Invalid user ID."}), 400
    db = get_db()
    cid = g.current_company_id
    existing = db.users.find_one({"_id": oid, "company_id": cid})
    if not existing:
        return jsonify({"error": "User not found in this company."}), 404

    data = request.get_json(silent=True) or {}
    updates: dict = {"updated_at": utc_now()}
    inc: dict = {}
    if "name" in data and str(data["name"]).strip():
        updates["name"] = str(data["name"]).strip()
    if "is_active" in data:
        updates["is_active"] = bool(data["is_active"])
        if not updates["is_active"]:
            inc["token_version"] = 1
    if "role" in data:
        new_role = str(data["role"]).lower()
        if new_role not in ("warehouse_manager", "driver"):
            return jsonify({"error": "Only 'warehouse_manager' or 'driver' roles are permitted."}), 403
        updates["role"] = new_role
    if "assigned_warehouses" in data and isinstance(data["assigned_warehouses"], list):
        valid_wh = []
        for wid in data["assigned_warehouses"]:
            w_oid = to_object_id(wid)
            if not w_oid or not db.warehouses.find_one({"_id": w_oid, "company_id": cid}):
                return jsonify({"error": f"Invalid warehouse ID: {wid}"}), 400
            valid_wh.append(str(w_oid))
        updates["assigned_warehouses"] = valid_wh
    if "driver_id" in data:
        new_did = data["driver_id"] or None
        if new_did:
            d_oid = to_object_id(new_did)
            if not d_oid or not db.drivers.find_one({"_id": d_oid, "company_id": cid}):
                return jsonify({"error": "Driver profile not found in this company."}), 400
            dup = db.users.find_one({"company_id": cid, "driver_id": str(d_oid), "_id": {"$ne": oid}})
            if dup:
                return jsonify({"error": f"This driver is already linked to {dup['email']}."}), 409
            new_did = str(d_oid)
        updates["driver_id"] = new_did

    update_op: dict = {"$set": updates}
    if inc:
        update_op["$inc"] = inc
    db.users.update_one({"_id": oid, "company_id": cid}, update_op)
    updated = db.users.find_one({"_id": oid})
    log_activity("user_updated", "user", user_id, f"Updated user {updated['email']}")
    return jsonify({"user": serialize_doc(updated)})


@admin_bp.get("/notifications")
@require_roles("admin", "warehouse_manager", "driver")
def get_notifications():
    db = get_db()
    if g.current_role == "admin":
        q: dict = {"$or": [{"company_id": None}, {"company_id": g.current_company_id}]} if g.current_company_id else {}
    elif g.current_role == "warehouse_manager":
        whs = list(g.current_user.get("assigned_warehouses") or [])
        q = {
            "company_id": g.current_company_id,
            "target_roles": {"$in": ["warehouse_manager"]},
            "$or": [{"target_warehouse_id": None}, {"target_warehouse_id": {"$in": whs}}],
        }
    else:
        q = {
            "company_id": g.current_company_id,
            "target_roles": {"$in": ["driver"]},
            "$or": [{"target_user_id": None}, {"target_user_id": g.current_user_id}],
        }
    items = list(db.notifications.find(q).sort("created_at", -1).limit(40))
    unread = db.notifications.count_documents({**q, "is_read": False})
    return jsonify({"notifications": serialize_doc(items), "unread_count": unread})


@admin_bp.patch("/notifications/mark-read")
@require_roles("admin", "warehouse_manager", "driver")
def mark_notifications_read():
    db = get_db()
    data = request.get_json(silent=True) or {}
    q: dict = {} if (g.current_role == "admin" and not g.current_company_id) else (
        {"$or": [{"company_id": None}, {"company_id": g.current_company_id}]}
        if g.current_role == "admin"
        else {"company_id": g.current_company_id, "target_roles": {"$in": [g.current_role]}}
    )
    if data.get("notification_id"):
        oid = to_object_id(data["notification_id"])
        if oid:
            q["_id"] = oid
    db.notifications.update_many(q, {"$set": {"is_read": True}})
    return jsonify({"message": "Notifications marked as read."})


@admin_bp.get("/activity-logs")
@require_roles("admin", "warehouse_manager", require_company=True)
def get_company_logs():
    db = get_db()
    logs = list(db.activity_logs.find({"company_id": g.current_company_id}).sort("created_at", -1).limit(60))
    return jsonify({"logs": serialize_doc(logs)})
