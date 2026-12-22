import csv
import io
from datetime import datetime
from flask import Blueprint, request, jsonify, g, Response
from pymongo.errors import DuplicateKeyError
from app.extensions import get_db
from app.config import ORDER_CATEGORIES, ORDER_CATEGORY_MAP, ORDER_STATUSES
from app.middleware.auth import require_roles, log_activity, push_notification, get_allowed_warehouse_ids
from app.utils.helpers import (
    serialize_doc,
    to_object_id,
    utc_now,
    is_valid_coord,
    make_geojson_point,
    safe_float,
    safe_int,
    IST,
)

order_bp = Blueprint("orders", __name__, url_prefix="/api/orders")

CSV_COLUMNS = [
    "order_id",
    "customer_name",
    "customer_email",
    "contact_number",
    "delivery_address",
    "locality",
    "lat",
    "lng",
    "product_name",
    "weight_kg",
    "quantity",
    "category",
    "priority",
    "delivery_date",
    "requested_time",
    "delivery_instructions",
    "applicable_charges",
    "fragile",
    "temperature_required",
    "required_vehicle_type",
]


def _today_ist() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d")


def _validate_order_row(row: dict, existing_ids: set, seen_in_batch: set) -> tuple[dict | None, list[str]]:
    errors = []
    oid = str(row.get("order_id", "")).strip()
    cust = str(row.get("customer_name", "")).strip()
    addr = str(row.get("delivery_address", "")).strip()
    locality = str(row.get("locality") or addr).strip()
    lat = safe_float(row.get("lat"))
    lng = safe_float(row.get("lng"))
    weight = safe_float(row.get("weight_kg"))
    category = str(row.get("category") or "General goods").strip()
    cat_info = ORDER_CATEGORY_MAP.get(category.lower())

    if not oid:
        errors.append("Missing order_id.")
    elif oid in existing_ids:
        errors.append(f"Duplicate order_id '{oid}' already exists in database.")
    elif oid in seen_in_batch:
        errors.append(f"Duplicate order_id '{oid}' repeated inside CSV file.")

    if not cust:
        errors.append("Missing customer_name.")
    if not addr:
        errors.append("Missing delivery_address.")
    if not is_valid_coord(lat, lng):
        errors.append(f"Invalid coordinates (lat={row.get('lat')}, lng={row.get('lng')}).")
    if weight is None or weight <= 0:
        errors.append(f"Invalid weight_kg ({row.get('weight_kg')}). Must be > 0.")

    if cat_info and cat_info["restriction"] == "prohibited":
        errors.append("Prohibited goods cannot be imported for delivery optimization.")

    # Restricted goods require company-level authorization AND explicit Admin approval!
    company_allows_restricted = bool((getattr(g, "current_company", None) or {}).get("allow_restricted_cargo", False))
    restricted_approved = bool(row.get("restricted_approved", False))
    if cat_info and cat_info["restriction"] == "restricted":
        if not company_allows_restricted:
            errors.append("Restricted goods are blocked: company has not configured restricted-cargo authorization.")
        elif restricted_approved and getattr(g, "current_role", None) != "admin":
            restricted_approved = False

    if errors:
        return None, errors

    fragile = str(row.get("fragile", "false")).strip().lower() in ("true", "1", "yes")
    temp_req = str(row.get("temperature_required", "false")).strip().lower() in ("true", "1", "yes")
    if category.lower() == "refrigerated goods":
        temp_req = True

    d_date = str(row.get("delivery_date") or "").strip()[:10] or _today_ist()

    cleaned = {
        "order_id": oid,
        "customer_name": cust,
        "customer_email": str(row.get("customer_email", "")).strip().lower(),
        "contact_number": str(row.get("contact_number", "")).strip(),
        "delivery_address": addr,
        "house_number": str(row.get("house_number", "")).strip(),
        "landmark": str(row.get("landmark", "")).strip(),
        "locality": locality,
        "lat": float(lat),
        "lng": float(lng),
        "product_name": str(row.get("product_name") or cat_info["name"] if cat_info else "General goods").strip(),
        "weight_kg": float(weight),
        "quantity": max(1, safe_int(row.get("quantity"), 1)),
        "dimensions": str(row.get("dimensions", "")).strip(),
        "category": cat_info["name"] if cat_info else "General goods",
        "priority": str(row.get("priority", "normal")).strip().lower() or "normal",
        "delivery_date": d_date,
        "requested_time": str(row.get("requested_time", "14:00")).strip(),
        "time_window_start": str(row.get("time_window_start", "")).strip(),
        "time_window_end": str(row.get("time_window_end", "")).strip(),
        "service_duration_min": max(1, safe_int(row.get("service_duration_min"), 10)),
        "delivery_instructions": str(row.get("delivery_instructions", "")).strip(),
        "applicable_charges": max(0.0, safe_float(row.get("applicable_charges"), 0.0)),
        "ready_for_dispatch": bool(row.get("ready_for_dispatch", False)),
        "fragile": fragile,
        "temperature_required": temp_req,
        "required_vehicle_type": "refrigerated" if temp_req else (str(row.get("required_vehicle_type") or "any").strip().lower()),
        "eligible_warehouses": row.get("eligible_warehouses") if isinstance(row.get("eligible_warehouses"), list) else [],
        "warehouse_id": str(row.get("warehouse_id", "")).strip() or None,
        "restricted_approved": restricted_approved,
    }
    return cleaned, []


@order_bp.get("/categories")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def list_categories():
    return jsonify({"categories": ORDER_CATEGORIES})


@order_bp.get("")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def list_orders():
    db = get_db()
    cid = g.current_company_id
    q: dict = {"company_id": cid}
    if g.current_role == "driver":
        did = g.current_user.get("driver_id")
        if not did:
            return jsonify({"orders": [], "total": 0})
        q["assigned_driver_id"] = str(did)
    elif g.current_role == "warehouse_manager":
        allowed_wh = list(get_allowed_warehouse_ids() or [])
        q["$and"] = q.get("$and", []) + [{
            "$or": [
                {"assigned_warehouse_id": {"$in": allowed_wh}},
                {"eligible_warehouses": {"$in": allowed_wh}},
                {"assigned_warehouse_id": {"$in": [None, ""]}},
                {"assigned_warehouse_id": {"$exists": False}},
            ]
        }]

    if request.args.get("status"):
        q["status"] = request.args.get("status").lower()
    if request.args.get("category"):
        q["category"] = request.args.get("category")
    if request.args.get("delivery_date"):
        q["delivery_date"] = request.args.get("delivery_date")[:10]

    schedule_filter = request.args.get("schedule_filter", "").lower()
    today_str = _today_ist()
    if schedule_filter == "today":
        q["delivery_date"] = today_str
        q["status"] = {"$nin": ["delivered", "cancelled"]}
    elif schedule_filter == "upcoming":
        q["delivery_date"] = {"$gt": today_str}
        q["status"] = {"$nin": ["delivered", "cancelled"]}
    elif schedule_filter == "overdue":
        q["delivery_date"] = {"$lt": today_str}
        q["status"] = {"$nin": ["delivered", "cancelled"]}
    elif schedule_filter == "completed":
        q["status"] = "delivered"

    search = request.args.get("search", "").strip()
    if search:
        q["$and"] = q.get("$and", []) + [{
            "$or": [
                {"order_id": {"$regex": search, "$options": "i"}},
                {"customer_name": {"$regex": search, "$options": "i"}},
                {"delivery_address": {"$regex": search, "$options": "i"}},
                {"locality": {"$regex": search, "$options": "i"}},
            ]
        }]
    orders = list(db.orders.find(q).sort("order_id", 1))
    return jsonify({"orders": serialize_doc(orders), "total": len(orders), "today_ist": today_str})


@order_bp.post("")
@require_roles("admin", "warehouse_manager", require_company=True)
def create_order():
    data = request.get_json(silent=True) or {}
    db = get_db()
    cid = g.current_company_id
    existing_ids = {o["order_id"] for o in db.orders.find({"company_id": cid}, {"order_id": 1})}
    cleaned, errors = _validate_order_row(data, existing_ids, set())
    if errors:
        return jsonify({"error": " ".join(errors), "errors": errors}), 400

    cat_info = ORDER_CATEGORY_MAP.get(cleaned["category"].lower())
    init_status = "pending"
    if cat_info and cat_info["restriction"] == "restricted" and not cleaned.get("restricted_approved"):
        init_status = "pending"  # Explicit review hold until Admin approves

    doc = {
        "company_id": cid,
        **cleaned,
        "location": make_geojson_point(cleaned["lat"], cleaned["lng"]),
        "status": init_status,
        "created_by": g.current_user_id,
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    try:
        res = db.orders.insert_one(doc)
        doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        return jsonify({"error": f"Order ID '{cleaned['order_id']}' already exists."}), 409

    push_notification(
        cid,
        f"New order {cleaned['order_id']}",
        f"{cleaned['customer_name']} · {cleaned['weight_kg']} kg scheduled for {cleaned['delivery_date']}.",
        level="info",
        category="order",
        target_roles=["admin", "warehouse_manager"],
        link_path="/orders",
    )
    log_activity("order_created", "order", cleaned["order_id"], f"{cleaned['customer_name']} ({cleaned['weight_kg']} kg)")
    return jsonify({"order": serialize_doc(doc)}), 201


@order_bp.post("/mark-ready")
@require_roles("warehouse_manager", "admin", require_company=True)
def mark_orders_ready():
    """Warehouse Manager validates order(s) and notifies central Admin they are ready for dispatch."""
    data = request.get_json(silent=True) or {}
    order_ids = data.get("order_ids") or []
    if not isinstance(order_ids, list) or not order_ids:
        return jsonify({"error": "Provide a list of order_ids."}), 400

    db = get_db()
    cid = g.current_company_id
    allowed_wh = get_allowed_warehouse_ids()
    updated = 0
    for oid_str in order_ids:
        ord_doc = db.orders.find_one({"company_id": cid, "order_id": str(oid_str)})
        if not ord_doc or ord_doc.get("status") not in ("pending", "approved", "unassigned"):
            continue
        if allowed_wh is not None and ord_doc.get("assigned_warehouse_id") and str(ord_doc["assigned_warehouse_id"]) not in allowed_wh:
            continue
        cat_info = ORDER_CATEGORY_MAP.get(str(ord_doc.get("category", "")).lower())
        if cat_info and cat_info["restriction"] == "prohibited":
            continue
        if cat_info and cat_info["restriction"] == "restricted" and not ord_doc.get("restricted_approved"):
            continue
        db.orders.update_one(
            {"_id": ord_doc["_id"], "company_id": cid},
            {"$set": {"status": "ready_for_dispatch", "ready_for_dispatch": True, "ready_marked_by": g.current_user.get("name", ""), "ready_marked_at": utc_now(), "updated_at": utc_now()}},
        )
        updated += 1

    if updated > 0:
        push_notification(
            cid,
            f"{updated} order(s) ready for dispatch",
            f"{g.current_user.get('name', 'Warehouse Manager')} marked {updated} order(s) ready for route optimization.",
            level="success",
            category="dispatch",
            target_roles=["admin"],
            link_path="/routes",
        )
        log_activity("orders_marked_ready", "order", "batch", f"Marked {updated} order(s) ready for dispatch")
    return jsonify({"updated_count": updated, "message": f"Marked {updated} order(s) ready for dispatch and notified Admin."})


@order_bp.put("/<order_doc_id>")
@require_roles("admin", "warehouse_manager", require_company=True)
def update_order(order_doc_id):
    oid = to_object_id(order_doc_id)
    db = get_db()
    cid = g.current_company_id
    existing = db.orders.find_one({"_id": oid, "company_id": cid}) if oid else db.orders.find_one({"order_id": order_doc_id, "company_id": cid})
    if not existing:
        return jsonify({"error": "Order not found."}), 404
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and existing.get("assigned_warehouse_id") and str(existing["assigned_warehouse_id"]) not in allowed_wh:
        return jsonify({"error": "You do not have access to this warehouse's order."}), 403

    data = request.get_json(silent=True) or {}
    updates: dict = {"updated_at": utc_now()}
    for f in ["customer_name", "contact_number", "delivery_address", "house_number", "landmark", "locality", "delivery_instructions", "priority", "required_vehicle_type", "dimensions", "requested_time", "time_window_start", "time_window_end"]:
        if f in data:
            updates[f] = str(data[f]).strip()
    if "delivery_date" in data and data["delivery_date"]:
        updates["delivery_date"] = str(data["delivery_date"])[:10]
    if "service_duration_min" in data:
        updates["service_duration_min"] = max(1, safe_int(data["service_duration_min"], 10))
    if "status" in data and str(data["status"]).lower() in ORDER_STATUSES:
        new_st = str(data["status"]).lower()
        if new_st == "cancelled" and existing.get("status") in ("dispatched", "in_transit", "delivered"):
            return jsonify({"error": f"Cannot cancel order in '{existing.get('status')}' status."}), 409
        updates["status"] = new_st
        if new_st == "cancelled":
            updates["assigned_vehicle_id"] = None
            updates["assigned_vehicle_code"] = None
            updates["assigned_driver_id"] = None
    if "weight_kg" in data:
        w = safe_float(data["weight_kg"])
        if w is None or w <= 0:
            return jsonify({"error": "Weight must be greater than 0 kg."}), 400
        updates["weight_kg"] = w
    if "lat" in data or "lng" in data:
        lat = safe_float(data.get("lat", existing["lat"]))
        lng = safe_float(data.get("lng", existing["lng"]))
        if not is_valid_coord(lat, lng):
            return jsonify({"error": "Invalid coordinates."}), 400
        updates["lat"] = lat
        updates["lng"] = lng
        updates["location"] = make_geojson_point(lat, lng)
    if "category" in data:
        cat_info = ORDER_CATEGORY_MAP.get(str(data["category"]).lower())
        if cat_info and cat_info["restriction"] == "prohibited":
            return jsonify({"error": "Prohibited goods are not allowed."}), 400
        updates["category"] = cat_info["name"] if cat_info else "General goods"
    if "restricted_approved" in data:
        if g.current_role != "admin":
            return jsonify({"error": "Only the central Admin can approve restricted cargo."}), 403
        if data["restricted_approved"] and not (g.current_company or {}).get("allow_restricted_cargo"):
            return jsonify({"error": "Enable company restricted-cargo policy first before approving."}), 400
        updates["restricted_approved"] = bool(data["restricted_approved"])
        updates["restricted_approved_by"] = g.current_user.get("name", "Admin")
    if "eligible_warehouses" in data and isinstance(data["eligible_warehouses"], list):
        updates["eligible_warehouses"] = data["eligible_warehouses"]

    db.orders.update_one({"_id": existing["_id"], "company_id": cid}, {"$set": updates})
    updated = db.orders.find_one({"_id": existing["_id"]})
    log_activity("order_updated", "order", updated["order_id"], "Updated order")
    return jsonify({"order": serialize_doc(updated)})


@order_bp.delete("/<order_doc_id>")
@require_roles("admin", "warehouse_manager", require_company=True)
def delete_order(order_doc_id):
    oid = to_object_id(order_doc_id)
    db = get_db()
    cid = g.current_company_id
    existing = db.orders.find_one({"_id": oid, "company_id": cid}) if oid else db.orders.find_one({"order_id": order_doc_id, "company_id": cid})
    if not existing:
        return jsonify({"error": "Order not found."}), 404
    if existing.get("status") in ("dispatched", "in_transit", "delivered"):
        return jsonify({"error": f"Cannot delete order in '{existing.get('status')}' status."}), 409
    db.orders.delete_one({"_id": existing["_id"], "company_id": cid})
    log_activity("order_deleted", "order", existing["order_id"], "Deleted order")
    return jsonify({"message": "Order deleted."})


@order_bp.get("/csv-template")
def download_csv_template():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(CSV_COLUMNS)
    today = _today_ist()
    writer.writerow(["ORD-201", "Coastal Mart", "+91 98490 00001", "Rushikonda, Visakhapatnam", "Rushikonda", "17.7832", "83.3812", "150", "6", "Electronics", "normal", today, "14:00", "true", "false", "any"])
    writer.writerow(["ORD-202", "Sunrise Pharma", "+91 98490 00002", "Yendada, Visakhapatnam", "Yendada", "17.7745", "83.3620", "85", "4", "Medicines", "high", today, "11:00", "false", "true", "refrigerated"])
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=routemind_orders_template.csv"},
    )


def _parse_csv_upload():
    file = request.files.get("file")
    if not file:
        return None, "Please upload a CSV file."
    if not file.filename.lower().endswith(".csv"):
        return None, "Only .csv files are supported."
    content = file.read().decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames:
        return None, "CSV file appears empty."
    return list(reader), None


@order_bp.post("/csv-preview")
@require_roles("admin", "warehouse_manager", require_company=True)
def preview_csv():
    rows, err = _parse_csv_upload()
    if err:
        return jsonify({"error": err}), 400
    db = get_db()
    existing_ids = {o["order_id"] for o in db.orders.find({"company_id": g.current_company_id}, {"order_id": 1})}
    seen_in_batch = set()
    preview_rows = []
    valid_records = []
    error_count = 0
    total_valid_weight = 0.0

    for idx, row in enumerate(rows, start=2):
        cleaned, row_errors = _validate_order_row(row, existing_ids, seen_in_batch)
        if row_errors:
            error_count += 1
            preview_rows.append({
                "row_number": idx,
                "order_id": str(row.get("order_id", "")).strip(),
                "locality": str(row.get("locality") or row.get("delivery_address", "")).strip(),
                "customer_name": str(row.get("customer_name", "")).strip(),
                "weight_kg": row.get("weight_kg"),
                "valid": False,
                "errors": row_errors,
            })
        else:
            seen_in_batch.add(cleaned["order_id"])
            total_valid_weight += cleaned["weight_kg"]
            valid_records.append(cleaned)
            preview_rows.append({
                "row_number": idx,
                "order_id": cleaned["order_id"],
                "locality": cleaned["locality"],
                "customer_name": cleaned["customer_name"],
                "weight_kg": cleaned["weight_kg"],
                "category": cleaned["category"],
                "delivery_date": cleaned["delivery_date"],
                "valid": True,
                "errors": [],
                "data": cleaned,
            })

    return jsonify({
        "filename": request.files["file"].filename,
        "total_rows": len(rows),
        "accepted_count": len(valid_records),
        "rejected_count": error_count,
        "total_valid_weight_kg": round(total_valid_weight, 2),
        "rows": preview_rows,
    })


@order_bp.post("/csv-confirm")
@require_roles("admin", "warehouse_manager", require_company=True)
def confirm_csv_import():
    data = request.get_json(silent=True) or {}
    records = data.get("orders") or []
    if not isinstance(records, list) or not records:
        return jsonify({"error": "No validated orders provided for import."}), 400
    db = get_db()
    cid = g.current_company_id
    existing_ids = {o["order_id"] for o in db.orders.find({"company_id": cid}, {"order_id": 1})}
    seen = set()
    inserted = 0
    rejected = 0

    for row in records:
        cleaned, errs = _validate_order_row(row, existing_ids, seen)
        if errs:
            rejected += 1
            continue
        seen.add(cleaned["order_id"])
        doc = {
            "company_id": cid,
            **cleaned,
            "location": make_geojson_point(cleaned["lat"], cleaned["lng"]),
            "status": "pending",
            "created_by": g.current_user_id,
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        try:
            db.orders.insert_one(doc)
            inserted += 1
        except DuplicateKeyError:
            rejected += 1

    log_activity("orders_csv_imported", "order", "bulk", f"Imported {inserted} orders ({rejected} skipped)")
    return jsonify({"inserted_count": inserted, "rejected_count": rejected, "message": f"Successfully imported {inserted} orders."}), 201
