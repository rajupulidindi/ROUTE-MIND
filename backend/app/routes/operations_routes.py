"""
Operational endpoints (Maintenance module removed per specification):
- Driver Rest Management (/api/rest-requests)
- Live Device Geolocation Tracking (/api/tracking)
- Physical Cargo Handovers (/api/handovers)
- Order & Trip Invoices (/api/invoices) — avoids double counting, verified tolls only
"""
import io
import uuid
from datetime import datetime, timezone
from flask import Blueprint, request, jsonify, g, Response
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from app.extensions import get_db
from app.middleware.auth import require_roles, log_activity, push_notification, get_allowed_warehouse_ids, get_platform_settings
from app.utils.helpers import serialize_doc, to_object_id, utc_now, format_ist, is_valid_coord, safe_float, safe_int

ops_bp = Blueprint("operations", __name__, url_prefix="/api")


# ---------- 1. DRIVER REST MANAGEMENT ----------
@ops_bp.get("/rest-requests")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def list_rest_requests():
    db = get_db()
    cid = g.current_company_id
    q: dict = {"company_id": cid}
    if g.current_role == "driver":
        q["driver_id"] = str(g.current_user.get("driver_id") or "")
    elif g.current_role == "warehouse_manager":
        q["warehouse_id"] = {"$in": list(get_allowed_warehouse_ids() or [])}
    items = list(db.driver_rest_requests.find(q).sort("created_at", -1).limit(50))
    return jsonify({"rest_requests": serialize_doc(items)})


@ops_bp.post("/rest-requests")
@require_roles("driver", require_company=True)
def create_rest_request():
    db = get_db()
    cid = g.current_company_id
    did = str(g.current_user.get("driver_id") or "")
    if not did:
        return jsonify({"error": "No linked driver profile found."}), 400
    driver = db.drivers.find_one({"_id": to_object_id(did), "company_id": cid})
    if not driver:
        return jsonify({"error": "Driver profile not found."}), 404

    data = request.get_json(silent=True) or {}
    duration = max(5, min(240, safe_int(data.get("duration_minutes"), 20)))
    reason = str(data.get("reason", "")).strip()
    safety_critical = bool(data.get("safety_critical", False))
    route_id = str(data.get("route_id") or "").strip() or None
    trip_id = str(data.get("trip_id") or "").strip() or None
    vehicle_id = str(driver.get("vehicle_id") or "") or None
    wh_id = str(driver.get("warehouse_id") or "") or None

    status = "approved" if safety_critical else "pending"
    now = utc_now()
    doc = {
        "company_id": cid,
        "driver_id": did,
        "driver_name": driver.get("name", ""),
        "driver_code": driver.get("driver_code", ""),
        "vehicle_id": vehicle_id,
        "warehouse_id": wh_id,
        "route_id": route_id,
        "trip_id": trip_id,
        "requested_at": now,
        "duration_minutes": duration,
        "reason": reason or ("Immediate safety-critical stop" if safety_critical else "Planned rest break"),
        "safety_critical": safety_critical,
        "status": status,
        "rest_started_at": now if safety_critical else None,
        "rest_ended_at": None,
        "reviewed_by": "System (Safety Override)" if safety_critical else None,
        "reviewed_at": now if safety_critical else None,
        "created_at": now,
        "updated_at": now,
    }
    res = db.driver_rest_requests.insert_one(doc)
    doc["_id"] = res.inserted_id
    if safety_critical:
        db.drivers.update_one({"_id": driver["_id"], "company_id": cid}, {"$set": {"availability": "on_rest", "updated_at": now}})
        if trip_id and to_object_id(trip_id):
            db.trips.update_one({"_id": to_object_id(trip_id), "company_id": cid, "status": "in_transit"}, {"$set": {"status": "resting", "updated_at": now}})

    push_notification(
        cid,
        f"{'Safety stop' if safety_critical else 'Rest request'}: {driver.get('name', '')}",
        f"{duration} min · {doc['reason']}",
        level="warning" if safety_critical else "info",
        category="rest",
        target_roles=["admin", "warehouse_manager"],
        target_warehouse_id=wh_id,
        link_path="/operations",
    )
    log_activity("rest_requested", "driver_rest", str(doc["_id"]), f"{driver.get('name')} ({duration} min, safety={safety_critical})")
    return jsonify({"rest_request": serialize_doc(doc)}), 201


@ops_bp.patch("/rest-requests/<request_id>/decision")
@require_roles("admin", "warehouse_manager", require_company=True)
def decide_rest_request(request_id):
    oid = to_object_id(request_id)
    if not oid:
        return jsonify({"error": "Invalid request ID."}), 400
    data = request.get_json(silent=True) or {}
    decision = str(data.get("status", "")).lower()
    note = str(data.get("note") or data.get("reason") or "").strip()
    if decision not in ("approved", "rejected"):
        return jsonify({"error": "Status must be 'approved' or 'rejected'."}), 400

    db = get_db()
    cid = g.current_company_id
    existing = db.driver_rest_requests.find_one({"_id": oid, "company_id": cid})
    if not existing:
        return jsonify({"error": "Rest request not found."}), 404
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and existing.get("warehouse_id") and str(existing["warehouse_id"]) not in allowed_wh:
        return jsonify({"error": "Rest request belongs to an unassigned warehouse."}), 403

    now = utc_now()
    res = db.driver_rest_requests.update_one(
        {"_id": oid, "company_id": cid, "status": "pending"},
        {"$set": {
            "status": decision,
            "review_note": note,
            "reviewed_by": g.current_user.get("name", ""),
            "reviewed_by_role": g.current_role,
            "reviewed_at": now,
            "rest_started_at": now if decision == "approved" else None,
            "updated_at": now,
        }},
    )
    if res.modified_count == 0:
        return jsonify({"error": f"Rest request was already '{existing.get('status')}' and cannot be modified."}), 409

    if decision == "approved":
        if existing.get("driver_id") and to_object_id(existing["driver_id"]):
            db.drivers.update_one({"_id": to_object_id(existing["driver_id"]), "company_id": cid}, {"$set": {"availability": "on_rest", "updated_at": now}})
        if existing.get("trip_id") and to_object_id(existing["trip_id"]):
            db.trips.update_one({"_id": to_object_id(existing["trip_id"]), "company_id": cid, "status": "in_transit"}, {"$set": {"status": "resting", "updated_at": now}})
        if existing.get("route_id") and to_object_id(existing["route_id"]):
            rt = db.routes.find_one({"_id": to_object_id(existing["route_id"]), "company_id": cid})
            if rt:
                add_min = int(existing.get("duration_minutes", 15))
                stops = rt.get("stops", [])
                for s in stops:
                    if s.get("status") not in ("delivered", "failed"):
                        s["eta_minutes"] = int(s.get("eta_minutes", 0) or 0) + add_min
                db.routes.update_one({"_id": rt["_id"]}, {"$set": {"stops": stops, "duration_min": float(rt.get("duration_min", 0) or 0) + add_min, "updated_at": now}})

    push_notification(
        cid,
        f"Rest request {decision}",
        f"{existing.get('driver_name', 'Driver')} ({existing.get('duration_minutes')} min) was {decision}.",
        level="success" if decision == "approved" else "warning",
        category="rest",
        target_roles=["driver", "admin", "warehouse_manager"],
        target_warehouse_id=existing.get("warehouse_id"),
        link_path="/driver",
    )
    log_activity(f"rest_{decision}", "driver_rest", request_id, f"{existing.get('driver_name')} -> {decision}")
    return jsonify({"rest_request": serialize_doc(db.driver_rest_requests.find_one({"_id": oid})), "message": f"Rest request {decision}."})


@ops_bp.post("/rest-requests/<request_id>/complete")
@require_roles("driver", require_company=True)
def complete_rest(request_id):
    oid = to_object_id(request_id)
    if not oid:
        return jsonify({"error": "Invalid request ID."}), 400
    db = get_db()
    cid = g.current_company_id
    did = str(g.current_user.get("driver_id") or "")
    existing = db.driver_rest_requests.find_one({"_id": oid, "company_id": cid, "driver_id": did})
    if not existing:
        return jsonify({"error": "Rest request not found."}), 404
    now = utc_now()
    db.driver_rest_requests.update_one({"_id": oid, "company_id": cid}, {"$set": {"status": "completed", "rest_ended_at": now, "updated_at": now}})
    if to_object_id(did):
        db.drivers.update_one({"_id": to_object_id(did), "company_id": cid}, {"$set": {"availability": "on_trip" if existing.get("trip_id") else "available", "updated_at": now}})
    if existing.get("trip_id") and to_object_id(existing["trip_id"]):
        db.trips.update_one({"_id": to_object_id(existing["trip_id"]), "company_id": cid, "status": "resting"}, {"$set": {"status": "in_transit", "updated_at": now}})
    log_activity("rest_completed", "driver_rest", request_id, f"{existing.get('driver_name')} resumed trip")
    return jsonify({"message": "Rest completed. Trip resumed.", "status": "completed"})


# ---------- 2. LIVE DEVICE GEOLOCATION TRACKING ----------
@ops_bp.post("/tracking/location")
@require_roles("driver", require_company=True)
def report_live_location():
    data = request.get_json(silent=True) or {}
    if not data.get("consent_granted"):
        return jsonify({"error": "Driver location consent is required to report GPS coordinates."}), 400
    lat = safe_float(data.get("lat"))
    lng = safe_float(data.get("lng"))
    if not is_valid_coord(lat, lng):
        return jsonify({"error": "Valid latitude and longitude are required."}), 400

    db = get_db()
    cid = g.current_company_id
    did = str(g.current_user.get("driver_id") or "")
    route_id = str(data.get("route_id", "")).strip()
    trip_id = str(data.get("trip_id", "")).strip()
    route = db.routes.find_one({"_id": to_object_id(route_id), "company_id": cid}) if to_object_id(route_id) else None
    trip = db.trips.find_one({"_id": to_object_id(trip_id), "company_id": cid}) if to_object_id(trip_id) else None
    target = route or trip
    if not target or str(target.get("driver_id")) != did:
        return jsonify({"error": "Authorized active trip/route not found."}), 403
    if target.get("status") not in ("dispatched", "in_transit", "returning_to_warehouse", "resting"):
        return jsonify({"error": "Location sharing is only permitted during active trips."}), 409

    now = utc_now()
    rec = {
        "company_id": cid,
        "route_id": route_id or target.get("route_id") or "",
        "trip_id": trip_id or target.get("trip_id") or (str(trip["_id"]) if trip else ""),
        "vehicle_id": str(target.get("vehicle_id", "")),
        "vehicle_code": target.get("vehicle_code", ""),
        "warehouse_id": str(target.get("warehouse_id", "")),
        "driver_id": did,
        "driver_name": g.current_user.get("name", ""),
        "lat": float(lat),
        "lng": float(lng),
        "accuracy_m": safe_float(data.get("accuracy_m")),
        "source": "device_geolocation",
        "consent_granted": True,
        "recorded_at": now,
    }
    db.tracking.insert_one(rec)
    if route:
        db.routes.update_one({"_id": route["_id"]}, {"$set": {"tracking_active": True, "last_lat": float(lat), "last_lng": float(lng), "last_location_at": now}})
    if trip:
        db.trips.update_one({"_id": trip["_id"]}, {"$set": {"tracking_active": True, "last_lat": float(lat), "last_lng": float(lng), "last_location_at": now}})
    return jsonify({"message": "Location recorded.", "tracking": serialize_doc(rec)}), 201


@ops_bp.post("/tracking/stop-sharing")
@require_roles("driver", require_company=True)
def stop_location_sharing():
    db = get_db()
    cid = g.current_company_id
    did = str(g.current_user.get("driver_id") or "")
    db.routes.update_many({"company_id": cid, "driver_id": did, "status": {"$in": ["dispatched", "in_transit"]}}, {"$set": {"tracking_active": False, "updated_at": utc_now()}})
    db.trips.update_many({"company_id": cid, "driver_id": did, "status": {"$in": ["dispatched", "in_transit", "returning_to_warehouse", "resting"]}}, {"$set": {"tracking_active": False, "updated_at": utc_now()}})
    log_activity("tracking_stopped", "tracking", did, "Driver withdrew/stopped live location sharing")
    return jsonify({"message": "Live location sharing stopped."})


@ops_bp.get("/tracking/live")
@require_roles("admin", "warehouse_manager", require_company=True)
def get_live_tracking():
    db = get_db()
    cid = g.current_company_id
    stale_s = get_platform_settings()["location_stale_seconds"]
    q: dict = {"company_id": cid, "status": {"$in": ["dispatched", "in_transit", "resting", "returning_to_warehouse"]}}
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None:
        q["warehouse_id"] = {"$in": list(allowed_wh)}
    if request.args.get("warehouse_id"):
        q["warehouse_id"] = request.args.get("warehouse_id")
    if request.args.get("vehicle_id"):
        q["vehicle_id"] = request.args.get("vehicle_id")
    if request.args.get("driver_id"):
        q["driver_id"] = request.args.get("driver_id")

    active_routes = list(db.routes.find(q))
    now = utc_now()
    items = []
    for r in active_routes:
        latest_pt = db.tracking.find_one({"company_id": cid, "$or": [{"route_id": str(r["_id"])}, {"trip_id": str(r.get("trip_id") or "__none__")}]}, sort=[("recorded_at", -1)])
        stops = r.get("stops", [])
        done = sum(1 for s in stops if s.get("status") in ("delivered", "failed"))
        is_stale = True
        age_s = None
        if latest_pt and latest_pt.get("recorded_at"):
            ts = latest_pt["recorded_at"]
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            age_s = int((now - ts).total_seconds())
            is_stale = age_s > stale_s
        items.append({
            "route_id": str(r["_id"]),
            "trip_id": r.get("trip_id"),
            "trip_code": r.get("trip_code"),
            "vehicle_id": r.get("vehicle_id"),
            "vehicle_code": r.get("vehicle_code"),
            "warehouse_id": r.get("warehouse_id"),
            "warehouse_name": r.get("warehouse_name"),
            "driver_name": r.get("driver_name"),
            "status": r.get("status"),
            "tracking_active": bool(r.get("tracking_active", False)),
            "stops_completed": done,
            "stops_total": len(stops),
            "last_location": serialize_doc(latest_pt),
            "is_stale": is_stale,
            "age_seconds": age_s,
            "source": "device_geolocation" if latest_pt else "awaiting_driver_consent",
        })
    return jsonify({
        "vehicles": items,
        "stale_threshold_seconds": stale_s,
        "browser_note": "Browser geolocation updates only while the driver tab is open with HTTPS and permission granted. No simulated positions are shown as live GPS.",
    })


# ---------- 3. PHYSICAL CARGO HANDOVERS ----------
@ops_bp.get("/handovers")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def list_handovers():
    db = get_db()
    cid = g.current_company_id
    q: dict = {"company_id": cid}
    if g.current_role == "driver":
        did = str(g.current_user.get("driver_id") or "")
        q["$or"] = [{"from_driver_id": did}, {"to_driver_id": did}]
    items = list(db.cargo_handovers.find(q).sort("created_at", -1).limit(50))
    return jsonify({"handovers": serialize_doc(items)})


@ops_bp.post("/handovers/<handover_id>/confirm")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def confirm_handover(handover_id):
    oid = to_object_id(handover_id)
    if not oid:
        return jsonify({"error": "Invalid handover ID."}), 400
    db = get_db()
    cid = g.current_company_id
    h = db.cargo_handovers.find_one({"_id": oid, "company_id": cid})
    if not h:
        return jsonify({"error": "Cargo handover record not found."}), 404
    if g.current_role == "driver":
        did = str(g.current_user.get("driver_id") or "")
        if did not in (str(h.get("from_driver_id") or ""), str(h.get("to_driver_id") or "")):
            return jsonify({"error": "You are not an authorized party to this cargo handover."}), 403
    if h.get("status") == "confirmed":
        return jsonify({"message": "Handover already confirmed.", "handover": serialize_doc(h), "idempotent": True})

    data = request.get_json(silent=True) or {}
    now = utc_now()
    db.cargo_handovers.update_one(
        {"_id": oid, "company_id": cid, "status": "pending"},
        {"$set": {
            "status": "confirmed",
            "confirmed_by": g.current_user.get("name", ""),
            "confirmed_by_role": g.current_role,
            "confirmation_notes": str(data.get("notes", "")).strip(),
            "confirmed_at": now,
            "updated_at": now,
        }},
    )
    if h.get("trip_id") and to_object_id(h["trip_id"]):
        db.trips.update_one({"_id": to_object_id(h["trip_id"]), "company_id": cid}, {"$set": {"status": "recovery_in_progress", "updated_at": now}})
    push_notification(
        cid,
        f"Cargo handover confirmed: {h.get('from_vehicle_code', '')} -> {h.get('to_vehicle_code', '')}",
        f"{len(h.get('order_ids', []))} order(s) physically transferred and unlocked for delivery.",
        level="success",
        category="handover",
        target_roles=["admin", "warehouse_manager", "driver"],
        link_path="/driver",
    )
    log_activity("handover_confirmed", "cargo_handover", handover_id, f"{h.get('from_vehicle_code')} -> {h.get('to_vehicle_code')}")
    return jsonify({"message": "Physical cargo handover confirmed.", "handover": serialize_doc(db.cargo_handovers.find_one({"_id": oid}))})


# ---------- 4. ORDER & TRIP INVOICES ----------
@ops_bp.post("/invoices/generate")
@require_roles("admin", "warehouse_manager", require_company=True)
def generate_invoice():
    """Generate either an individual 'order' invoice or a complete 'trip' invoice (preventing duplicate generation)."""
    data = request.get_json(silent=True) or {}
    db = get_db()
    cid = g.current_company_id
    inv_type = str(data.get("invoice_type") or ("order" if data.get("order_id") else "trip")).lower()
    route_id = str(data.get("route_id", "")).strip()
    trip_id = str(data.get("trip_id", "")).strip()
    order_id = str(data.get("order_id", "")).strip()
    extra_charges = round(max(0.0, safe_float(data.get("additional_charges"), 0.0)), 2)
    verified_toll = safe_float(data.get("toll_charges")) if data.get("toll_charges") not in (None, "") else None

    if inv_type == "order" and order_id:
        order = db.orders.find_one({"company_id": cid, "order_id": order_id})
        if not order:
            return jsonify({"error": "Order not found."}), 404
        if db.invoices.find_one({"company_id": cid, "invoice_type": "order", "order_id": order_id}):
            return jsonify({"error": f"An invoice already exists for order {order_id}. Duplicate generation blocked."}), 409
        base_charge = round(float(order.get("applicable_charges", 0.0) or 0.0), 2)
        urgency = round(float(order.get("urgency_surcharge", 0.0) or 0.0), 2)
        total = round(base_charge + urgency + extra_charges + (verified_toll or 0.0), 2)
        inv_no = f"INV-O-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        doc = {
            "invoice_number": inv_no,
            "invoice_type": "order",
            "company_id": cid,
            "company_name": (g.current_company or {}).get("name", ""),
            "warehouse_id": order.get("assigned_warehouse_id") or order.get("warehouse_id"),
            "order_id": order_id,
            "trip_id": order.get("trip_id"),
            "trip_code": order.get("trip_code"),
            "customer_name": order.get("customer_name", ""),
            "product_name": order.get("product_name") or order.get("category", ""),
            "quantity": order.get("quantity", 1),
            "weight_kg": order.get("weight_kg", 0.0),
            "driver_id": order.get("assigned_driver_id"),
            "base_charge": base_charge,
            "fuel_cost": None,
            "toll_charges": round(verified_toll, 2) if verified_toll is not None else None,
            "toll_status": "verified" if verified_toll is not None else "unavailable",
            "urgency_surcharge": urgency,
            "additional_charges": extra_charges,
            "total_amount": total,
            "payment_status": "not_collected_estimate",
            "double_count_note": "Order invoice is standalone and not summed again inside trip totals.",
            "tax_disclaimer": "Internal operational statement — not a statutory GST tax invoice unless tax compliance is verified.",
            "issued_by": g.current_user.get("name", ""),
            "issued_at": utc_now(),
            "created_at": utc_now(),
        }
        res = db.invoices.insert_one(doc)
        doc["_id"] = res.inserted_id
        log_activity("order_invoice_generated", "invoice", inv_no, f"Order invoice {inv_no} ({order_id})")
        return jsonify({"invoice": serialize_doc(doc)}), 201

    # Trip / Route invoice
    trip = db.trips.find_one({"_id": to_object_id(trip_id), "company_id": cid}) if (trip_id and to_object_id(trip_id)) else None
    if trip and not route_id:
        route_id = str(trip.get("route_id") or "")
    route = db.routes.find_one({"_id": to_object_id(route_id), "company_id": cid}) if (route_id and to_object_id(route_id)) else None
    if not trip and not route:
        return jsonify({"error": "Valid trip_id or route_id is required."}), 400
    target = route or trip
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and str(target.get("warehouse_id", "")) not in allowed_wh:
        return jsonify({"error": "Trip/route belongs to an unassigned warehouse."}), 403

    ref_key = {"trip_id": str(trip["_id"])} if trip else {"route_id": str(route["_id"])}
    if db.invoices.find_one({"company_id": cid, "invoice_type": "trip", **ref_key}):
        return jsonify({"error": "A trip invoice already exists for this trip/route. Duplicate generation blocked."}), 409

    base_charge = round(float(target.get("incremental_trip_cost") or target.get("estimated_cost") or 0.0), 2)
    fuel_cost = round(float(target.get("fuel_cost", 0.0) or 0.0), 2)
    toll_val = verified_toll if verified_toll is not None else target.get("toll_charges")
    ord_ids = target.get("order_ids") or []
    urgency_total = round(sum(float(o.get("urgency_surcharge", 0.0) or 0.0) for o in db.orders.find({"company_id": cid, "order_id": {"$in": ord_ids}})), 2)
    total = round(base_charge + urgency_total + extra_charges, 2)
    inv_no = f"INV-T-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    doc = {
        "invoice_number": inv_no,
        "invoice_type": "trip",
        "company_id": cid,
        "company_name": (g.current_company or {}).get("name", ""),
        "warehouse_id": target.get("warehouse_id"),
        "warehouse_name": target.get("warehouse_name", ""),
        "trip_id": str(trip["_id"]) if trip else target.get("trip_id"),
        "trip_code": (trip or target).get("trip_code", ""),
        "route_id": str(route["_id"]) if route else None,
        "vehicle_code": target.get("vehicle_code", ""),
        "driver_id": target.get("driver_id"),
        "driver_name": target.get("driver_name", ""),
        "base_charge": base_charge,
        "fuel_cost": fuel_cost,
        "toll_charges": round(float(toll_val), 2) if toll_val is not None else None,
        "toll_status": "verified" if toll_val is not None else "unavailable",
        "urgency_surcharge": urgency_total,
        "additional_charges": extra_charges,
        "total_amount": total,
        "order_count": len(ord_ids) or target.get("stop_count", 0),
        "distance_km": target.get("distance_km", 0.0),
        "payment_status": "not_collected_estimate",
        "double_count_note": "Trip summary excludes standalone order invoice totals to avoid double counting.",
        "tax_disclaimer": "Internal operational statement — not a statutory GST tax invoice unless verified against tax rules.",
        "issued_by": g.current_user.get("name", ""),
        "issued_at": utc_now(),
        "created_at": utc_now(),
    }
    res = db.invoices.insert_one(doc)
    doc["_id"] = res.inserted_id
    push_notification(cid, f"Invoice generated: {inv_no}", f"Trip invoice created (INR {total:.2f}).", "info", "invoice", ["admin", "warehouse_manager", "driver"], target.get("warehouse_id"), link_path="/invoices")
    log_activity("invoice_generated", "invoice", inv_no, f"Generated {inv_no} (INR {total})")
    return jsonify({"invoice": serialize_doc(doc)}), 201


@ops_bp.get("/invoices")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def list_invoices():
    db = get_db()
    cid = g.current_company_id
    q: dict = {"company_id": cid}
    if g.current_role == "driver":
        q["driver_id"] = str(g.current_user.get("driver_id") or "")
    elif g.current_role == "warehouse_manager":
        q["warehouse_id"] = {"$in": list(get_allowed_warehouse_ids() or [])}
    if request.args.get("warehouse_id"):
        q["warehouse_id"] = request.args.get("warehouse_id")
    if request.args.get("trip_id"):
        q["trip_id"] = request.args.get("trip_id")
    if request.args.get("order_id"):
        q["order_id"] = request.args.get("order_id")
    if request.args.get("invoice_type"):
        q["invoice_type"] = request.args.get("invoice_type")

    items = list(db.invoices.find(q).sort("created_at", -1).limit(100))
    out = []
    for inv in items:
        s = serialize_doc(inv)
        if g.current_role == "driver":
            s["confidential_billing_redacted"] = True
            s["base_charge"] = None
            s["total_amount"] = None
        out.append(s)
    return jsonify({"invoices": out})


@ops_bp.get("/invoices/<invoice_id>/pdf")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def download_invoice_pdf(invoice_id):
    oid = to_object_id(invoice_id)
    if not oid:
        return jsonify({"error": "Invalid invoice ID."}), 400
    db = get_db()
    inv = db.invoices.find_one({"_id": oid, "company_id": g.current_company_id})
    if not inv:
        return jsonify({"error": "Invoice not found."}), 404
    if g.current_role == "driver" and str(inv.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Drivers can only download their own trip documents."}), 403
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and inv.get("warehouse_id") and str(inv["warehouse_id"]) not in allowed_wh:
        return jsonify({"error": "Invoice belongs to an unassigned warehouse."}), 403

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=f"RouteMind Invoice {inv['invoice_number']}")
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"RouteMind — {'Order' if inv.get('invoice_type') == 'order' else 'Trip'} Invoice", styles["Title"]),
        Paragraph(f"<b>Ref:</b> {inv['invoice_number']} &nbsp;|&nbsp; <b>Date:</b> {format_ist(inv.get('issued_at'))}", styles["Normal"]),
        Paragraph(f"<b>Company:</b> {inv.get('company_name', '')} &nbsp;|&nbsp; <b>Warehouse:</b> {inv.get('warehouse_name', '')}", styles["Normal"]),
        Paragraph(f"<b>Order/Trip:</b> {inv.get('order_id') or inv.get('trip_code') or inv.get('vehicle_code', '')}", styles["Normal"]),
        Spacer(1, 12),
    ]
    toll_txt = f"INR {inv['toll_charges']:.2f} (verified)" if inv.get("toll_charges") is not None else "Toll information unavailable"
    if g.current_role == "driver":
        rows = [
            ["Field", "Value"],
            ["Orders / Stops", str(inv.get("order_count", 1))],
            ["Distance (km)", str(inv.get("distance_km", 0))],
            ["Tolls", toll_txt],
            ["Note", "Billing amounts redacted for Driver role"],
        ]
    else:
        rows = [
            ["Line Item", "Amount (INR)"],
            ["Base Charge / Estimate", f"{inv.get('base_charge', 0):.2f}"],
            ["Fuel Cost (where applicable)", f"{inv['fuel_cost']:.2f}" if inv.get("fuel_cost") is not None else "—"],
            ["Toll Charges", toll_txt],
            ["Urgency Surcharge", f"{inv.get('urgency_surcharge', 0):.2f}"],
            ["Additional Charges", f"{inv.get('additional_charges', 0):.2f}"],
            ["Total Estimate", f"{inv.get('total_amount', 0):.2f}"],
        ]
    tbl = Table(rows, colWidths=[260, 200])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#203B32")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#DFE5DF")),
        ("PADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 10))
    story.append(Paragraph(inv.get("tax_disclaimer", ""), styles["Normal"]))
    doc.build(story)
    buf.seek(0)
    return Response(buf.getvalue(), mimetype="application/pdf", headers={"Content-Disposition": f"attachment; filename={inv['invoice_number']}.pdf"})
