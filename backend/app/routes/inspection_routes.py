import io
import json
from flask import Blueprint, request, jsonify, g, send_file
from PIL import Image
from app.extensions import get_db, get_gridfs
from app.config import Config
from app.middleware.auth import require_roles, log_activity, push_notification, get_allowed_warehouse_ids
from app.routes.vehicle_routes import get_driver_assigned_vehicle_ids
from app.utils.helpers import serialize_doc, to_object_id, utc_now, safe_float

inspection_bp = Blueprint("inspections", __name__, url_prefix="/api/inspections")

INSPECTION_CHECKLIST_ITEMS = [
    {"key": "tyres", "label": "Tyres", "safety_critical": True},
    {"key": "brakes", "label": "Brakes", "safety_critical": True},
    {"key": "headlights", "label": "Headlights", "safety_critical": True},
    {"key": "indicators", "label": "Indicators", "safety_critical": True},
    {"key": "brake_lights", "label": "Brake lights", "safety_critical": True},
    {"key": "mirrors", "label": "Mirrors", "safety_critical": False},
    {"key": "horn", "label": "Horn", "safety_critical": False},
    {"key": "windscreen", "label": "Windscreen", "safety_critical": False},
    {"key": "wipers", "label": "Wipers", "safety_critical": False},
    {"key": "engine_warning_indicators", "label": "Engine warning indicators", "safety_critical": True},
    {"key": "fuel_level", "label": "Fuel level", "safety_critical": False},
    {"key": "oil_leakage", "label": "Oil leakage", "safety_critical": True},
    {"key": "external_body_damage", "label": "External body damage", "safety_critical": False},
    {"key": "cargo_compartment", "label": "Cargo compartment", "safety_critical": False},
    {"key": "emergency_equipment", "label": "Emergency equipment", "safety_critical": False},
]
SAFETY_CRITICAL_KEYS = {it["key"] for it in INSPECTION_CHECKLIST_ITEMS if it["safety_critical"]}
CHECKLIST_LABEL_MAP = {it["key"]: it["label"] for it in INSPECTION_CHECKLIST_ITEMS}
VALID_CHECKLIST_CHOICES = {"good", "needs_attention", "damaged", "not_applicable"}

PHOTO_SLOTS = [
    {"key": "front_view", "label": "Front view"},
    {"key": "rear_view", "label": "Rear view"},
    {"key": "left_side", "label": "Left side"},
    {"key": "right_side", "label": "Right side"},
    {"key": "dashboard_odometer", "label": "Dashboard & Odometer"},
    {"key": "tyres", "label": "Tyres"},
    {"key": "cargo_compartment", "label": "Cargo compartment"},
    {"key": "damage", "label": "Damage photo"},
    {"key": "additional", "label": "Additional photo"},
]


def _normalize_stage(raw: str) -> str | None:
    s = str(raw or "pre_delivery").strip().lower()
    if s in ("pre_delivery", "pre_trip", "pretrip"):
        return "pre_delivery"
    if s in ("post_delivery", "post_trip", "posttrip"):
        return "post_delivery"
    return None


def _parse_checklist(raw_val) -> tuple[list[dict], list[str], bool]:
    """
    Validate and normalize the 15-item Vehicle Condition Checklist.
    Returns (normalized_items, safety_critical_issues, has_damage_in_checklist).
    """
    if not raw_val:
        return [], [], False
    parsed = raw_val
    if isinstance(raw_val, str):
        try:
            parsed = json.loads(raw_val)
        except Exception:
            raise ValueError("Invalid checklist JSON format.")

    items_by_key: dict[str, dict] = {}
    if isinstance(parsed, dict):
        for k, v in parsed.items():
            if isinstance(v, dict):
                items_by_key[str(k)] = v
            else:
                items_by_key[str(k)] = {"status": str(v), "comment": ""}
    elif isinstance(parsed, list):
        for entry in parsed:
            if isinstance(entry, dict) and entry.get("key"):
                items_by_key[str(entry["key"])] = entry
    else:
        raise ValueError("Checklist must be an object or array.")

    normalized: list[dict] = []
    safety_issues: list[str] = []
    has_damage = False
    for meta in INSPECTION_CHECKLIST_ITEMS:
        k = meta["key"]
        entry = items_by_key.get(k)
        if not entry:
            continue
        status = str(entry.get("status", "good")).strip().lower()
        if status not in VALID_CHECKLIST_CHOICES:
            raise ValueError(f"Invalid checklist status '{status}' for {meta['label']}.")
        comment = str(entry.get("comment") or "").strip()
        if status == "damaged":
            has_damage = True
            if meta["safety_critical"]:
                safety_issues.append(f"{meta['label']}: damaged" + (f" ({comment})" if comment else ""))
        normalized.append({
            "key": k,
            "label": meta["label"],
            "safety_critical": meta["safety_critical"],
            "status": status,
            "comment": comment,
        })
    return normalized, safety_issues, has_damage


def _validate_and_compress_image(file_storage) -> tuple[bytes, str, int]:
    filename = file_storage.filename or ""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in Config.ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError(f"Unsupported file type (.{ext or 'unknown'}). Allowed: JPG, JPEG, PNG, WEBP.")
    raw = file_storage.read()
    if not raw:
        raise ValueError("Uploaded image file is empty.")
    if len(raw) > Config.MAX_UPLOAD_SIZE_BYTES:
        raise ValueError(f"Image exceeds maximum size of {Config.MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)} MB.")
    # Reject spoofed files using magic bytes + Pillow decode verification
    valid_magic = (
        raw.startswith(b"\xff\xd8\xff")
        or raw.startswith(b"\x89PNG\r\n\x1a\n")
        or (len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP")
    )
    if not valid_magic:
        raise ValueError("File content does not match a valid JPG, PNG, or WebP image.")
    try:
        with Image.open(io.BytesIO(raw)) as verify_img:
            verify_img.verify()
        img = Image.open(io.BytesIO(raw))
        img = img.convert("RGB")
        img.thumbnail((1280, 1280))
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=78, optimize=True)
        compressed = out.getvalue()
        return compressed, "image/jpeg", len(compressed)
    except Exception as exc:
        raise ValueError(f"Invalid image file content: {exc}")


def _authorize_driver_for_vehicle(db, cid: str, my_did: str, vehicle: dict | None, trip_id: str | None = None) -> tuple[bool, str]:
    if not my_did:
        return False, "No driver profile is linked to this login."
    if not vehicle:
        return False, "Vehicle not found."
    v_ids, v_codes, _ = get_driver_assigned_vehicle_ids(db, cid, my_did)
    vid = str(vehicle["_id"])
    vcode = str(vehicle.get("vehicle_code") or "")
    if trip_id and to_object_id(trip_id):
        trip = db.trips.find_one({"_id": to_object_id(trip_id), "company_id": cid})
        if trip and str(trip.get("driver_id") or "") != my_did:
            return False, "You can only inspect vehicles for your own assigned trips."
    if vid in v_ids or vcode in v_codes or str(vehicle.get("driver_id") or "") == my_did:
        return True, ""
    return False, "Drivers can only submit inspections for vehicles assigned to them or their trips."


def _save_uploaded_photos(fs, files, photo_labels, stage, vehicle_id, cid, warehouse_id, driver_id, route_id, trip_id, user_id) -> list[dict]:
    photos_meta = []
    for idx, f in enumerate(files):
        if not f or not f.filename:
            continue
        compressed, mime, size = _validate_and_compress_image(f)
        label = (photo_labels[idx] if idx < len(photo_labels) else f"photo_{idx+1}").strip() or f"photo_{idx+1}"
        file_id = fs.put(
            compressed,
            filename=f"{stage}_{vehicle_id}_{label}_{idx}.jpg",
            content_type=mime,
            metadata={
                "company_id": cid,
                "warehouse_id": warehouse_id,
                "vehicle_id": vehicle_id,
                "driver_id": str(driver_id) if driver_id else None,
                "route_id": route_id,
                "trip_id": trip_id,
                "label": label,
                "uploaded_by": user_id,
            },
        )
        photos_meta.append({
            "file_id": str(file_id),
            "label": label,
            "original_filename": f.filename,
            "content_type": mime,
            "size_bytes": size,
            "url": f"/api/inspections/files/{file_id}",
        })
    return photos_meta


@inspection_bp.get("")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def list_inspections():
    db = get_db()
    cid = g.current_company_id
    q: dict = {"company_id": cid}
    if g.current_role == "driver":
        my_did = str(g.current_user.get("driver_id") or "")
        my_trip_ids = [str(t["_id"]) for t in db.trips.find({"company_id": cid, "driver_id": my_did}, {"_id": 1})] if my_did else []
        clauses = [{"inspector_id": g.current_user_id}]
        if my_did:
            clauses.append({"driver_id": my_did})
        if my_trip_ids:
            clauses.append({"trip_id": {"$in": my_trip_ids}})
        q["$or"] = clauses
    elif g.current_role == "warehouse_manager":
        allowed_wh = get_allowed_warehouse_ids()
        if allowed_wh is not None:
            allowed_vehs = list(db.vehicles.find({"company_id": cid, "warehouse_id": {"$in": list(allowed_wh)}}, {"vehicle_code": 1, "_id": 1}))
            allowed_vids = {str(v["_id"]) for v in allowed_vehs} | {v.get("vehicle_code", "") for v in allowed_vehs}
            q["vehicle_id"] = {"$in": list(allowed_vids)}

    if request.args.get("vehicle_id"):
        q["vehicle_id"] = request.args.get("vehicle_id")
    if request.args.get("route_id"):
        q["route_id"] = request.args.get("route_id")
    if request.args.get("trip_id"):
        q["trip_id"] = request.args.get("trip_id")
    if request.args.get("stage"):
        norm = _normalize_stage(request.args.get("stage"))
        if norm:
            q["stage"] = norm
    if request.args.get("status"):
        q["verification_status"] = request.args.get("status").lower()
    items = list(db.vehicle_inspections.find(q).sort("created_at", -1).limit(100))
    return jsonify({
        "inspections": serialize_doc(items),
        "checklist_schema": INSPECTION_CHECKLIST_ITEMS,
        "photo_slots_schema": PHOTO_SLOTS,
        "roadworthiness_disclaimer": "Photographs alone do not certify mechanical roadworthiness. Physical inspection checklist by Warehouse Manager and final Admin review are required.",
    })


@inspection_bp.post("")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def create_inspection():
    """Stage 1: Driver saves draft or submits vehicle inspection details + photos (or Admin/WM submits inspection)."""
    db = get_db()
    fs = get_gridfs()
    cid = g.current_company_id

    if request.content_type and "multipart/form-data" in request.content_type:
        form = request.form
        vehicle_id = str(form.get("vehicle_id", "")).strip()
        route_id = str(form.get("route_id", "")).strip() or None
        trip_id = str(form.get("trip_id", "")).strip() or None
        odometer_raw = form.get("odometer_km")
        fuel_level = str(form.get("fuel_level", "")).strip()
        stage_raw = form.get("inspection_type") or form.get("stage") or "pre_delivery"
        condition = str(form.get("condition", "good")).strip().lower()
        existing_damage = str(form.get("existing_damage", "")).strip()
        new_damage = str(form.get("new_damage", "")).strip()
        damage_report = str(form.get("damage_report", "")).strip() or new_damage
        mechanical_observations = str(form.get("mechanical_observations", "")).strip()
        remarks = str(form.get("remarks", "")).strip()
        notes = str(form.get("notes", "")).strip() or remarks
        checklist_raw = form.get("checklist")
        action = str(form.get("action", "submit")).strip().lower()
        photo_labels = form.getlist("photo_labels")
        files = request.files.getlist("photos")
    else:
        data = request.get_json(silent=True) or {}
        vehicle_id = str(data.get("vehicle_id", "")).strip()
        route_id = str(data.get("route_id", "")).strip() or None
        trip_id = str(data.get("trip_id", "")).strip() or None
        odometer_raw = data.get("odometer_km")
        fuel_level = str(data.get("fuel_level", "")).strip()
        stage_raw = data.get("inspection_type") or data.get("stage") or "pre_delivery"
        condition = str(data.get("condition", "good")).strip().lower()
        existing_damage = str(data.get("existing_damage", "")).strip()
        new_damage = str(data.get("new_damage", "")).strip()
        damage_report = str(data.get("damage_report", "")).strip() or new_damage
        mechanical_observations = str(data.get("mechanical_observations", "")).strip()
        remarks = str(data.get("remarks", "")).strip()
        notes = str(data.get("notes", "")).strip() or remarks
        checklist_raw = data.get("checklist")
        action = str(data.get("action", "submit")).strip().lower()
        photo_labels = []
        files = []

    stage = _normalize_stage(stage_raw)
    if not stage:
        return jsonify({"error": "Stage must be 'pre_delivery'/'pre_trip' or 'post_delivery'/'post_trip'."}), 400
    if action not in ("draft", "submit"):
        return jsonify({"error": "Action must be 'draft' or 'submit'."}), 400
    if not vehicle_id:
        return jsonify({"error": "vehicle_id is required."}), 400

    odometer_km = None
    if odometer_raw not in (None, ""):
        odometer_km = safe_float(odometer_raw)
        if odometer_km is None or odometer_km < 0:
            return jsonify({"error": "Odometer reading must be a non-negative number."}), 400

    try:
        checklist_items, safety_issues, has_damage_in_checklist = _parse_checklist(checklist_raw)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    v_oid = to_object_id(vehicle_id)
    vehicle = db.vehicles.find_one({"_id": v_oid, "company_id": cid}) if v_oid else db.vehicles.find_one({"vehicle_code": vehicle_id, "company_id": cid})
    if not vehicle:
        return jsonify({"error": "Vehicle not found."}), 404

    if g.current_role == "driver":
        my_did = str(g.current_user.get("driver_id") or "")
        ok, err_msg = _authorize_driver_for_vehicle(db, cid, my_did, vehicle, trip_id=trip_id)
        if not ok:
            return jsonify({"error": err_msg}), 403
    elif g.current_role == "warehouse_manager":
        allowed_wh = get_allowed_warehouse_ids()
        if allowed_wh is not None and str(vehicle.get("warehouse_id", "")) not in allowed_wh:
            return jsonify({"error": "You do not have access to this vehicle's warehouse."}), 403

    driver_id = g.current_user.get("driver_id") or vehicle.get("driver_id")
    trip_doc = None
    if trip_id and to_object_id(trip_id):
        trip_doc = db.trips.find_one({"_id": to_object_id(trip_id), "company_id": cid})
        if trip_doc and not route_id and trip_doc.get("route_id"):
            route_id = str(trip_doc["route_id"])
    driver_doc = db.drivers.find_one({"_id": to_object_id(driver_id), "company_id": cid}) if driver_id and to_object_id(driver_id) else None
    warehouse_id = str(vehicle.get("warehouse_id", "")) if vehicle else None
    wh_doc = db.warehouses.find_one({"_id": to_object_id(warehouse_id), "company_id": cid}) if warehouse_id and to_object_id(warehouse_id) else None

    has_damage_reported = bool(has_damage_in_checklist or condition == "damaged" or new_damage or damage_report)
    incoming_labels = {str(l).strip().lower() for i, l in enumerate(photo_labels) if i < len(files) and files[i] and files[i].filename}
    if action == "submit" and has_damage_reported and "damage" not in incoming_labels:
        return jsonify({"error": "A damage photograph is required when damage is reported."}), 400

    try:
        photos_meta = _save_uploaded_photos(
            fs, files, photo_labels, stage, vehicle_id, cid, warehouse_id,
            driver_id, route_id, trip_id, g.current_user_id,
        )
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    # Enforce 3-stage workflow (or save draft without notifying/blocking)
    if action == "draft":
        wf_stage = "draft"
        ver_status = "draft"
    elif g.current_role == "driver":
        wf_stage = "awaiting_wm_check"
        ver_status = "pending"
    elif g.current_role == "warehouse_manager":
        wf_stage = "awaiting_admin_approval"
        ver_status = "pending"
    else:
        if safety_issues:
            wf_stage = "awaiting_admin_approval"
            ver_status = "pending"
        else:
            wf_stage = "admin_reviewed"
            ver_status = "approved"

    now = utc_now()
    doc = {
        "company_id": cid,
        "vehicle_id": vehicle.get("vehicle_code") or str(vehicle["_id"]),
        "vehicle_doc_id": str(vehicle["_id"]),
        "vehicle_code": vehicle.get("vehicle_code", vehicle_id),
        "vehicle_registration": vehicle.get("registration_number", ""),
        "vehicle_type": vehicle.get("vehicle_type", ""),
        "vehicle_model": vehicle.get("vehicle_name", ""),
        "vehicle_capacity_kg": vehicle.get("max_weight_kg", 0),
        "warehouse_id": warehouse_id,
        "warehouse_name": wh_doc.get("name", "") if wh_doc else "",
        "route_id": route_id,
        "trip_id": trip_id,
        "trip_code": trip_doc.get("trip_code", "") if trip_doc else "",
        "odometer_km": odometer_km,
        "fuel_level": fuel_level,
        "driver_id": str(driver_id) if driver_id else None,
        "driver_name": driver_doc.get("name", g.current_user.get("name", "")) if driver_doc else g.current_user.get("name", ""),
        "inspector_id": g.current_user_id,
        "inspector_name": g.current_user.get("name", ""),
        "stage": stage,
        "inspection_type": "pre_trip" if stage == "pre_delivery" else "post_trip",
        "workflow_stage": wf_stage,
        "condition": condition,
        "notes": notes,
        "remarks": remarks,
        "existing_damage": existing_damage,
        "new_damage": new_damage,
        "damage_report": damage_report,
        "mechanical_observations": mechanical_observations,
        "checklist": checklist_items,
        "safety_critical_issues": safety_issues,
        "safety_hold": bool(safety_issues),
        "photos": photos_meta,
        "wm_checklist": None,
        "previous_reviews": [],
        "verified": ver_status == "approved",
        "verification_status": ver_status,
        "created_at": now,
        "updated_at": now,
    }
    res = db.vehicle_inspections.insert_one(doc)
    doc["_id"] = res.inserted_id

    if action == "submit":
        if stage == "pre_delivery":
            db.vehicles.update_one({"_id": vehicle["_id"], "company_id": cid}, {"$set": {"inspection_status": ver_status, "updated_at": now}})
        level = "warning" if safety_issues else "info"
        safety_suffix = f" SAFETY HOLD: {len(safety_issues)} safety-critical issue(s) flagged." if safety_issues else ""
        push_notification(
            cid,
            f"{'Pre-Trip' if stage == 'pre_delivery' else 'Post-Trip'} inspection submitted: {doc['vehicle_code']}",
            f"{g.current_user.get('name', 'User')} submitted {len(photos_meta)} photo(s) ({wf_stage.replace('_', ' ')}).{safety_suffix}",
            level=level,
            category="inspection",
            target_roles=["admin", "warehouse_manager"],
            target_warehouse_id=warehouse_id,
            link_path="/inspections",
        )
        log_activity("inspection_submitted", "inspection", str(doc["_id"]), f"{stage} inspection ({len(photos_meta)} photos) -> {wf_stage}{safety_suffix}")
    else:
        log_activity("inspection_draft_saved", "inspection", str(doc["_id"]), f"{stage} draft saved ({len(photos_meta)} photos)")

    return jsonify({"inspection": serialize_doc(doc)}), 201


@inspection_bp.put("/<inspection_id>")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def update_or_resubmit_inspection(inspection_id):
    """Update a Draft inspection or resubmit a Rejected / Needs-Corrections inspection."""
    oid = to_object_id(inspection_id)
    if not oid:
        return jsonify({"error": "Invalid inspection ID."}), 400
    db = get_db()
    fs = get_gridfs()
    cid = g.current_company_id
    existing = db.vehicle_inspections.find_one({"_id": oid, "company_id": cid})
    if not existing:
        return jsonify({"error": "Inspection not found."}), 404

    if g.current_role == "driver":
        my_did = str(g.current_user.get("driver_id") or "")
        if str(existing.get("inspector_id")) != g.current_user_id and str(existing.get("driver_id") or "") != my_did:
            return jsonify({"error": "You can only edit your own inspections."}), 403
    elif g.current_role == "warehouse_manager":
        allowed_wh = get_allowed_warehouse_ids()
        if allowed_wh is not None and existing.get("warehouse_id") and str(existing.get("warehouse_id")) not in allowed_wh:
            return jsonify({"error": "Inspection belongs to an unassigned warehouse."}), 403

    cur_status = existing.get("verification_status") or existing.get("workflow_stage")
    if g.current_role == "driver" and cur_status not in ("draft", "rejected", "needs_corrections"):
        return jsonify({"error": f"Cannot edit an inspection in status '{cur_status}'."}), 409

    if request.content_type and "multipart/form-data" in request.content_type:
        form = request.form
        odometer_raw = form.get("odometer_km")
        fuel_level = form.get("fuel_level")
        stage_raw = form.get("inspection_type") or form.get("stage")
        condition = form.get("condition")
        existing_damage = form.get("existing_damage")
        new_damage = form.get("new_damage")
        damage_report = form.get("damage_report")
        mechanical_observations = form.get("mechanical_observations")
        remarks = form.get("remarks")
        notes = form.get("notes")
        checklist_raw = form.get("checklist")
        action = str(form.get("action", "submit")).strip().lower()
        remove_ids = set(form.getlist("remove_file_ids"))
        raw_rem_json = form.get("remove_file_ids_json")
        if raw_rem_json:
            try:
                remove_ids.update(str(x) for x in json.loads(raw_rem_json))
            except Exception:
                pass
        photo_labels = form.getlist("photo_labels")
        files = request.files.getlist("photos")
    else:
        data = request.get_json(silent=True) or {}
        odometer_raw = data.get("odometer_km")
        fuel_level = data.get("fuel_level")
        stage_raw = data.get("inspection_type") or data.get("stage")
        condition = data.get("condition")
        existing_damage = data.get("existing_damage")
        new_damage = data.get("new_damage")
        damage_report = data.get("damage_report")
        mechanical_observations = data.get("mechanical_observations")
        remarks = data.get("remarks")
        notes = data.get("notes")
        checklist_raw = data.get("checklist")
        action = str(data.get("action", "submit")).strip().lower()
        remove_ids = {str(x) for x in (data.get("remove_file_ids") or [])}
        photo_labels = []
        files = []

    if action not in ("draft", "submit"):
        return jsonify({"error": "Action must be 'draft' or 'submit'."}), 400

    updates: dict = {"updated_at": utc_now()}
    if stage_raw is not None:
        st = _normalize_stage(stage_raw)
        if not st:
            return jsonify({"error": "Invalid inspection stage."}), 400
        updates["stage"] = st
        updates["inspection_type"] = "pre_trip" if st == "pre_delivery" else "post_trip"
    if odometer_raw not in (None, ""):
        ov = safe_float(odometer_raw)
        if ov is None or ov < 0:
            return jsonify({"error": "Odometer reading must be a non-negative number."}), 400
        updates["odometer_km"] = ov
    if fuel_level is not None:
        updates["fuel_level"] = str(fuel_level).strip()
    if condition is not None:
        updates["condition"] = str(condition).strip().lower()
    if existing_damage is not None:
        updates["existing_damage"] = str(existing_damage).strip()
    if new_damage is not None:
        updates["new_damage"] = str(new_damage).strip()
    if damage_report is not None:
        updates["damage_report"] = str(damage_report).strip()
    if mechanical_observations is not None:
        updates["mechanical_observations"] = str(mechanical_observations).strip()
    if remarks is not None:
        updates["remarks"] = str(remarks).strip()
    if notes is not None:
        updates["notes"] = str(notes).strip()

    checklist_items = existing.get("checklist") or []
    safety_issues = existing.get("safety_critical_issues") or []
    has_damage_in_checklist = any(it.get("status") == "damaged" for it in checklist_items)
    if checklist_raw is not None and checklist_raw != "":
        try:
            checklist_items, safety_issues, has_damage_in_checklist = _parse_checklist(checklist_raw)
        except ValueError as err:
            return jsonify({"error": str(err)}), 400
        updates["checklist"] = checklist_items
        updates["safety_critical_issues"] = safety_issues
        updates["safety_hold"] = bool(safety_issues)

    retained_photos = [p for p in (existing.get("photos") or []) if str(p.get("file_id")) not in remove_ids]
    try:
        new_photos = _save_uploaded_photos(
            fs, files, photo_labels, updates.get("stage", existing.get("stage", "pre_delivery")),
            existing.get("vehicle_code", existing.get("vehicle_id", "")),
            cid, existing.get("warehouse_id"), existing.get("driver_id"),
            existing.get("route_id"), existing.get("trip_id"), g.current_user_id,
        )
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    # Replace same-slot photos if new photo uploaded for that named slot
    new_slots = {p.get("label") for p in new_photos if p.get("label") and p.get("label") != "additional"}
    combined_photos = [p for p in retained_photos if p.get("label") not in new_slots] + new_photos
    updates["photos"] = combined_photos

    eff_cond = updates.get("condition", existing.get("condition", "good"))
    eff_new_dmg = updates.get("new_damage", existing.get("new_damage", ""))
    eff_dmg_rep = updates.get("damage_report", existing.get("damage_report", ""))
    has_damage_reported = bool(has_damage_in_checklist or eff_cond == "damaged" or eff_new_dmg or eff_dmg_rep)
    if action == "submit" and has_damage_reported and not any(str(p.get("label") or "").lower() == "damage" for p in combined_photos):
        return jsonify({"error": "A damage photograph is required when damage is reported."}), 400

    prev_reviews = list(existing.get("previous_reviews") or [])
    if action == "submit" and cur_status in ("rejected", "needs_corrections"):
        prev_reviews.append({
            "status": cur_status,
            "note": existing.get("verification_note", ""),
            "reviewed_by": existing.get("verified_by", ""),
            "reviewed_at": existing.get("verified_at").isoformat() if hasattr(existing.get("verified_at"), "isoformat") else existing.get("verified_at"),
        })
        updates["previous_reviews"] = prev_reviews
        updates["verification_note"] = ""

    if action == "draft":
        updates["workflow_stage"] = "draft"
        updates["verification_status"] = "draft"
        updates["verified"] = False
    elif g.current_role == "driver":
        updates["workflow_stage"] = "awaiting_wm_check"
        updates["verification_status"] = "pending"
        updates["verified"] = False
    elif g.current_role == "warehouse_manager":
        updates["workflow_stage"] = "awaiting_admin_approval"
        updates["verification_status"] = "pending"
        updates["verified"] = False

    db.vehicle_inspections.update_one({"_id": oid, "company_id": cid}, {"$set": updates})
    updated = db.vehicle_inspections.find_one({"_id": oid})

    if action == "submit":
        stage = updates.get("stage", existing.get("stage", "pre_delivery"))
        if stage == "pre_delivery":
            v_ref = existing.get("vehicle_doc_id") or existing.get("vehicle_id")
            v_oid = to_object_id(v_ref)
            if v_oid:
                db.vehicles.update_one({"_id": v_oid, "company_id": cid}, {"$set": {"inspection_status": "pending", "updated_at": utc_now()}})
        push_notification(
            cid,
            f"Inspection {'resubmitted' if cur_status in ('rejected', 'needs_corrections') else 'submitted'}: {existing.get('vehicle_code', '')}",
            f"{g.current_user.get('name', 'Driver')} submitted updated inspection ({len(combined_photos)} photo(s)).",
            level="warning" if safety_issues else "info",
            category="inspection",
            target_roles=["admin", "warehouse_manager"],
            target_warehouse_id=existing.get("warehouse_id"),
            link_path="/inspections",
        )
        log_activity("inspection_resubmitted", "inspection", inspection_id, f"Updated inspection -> {updates.get('workflow_stage')}")
    return jsonify({"inspection": serialize_doc(updated), "message": "Draft saved." if action == "draft" else "Inspection submitted for review."})


@inspection_bp.patch("/<inspection_id>/wm-check")
@require_roles("warehouse_manager", "admin", require_company=True)
def submit_wm_physical_check(inspection_id):
    """Stage 2: Warehouse Manager completes physical checklist and submits to Admin for approval."""
    oid = to_object_id(inspection_id)
    if not oid:
        return jsonify({"error": "Invalid inspection ID."}), 400
    db = get_db()
    existing = db.vehicle_inspections.find_one({"_id": oid, "company_id": g.current_company_id})
    if not existing:
        return jsonify({"error": "Inspection not found."}), 404
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and existing.get("warehouse_id") and str(existing.get("warehouse_id")) not in allowed_wh:
        return jsonify({"error": "Inspection belongs to a warehouse outside your assignment."}), 403

    data = request.get_json(silent=True) or {}
    rec = str(data.get("recommendation") or ("approve" if data.get("passed", False) else "reject")).strip().lower()
    if rec not in ("approve", "reject", "needs_corrections"):
        rec = "approve" if data.get("passed", False) else "reject"
    checklist = {
        "brakes_ok": bool(data.get("brakes_ok", False)),
        "tyres_ok": bool(data.get("tyres_ok", False)),
        "lights_ok": bool(data.get("lights_ok", False)),
        "cargo_securing_ok": bool(data.get("cargo_securing_ok", False)),
        "cleanliness_ok": bool(data.get("cleanliness_ok", False)),
        "mechanical_notes": str(data.get("mechanical_notes") or data.get("observations") or "").strip(),
        "observations": str(data.get("observations") or data.get("mechanical_notes") or "").strip(),
        "recommendation": rec,
        "passed": bool(data.get("passed", rec == "approve")),
        "checked_by": g.current_user.get("name", ""),
        "checked_by_id": g.current_user_id,
        "checked_at": utc_now().isoformat(),
    }
    db.vehicle_inspections.update_one(
        {"_id": oid, "company_id": g.current_company_id},
        {"$set": {"wm_checklist": checklist, "workflow_stage": "awaiting_admin_approval", "updated_at": utc_now()}},
    )
    push_notification(
        g.current_company_id,
        f"Physical inspection ready for Admin: {existing.get('vehicle_code', '')}",
        f"{g.current_user.get('name', 'Warehouse Manager')} recommended '{rec.replace('_', ' ')}' (passed={checklist['passed']}).",
        level="info" if rec == "approve" else "warning",
        category="inspection",
        target_roles=["admin"],
        link_path="/inspections",
    )
    log_activity("inspection_wm_checked", "inspection", inspection_id, f"Physical checklist passed={checklist['passed']} rec={rec}")
    updated = db.vehicle_inspections.find_one({"_id": oid})
    return jsonify({"inspection": serialize_doc(updated), "message": "Physical inspection report submitted to Admin."})


@inspection_bp.get("/files/<file_id>")
@require_roles("admin", "warehouse_manager", "driver")
def get_inspection_file(file_id):
    oid = to_object_id(file_id)
    if not oid:
        return jsonify({"error": "Invalid file ID."}), 400
    try:
        grid_out = get_gridfs().get(oid)
    except Exception:
        return jsonify({"error": "File not found."}), 404

    meta = grid_out.metadata or {}
    if g.current_role != "admin":
        if not g.current_company_id or str(meta.get("company_id")) != str(g.current_company_id):
            return jsonify({"error": "Access denied."}), 403
    elif g.current_company_id and str(meta.get("company_id")) != str(g.current_company_id):
        # Respect explicit X-Company-Id selection even for Admin (blocks cross-company leaks in UI context)
        return jsonify({"error": "Access denied for the selected company context."}), 403
    if g.current_role == "driver":
        my_did = str(g.current_user.get("driver_id") or "")
        allowed = str(meta.get("uploaded_by")) == g.current_user_id or (my_did and str(meta.get("driver_id")) == my_did)
        if not allowed and meta.get("trip_id") and to_object_id(meta.get("trip_id")):
            t = get_db().trips.find_one({"_id": to_object_id(meta["trip_id"]), "company_id": g.current_company_id})
            if t and my_did and str(t.get("driver_id") or "") == my_did:
                allowed = True
        if not allowed:
            return jsonify({"error": "Access denied."}), 403
    elif g.current_role == "warehouse_manager":
        allowed_wh = get_allowed_warehouse_ids()
        if allowed_wh is not None and meta.get("warehouse_id") and str(meta.get("warehouse_id")) not in allowed_wh:
            return jsonify({"error": "Access denied for this warehouse."}), 403

    mime = grid_out._file.get("contentType", "image/jpeg") if hasattr(grid_out, "_file") and isinstance(grid_out._file, dict) else "image/jpeg"
    return send_file(io.BytesIO(grid_out.read()), mimetype=mime, download_name=grid_out.filename or "inspection.jpg")


@inspection_bp.patch("/<inspection_id>/verify")
@require_roles("admin", require_company=True)
def verify_inspection(inspection_id):
    """Stage 3: ONLY central Admin approves/rejects/requests corrections for a vehicle inspection."""
    oid = to_object_id(inspection_id)
    if not oid:
        return jsonify({"error": "Invalid inspection ID."}), 400
    data = request.get_json(silent=True) or {}
    decision = str(data.get("status", "approved")).lower().strip()
    if decision not in ("approved", "rejected", "needs_corrections"):
        return jsonify({"error": "Status must be 'approved', 'rejected', or 'needs_corrections'."}), 400
    note = str(data.get("reason") or data.get("notes") or "").strip()
    if decision in ("rejected", "needs_corrections") and not note:
        return jsonify({"error": f"A reason/instruction note is required when marking '{decision.replace('_', ' ')}'."}), 400

    db = get_db()
    cid = g.current_company_id
    existing = db.vehicle_inspections.find_one({"_id": oid, "company_id": cid})
    if not existing:
        return jsonify({"error": "Inspection not found."}), 404

    if decision == "approved" and existing.get("safety_hold") and not data.get("override_safety_hold"):
        return jsonify({
            "error": "Safety-critical issue(s) were reported on this checklist. Review and reject for maintenance, or explicitly confirm override with a note.",
            "safety_critical_issues": existing.get("safety_critical_issues") or [],
            "requires_safety_override": True,
        }), 409

    wf_stage = "needs_corrections" if decision == "needs_corrections" else "admin_reviewed"
    db.vehicle_inspections.update_one(
        {"_id": oid, "company_id": cid},
        {
            "$set": {
                "verified": decision == "approved",
                "verification_status": decision,
                "workflow_stage": wf_stage,
                "verification_note": note,
                "verified_by": g.current_user.get("name", "Admin"),
                "verified_at": utc_now(),
                "updated_at": utc_now(),
            }
        },
    )

    # Sync vehicle inspection_status so dispatch gate reflects latest Admin decision
    if existing.get("stage") == "pre_delivery":
        vid = existing.get("vehicle_doc_id") or existing.get("vehicle_id")
        v_oid = to_object_id(vid)
        veh = db.vehicles.find_one({"_id": v_oid, "company_id": cid}) if v_oid else db.vehicles.find_one({"vehicle_code": vid, "company_id": cid})
        if veh:
            veh_insp_status = "pending" if decision == "needs_corrections" else decision
            db.vehicles.update_one({"_id": veh["_id"], "company_id": cid}, {"$set": {"inspection_status": veh_insp_status, "updated_at": utc_now()}})

    push_notification(
        cid,
        f"Inspection {decision.replace('_', ' ')}: {existing.get('vehicle_code', '')}",
        note or f"Central Admin marked inspection {decision.replace('_', ' ')}.",
        level="success" if decision == "approved" else ("warning" if decision == "needs_corrections" else "error"),
        category="inspection",
        target_roles=["admin", "warehouse_manager", "driver"],
        target_warehouse_id=existing.get("warehouse_id"),
        link_path="/inspections",
    )
    log_activity(f"inspection_{decision}", "inspection", inspection_id, note or f"Vehicle {existing.get('vehicle_id')}")
    return jsonify({
        "message": f"Inspection {decision.replace('_', ' ')}.",
        "verification_status": decision,
        "verified": decision == "approved",
    })
