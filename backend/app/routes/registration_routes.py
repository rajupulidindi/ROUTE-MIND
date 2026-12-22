"""
Public Registration & Admin Approval Workflow for RouteMind (PS-TRANS-03).

Supports ONLY two public registration roles:
  1. Warehouse Manager (/api/registrations/warehouse-manager)
  2. Driver (/api/registrations/driver)

Central Admin registration is NEVER exposed publicly.
Private documents are stored in MongoDB GridFS and served exclusively to Admin.
"""
import io
from datetime import datetime
from flask import Blueprint, request, jsonify, g, send_file
from app.extensions import get_db, get_gridfs
from app.config import Config, REGISTRATION_STATUSES
from app.authentication.security import hash_password, verify_password
from app.middleware.auth import require_roles, log_activity, push_notification
from app.utils.helpers import (
    serialize_doc,
    to_object_id,
    utc_now,
    validate_email,
    sanitize_code,
    is_valid_coord,
    make_geojson_point,
    safe_float,
    safe_int,
    IST,
)

reg_bp = Blueprint("registrations", __name__, url_prefix="/api")


def _matches_magic_bytes(ext: str, raw: bytes) -> bool:
    if ext == "pdf":
        return raw.startswith(b"%PDF-")
    if ext == "png":
        return raw.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in ("jpg", "jpeg"):
        return raw.startswith(b"\xff\xd8\xff")
    if ext == "webp":
        return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    return False


def _save_private_uploads(files_map: dict, reg_kind: str, email: str) -> tuple[list[dict], str | None]:
    fs = get_gridfs()
    saved = []
    for label, file_obj in files_map.items():
        if not file_obj or not getattr(file_obj, "filename", ""):
            continue
        ext = file_obj.filename.rsplit(".", 1)[-1].lower() if "." in file_obj.filename else ""
        allowed_exts = Config.ALLOWED_IMAGE_EXTENSIONS if label == "profile_photo" else Config.ALLOWED_DOC_EXTENSIONS
        if ext not in allowed_exts:
            return [], f"Unsupported document type for '{label}'. Allowed: {', '.join(sorted(allowed_exts))}."
        raw = file_obj.read()
        if not raw or len(raw) > Config.MAX_UPLOAD_SIZE_BYTES:
            return [], f"File '{label}' is empty or exceeds {Config.MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)} MB."
        if not _matches_magic_bytes(ext, raw):
            return [], f"File '{label}' content does not match a valid .{ext} file."
        fid = fs.put(
            raw,
            filename=file_obj.filename,
            content_type=file_obj.mimetype or "application/octet-stream",
            metadata={"kind": "registration_doc", "label": label, "reg_kind": reg_kind, "email": email},
        )
        saved.append({
            "file_id": str(fid),
            "label": label,
            "filename": file_obj.filename,
            "content_type": file_obj.mimetype or "application/octet-stream",
            "size_bytes": len(raw),
            "uploaded_at": utc_now().isoformat(),
        })
    return saved, None


def _parse_payload():
    if request.content_type and "multipart/form-data" in request.content_type:
        return request.form, request.files
    return (request.get_json(silent=True) or {}), {}


def _public_reg_view(doc: dict) -> dict:
    out = serialize_doc(doc)
    out.pop("password_hash", None)
    return out


# ---------- 1. PUBLIC WAREHOUSE MANAGER REGISTRATION ----------
@reg_bp.post("/registrations/warehouse-manager")
def register_warehouse_manager():
    data, files = _parse_payload()
    if str(data.get("role", "")).lower() in ("admin", "super_admin", "company_admin"):
        return jsonify({"error": "Admin registration is not permitted publicly."}), 403

    full_name = str(data.get("full_name") or data.get("name") or "").strip()
    email = str(data.get("email", "")).strip().lower()
    mobile = str(data.get("mobile") or data.get("phone") or "").strip()
    address = str(data.get("address", "")).strip()
    password = str(data.get("password", ""))
    confirm = str(data.get("confirm_password", ""))

    # Company info (new company OR request association with existing company_code)
    request_mode = str(data.get("request_mode", "new_company")).lower()
    existing_company_code = str(data.get("existing_company_code", "")).strip().upper()
    company_name = str(data.get("company_name", "")).strip()
    company_address = str(data.get("company_address", "")).strip()
    company_contact = str(data.get("company_contact", "")).strip()
    company_email = str(data.get("company_email") or email).strip().lower()
    company_reg_no = str(data.get("company_registration_no", "")).strip()

    # Warehouse info
    wh_mode = str(data.get("warehouse_mode", "new_warehouse")).lower()
    wh_name = str(data.get("warehouse_name", "")).strip()
    wh_address = str(data.get("warehouse_address", "")).strip()
    wh_city = str(data.get("warehouse_city", "")).strip()
    wh_state = str(data.get("warehouse_state", "")).strip()
    wh_pin = str(data.get("warehouse_pincode", "")).strip()
    wh_lat = safe_float(data.get("warehouse_lat"))
    wh_lng = safe_float(data.get("warehouse_lng"))
    wh_cap = safe_float(data.get("warehouse_capacity_kg"), 5000.0)
    wh_contact = str(data.get("warehouse_contact") or mobile).strip()

    if not full_name or not validate_email(email) or not mobile:
        return jsonify({"error": "Full name, valid email, and mobile number are required."}), 400
    if len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters long."}), 400
    if password != confirm:
        return jsonify({"error": "Password and confirm password do not match."}), 400
    if request_mode == "new_company" and not company_name:
        return jsonify({"error": "Company name is required for a new company request."}), 400
    if request_mode == "existing_company" and not existing_company_code:
        return jsonify({"error": "Enter the target company code to request association."}), 400
    if wh_mode == "new_warehouse":
        if not wh_name or not wh_address or not wh_city or not wh_state or not wh_pin:
            return jsonify({"error": "Warehouse name, address, city, state, and PIN code are required."}), 400
        if not is_valid_coord(wh_lat, wh_lng):
            return jsonify({"error": "Select a valid warehouse location (latitude & longitude) on the map."}), 400

    db = get_db()
    if db.users.find_one({"email": email}):
        return jsonify({"error": "An account with this email already exists."}), 409
    if db.registration_requests.find_one({"email": email, "status": "pending_verification"}):
        return jsonify({"error": "A pending registration already exists for this email."}), 409

    # Never expose private company records on public lookup; only store applicant request
    file_map = {
        "id_document": files.get("id_document"),
        "company_document": files.get("company_document"),
        "warehouse_document": files.get("warehouse_document"),
    }
    docs, err = _save_private_uploads(file_map, "warehouse_manager", email)
    if err:
        return jsonify({"error": err}), 400

    now = utc_now()
    req_doc = {
        "applicant_role": "warehouse_manager",
        "full_name": full_name,
        "email": email,
        "mobile": mobile,
        "address": address,
        "password_hash": hash_password(password),
        "request_mode": request_mode,
        "existing_company_code": existing_company_code,
        "company_info": {
            "company_name": company_name,
            "company_address": company_address,
            "company_contact": company_contact,
            "company_email": company_email,
            "registration_number": company_reg_no,
        },
        "warehouse_mode": wh_mode,
        "warehouse_info": {
            "name": wh_name,
            "address": wh_address,
            "city": wh_city,
            "state": wh_state,
            "pincode": wh_pin,
            "lat": wh_lat,
            "lng": wh_lng,
            "storage_capacity_kg": max(0.0, float(wh_cap or 0.0)),
            "contact_phone": wh_contact,
        },
        "documents": docs,
        "status": "pending_verification",
        "review_note": "",
        "created_at": now,
        "updated_at": now,
    }
    res = db.registration_requests.insert_one(req_doc)
    req_doc["_id"] = res.inserted_id

    push_notification(
        company_id=None,
        title="New Warehouse Manager registration",
        message=f"{full_name} ({email}) submitted a registration request awaiting Admin verification.",
        level="info",
        category="registration",
        target_roles=["admin"],
        link_path="/registrations",
    )
    log_activity("wm_registration_submitted", "registration", str(req_doc["_id"]), f"WM registration submitted: {email}")
    return jsonify({
        "message": "Warehouse Manager application submitted as Pending Verification. Admin will review your details.",
        "registration": _public_reg_view(req_doc),
    }), 201


# ---------- 2. PUBLIC DRIVER REGISTRATION ----------
@reg_bp.post("/registrations/driver")
def register_driver_public():
    data, files = _parse_payload()
    if str(data.get("role", "")).lower() in ("admin", "super_admin", "company_admin"):
        return jsonify({"error": "Admin registration is not permitted publicly."}), 403

    full_name = str(data.get("full_name") or data.get("name") or "").strip()
    email = str(data.get("email", "")).strip().lower()
    mobile = str(data.get("mobile") or data.get("phone") or "").strip()
    address = str(data.get("address", "")).strip()
    password = str(data.get("password", ""))
    confirm = str(data.get("confirm_password", ""))
    licence_number = str(data.get("licence_number", "")).strip().upper()
    licence_category = str(data.get("licence_category", "LMV / HMV")).strip()
    licence_expiry = str(data.get("licence_expiry_date", "")).strip()[:10]
    experience_years = max(0, safe_int(data.get("experience_years"), 0))
    preferred_company_code = str(data.get("preferred_company_code", "")).strip().upper()

    if not full_name or not validate_email(email) or not mobile:
        return jsonify({"error": "Full name, valid email, and mobile number are required."}), 400
    if len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters long."}), 400
    if password != confirm:
        return jsonify({"error": "Password and confirm password do not match."}), 400
    if not licence_number or not licence_expiry:
        return jsonify({"error": "Driving licence number and expiry date are required."}), 400

    today_ist = datetime.now(IST).strftime("%Y-%m-%d")
    if licence_expiry < today_ist:
        return jsonify({"error": "Driving licence appears expired. Please provide a valid unexpired licence."}), 400

    db = get_db()
    if db.users.find_one({"email": email}):
        return jsonify({"error": "An account with this email already exists."}), 409
    if db.registration_requests.find_one({"email": email, "status": "pending_verification"}):
        return jsonify({"error": "A pending registration already exists for this email."}), 409

    file_map = {
        "licence_front": files.get("licence_front"),
        "licence_back": files.get("licence_back"),
        "profile_photo": files.get("profile_photo"),
        "verification_doc": files.get("verification_doc"),
    }
    docs, err = _save_private_uploads(file_map, "driver", email)
    if err:
        return jsonify({"error": err}), 400

    now = utc_now()
    req_doc = {
        "applicant_role": "driver",
        "full_name": full_name,
        "email": email,
        "mobile": mobile,
        "address": address,
        "password_hash": hash_password(password),
        "driver_info": {
            "licence_number": licence_number,
            "licence_category": licence_category,
            "licence_expiry_date": licence_expiry,
            "experience_years": experience_years,
            "preferred_company_code": preferred_company_code,
        },
        "documents": docs,
        "status": "pending_verification",
        "review_note": "",
        "is_official_govt_verified": False,
        "created_at": now,
        "updated_at": now,
    }
    res = db.registration_requests.insert_one(req_doc)
    req_doc["_id"] = res.inserted_id

    push_notification(
        company_id=None,
        title="New Driver registration",
        message=f"{full_name} ({licence_number}) submitted driver documents awaiting Admin approval.",
        level="info",
        category="registration",
        target_roles=["admin"],
        link_path="/registrations",
    )
    log_activity("driver_registration_submitted", "registration", str(req_doc["_id"]), f"Driver registration submitted: {email}")
    return jsonify({
        "message": "Driver application submitted as Pending Verification. Admin will review your documents and assign a warehouse.",
        "registration": _public_reg_view(req_doc),
    }), 201


# ---------- 3. APPLICANT STATUS CHECK & CORRECTION RESUBMISSION ----------
@reg_bp.post("/registrations/status")
def check_registration_status():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    if not validate_email(email) or not password:
        return jsonify({"error": "Email and password are required to check registration status."}), 400
    db = get_db()
    reg = db.registration_requests.find_one({"email": email}, sort=[("created_at", -1)])
    if not reg or not verify_password(reg.get("password_hash", ""), password):
        return jsonify({"error": "No matching application found for those credentials."}), 404
    return jsonify({
        "registration": {
            "id": str(reg["_id"]),
            "applicant_role": reg.get("applicant_role"),
            "full_name": reg.get("full_name"),
            "email": reg.get("email"),
            "status": reg.get("status"),
            "review_note": reg.get("review_note", ""),
            "created_at": serialize_doc(reg.get("created_at")),
            "updated_at": serialize_doc(reg.get("updated_at")),
        }
    })


@reg_bp.put("/registrations/resubmit")
def resubmit_registration():
    data, files = _parse_payload()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    db = get_db()
    reg = db.registration_requests.find_one({"email": email}, sort=[("created_at", -1)])
    if not reg or not verify_password(reg.get("password_hash", ""), password):
        return jsonify({"error": "Invalid applicant credentials."}), 403
    if reg.get("status") != "needs_corrections":
        return jsonify({"error": "Only applications marked 'needs_corrections' can be resubmitted."}), 409

    updates = {"status": "pending_verification", "updated_at": utc_now()}
    if data.get("full_name"):
        updates["full_name"] = str(data["full_name"]).strip()
    if data.get("mobile"):
        updates["mobile"] = str(data["mobile"]).strip()
    if data.get("address"):
        updates["address"] = str(data["address"]).strip()

    if reg.get("applicant_role") == "driver":
        di = dict(reg.get("driver_info") or {})
        for k in ("licence_number", "licence_category", "licence_expiry_date"):
            if data.get(k):
                di[k] = str(data[k]).strip()
        if data.get("experience_years"):
            di["experience_years"] = max(0, safe_int(data.get("experience_years"), 0))
        updates["driver_info"] = di
    else:
        wi = dict(reg.get("warehouse_info") or {})
        for k in ("name", "address", "city", "state", "pincode", "contact_phone"):
            form_k = f"warehouse_{k}" if k != "contact_phone" else "warehouse_contact"
            if data.get(form_k):
                wi[k] = str(data[form_k]).strip()
        if data.get("warehouse_lat") and data.get("warehouse_lng"):
            wi["lat"] = safe_float(data.get("warehouse_lat"))
            wi["lng"] = safe_float(data.get("warehouse_lng"))
        updates["warehouse_info"] = wi

    if files:
        file_map = {k: files[k] for k in files}
        docs, err = _save_private_uploads(file_map, reg.get("applicant_role"), email)
        if err:
            return jsonify({"error": err}), 400
        updates["documents"] = (reg.get("documents") or []) + docs

    db.registration_requests.update_one({"_id": reg["_id"]}, {"$set": updates})
    push_notification(
        company_id=None,
        title="Registration corrected & resubmitted",
        message=f"{updates.get('full_name', reg['full_name'])} resubmitted their {reg['applicant_role']} application.",
        level="info",
        category="registration",
        target_roles=["admin"],
        link_path="/registrations",
    )
    return jsonify({"message": "Application resubmitted for Admin verification."})


# ---------- 4. CENTRAL ADMIN REVIEW & APPROVAL ----------
@reg_bp.get("/admin/registrations")
@require_roles("admin")
def list_registrations():
    db = get_db()
    q: dict = {}
    if request.args.get("role"):
        q["applicant_role"] = request.args.get("role").lower()
    if request.args.get("status"):
        q["status"] = request.args.get("status").lower()
    items = list(db.registration_requests.find(q).sort("created_at", -1).limit(100))
    return jsonify({"registrations": [_public_reg_view(r) for r in items]})


@reg_bp.get("/admin/registrations/<reg_id>")
@require_roles("admin")
def get_registration(reg_id):
    oid = to_object_id(reg_id)
    if not oid:
        return jsonify({"error": "Invalid registration ID."}), 400
    reg = get_db().registration_requests.find_one({"_id": oid})
    if not reg:
        return jsonify({"error": "Registration not found."}), 404
    return jsonify({"registration": _public_reg_view(reg)})


@reg_bp.get("/admin/registrations/<reg_id>/files/<file_id>")
@require_roles("admin")
def download_registration_file(reg_id, file_id):
    oid = to_object_id(reg_id)
    foid = to_object_id(file_id)
    if not oid or not foid:
        return jsonify({"error": "Invalid ID."}), 400
    reg = get_db().registration_requests.find_one({"_id": oid})
    if not reg or not any(d.get("file_id") == file_id for d in (reg.get("documents") or [])):
        return jsonify({"error": "Document not found for this registration."}), 404
    try:
        grid_out = get_gridfs().get(foid)
    except Exception:
        return jsonify({"error": "File not found."}), 404
    mime = grid_out._file.get("contentType", "application/octet-stream") if hasattr(grid_out, "_file") and isinstance(grid_out._file, dict) else "application/octet-stream"
    return send_file(io.BytesIO(grid_out.read()), mimetype=mime, download_name=grid_out.filename or "document")


@reg_bp.post("/admin/registrations/<reg_id>/approve")
@require_roles("admin")
def approve_registration(reg_id):
    oid = to_object_id(reg_id)
    if not oid:
        return jsonify({"error": "Invalid registration ID."}), 400
    db = get_db()
    reg = db.registration_requests.find_one({"_id": oid})
    if not reg:
        return jsonify({"error": "Registration not found."}), 404
    if reg.get("status") == "approved":
        return jsonify({"error": "Application is already approved."}), 409
    if db.users.find_one({"email": reg["email"]}):
        return jsonify({"error": "An active login with this email already exists."}), 409

    data = request.get_json(silent=True) or {}
    note = str(data.get("note", "Approved by central Admin.")).strip()
    now = utc_now()

    if reg["applicant_role"] == "warehouse_manager":
        # Create or link Company (prevent duplicate company names/emails)
        comp_id = str(data.get("company_id") or "").strip()
        if comp_id and to_object_id(comp_id):
            company = db.companies.find_one({"_id": to_object_id(comp_id)})
            if not company:
                return jsonify({"error": "Selected company not found."}), 404
        elif reg.get("request_mode") == "existing_company" and reg.get("existing_company_code"):
            company = db.companies.find_one({"company_code": reg["existing_company_code"]})
            if not company:
                return jsonify({"error": f"Company code '{reg['existing_company_code']}' not found. Select an existing company explicitly."}), 400
        else:
            ci = reg.get("company_info") or {}
            cname = ci.get("company_name") or ""
            company = db.companies.find_one({"name": cname}) or db.companies.find_one({"email": ci.get("company_email")})
            if not company:
                base = sanitize_code("RM", cname)
                code, i = base, 1
                while db.companies.find_one({"company_code": code}):
                    i += 1
                    code = f"{base}{i}"
                c_res = db.companies.insert_one({
                    "company_code": code,
                    "name": cname,
                    "email": ci.get("company_email") or reg["email"],
                    "contact_name": reg["full_name"],
                    "phone": ci.get("company_contact") or reg["mobile"],
                    "address": ci.get("company_address", ""),
                    "city": (reg.get("warehouse_info") or {}).get("city", ""),
                    "registration_number": ci.get("registration_number", ""),
                    "status": "approved",
                    "verification_status": "approved",
                    "allow_restricted_cargo": False,
                    "urgency_surcharge": Config.DEFAULT_URGENCY_SURCHARGE,
                    "is_demo": False,
                    "plan_version": 0,
                    "created_at": now,
                    "updated_at": now,
                })
                company = db.companies.find_one({"_id": c_res.inserted_id})
        company_id = str(company["_id"])

        # Create or link Warehouse (prevent duplicate warehouse names in same company)
        wh_id = str(data.get("warehouse_id") or "").strip()
        if wh_id and to_object_id(wh_id):
            wh = db.warehouses.find_one({"_id": to_object_id(wh_id), "company_id": company_id})
            if not wh:
                return jsonify({"error": "Selected warehouse does not belong to the chosen company."}), 400
        else:
            wi = reg.get("warehouse_info") or {}
            wh_name = wi.get("name") or "Primary Warehouse"
            wh = db.warehouses.find_one({"company_id": company_id, "name": wh_name})
            if not wh:
                w_base = sanitize_code("WH", wh_name)[:6]
                w_code, j = w_base, 1
                while db.warehouses.find_one({"company_id": company_id, "warehouse_code": w_code}):
                    j += 1
                    w_code = f"{w_base}{j}"
                lat = float(wi.get("lat") or 0.0)
                lng = float(wi.get("lng") or 0.0)
                w_res = db.warehouses.insert_one({
                    "company_id": company_id,
                    "warehouse_code": w_code,
                    "name": wh_name,
                    "locality": wi.get("city", ""),
                    "address": wi.get("address", ""),
                    "city": wi.get("city", ""),
                    "state": wi.get("state", ""),
                    "pincode": wi.get("pincode", ""),
                    "lat": lat,
                    "lng": lng,
                    "location": make_geojson_point(lat, lng),
                    "storage_capacity_kg": float(wi.get("storage_capacity_kg") or 5000.0),
                    "contact_phone": wi.get("contact_phone") or reg["mobile"],
                    "status": "active",
                    "color": "#203B32",
                    "created_at": now,
                    "updated_at": now,
                })
                wh = db.warehouses.find_one({"_id": w_res.inserted_id})
        wh_id = str(wh["_id"])

        u_res = db.users.insert_one({
            "name": reg["full_name"],
            "email": reg["email"],
            "phone": reg["mobile"],
            "address": reg.get("address", ""),
            "password_hash": reg["password_hash"],
            "role": "warehouse_manager",
            "company_id": company_id,
            "assigned_warehouses": [wh_id],
            "token_version": 1,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        })
        db.registration_requests.update_one(
            {"_id": oid},
            {"$set": {
                "status": "approved",
                "review_note": note,
                "approved_company_id": company_id,
                "approved_warehouse_id": wh_id,
                "created_user_id": str(u_res.inserted_id),
                "reviewed_by": g.current_user.get("name", "Admin"),
                "reviewed_at": now,
                "updated_at": now,
            }},
        )
        push_notification(
            company_id=company_id,
            title="Warehouse Manager account approved",
            message=f"{reg['full_name']} approved and assigned to {wh.get('name')}.",
            level="success",
            category="registration",
            target_roles=["admin", "warehouse_manager"],
            target_warehouse_id=wh_id,
            target_user_id=str(u_res.inserted_id),
            link_path="/dashboard",
        )
        log_activity("wm_registration_approved", "registration", reg_id, f"Approved WM {reg['email']} -> {company['name']} / {wh['name']}", company_id)
        return jsonify({
            "message": "Warehouse Manager approved and workspace activated.",
            "company_id": company_id,
            "warehouse_id": wh_id,
            "user_id": str(u_res.inserted_id),
        })

    # Driver approval — Admin MUST specify company_id and warehouse_id
    company_id = str(data.get("company_id") or "").strip()
    wh_id = str(data.get("warehouse_id") or "").strip()
    if not company_id or not to_object_id(company_id) or not wh_id or not to_object_id(wh_id):
        return jsonify({"error": "Select both target company and warehouse before approving a Driver."}), 400
    company = db.companies.find_one({"_id": to_object_id(company_id)})
    wh = db.warehouses.find_one({"_id": to_object_id(wh_id), "company_id": company_id})
    if not company or not wh:
        return jsonify({"error": "Invalid company or warehouse assignment."}), 400

    di = reg.get("driver_info") or {}
    today_ist = datetime.now(IST).strftime("%Y-%m-%d")
    if di.get("licence_expiry_date") and str(di["licence_expiry_date"])[:10] < today_ist:
        return jsonify({"error": "Cannot approve driver with an expired driving licence."}), 400

    count = db.drivers.count_documents({"company_id": company_id}) + 1
    d_code = f"D{count}"
    while db.drivers.find_one({"company_id": company_id, "driver_code": d_code}):
        count += 1
        d_code = f"D{count}"
    emp_id = f"EMP-{100 + count}"
    while db.drivers.find_one({"company_id": company_id, "employee_id": emp_id}):
        count += 1
        emp_id = f"EMP-{100 + count}"

    drv_res = db.drivers.insert_one({
        "company_id": company_id,
        "driver_code": d_code,
        "employee_id": emp_id,
        "name": reg["full_name"],
        "phone": reg["mobile"],
        "email": reg["email"],
        "address": reg.get("address", ""),
        "licence_number": di.get("licence_number", ""),
        "licence_category": di.get("licence_category", ""),
        "licence_expiry_date": di.get("licence_expiry_date", ""),
        "vehicle_categories": ["van", "mini_truck", "heavy_truck", "refrigerated"],
        "experience_years": di.get("experience_years", 0),
        "verification_status": "verified",
        "verification_note": note or "Manually reviewed by Admin (not government API verified).",
        "is_official_govt_verified": False,
        "verified_by": g.current_user.get("name", "Admin"),
        "verified_at": now,
        "verification_documents": reg.get("documents") or [],
        "warehouse_id": wh_id,
        "vehicle_id": None,
        "availability": "available",
        "completed_deliveries": 0,
        "failed_deliveries": 0,
        "created_at": now,
        "updated_at": now,
    })
    drv_id = str(drv_res.inserted_id)

    u_res = db.users.insert_one({
        "name": reg["full_name"],
        "email": reg["email"],
        "phone": reg["mobile"],
        "address": reg.get("address", ""),
        "password_hash": reg["password_hash"],
        "role": "driver",
        "company_id": company_id,
        "driver_id": drv_id,
        "assigned_warehouses": [],
        "token_version": 1,
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    })
    db.registration_requests.update_one(
        {"_id": oid},
        {"$set": {
            "status": "approved",
            "review_note": note,
            "approved_company_id": company_id,
            "approved_warehouse_id": wh_id,
            "created_driver_id": drv_id,
            "created_user_id": str(u_res.inserted_id),
            "reviewed_by": g.current_user.get("name", "Admin"),
            "reviewed_at": now,
            "updated_at": now,
        }},
    )
    push_notification(
        company_id=company_id,
        title="New approved Driver assigned",
        message=f"{reg['full_name']} ({d_code}) was approved by Admin and assigned to {wh.get('name')}.",
        level="success",
        category="registration",
        target_roles=["admin", "warehouse_manager", "driver"],
        target_warehouse_id=wh_id,
        target_user_id=str(u_res.inserted_id),
        link_path="/drivers",
    )
    log_activity("driver_registration_approved", "registration", reg_id, f"Approved Driver {reg['email']} -> {company['name']} / {wh['name']}", company_id)
    return jsonify({
        "message": "Driver approved and assigned to warehouse.",
        "company_id": company_id,
        "warehouse_id": wh_id,
        "driver_id": drv_id,
        "user_id": str(u_res.inserted_id),
    })


@reg_bp.post("/admin/registrations/<reg_id>/reject")
@require_roles("admin")
def reject_registration(reg_id):
    oid = to_object_id(reg_id)
    if not oid:
        return jsonify({"error": "Invalid registration ID."}), 400
    data = request.get_json(silent=True) or {}
    reason = str(data.get("reason") or data.get("note") or "").strip()
    if not reason:
        return jsonify({"error": "A rejection reason is mandatory."}), 400
    db = get_db()
    reg = db.registration_requests.find_one({"_id": oid})
    if not reg:
        return jsonify({"error": "Registration not found."}), 404
    db.registration_requests.update_one(
        {"_id": oid},
        {"$set": {
            "status": "rejected",
            "review_note": reason,
            "reviewed_by": g.current_user.get("name", "Admin"),
            "reviewed_at": utc_now(),
            "updated_at": utc_now(),
        }},
    )
    log_activity("registration_rejected", "registration", reg_id, f"Rejected {reg['email']}: {reason}")
    return jsonify({"message": "Registration rejected.", "status": "rejected"})


@reg_bp.post("/admin/registrations/<reg_id>/request-corrections")
@require_roles("admin")
def request_corrections(reg_id):
    oid = to_object_id(reg_id)
    if not oid:
        return jsonify({"error": "Invalid registration ID."}), 400
    data = request.get_json(silent=True) or {}
    note = str(data.get("note") or data.get("reason") or "").strip()
    if not note:
        return jsonify({"error": "Correction instructions are required."}), 400
    db = get_db()
    reg = db.registration_requests.find_one({"_id": oid})
    if not reg:
        return jsonify({"error": "Registration not found."}), 404
    db.registration_requests.update_one(
        {"_id": oid},
        {"$set": {
            "status": "needs_corrections",
            "review_note": note,
            "reviewed_by": g.current_user.get("name", "Admin"),
            "reviewed_at": utc_now(),
            "updated_at": utc_now(),
        }},
    )
    log_activity("registration_needs_corrections", "registration", reg_id, f"Corrections requested for {reg['email']}: {note}")
    return jsonify({"message": "Correction request saved.", "status": "needs_corrections"})
