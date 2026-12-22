"""
First-Class Trip Lifecycle, Goods Verification Checklist, Secure OTP Delivery
Verification, Failed Delivery / Trip Failure, Return-to-Warehouse & Vehicle
Submission Workflow, and Driver Trip Statements.

Lifecycle:
  draft -> planned -> awaiting_inspection -> approved -> dispatched -> in_transit
  -> returning_to_warehouse -> vehicle_submitted -> awaiting_final_inspection -> completed
Additional states: resting, breakdown, awaiting_recovery, awaiting_handover,
  recovery_in_progress, failed, cancelled.
"""
import io
import secrets
import smtplib
from email.message import EmailMessage
from datetime import datetime, timedelta, timezone
from flask import Blueprint, request, jsonify, g, Response
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from app.extensions import get_db, get_gridfs
from app.config import Config, FAILURE_REASONS, TRIP_STATUSES
from app.authentication.security import hash_password, verify_password
from app.middleware.auth import require_roles, log_activity, push_notification, get_allowed_warehouse_ids
from app.optimization.osrm_service import build_distance_matrix, fetch_route_geometry
from app.optimization.cost_model import calculate_vehicle_route_metrics
from app.utils.helpers import serialize_doc, to_object_id, utc_now, format_ist, safe_float, is_valid_coord, IST

trip_bp = Blueprint("trips", __name__, url_prefix="/api")

# Isolated in-memory capture used STRICTLY by automated tests (never in production, never exposed via API!)
_TEST_OTP_CAPTURE: dict[str, str] = {}


def get_test_otp_for_pytest(trip_id: str, order_id: str) -> str | None:
    if Config.IS_PRODUCTION:
        return None
    return _TEST_OTP_CAPTURE.get(f"{trip_id}:{order_id}")


def clear_test_otp_capture():
    _TEST_OTP_CAPTURE.clear()


def _send_otp_via_configured_provider(order_doc: dict, otp_code: str, trip_code: str) -> tuple[bool, str]:
    """Send OTP via configured SMTP email (SMS provider requires external gateway keys).
    In non-production testing mode (OTP_TEST_MODE=true or app TESTING), captures in memory ONLY.
    NEVER logs OTP values or returns them in API responses.
    """
    cust_email = str(order_doc.get("customer_email") or "").strip()
    if Config.SMTP_HOST and Config.SMTP_USER and Config.SMTP_PASSWORD and cust_email:
        try:
            msg = EmailMessage()
            msg["Subject"] = f"RouteMind Delivery OTP — {order_doc.get('order_id')}"
            msg["From"] = Config.SMTP_FROM or Config.SMTP_USER
            msg["To"] = cust_email
            msg.set_content(
                f"Your one-time delivery verification code for order {order_doc.get('order_id')} "
                f"(trip {trip_code}) is {otp_code}. Valid for {Config.OTP_EXPIRY_MINUTES} minutes. "
                f"Share it with the driver only upon receiving your package."
            )
            with smtplib.SMTP(Config.SMTP_HOST, Config.SMTP_PORT, timeout=10) as smtp:
                smtp.starttls()
                smtp.login(Config.SMTP_USER, Config.SMTP_PASSWORD)
                smtp.send_message(msg)
            return True, "smtp_email"
        except Exception:
            return False, "smtp_failed"

    from flask import current_app
    if (Config.OTP_TEST_MODE or current_app.config.get("TESTING")) and not Config.IS_PRODUCTION:
        return True, "isolated_test_adapter"

    return False, "provider_not_configured"


def _gen_trip_code(db, cid: str) -> str:
    n = db.trips.count_documents({"company_id": cid}) + 1
    code = f"TRP-{datetime.now(IST).strftime('%y%m%d')}-{n:03d}"
    while db.trips.find_one({"company_id": cid, "trip_code": code}):
        n += 1
        code = f"TRP-{datetime.now(IST).strftime('%y%m%d')}-{n:03d}"
    return code


def _is_licence_expired(driver: dict) -> bool:
    exp = str(driver.get("licence_expiry_date") or "").strip()
    if not exp:
        return False
    return exp[:10] < datetime.now(IST).strftime("%Y-%m-%d")


def _record_event(db, cid: str, trip_id: str, event_type: str, summary: str, order_id: str | None = None):
    db.delivery_events.insert_one({
        "company_id": cid,
        "trip_id": trip_id,
        "order_id": order_id,
        "event_type": event_type,
        "summary": summary,
        "actor_id": getattr(g, "current_user_id", None),
        "actor_name": (getattr(g, "current_user", None) or {}).get("name", "System"),
        "actor_role": getattr(g, "current_role", "system"),
        "created_at": utc_now(),
    })


def _match_route_for_trip(db, cid: str, trip: dict, candidate_routes: list[dict] | None = None) -> tuple[dict | None, str]:
    """
    Resolve the route for a trip NON-DESTRUCTIVELY:
      1. Explicit trip.route_id lookup ('linked')
      2. Fallback match in db.routes (non-superseded) by trip_id, overlapping order_ids, or vehicle_id ('matched_existing')
    Does NOT overwrite existing trip/route assignments.
    """
    rid = to_object_id(trip.get("route_id"))
    if rid:
        if candidate_routes is not None:
            for r in candidate_routes:
                if r.get("_id") == rid:
                    return r, "linked"
        else:
            r = db.routes.find_one({"_id": rid, "company_id": cid})
            if r:
                return r, "linked"

    tid = str(trip["_id"])
    t_orders = set(trip.get("order_ids") or [])
    tvid = str(trip.get("vehicle_id") or "")

    pool = candidate_routes
    if pool is None:
        pool = list(
            db.routes.find({
                "company_id": cid,
                "status": {"$nin": ["superseded", "aborted_breakdown", "cancelled"]},
            }).sort("updated_at", -1)
        )

    best_route = None
    best_score = (-1, -1, 0)
    for r in pool:
        if r.get("status") in ("superseded", "aborted_breakdown", "cancelled"):
            continue
        exact_trip = 1 if str(r.get("trip_id") or "") == tid else 0
        r_orders = set(r.get("order_ids") or [s.get("order_id") for s in (r.get("stops") or []) if s.get("order_id")])
        overlap = len(t_orders & r_orders) if t_orders else 0
        same_veh = 1 if (tvid and str(r.get("vehicle_id") or "") == tvid) else 0
        if not exact_trip and overlap == 0 and not same_veh:
            continue
        # Only match by vehicle alone if the trip has no conflicting order set or route is newer active
        if not exact_trip and overlap == 0 and t_orders and r_orders:
            continue
        score = (exact_trip, overlap, same_veh)
        if score > best_score:
            best_score = score
            best_route = r

    return (best_route, "matched_existing") if best_route else (None, "none")


def _compute_route_metrics_and_diagnostics(
    trip: dict,
    wh: dict | None,
    orders: list[dict],
    route: dict | None,
    route_match_source: str,
) -> tuple[dict, dict, list[dict]]:
    """Compute live stop status overlay, remaining distance, next stop, and actionable diagnostics."""
    order_map = {str(o.get("order_id")): o for o in orders}
    stops_out: list[dict] = []
    completed_count = 0
    failed_count = 0
    remaining_count = 0
    next_stop = None
    remaining_km = 0.0

    raw_stops = list((route or {}).get("stops") or [])
    raw_stops.sort(key=lambda s: int(s.get("sequence") or 0))
    for idx, s in enumerate(raw_stops):
        sc = dict(s)
        oid_str = str(sc.get("order_id") or "")
        live_o = order_map.get(oid_str)
        if live_o:
            sc["status"] = live_o.get("status", sc.get("status", "assigned"))
            sc["customer_name"] = live_o.get("customer_name") or sc.get("customer_name", "")
            sc["category"] = live_o.get("category") or sc.get("category", "")
            sc["delivery_address"] = live_o.get("delivery_address") or sc.get("delivery_address", "")
            sc["house_number"] = live_o.get("house_number") or sc.get("house_number", "")
            sc["landmark"] = live_o.get("landmark") or sc.get("landmark", "")
            sc["delivery_instructions"] = live_o.get("delivery_instructions") or sc.get("delivery_instructions", "")
            sc["failure_reason"] = live_o.get("failure_reason") or sc.get("failure_reason", "")
            if is_valid_coord(live_o.get("lat"), live_o.get("lng")):
                sc["lat"] = float(live_o["lat"])
                sc["lng"] = float(live_o["lng"])
        if not sc.get("sequence"):
            sc["sequence"] = idx + 1
        st = str(sc.get("status") or "").lower()
        if st == "delivered":
            completed_count += 1
        elif st == "failed":
            failed_count += 1
        else:
            remaining_count += 1
            remaining_km += float(sc.get("leg_distance_km") or 0.0)
            if next_stop is None:
                next_stop = sc
        stops_out.append(sc)

    total_dist = float((route or {}).get("distance_km") or trip.get("distance_km") or 0.0)
    if remaining_count == 0:
        remaining_km = 0.0
    elif total_dist > 0 and remaining_count == len(stops_out):
        remaining_km = total_dist
    elif total_dist > 0 and remaining_km <= 0 and len(stops_out) > 0:
        remaining_km = round(total_dist * (remaining_count / len(stops_out)), 2)
    else:
        remaining_km = round(min(total_dist, remaining_km) if total_dist > 0 else remaining_km, 2)

    # Return leg info back to warehouse if warehouse coords valid
    if route and not route.get("stops") and orders:
        completed_count = sum(1 for o in orders if o.get("status") == "delivered")
        failed_count = sum(1 for o in orders if o.get("status") == "failed")
        remaining_count = len(orders) - completed_count - failed_count
    elif not route and orders:
        completed_count = sum(1 for o in orders if o.get("status") == "delivered")
        failed_count = sum(1 for o in orders if o.get("status") == "failed")
        remaining_count = len(orders) - completed_count - failed_count

    metrics = {
        "total_stops": len(stops_out) if stops_out else len(orders),
        "completed_count": completed_count,
        "failed_count": failed_count,
        "remaining_count": remaining_count,
        "total_distance_km": round(total_dist, 2),
        "remaining_distance_km": round(remaining_km, 2),
        "estimated_duration_min": round(float((route or {}).get("duration_min") or trip.get("duration_min") or 0.0), 1),
        "distance_source": (route or {}).get("distance_source") or "none",
        "distance_source_label": (route or {}).get("distance_source_label") or "",
        "geometry_source": (route or {}).get("geometry_source") or "none",
        "is_approximate_geometry": bool((route or {}).get("is_approximate_geometry")),
        "return_to_depot": True,
        "next_stop": next_stop,
    }

    missing_order_coords = [o.get("order_id") for o in orders if not is_valid_coord(o.get("lat"), o.get("lng"))]
    if not orders:
        diag = {
            "code": "no_orders",
            "message": "No delivery orders are assigned to this trip yet.",
            "can_preview_route": False,
            "can_start_navigation": False,
            "route_match_source": route_match_source,
        }
    elif not wh or not is_valid_coord(wh.get("lat"), wh.get("lng")):
        diag = {
            "code": "missing_warehouse_coords",
            "message": "Starting warehouse coordinates are missing. Ask Admin or Warehouse Manager to set the warehouse location.",
            "can_preview_route": False,
            "can_start_navigation": False,
            "route_match_source": route_match_source,
        }
    elif not route:
        diag = {
            "code": "missing_route_optimization",
            "message": (
                f"Delivery coordinates missing for {', '.join(missing_order_coords)}."
                if missing_order_coords
                else "Orders are assigned to this trip, but route optimization has not been confirmed yet."
            ),
            "can_preview_route": False,
            "can_start_navigation": False,
            "route_match_source": route_match_source,
        }
    elif missing_order_coords and not stops_out:
        diag = {
            "code": "missing_order_coords",
            "message": f"Delivery coordinates are missing for Order {', '.join(missing_order_coords)}.",
            "can_preview_route": False,
            "can_start_navigation": False,
            "route_match_source": route_match_source,
        }
    elif route.get("is_approximate_geometry"):
        diag = {
            "code": "routing_fallback",
            "message": "Routing service was temporarily unavailable when this route was generated — showing estimated straight-line fallback geometry.",
            "can_preview_route": True,
            "can_start_navigation": trip.get("status") in ("dispatched", "in_transit", "returning_to_warehouse"),
            "route_match_source": route_match_source,
        }
    elif trip.get("status") in ("draft", "planned") and route.get("status") == "planned":
        diag = {
            "code": "route_unconfirmed",
            "message": "An optimized route preview is available below. Dispatch and pre-trip inspection approval are required before starting delivery navigation.",
            "can_preview_route": True,
            "can_start_navigation": False,
            "route_match_source": route_match_source,
        }
    elif trip.get("status") == "draft" and route.get("status") == "dispatched":
        diag = {
            "code": "ready_preview_awaiting_dispatch_sync",
            "message": "Your approved optimized route is shown below. Complete your pre-trip inspection and wait for management to finalize dispatch confirmation before starting the trip.",
            "can_preview_route": True,
            "can_start_navigation": False,
            "route_match_source": route_match_source,
        }
    else:
        diag = {
            "code": "ready",
            "message": "Approved optimized route loaded.",
            "can_preview_route": True,
            "can_start_navigation": trip.get("status") in ("dispatched", "in_transit", "returning_to_warehouse"),
            "route_match_source": route_match_source,
        }

    return metrics, diag, stops_out


def _find_latest_pretrip_inspection(db, cid: str, trip: dict, veh: dict | None, route: dict | None, pool: list[dict] | None = None) -> dict | None:
    """
    Resolve the most relevant pre-trip inspection for a trip/vehicle/route WITHOUT requiring
    re-submission when a valid approved inspection already exists on the same vehicle/trip.
    Prefers exact trip_id match > route_id match > vehicle match, newest first.
    """
    tid = str(trip["_id"])
    rid = str(route["_id"]) if route and route.get("_id") else str(trip.get("route_id") or "")
    vid = str(veh["_id"]) if veh and veh.get("_id") else str(trip.get("vehicle_id") or "")
    vcode = str(veh.get("vehicle_code") or "") if veh else ""

    if pool is None:
        clauses = [{"trip_id": tid}]
        if rid:
            clauses.append({"route_id": rid})
        if vid:
            clauses.append({"vehicle_doc_id": vid})
            clauses.append({"vehicle_id": vid})
        if vcode:
            clauses.append({"vehicle_id": vcode})
            clauses.append({"vehicle_code": vcode})
        pool = list(
            db.vehicle_inspections.find({
                "company_id": cid,
                "stage": {"$in": ["pre_delivery", "pre_trip"]},
                "$or": clauses,
            }).sort("updated_at", -1)
        )

    best = None
    best_score = (-1, "")
    for ins in pool:
        if ins.get("stage") not in ("pre_delivery", "pre_trip"):
            continue
        is_trip = 1 if str(ins.get("trip_id") or "") == tid else 0
        is_route = 1 if (rid and str(ins.get("route_id") or "") == rid) else 0
        is_veh = 1 if (
            (vid and (str(ins.get("vehicle_doc_id") or "") == vid or str(ins.get("vehicle_id") or "") == vid))
            or (vcode and (str(ins.get("vehicle_code") or "") == vcode or str(ins.get("vehicle_id") or "") == vcode))
        ) else 0
        if not (is_trip or is_route or is_veh):
            continue
        ts_val = ins.get("updated_at") or ins.get("created_at")
        ts_key = ts_val.isoformat() if hasattr(ts_val, "isoformat") else str(ts_val or "")
        # Prefer exact trip match first, then approved over draft, then newest timestamp
        tier = 3 if is_trip else (2 if is_route else 1)
        score = (tier, ts_key)
        if score > best_score:
            best_score = score
            best = ins
    return best


def _evaluate_start_trip_eligibility(
    db,
    cid: str,
    trip: dict,
    veh: dict | None,
    drv: dict | None,
    route: dict | None,
    orders: list[dict],
    latest_insp: dict | None = None,
) -> dict:
    """
    Single source of truth for Start Trip eligibility (no circular dependencies!).
    Does NOT treat this trip's own reserved vehicle/driver as unavailable, recognizes
    legacy approved inspections linked by vehicle/route/trip, and NEVER requires Start OTP
    to enable the Start Trip button that initiates Start OTP verification.
    """
    tid = str(trip["_id"])
    t_status = str(trip.get("status") or "").lower()
    r_status = str((route or {}).get("status") or "").lower()
    already_started = t_status in ("in_transit", "returning_to_warehouse", "vehicle_submitted", "awaiting_final_inspection", "completed")
    blockers: list[str] = []

    not_started = not already_started and t_status not in ("cancelled", "failed")
    if t_status == "in_transit":
        blockers.append("Trip has already started.")
    elif already_started:
        blockers.append(f"Trip is already '{t_status.replace('_', ' ')}'.")
    elif t_status in ("cancelled", "failed"):
        blockers.append(f"Trip is '{t_status}' and cannot be started.")

    # Driver check
    driver_ok = False
    if not drv:
        blockers.append("Driver assignment missing.")
    elif drv.get("verification_status") != "verified":
        blockers.append("Driver registration is awaiting Admin verification.")
    elif _is_licence_expired(drv):
        blockers.append("Driver's driving licence is expired.")
    elif drv.get("availability") == "on_rest":
        blockers.append("Driver is currently on an approved rest period.")
    elif db.trips.find_one({
        "company_id": cid,
        "driver_id": str(drv["_id"]),
        "_id": {"$ne": trip["_id"]},
        "status": {"$in": ["in_transit", "returning_to_warehouse"]},
    }):
        blockers.append("Another active trip is already in progress for this driver.")
    else:
        driver_ok = True

    # Vehicle check (do NOT reject a vehicle already reserved/dispatched for THIS trip!)
    vehicle_ok = False
    if not veh:
        blockers.append("Vehicle assignment missing.")
    else:
        vs = str(veh.get("status") or "").lower()
        reserved_for_this_trip = (
            str(veh.get("current_trip_id") or "") == tid
            or (route and str(route.get("vehicle_id") or "") == str(veh["_id"]))
            or str(trip.get("vehicle_id") or "") == str(veh["_id"])
        )
        if vs in ("available", "assigned", "dispatched") or (vs in ("on_delivery", "in_transit") and reserved_for_this_trip and not already_started):
            vehicle_ok = True
        else:
            blockers.append(f"Assigned vehicle is '{vs}' and unavailable.")

    # Orders & optimized route
    orders_ok = len(orders) > 0
    if not orders_ok:
        blockers.append("No orders are assigned to this trip.")

    route_ok = bool(route and (route.get("stops") or orders))
    if not route_ok:
        blockers.append("Optimized route has not been assigned.")

    # Dispatch authorization (accepts either trip.status=='dispatched' OR matched route dispatched!)
    dispatch_ok = t_status == "dispatched" or r_status in ("dispatched", "in_transit")
    if not dispatch_ok:
        blockers.append("Waiting for dispatch authorization.")

    # Goods confirmation
    goods_ok = bool(trip.get("goods_verified"))
    if not goods_ok:
        if trip.get("goods_discrepancy_reported"):
            blockers.append("Resolve the reported goods discrepancy before departure.")
        else:
            blockers.append("Goods confirmation pending.")

    # Pre-trip inspection check (resolves linked trip, route, OR vehicle approved inspection!)
    insp_status_key = "missing"
    inspection_ok = False
    no_safety_hold = True
    if latest_insp is None and veh:
        latest_insp = _find_latest_pretrip_inspection(db, cid, trip, veh, route)

    if latest_insp:
        vs_i = str(latest_insp.get("verification_status") or ("approved" if latest_insp.get("verified") else "pending")).lower()
        wf_i = str(latest_insp.get("workflow_stage") or "").lower()
        if vs_i == "approved":
            insp_status_key = "approved"
            inspection_ok = True
        elif latest_insp.get("safety_hold"):
            insp_status_key = "safety_hold"
            no_safety_hold = False
            blockers.append("Safety issue requires resolution.")
        elif vs_i == "rejected":
            insp_status_key = "rejected"
            blockers.append("Pre-trip inspection was rejected. Submit a new inspection.")
        elif vs_i == "needs_corrections":
            insp_status_key = "needs_corrections"
            blockers.append("Pre-trip inspection needs corrections. Update and resubmit it.")
        elif wf_i == "awaiting_wm_check":
            insp_status_key = "awaiting_wm_check"
            blockers.append("Waiting for Warehouse Manager inspection.")
        elif wf_i == "draft":
            insp_status_key = "draft"
            blockers.append("Pre-trip inspection draft has not been submitted yet.")
        else:
            insp_status_key = "awaiting_admin_approval"
            blockers.append("Waiting for Admin inspection approval.")
    elif veh and str(veh.get("inspection_status") or "").lower() == "approved":
        insp_status_key = "approved"
        inspection_ok = True
    else:
        blockers.append("Submit a pre-trip vehicle inspection for approval.")

    eligible = all([
        not_started, driver_ok, vehicle_ok, orders_ok, route_ok,
        dispatch_ok, goods_ok, inspection_ok, no_safety_hold,
    ])
    return {
        "eligible": eligible,
        "blockers": blockers,
        "primary_reason": blockers[0] if blockers else "",
        "checks": {
            "not_started": not_started,
            "driver_ok": driver_ok,
            "vehicle_ok": vehicle_ok,
            "orders_ok": orders_ok,
            "route_ok": route_ok,
            "dispatch_ok": dispatch_ok,
            "goods_ok": goods_ok,
            "inspection_ok": inspection_ok,
            "no_safety_hold": no_safety_hold,
        },
        "inspection_status": insp_status_key,
        "matched_inspection_id": str(latest_insp["_id"]) if latest_insp else None,
        "dispatch_authorized": dispatch_ok,
        "already_started": already_started,
        "start_otp_verified": bool(trip.get("start_otp_verified")),
        "start_otp_verified_at": serialize_doc(trip.get("start_otp_verified_at")),
    }


def _evaluate_delivery_progress_and_completion(trip: dict, orders: list[dict]) -> tuple[dict, dict]:
    """Compute real DB-backed delivery progress and Complete Deliveries OTP eligibility."""
    total = len(orders)
    delivered = sum(1 for o in orders if str(o.get("status") or "").lower() in ("delivered", "otp_verified"))
    failed = sum(1 for o in orders if str(o.get("status") or "").lower() == "failed")
    returned = sum(1 for o in orders if str(o.get("status") or "").lower() == "returned")
    cancelled = sum(1 for o in orders if str(o.get("status") or "").lower() == "cancelled")
    pending = max(0, total - delivered - failed - returned - cancelled)
    progress_pct = round((delivered / total) * 100) if total > 0 else 0

    t_status = str(trip.get("status") or "").lower()
    otp_done = bool(trip.get("delivery_phase_status") == "completed" or trip.get("completion_otp_verified"))
    all_delivered_ok = total > 0 and delivered == total
    all_resolved_with_failures = total > 0 and pending == 0 and failed > 0

    if otp_done:
        reason = "Delivery phase already completed."
    elif t_status != "in_transit":
        reason = "Start the trip before completing deliveries." if t_status in ("draft", "planned", "dispatched", "awaiting_inspection", "approved") else f"Delivery phase is '{t_status.replace('_', ' ')}'."
    elif total == 0:
        reason = "No delivery orders assigned to this trip."
    elif pending > 0:
        reason = f"{pending} of {total} delivery order(s) still pending."
    elif failed > 0:
        reason = f"{failed} failed delivery(ies) cannot be counted as delivered. Use failed-delivery return resolution."
    else:
        reason = ""

    progress = {
        "total_orders": total,
        "delivered_count": delivered,
        "failed_count": failed,
        "returned_count": returned,
        "pending_count": pending,
        "progress_pct": progress_pct,
        "label": f"{delivered}/{total}",
        "all_delivered_successfully": all_delivered_ok,
        "all_resolved_with_failures": all_resolved_with_failures,
    }
    completion = {
        "can_complete_deliveries": bool(t_status == "in_transit" and all_delivered_ok and not otp_done),
        "can_end_route_with_failures": bool(t_status == "in_transit" and all_resolved_with_failures),
        "delivery_phase_completed": otp_done,
        "deliveries_completed_at": serialize_doc(trip.get("deliveries_completed_at") or trip.get("completion_otp_verified_at")),
        "delivery_phase_status": trip.get("delivery_phase_status") or ("completed" if otp_done else ("in_progress" if t_status == "in_transit" else "pending")),
        "reason": reason,
    }
    return progress, completion


def _sync_trip_from_route(db, trip: dict, lazy_fetch_geometry: bool = False) -> dict:
    """Attach linked vehicle, driver, orders, route (with safe fallback lookup), inspections, return, and events."""
    cid = trip["company_id"]
    tid = str(trip["_id"])
    wh = db.warehouses.find_one({"_id": to_object_id(trip.get("warehouse_id")), "company_id": cid}) if to_object_id(trip.get("warehouse_id")) else None
    veh = db.vehicles.find_one({"_id": to_object_id(trip.get("vehicle_id")), "company_id": cid}) if to_object_id(trip.get("vehicle_id")) else None
    drv = db.drivers.find_one({"_id": to_object_id(trip.get("driver_id")), "company_id": cid}) if to_object_id(trip.get("driver_id")) else None
    route, match_source = _match_route_for_trip(db, cid, trip)
    order_id_set = list(trip.get("order_ids") or [])
    if not order_id_set and route and route.get("stops"):
        order_id_set = [s.get("order_id") for s in route["stops"] if s.get("order_id")]
    orders = list(db.orders.find({"company_id": cid, "order_id": {"$in": order_id_set}})) if order_id_set else []

    # Non-destructive lazy geometry backfill: ONLY if approved stop sequence exists and geometry is completely missing
    if lazy_fetch_geometry and route and route.get("stops") and not route.get("geometry"):
        w_lat = route.get("warehouse_lat") if is_valid_coord(route.get("warehouse_lat"), route.get("warehouse_lng")) else (wh.get("lat") if wh else None)
        w_lng = route.get("warehouse_lng") if is_valid_coord(route.get("warehouse_lat"), route.get("warehouse_lng")) else (wh.get("lng") if wh else None)
        if is_valid_coord(w_lat, w_lng):
            ordered_stops = sorted(route.get("stops") or [], key=lambda s: int(s.get("sequence") or 0))
            pts = [(float(w_lat), float(w_lng))]
            valid_pts = True
            for s in ordered_stops:
                if is_valid_coord(s.get("lat"), s.get("lng")):
                    pts.append((float(s["lat"]), float(s["lng"])))
                else:
                    valid_pts = False
                    break
            if valid_pts and len(pts) >= 2:
                pts.append((float(w_lat), float(w_lng)))
                try:
                    geom = fetch_route_geometry(pts, use_osrm=True)
                    if geom.get("geometry"):
                        db.routes.update_one(
                            {"_id": route["_id"], "company_id": cid, "$or": [{"geometry": {"$exists": False}}, {"geometry": None}, {"geometry": []}]},
                            {"$set": {
                                "geometry": geom["geometry"],
                                "geometry_source": geom["geometry_source"],
                                "is_approximate_geometry": geom["is_approximate"],
                                "updated_at": utc_now(),
                            }},
                        )
                        route = dict(route)
                        route["geometry"] = geom["geometry"]
                        route["geometry_source"] = geom["geometry_source"]
                        route["is_approximate_geometry"] = geom["is_approximate"]
                except Exception:
                    pass

    insp_or = [{"trip_id": tid}]
    if route:
        insp_or.append({"route_id": str(route["_id"])})
    inspections = list(db.vehicle_inspections.find({"company_id": cid, "$or": insp_or}).sort("created_at", -1))
    ret_rec = db.vehicle_returns.find_one({"company_id": cid, "trip_id": tid})
    events = list(db.delivery_events.find({"company_id": cid, "trip_id": tid}).sort("created_at", -1).limit(40))
    breakdowns = list(db.breakdowns.find({"company_id": cid, "$or": [{"trip_id": tid}, {"route_id": str(route["_id"]) if route else "__none__"}]}).sort("created_at", -1))
    handovers = list(db.cargo_handovers.find({"company_id": cid, "$or": [{"trip_id": tid}, {"to_route_id": str(route["_id"]) if route else "__none__"}]}).sort("created_at", -1))

    metrics, diagnostics, stops_out = _compute_route_metrics_and_diagnostics(trip, wh, orders, route, match_source)
    route_serialized = serialize_doc(route) if route else None
    if route_serialized is not None:
        route_serialized["stops"] = serialize_doc(stops_out)
        if not route_serialized.get("warehouse_lat") and wh and is_valid_coord(wh.get("lat"), wh.get("lng")):
            route_serialized["warehouse_lat"] = float(wh["lat"])
            route_serialized["warehouse_lng"] = float(wh["lng"])
            route_serialized["warehouse_name"] = wh.get("name", "")

    out = serialize_doc(trip)
    out["warehouse"] = serialize_doc(wh)
    out["vehicle"] = serialize_doc(veh)
    out["driver"] = serialize_doc(drv)
    out["route"] = route_serialized
    out["route_match_source"] = match_source
    out["route_metrics"] = metrics
    out["navigation_diagnostics"] = diagnostics
    latest_insp = _find_latest_pretrip_inspection(db, cid, trip, veh, route, pool=inspections)
    out["start_eligibility"] = _evaluate_start_trip_eligibility(db, cid, trip, veh, drv, route, orders, latest_insp=latest_insp)
    progress, completion = _evaluate_delivery_progress_and_completion(trip, orders)
    out["delivery_progress"] = progress
    out["completion_eligibility"] = completion
    out["can_start_trip"] = out["start_eligibility"]["eligible"]
    out["start_blockers"] = out["start_eligibility"]["blockers"]
    if not out.get("distance_km") and metrics["total_distance_km"] > 0:
        out["distance_km"] = metrics["total_distance_km"]
    if not out.get("duration_min") and metrics["estimated_duration_min"] > 0:
        out["duration_min"] = metrics["estimated_duration_min"]
    if not out.get("route_id") and route_serialized:
        out["effective_route_id"] = route_serialized["id"]
    else:
        out["effective_route_id"] = out.get("route_id")
    out["orders"] = serialize_doc(orders)
    out["inspections"] = serialize_doc(inspections)
    out["vehicle_return"] = serialize_doc(ret_rec)
    out["events"] = serialize_doc(events)
    out["breakdowns"] = serialize_doc(breakdowns)
    out["handovers"] = serialize_doc(handovers)
    out["failure_reasons"] = FAILURE_REASONS
    return out


# ---------- 1. LIST & GET TRIPS ----------
@trip_bp.get("/trips")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def list_trips():
    db = get_db()
    cid = g.current_company_id
    q: dict = {"company_id": cid}
    if g.current_role == "driver":
        did = str(g.current_user.get("driver_id") or "")
        if not did:
            return jsonify({"trips": []})
        q["driver_id"] = did
    elif g.current_role == "warehouse_manager":
        whs = list(get_allowed_warehouse_ids() or [])
        q["warehouse_id"] = {"$in": whs}

    for param, key in (("warehouse_id", "warehouse_id"), ("status", "status"), ("driver_id", "driver_id"), ("vehicle_id", "vehicle_id"), ("trip_code", "trip_code"), ("scheduled_date", "scheduled_date")):
        if request.args.get(param):
            q[key] = request.args.get(param).lower() if key == "status" else request.args.get(param)

    trips = list(db.trips.find(q).sort("created_at", -1).limit(100))
    wh_map = {str(w["_id"]): w.get("name", "") for w in db.warehouses.find({"company_id": cid})}
    veh_map = {str(v["_id"]): v for v in db.vehicles.find({"company_id": cid})}
    drv_map = {str(d["_id"]): d for d in db.drivers.find({"company_id": cid})}
    routes_pool = list(db.routes.find({"company_id": cid, "status": {"$nin": ["superseded", "aborted_breakdown", "cancelled"]}}).sort("updated_at", -1))
    insp_pool = list(db.vehicle_inspections.find({"company_id": cid, "stage": {"$in": ["pre_delivery", "pre_trip"]}}).sort("updated_at", -1))
    all_order_ids = list({oid for t in trips for oid in (t.get("order_ids") or [])})
    order_docs_map = {
        o["order_id"]: o
        for o in db.orders.find({"company_id": cid, "order_id": {"$in": all_order_ids}})
    } if all_order_ids else {}

    out = []
    for t in trips:
        item = serialize_doc(t)
        v = veh_map.get(str(t.get("vehicle_id", "")))
        drv_doc = drv_map.get(str(t.get("driver_id", "")))
        matched_r, match_source = _match_route_for_trip(db, cid, t, candidate_routes=routes_pool)
        t_oids = list(t.get("order_ids") or [])
        t_orders = [order_docs_map[oid_s] for oid_s in t_oids if oid_s in order_docs_map]
        latest_insp = _find_latest_pretrip_inspection(db, cid, t, v, matched_r, pool=insp_pool)
        elig = _evaluate_start_trip_eligibility(db, cid, t, v, drv_doc, matched_r, t_orders, latest_insp=latest_insp)
        progress, completion = _evaluate_delivery_progress_and_completion(t, t_orders)

        item["warehouse_name"] = wh_map.get(str(t.get("warehouse_id", "")), "")
        item["vehicle_code"] = (v or {}).get("vehicle_code", "")
        item["vehicle_registration"] = (v or {}).get("registration_number", "")
        item["vehicle_capacity_kg"] = (v or {}).get("max_weight_kg", 0)
        item["vehicle_inspection_status"] = elig["inspection_status"]
        item["driver_name"] = (drv_doc or {}).get("name", "")
        item["has_route"] = bool(matched_r)
        item["route_match_source"] = match_source
        item["route_status"] = matched_r.get("status") if matched_r else None
        item["effective_route_id"] = str(matched_r["_id"]) if matched_r else item.get("route_id")
        if matched_r:
            item["distance_km"] = item.get("distance_km") or matched_r.get("distance_km")
            item["duration_min"] = item.get("duration_min") or matched_r.get("duration_min")
            item["geometry_points_count"] = len(matched_r.get("geometry") or [])
            item["stop_count"] = len(matched_r.get("stops") or []) or len(t_oids)
        else:
            item["geometry_points_count"] = 0
            item["stop_count"] = len(t_oids)
        item["completed_count"] = progress["delivered_count"]
        item["failed_count"] = progress["failed_count"]
        item["remaining_count"] = progress["pending_count"]
        item["delivery_progress"] = progress
        item["start_eligibility"] = elig
        item["completion_eligibility"] = completion
        item["can_start_trip"] = elig["eligible"]
        item["start_blockers"] = elig["blockers"]
        out.append(item)
    return jsonify({"trips": out, "failure_reasons": FAILURE_REASONS})


@trip_bp.get("/trips/<trip_id>")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def get_trip_detail(trip_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else db.trips.find_one({"trip_code": trip_id, "company_id": cid})
    if not trip:
        return jsonify({"error": "Trip not found."}), 404
    if g.current_role == "driver" and str(trip.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Drivers can only view their assigned trips."}), 403
    if g.current_role == "warehouse_manager":
        whs = get_allowed_warehouse_ids()
        if whs is not None and str(trip.get("warehouse_id", "")) not in whs:
            return jsonify({"error": "Trip belongs to an unassigned warehouse."}), 403
    return jsonify({"trip": _sync_trip_from_route(db, trip, lazy_fetch_geometry=True)})


# ---------- 2. CREATE TRIP FROM SELECTED ORDERS ----------
@trip_bp.post("/trips")
@require_roles("admin", "warehouse_manager", require_company=True)
def create_trip():
    data = request.get_json(silent=True) or {}
    db = get_db()
    cid = g.current_company_id
    warehouse_id = str(data.get("warehouse_id", "")).strip()
    vehicle_id = str(data.get("vehicle_id", "")).strip()
    driver_id = str(data.get("driver_id", "")).strip()
    order_ids = data.get("order_ids") or []
    scheduled_date = str(data.get("scheduled_date") or datetime.now(IST).strftime("%Y-%m-%d"))[:10]
    verified_toll = safe_float(data.get("verified_toll_charges")) if data.get("verified_toll_charges") not in (None, "") else None
    objective = str(data.get("objective", "min_distance")).lower()

    if not warehouse_id or not order_ids:
        return jsonify({"error": "warehouse_id and at least one order_id are required."}), 400
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and warehouse_id not in allowed_wh:
        return jsonify({"error": "You can only create trips for your assigned warehouse(s)."}), 403

    wh = db.warehouses.find_one({"_id": to_object_id(warehouse_id), "company_id": cid}) if to_object_id(warehouse_id) else None
    if not wh or wh.get("status") != "active":
        return jsonify({"error": "Selected warehouse is missing or inactive."}), 400

    # Validate vehicle & driver if selected (also support draft creation without them)
    veh = None
    if vehicle_id:
        veh = db.vehicles.find_one({"_id": to_object_id(vehicle_id), "company_id": cid}) if to_object_id(vehicle_id) else None
        if not veh:
            return jsonify({"error": "Selected vehicle not found."}), 404
        if str(veh.get("warehouse_id")) != warehouse_id:
            return jsonify({"error": "Selected vehicle does not belong to this warehouse."}), 400
        if veh.get("status") not in ("available", "assigned"):
            return jsonify({"error": f"Vehicle {veh.get('vehicle_code')} is '{veh.get('status')}' and unavailable."}), 409
        if db.trips.find_one({"company_id": cid, "vehicle_id": vehicle_id, "status": {"$in": ["draft", "planned", "awaiting_inspection", "approved", "dispatched", "in_transit", "resting", "breakdown", "awaiting_recovery", "awaiting_handover", "recovery_in_progress", "returning_to_warehouse", "vehicle_submitted", "awaiting_final_inspection"]}}):
            return jsonify({"error": f"Vehicle {veh.get('vehicle_code')} is already assigned to another open trip."}), 409

    drv = None
    if driver_id:
        drv = db.drivers.find_one({"_id": to_object_id(driver_id), "company_id": cid}) if to_object_id(driver_id) else None
        if not drv:
            return jsonify({"error": "Selected driver not found."}), 404
        if drv.get("verification_status") != "verified":
            return jsonify({"error": "Selected driver is awaiting Admin verification."}), 409
        if _is_licence_expired(drv):
            return jsonify({"error": "Selected driver's licence is expired."}), 409
        if drv.get("availability") not in ("available", "assigned", "on_duty"):
            return jsonify({"error": f"Driver {drv.get('name')} is '{drv.get('availability')}'."}), 409
        if db.trips.find_one({"company_id": cid, "driver_id": driver_id, "status": {"$in": ["dispatched", "in_transit", "returning_to_warehouse", "resting"]}}):
            return jsonify({"error": f"Driver {drv.get('name')} already has an active trip."}), 409
    elif veh and veh.get("driver_id"):
        driver_id = str(veh["driver_id"])
        drv = db.drivers.find_one({"_id": to_object_id(driver_id), "company_id": cid}) if to_object_id(driver_id) else None

    # Validate selected orders & prevent duplicate active assignment
    orders = list(db.orders.find({"company_id": cid, "order_id": {"$in": list(dict.fromkeys(order_ids))}}))
    if len(orders) != len(set(order_ids)):
        return jsonify({"error": "One or more selected order IDs were not found."}), 400

    total_weight = 0.0
    for o in orders:
        if o.get("status") in ("delivered", "cancelled", "dispatched", "in_transit", "otp_verified"):
            return jsonify({"error": f"Order {o['order_id']} is '{o['status']}' and cannot be added to a new trip."}), 409
        if o.get("warehouse_id") and str(o["warehouse_id"]) != warehouse_id:
            return jsonify({"error": f"Order {o['order_id']} belongs to a different warehouse."}), 400
        if db.trips.find_one({"company_id": cid, "order_ids": o["order_id"], "status": {"$in": ["draft", "planned", "awaiting_inspection", "approved", "dispatched", "in_transit", "resting", "breakdown", "awaiting_recovery", "awaiting_handover", "recovery_in_progress", "returning_to_warehouse", "vehicle_submitted", "awaiting_final_inspection"]}}):
            return jsonify({"error": f"Order {o['order_id']} is already assigned to another active trip."}), 409
        total_weight += float(o.get("weight_kg", 0) or 0)

    if veh and total_weight > float(veh.get("max_weight_kg", 0) or 0) + 1e-5:
        return jsonify({"error": f"Total cargo weight ({round(total_weight, 1)} kg) exceeds vehicle capacity ({veh.get('max_weight_kg')} kg)."}), 400

    now = utc_now()
    trip_code = _gen_trip_code(db, cid)
    checklist = [
        {
            "order_id": o["order_id"],
            "product_name": o.get("product_name") or o.get("category", "General goods"),
            "category": o.get("category", "General goods"),
            "quantity": o.get("quantity", 1),
            "weight_kg": o.get("weight_kg", 0),
            "handling_instructions": o.get("delivery_instructions") or ("Fragile — handle with care" if o.get("fragile") else "Standard handling"),
            "status": "pending",
            "notes": "",
        }
        for o in orders
    ]
    trip_doc = {
        "company_id": cid,
        "trip_code": trip_code,
        "warehouse_id": warehouse_id,
        "vehicle_id": vehicle_id or None,
        "driver_id": driver_id or None,
        "order_ids": [o["order_id"] for o in orders],
        "total_weight_kg": round(total_weight, 2),
        "scheduled_date": scheduled_date,
        "objective": objective,
        "toll_charges": round(verified_toll, 2) if verified_toll is not None else None,
        "toll_status": "verified" if verified_toll is not None else "unavailable",
        "route_id": None,
        "route_version": 0,
        "goods_checklist": checklist,
        "goods_verified": False,
        "goods_discrepancy_reported": False,
        "status": "draft",
        "created_by": g.current_user_id,
        "created_by_name": g.current_user.get("name", ""),
        "created_at": now,
        "updated_at": now,
    }
    res = db.trips.insert_one(trip_doc)
    tid = str(res.inserted_id)

    db.orders.update_many(
        {"company_id": cid, "order_id": {"$in": trip_doc["order_ids"]}},
        {"$set": {"trip_id": tid, "trip_code": trip_code, "assigned_warehouse_id": warehouse_id, "status": "assigned", "updated_at": now}},
    )
    if veh:
        db.vehicles.update_one({"_id": veh["_id"]}, {"$set": {"status": "assigned", "current_trip_id": tid, "updated_at": now}})

    _record_event(db, cid, tid, "trip_created", f"Created draft trip {trip_code} with {len(orders)} order(s) ({round(total_weight, 1)} kg).")
    push_notification(
        cid,
        f"New trip created: {trip_code}",
        f"{len(orders)} order(s) ({round(total_weight, 1)} kg) scheduled for {scheduled_date}.",
        level="info",
        category="trip",
        target_roles=["admin", "warehouse_manager", "driver"],
        target_warehouse_id=warehouse_id,
        target_user_id=str(drv.get("_id")) if drv else None,
        link_path="/routes",
    )
    log_activity("trip_created", "trip", tid, f"Created {trip_code} ({len(orders)} orders)")
    return jsonify({"trip": _sync_trip_from_route(db, db.trips.find_one({"_id": res.inserted_id}))}), 201


# ---------- 3. PLAN & APPLY OPTIMIZED ROUTE TO SPECIFIC TRIP ----------
@trip_bp.post("/trips/<trip_id>/optimize")
@require_roles("admin", "warehouse_manager", require_company=True)
def optimize_single_trip(trip_id):
    """Run genuine Google OR-Tools route sequencing for the selected trip's orders."""
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip:
        return jsonify({"error": "Trip not found."}), 404
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and str(trip.get("warehouse_id", "")) not in allowed_wh:
        return jsonify({"error": "Trip belongs to an unassigned warehouse."}), 403

    data = request.get_json(silent=True) or {}
    objective = str(data.get("objective") or trip.get("objective") or "min_distance").lower()
    use_osrm = bool(data.get("use_osrm", True))
    apply_route = bool(data.get("apply_route", False))
    verified_toll = safe_float(data.get("verified_toll_charges")) if data.get("verified_toll_charges") not in (None, "") else trip.get("toll_charges")

    wh = db.warehouses.find_one({"_id": to_object_id(trip["warehouse_id"]), "company_id": cid})
    veh_id = data.get("vehicle_id") or trip.get("vehicle_id")
    drv_id = data.get("driver_id") or trip.get("driver_id")
    if not veh_id or not to_object_id(veh_id):
        return jsonify({"error": "Assign a vehicle before optimizing this trip."}), 400
    veh = db.vehicles.find_one({"_id": to_object_id(veh_id), "company_id": cid})
    if not veh:
        return jsonify({"error": "Vehicle not found."}), 404
    drv = db.drivers.find_one({"_id": to_object_id(drv_id), "company_id": cid}) if drv_id and to_object_id(drv_id) else None
    orders = list(db.orders.find({"company_id": cid, "order_id": {"$in": trip.get("order_ids") or []}}))
    if not orders:
        return jsonify({"error": "Trip has no orders to optimize."}), 400

    total_w = sum(float(o.get("weight_kg", 0) or 0) for o in orders)
    if total_w > float(veh.get("max_weight_kg", 0) or 0) + 1e-5:
        return jsonify({"error": f"Cargo weight ({total_w} kg) exceeds vehicle capacity ({veh.get('max_weight_kg')} kg)."}), 400

    if not is_valid_coord(wh.get("lat"), wh.get("lng")):
        return jsonify({"error": f"Warehouse coordinates missing or invalid for {wh.get('name', 'warehouse')}."}), 400
    bad_coords = [o.get("order_id") for o in orders if not is_valid_coord(o.get("lat"), o.get("lng"))]
    if bad_coords:
        return jsonify({"error": f"Delivery coordinates missing or invalid for Order {bad_coords[0]}."}), 400

    coords = [(float(wh["lat"]), float(wh["lng"]))] + [(float(o["lat"]), float(o["lng"])) for o in orders]
    matrix = build_distance_matrix(coords, use_osrm=use_osrm)
    dist_m = matrix["distance_matrix_km"]
    dur_m = matrix["duration_matrix_min"]

    from app.optimization.ortools_engine import solve_mdcvrp
    solved = solve_mdcvrp(
        warehouses=[wh],
        vehicles=[veh],
        orders=orders,
        distance_matrix_km=dist_m,
        duration_matrix_min=dur_m,
        wh_node_map={str(wh["_id"]): 0},
        order_node_start=1,
        coords=coords,
        objective=objective,
        time_limit_s=max(2, min(15, int(data.get("time_limit_s", 5)))),
        allow_partial_recovery=False,
        respect_capacity=True,
        return_to_depot=True,
    )
    if not solved["routes"] or not solved["routes"][0].get("stops"):
        return jsonify({"error": f"No feasible route found ({solved['solver_status']}).", "unassigned_orders": solved["unassigned_orders"]}), 422

    r_obj = solved["routes"][0]
    pts = [(float(wh["lat"]), float(wh["lng"]))] + [(float(s["lat"]), float(s["lng"])) for s in r_obj["stops"]] + [(float(wh["lat"]), float(wh["lng"]))]
    geom = fetch_route_geometry(pts, use_osrm=bool(use_osrm and matrix["distance_source"] != "haversine_fallback"))
    metrics = calculate_vehicle_route_metrics(veh, r_obj["distance_km"], r_obj["duration_min"], r_obj["assigned_weight_kg"], toll_charges=verified_toll)
    r_obj.update(metrics)
    r_obj["geometry"] = geom["geometry"]
    r_obj["geometry_source"] = geom["geometry_source"]
    r_obj["is_approximate_geometry"] = geom["is_approximate"]
    r_obj["distance_source"] = matrix["distance_source"]
    r_obj["distance_source_label"] = matrix["distance_source_label"]
    r_obj["driver_id"] = str(drv["_id"]) if drv else None
    r_obj["driver_name"] = drv.get("name", "Unassigned") if drv else "Unassigned"
    r_obj["trip_id"] = str(trip["_id"])
    r_obj["trip_code"] = trip["trip_code"]

    if not apply_route:
        return jsonify({
            "preview": True,
            "route": serialize_doc(r_obj),
            "solver_status": solved["solver_status"],
            "is_proven_optimal": False,
            "distance_source": matrix["distance_source"],
            "distance_source_label": matrix["distance_source_label"],
            "toll_status": metrics["toll_status"],
        })

    # Persist confirmed route against this specific trip ID with incremented route_version
    now = utc_now()
    new_ver = int(trip.get("route_version", 0) or 0) + 1
    route_doc = {
        **r_obj,
        "company_id": cid,
        "warehouse_id": str(wh["_id"]),
        "warehouse_name": wh.get("name", ""),
        "warehouse_code": wh.get("warehouse_code", ""),
        "vehicle_id": str(veh["_id"]),
        "vehicle_code": veh.get("vehicle_code", ""),
        "route_version": new_ver,
        "status": "planned",
        "created_at": now,
        "updated_at": now,
    }
    ins = db.routes.insert_one(route_doc)
    route_id = str(ins.inserted_id)

    new_status = trip.get("status")
    if new_status in ("draft", "planned"):
        new_status = "planned"

    db.trips.update_one(
        {"_id": oid, "company_id": cid},
        {"$set": {
            "route_id": route_id,
            "route_version": new_ver,
            "vehicle_id": str(veh["_id"]),
            "driver_id": str(drv["_id"]) if drv else None,
            "objective": objective,
            "distance_km": r_obj["distance_km"],
            "duration_min": r_obj["duration_min"],
            "fuel_consumption_l": r_obj["fuel_consumption_l"],
            "fuel_cost": r_obj["fuel_cost"],
            "estimated_cost": r_obj["incremental_trip_cost"],
            "toll_charges": metrics["toll_charges"],
            "toll_status": metrics["toll_status"],
            "status": new_status,
            "updated_at": now,
        }},
    )
    _record_event(db, cid, str(trip["_id"]), "route_confirmed", f"Confirmed route v{new_ver} ({r_obj['distance_km']} km, {matrix['distance_source_label']}).")
    push_notification(
        cid,
        f"Route v{new_ver} assigned: {trip['trip_code']}",
        f"Updated navigation route ({r_obj['distance_km']} km) is ready.",
        level="success",
        category="route",
        target_roles=["admin", "warehouse_manager", "driver"],
        target_warehouse_id=str(wh["_id"]),
        target_user_id=str(drv["_id"]) if drv else None,
        link_path="/driver",
    )
    return jsonify({
        "preview": False,
        "message": f"Route v{new_ver} confirmed for trip {trip['trip_code']}.",
        "trip": _sync_trip_from_route(db, db.trips.find_one({"_id": oid})),
    })


# ---------- 4. DISPATCH TRIP (WITH FULL REVALIDATION) ----------
@trip_bp.post("/trips/<trip_id>/dispatch")
@require_roles("admin", "warehouse_manager", require_company=True)
def dispatch_trip(trip_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip:
        return jsonify({"error": "Trip not found."}), 404
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and str(trip.get("warehouse_id", "")) not in allowed_wh:
        return jsonify({"error": "Trip belongs to an unassigned warehouse."}), 403
    if trip.get("status") in ("dispatched", "in_transit", "completed"):
        return jsonify({"error": f"Trip is already '{trip.get('status')}'. Duplicate dispatch blocked."}), 409

    errors = []
    matched_route, _ = _match_route_for_trip(db, cid, trip)
    if not trip.get("route_id") and not matched_route:
        errors.append("Confirm an optimized route before dispatching.")
    veh = db.vehicles.find_one({"_id": to_object_id(trip.get("vehicle_id")), "company_id": cid}) if to_object_id(trip.get("vehicle_id")) else None
    if not veh:
        errors.append("Assigned vehicle not found.")
    else:
        vs = str(veh.get("status") or "").lower()
        reserved_here = (
            str(veh.get("current_trip_id") or "") == str(trip["_id"])
            or (matched_route and str(matched_route.get("vehicle_id") or "") == str(veh["_id"]))
        )
        if vs not in ("available", "assigned") and not (vs in ("dispatched", "on_delivery") and reserved_here):
            errors.append(f"Vehicle status is '{veh.get('status')}' and cannot be dispatched.")
        elif str(veh.get("inspection_status") or "").lower() != "approved":
            pre_ok = _find_latest_pretrip_inspection(db, cid, trip, veh, matched_route)
            if not pre_ok or str(pre_ok.get("verification_status") or "").lower() != "approved":
                errors.append("Pre-trip vehicle inspection must be approved by Admin before dispatch.")

    drv = db.drivers.find_one({"_id": to_object_id(trip.get("driver_id")), "company_id": cid}) if to_object_id(trip.get("driver_id")) else None
    if not drv:
        errors.append("Assigned driver not found.")
    else:
        if drv.get("verification_status") != "verified":
            errors.append("Driver is awaiting manual Admin verification.")
        if _is_licence_expired(drv):
            errors.append("Driver's licence is expired.")
        if drv.get("availability") not in ("available", "assigned", "on_duty"):
            errors.append(f"Driver is currently '{drv.get('availability')}'.")

    if errors:
        return jsonify({"error": "Dispatch validation failed.", "errors": errors}), 409

    now = utc_now()
    res = db.trips.update_one(
        {"_id": oid, "company_id": cid, "status": {"$in": ["draft", "planned", "awaiting_inspection", "approved"]}},
        {"$set": {"status": "dispatched", "dispatched_at": now, "dispatched_by": g.current_user.get("name", ""), "updated_at": now}},
    )
    if res.modified_count == 0:
        return jsonify({"error": "Trip state changed concurrently."}), 409

    if trip.get("route_id") and to_object_id(trip["route_id"]):
        db.routes.update_one({"_id": to_object_id(trip["route_id"]), "company_id": cid}, {"$set": {"status": "dispatched", "dispatched_at": now, "updated_at": now}})
    db.vehicles.update_one({"_id": veh["_id"]}, {"$set": {"status": "dispatched", "updated_at": now}})
    db.orders.update_many(
        {"company_id": cid, "order_id": {"$in": trip.get("order_ids") or []}},
        {"$set": {"status": "dispatched", "updated_at": now}},
    )
    _record_event(db, cid, str(trip["_id"]), "dispatched", f"Dispatched {trip['trip_code']} with {veh['vehicle_code']} & {drv['name']}.")
    push_notification(
        cid,
        f"Trip dispatched: {trip['trip_code']}",
        f"Assigned to {veh['vehicle_code']} / {drv['name']}. Verify goods before starting.",
        level="info",
        category="dispatch",
        target_roles=["admin", "warehouse_manager", "driver"],
        target_warehouse_id=trip.get("warehouse_id"),
        link_path="/driver",
    )
    return jsonify({"message": "Trip dispatched.", "trip": _sync_trip_from_route(db, db.trips.find_one({"_id": oid}))})


# ---------- 5. VERIFY GOODS BEFORE TRIP (DRIVER CHECKLIST) ----------
@trip_bp.post("/trips/<trip_id>/verify-goods")
@require_roles("driver", require_company=True)
def verify_goods_checklist(trip_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip:
        return jsonify({"error": "Trip not found."}), 404
    if str(trip.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "You can only verify goods for your assigned trip."}), 403

    data = request.get_json(silent=True) or {}
    items = data.get("items") or []
    if not items:
        return jsonify({"error": "Checklist items are required."}), 400

    valid_statuses = ("confirmed", "missing", "damaged", "incorrect_quantity")
    has_discrepancy = False
    clean_items = []
    for it in items:
        st = str(it.get("status", "confirmed")).lower()
        if st not in valid_statuses:
            return jsonify({"error": f"Invalid goods status '{st}'."}), 400
        if st != "confirmed":
            has_discrepancy = True
        clean_items.append({
            "order_id": str(it.get("order_id", "")),
            "product_name": str(it.get("product_name", "")),
            "category": str(it.get("category", "")),
            "quantity": it.get("quantity", 1),
            "weight_kg": it.get("weight_kg", 0),
            "handling_instructions": str(it.get("handling_instructions", "")),
            "status": st,
            "notes": str(it.get("notes", "")).strip(),
        })

    now = utc_now()
    db.trips.update_one(
        {"_id": oid, "company_id": cid},
        {"$set": {
            "goods_checklist": clean_items,
            "goods_verified": not has_discrepancy,
            "goods_discrepancy_reported": has_discrepancy,
            "goods_verified_at": now,
            "goods_verified_by": g.current_user.get("name", ""),
            "updated_at": now,
        }},
    )
    if has_discrepancy:
        _record_event(db, cid, str(trip["_id"]), "goods_discrepancy", "Driver reported missing/damaged/incorrect goods during pre-trip check.")
        push_notification(
            cid,
            f"Goods discrepancy on {trip['trip_code']}",
            f"{g.current_user.get('name', 'Driver')} reported cargo discrepancy before departure. Departure held until resolved.",
            level="error",
            category="cargo",
            target_roles=["admin", "warehouse_manager"],
            target_warehouse_id=trip.get("warehouse_id"),
            link_path=f"/overview?trip_id={trip['trip_code']}",
        )
        return jsonify({"message": "Discrepancy reported. Management has been notified; departure is blocked until resolved.", "goods_verified": False, "goods_discrepancy_reported": True})

    _record_event(db, cid, str(trip["_id"]), "goods_verified", "Driver confirmed all goods received before trip.")
    return jsonify({"message": "All goods verified and ready for departure.", "goods_verified": True, "goods_discrepancy_reported": False})


@trip_bp.post("/trips/<trip_id>/resolve-discrepancy")
@require_roles("admin", "warehouse_manager", require_company=True)
def resolve_goods_discrepancy(trip_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip:
        return jsonify({"error": "Trip not found."}), 404
    note = str((request.get_json(silent=True) or {}).get("note", "Resolved and authorized by management.")).strip()
    db.trips.update_one(
        {"_id": oid, "company_id": cid},
        {"$set": {"goods_verified": True, "goods_discrepancy_reported": False, "discrepancy_resolution_note": note, "updated_at": utc_now()}},
    )
    _record_event(db, cid, str(trip["_id"]), "discrepancy_resolved", note)
    return jsonify({"message": "Goods discrepancy resolved and departure authorized."})


# ---------- 6. START TRIP (NO DRIVER OTP REQUIRED) ----------
def _activate_started_trip(db, cid: str, trip: dict, veh: dict, drv: dict, route: dict | None) -> dict:
    """Atomically activate an eligible trip and preserve the approved optimized route."""
    oid = trip["_id"]
    now = utc_now()
    t_update = {
        "status": "in_transit",
        "started_at": now,
        "tracking_active": True,
        "updated_at": now,
    }
    if route and not trip.get("route_id"):
        t_update["route_id"] = str(route["_id"])

    # Conditional write prevents duplicate concurrent Start Trip transitions!
    res = db.trips.update_one(
        {"_id": oid, "company_id": cid, "status": {"$in": ["draft", "planned", "awaiting_inspection", "approved", "dispatched"]}},
        {"$set": t_update},
    )
    if res.modified_count == 0:
        return db.trips.find_one({"_id": oid, "company_id": cid})

    if route:
        db.routes.update_one(
            {"_id": route["_id"], "company_id": cid},
            {"$set": {
                "status": "in_transit",
                "started_at": now,
                "trip_id": str(oid),
                "trip_code": trip.get("trip_code", ""),
                "driver_id": str(drv["_id"]),
                "driver_name": drv.get("name", ""),
                "tracking_active": True,
                "updated_at": now,
            }},
        )
    db.vehicles.update_one(
        {"_id": veh["_id"], "company_id": cid},
        {"$set": {"status": "in_transit", "current_trip_id": str(oid), "updated_at": now}},
    )
    db.drivers.update_one(
        {"_id": drv["_id"], "company_id": cid},
        {"$set": {"availability": "on_trip", "updated_at": now}},
    )
    db.orders.update_many(
        {"company_id": cid, "order_id": {"$in": trip.get("order_ids") or []}, "status": {"$in": ["pending", "approved", "assigned", "dispatched"]}},
        {"$set": {"status": "in_transit", "updated_at": now}},
    )
    _record_event(
        db, cid, str(oid), "trip_started",
        f"Driver {drv['name']} started trip {trip['trip_code']}.",
    )
    push_notification(
        cid,
        f"Trip started: {trip['trip_code']}",
        f"{drv['name']} departed from warehouse with {veh.get('vehicle_code', '')}.",
        "info",
        "trip",
        ["admin", "warehouse_manager"],
        trip.get("warehouse_id"),
        link_path=f"/overview?trip_id={trip['trip_code']}",
    )
    log_activity("trip_started", "trip", str(oid), f"Started {trip['trip_code']}")
    return db.trips.find_one({"_id": oid, "company_id": cid})


@trip_bp.post("/trips/<trip_id>/start")
@require_roles("driver", require_company=True)
def start_trip_v2(trip_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip:
        return jsonify({"error": "Trip not found."}), 404
    if str(trip.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Drivers can only start their assigned trip."}), 403
    if trip.get("status") == "in_transit":
        return jsonify({"message": "Trip already in transit.", "status": "in_transit", "idempotent": True, "auto_open_navigation": True, "trip": _sync_trip_from_route(db, trip)})

    veh = db.vehicles.find_one({"_id": to_object_id(trip.get("vehicle_id")), "company_id": cid}) if to_object_id(trip.get("vehicle_id")) else None
    drv = db.drivers.find_one({"_id": to_object_id(trip.get("driver_id")), "company_id": cid}) if to_object_id(trip.get("driver_id")) else None
    route, _ = _match_route_for_trip(db, cid, trip)
    orders = list(db.orders.find({"company_id": cid, "order_id": {"$in": trip.get("order_ids") or []}}))
    elig = _evaluate_start_trip_eligibility(db, cid, trip, veh, drv, route, orders)
    if not elig["eligible"]:
        return jsonify({"error": elig["primary_reason"] or "Cannot start trip yet.", "reasons": elig["blockers"], "start_eligibility": elig}), 409

    updated_trip = _activate_started_trip(db, cid, trip, veh, drv, route)
    return jsonify({
        "message": "Trip started. Optimized navigation is ready.",
        "status": "in_transit",
        "auto_open_navigation": True,
        "trip": _sync_trip_from_route(db, updated_trip),
    })


# ---------- 7. OTP DELIVERY VERIFICATION ----------
@trip_bp.post("/trips/<trip_id>/orders/<order_id>/request-otp")
@require_roles("driver", require_company=True)
def request_delivery_otp(trip_id, order_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip or str(trip.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Authorized trip not found."}), 403
    if trip.get("status") != "in_transit":
        return jsonify({"error": "Trip must be 'in_transit' to request delivery OTP."}), 409
    if order_id not in (trip.get("order_ids") or []):
        return jsonify({"error": "Order does not belong to this trip."}), 404

    order = db.orders.find_one({"company_id": cid, "order_id": order_id})
    if not order:
        return jsonify({"error": "Order not found."}), 404
    if order.get("status") in ("delivered", "otp_verified"):
        return jsonify({"error": f"Order {order_id} is already delivered."}), 409

    # Block if handover pending
    if db.cargo_handovers.find_one({"company_id": cid, "status": "pending", "order_ids": order_id}):
        return jsonify({"error": "Physical cargo handover must be confirmed before requesting delivery OTP."}), 409

    # Enforce resend cooldown
    now = utc_now()
    last = db.delivery_otps.find_one({"company_id": cid, "trip_id": str(trip["_id"]), "order_id": order_id}, sort=[("created_at", -1)])
    if last and last.get("created_at"):
        ts = last["created_at"]
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        elapsed = (now - ts).total_seconds()
        if elapsed < Config.OTP_RESEND_COOLDOWN_SECONDS:
            wait = int(Config.OTP_RESEND_COOLDOWN_SECONDS - elapsed)
            return jsonify({"error": f"Please wait {wait}s before requesting a new OTP."}), 429

    # Generate cryptographically secure 6-digit OTP (NEVER stored plaintext, NEVER returned in API!)
    otp_code = f"{secrets.randbelow(1000000):06d}"
    expires_at = now + timedelta(minutes=Config.OTP_EXPIRY_MINUTES)
    sent_ok, channel = _send_otp_via_configured_provider(order, otp_code, trip["trip_code"])
    if not sent_ok:
        log_activity("otp_delivery_blocked", "otp", order_id, f"External OTP delivery unavailable ({channel})", cid, outcome="blocked")
        return jsonify({
            "error": "OTP delivery provider is not configured (BLOCKED). Configure SMTP or SMS gateway credentials to send OTPs to customers.",
            "delivery_status": "blocked",
            "channel": channel,
        }), 503

    # Invalidate any prior active OTPs for this order/trip
    db.delivery_otps.update_many(
        {"company_id": cid, "trip_id": str(trip["_id"]), "order_id": order_id, "used": False},
        {"$set": {"invalidated": True}},
    )
    db.delivery_otps.insert_one({
        "company_id": cid,
        "trip_id": str(trip["_id"]),
        "order_id": order_id,
        "otp_hash": hash_password(otp_code),
        "attempts": 0,
        "max_attempts": Config.OTP_MAX_ATTEMPTS,
        "used": False,
        "invalidated": False,
        "channel": channel,
        "expires_at": expires_at,
        "created_at": now,
    })

    if channel == "isolated_test_adapter" and not Config.IS_PRODUCTION:
        _TEST_OTP_CAPTURE[f"{trip['_id']}:{order_id}"] = otp_code

    _record_event(db, cid, str(trip["_id"]), "otp_requested", f"Delivery OTP issued via {channel} (code hidden).", order_id)
    # NEVER return the OTP code in response JSON!
    return jsonify({
        "message": f"One-time verification code sent to customer ({channel}). Ask customer for the 6-digit code.",
        "delivery_channel": channel,
        "expires_in_minutes": Config.OTP_EXPIRY_MINUTES,
        "resend_cooldown_seconds": Config.OTP_RESEND_COOLDOWN_SECONDS,
    })


@trip_bp.post("/trips/<trip_id>/orders/<order_id>/verify-otp")
@require_roles("driver", require_company=True)
def verify_delivery_otp(trip_id, order_id):
    data = request.get_json(silent=True) or {}
    submitted = str(data.get("otp", "")).strip()
    if not submitted or not submitted.isdigit():
        return jsonify({"error": "Enter the numeric 6-digit OTP provided by the customer."}), 400

    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip or str(trip.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Authorized trip not found."}), 403

    order = db.orders.find_one({"company_id": cid, "order_id": order_id})
    if not order:
        return jsonify({"error": "Order not found."}), 404
    if order.get("status") == "delivered":
        return jsonify({"message": f"Order {order_id} was already delivered.", "idempotent": True})

    otp_rec = db.delivery_otps.find_one(
        {"company_id": cid, "trip_id": str(trip["_id"]), "order_id": order_id, "used": False, "invalidated": False},
        sort=[("created_at", -1)],
    )
    if not otp_rec:
        return jsonify({"error": "No active OTP found. Request a new delivery OTP first."}), 400

    now = utc_now()
    exp = otp_rec.get("expires_at")
    if exp and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp and exp < now:
        db.delivery_otps.update_one({"_id": otp_rec["_id"]}, {"$set": {"invalidated": True}})
        return jsonify({"error": "OTP has expired. Request a new OTP."}), 400

    if int(otp_rec.get("attempts", 0)) >= int(otp_rec.get("max_attempts", Config.OTP_MAX_ATTEMPTS)):
        db.delivery_otps.update_one({"_id": otp_rec["_id"]}, {"$set": {"invalidated": True}})
        return jsonify({"error": "Maximum OTP retry limit reached. Request a new OTP."}), 429

    if not verify_password(otp_rec["otp_hash"], submitted):
        db.delivery_otps.update_one({"_id": otp_rec["_id"]}, {"$inc": {"attempts": 1}})
        remaining = max(0, int(otp_rec.get("max_attempts", 5)) - int(otp_rec.get("attempts", 0)) - 1)
        return jsonify({"error": f"Invalid OTP. {remaining} attempt(s) remaining."}), 400

    # Atomic single-use OTP consume!
    res = db.delivery_otps.update_one(
        {"_id": otp_rec["_id"], "used": False},
        {"$set": {"used": True, "verified_at": now}},
    )
    if res.modified_count == 0:
        return jsonify({"error": "OTP has already been used."}), 409

    # Mark order otp_verified -> delivered & update route stop + driver completed count
    db.orders.update_one(
        {"company_id": cid, "order_id": order_id},
        {"$set": {"status": "delivered", "otp_verified": True, "otp_verified_at": now, "delivered_at": now, "updated_at": now}},
    )
    if trip.get("route_id") and to_object_id(trip["route_id"]):
        rt = db.routes.find_one({"_id": to_object_id(trip["route_id"])})
        if rt:
            stops = rt.get("stops", [])
            for s in stops:
                if s.get("order_id") == order_id:
                    s["status"] = "delivered"
                    s["otp_verified"] = True
                    s["completed_at"] = now.isoformat()
            db.routes.update_one({"_id": rt["_id"]}, {"$set": {"stops": stops, "updated_at": now}})

    db.drivers.update_one({"_id": to_object_id(trip["driver_id"])}, {"$inc": {"completed_deliveries": 1}})
    _record_event(db, cid, str(trip["_id"]), "otp_verified_delivery", f"Order {order_id} OTP-verified and marked Delivered.", order_id)
    push_notification(cid, f"Delivery confirmed (OTP): {order_id}", f"{order_id} on {trip['trip_code']} verified and delivered.", "success", "delivery", ["admin", "warehouse_manager"], trip.get("warehouse_id"), link_path=f"/overview?trip_id={trip['trip_code']}")
    return jsonify({"message": f"OTP verified. Order {order_id} marked Delivered.", "status": "delivered"})


# ---------- 8. MARK ORDER FAILED (EXACT 7 REASONS) & REPORT TRIP FAILURE ----------
@trip_bp.post("/trips/<trip_id>/orders/<order_id>/fail")
@require_roles("driver", require_company=True)
def fail_delivery_order(trip_id, order_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip or str(trip.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Authorized trip not found."}), 403
    if trip.get("status") != "in_transit":
        return jsonify({"error": "Trip must be 'in_transit' to mark a delivery failed."}), 409

    if request.content_type and "multipart/form-data" in request.content_type:
        reason = str(request.form.get("reason", "")).strip()
        notes = str(request.form.get("notes", "")).strip()
        photo = request.files.get("photo")
    else:
        data = request.get_json(silent=True) or {}
        reason = str(data.get("reason", "")).strip()
        notes = str(data.get("notes", "")).strip()
        photo = None

    if reason not in FAILURE_REASONS:
        return jsonify({"error": f"Select a valid failure reason: {', '.join(FAILURE_REASONS)}."}), 400

    photo_meta = None
    if photo and photo.filename:
        raw = photo.read()
        if raw and len(raw) <= Config.MAX_UPLOAD_SIZE_BYTES:
            fid = get_gridfs().put(raw, filename=photo.filename, content_type=photo.mimetype or "image/jpeg", metadata={"company_id": cid, "trip_id": str(trip["_id"]), "order_id": order_id, "kind": "failed_delivery_photo"})
            photo_meta = {"file_id": str(fid), "filename": photo.filename}

    now = utc_now()
    db.orders.update_one(
        {"company_id": cid, "order_id": order_id, "status": {"$ne": "delivered"}},
        {"$set": {"status": "failed", "failure_reason": reason, "failure_notes": notes, "failed_at": now, "failure_photo": photo_meta, "needs_followup": True, "updated_at": now}},
    )
    if trip.get("route_id") and to_object_id(trip["route_id"]):
        rt = db.routes.find_one({"_id": to_object_id(trip["route_id"])})
        if rt:
            stops = rt.get("stops", [])
            for s in stops:
                if s.get("order_id") == order_id:
                    s["status"] = "failed"
                    s["failure_reason"] = reason
                    s["completed_at"] = now.isoformat()
            db.routes.update_one({"_id": rt["_id"]}, {"$set": {"stops": stops, "updated_at": now}})

    db.drivers.update_one({"_id": to_object_id(trip["driver_id"])}, {"$inc": {"failed_deliveries": 1}})
    _record_event(db, cid, str(trip["_id"]), "delivery_failed", f"Order {order_id} failed: {reason}. {notes}".strip(), order_id)
    push_notification(cid, f"Delivery failed: {order_id}", f"{reason} on {trip['trip_code']}.", "error", "delivery", ["admin", "warehouse_manager"], trip.get("warehouse_id"), link_path="/orders")
    return jsonify({"message": f"Order {order_id} marked Failed ({reason}). Other deliveries remain active.", "status": "failed"})


@trip_bp.post("/trips/<trip_id>/report-failure")
@require_roles("driver", require_company=True)
def report_trip_failure(trip_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip or str(trip.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Authorized trip not found."}), 403
    reason = str((request.get_json(silent=True) or {}).get("reason", "")).strip()
    if not reason:
        return jsonify({"error": "A reason is required to report trip failure."}), 400
    now = utc_now()
    db.trips.update_one({"_id": oid}, {"$set": {"status": "failed", "failure_reason": reason, "requires_management_review": True, "updated_at": now}})
    _record_event(db, cid, str(trip["_id"]), "trip_failed", f"Trip failure reported: {reason}")
    push_notification(cid, f"Trip failure: {trip['trip_code']}", reason, "error", "trip", ["admin", "warehouse_manager"], trip.get("warehouse_id"), link_path=f"/overview?trip_id={trip['trip_code']}")
    return jsonify({"message": "Trip failure reported. Management review required for unresolved cargo.", "status": "failed"})


# ---------- 9. COMPLETE DELIVERIES (NO DRIVER OTP REQUIRED) -> RETURN -> SUBMIT VEHICLE -> WM ACCEPT -> ADMIN FINAL CLOSE ----------
@trip_bp.post("/trips/<trip_id>/complete-deliveries")
@require_roles("driver", require_company=True)
def complete_deliveries_direct(trip_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip or str(trip.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Authorized trip not found."}), 403
    if trip.get("delivery_phase_status") == "completed" and trip.get("status") in ("returning_to_warehouse", "vehicle_submitted", "awaiting_final_inspection", "completed"):
        return jsonify({"message": "Delivery phase already completed.", "idempotent": True, "status": trip.get("status"), "trip": _sync_trip_from_route(db, trip)})

    orders = list(db.orders.find({"company_id": cid, "order_id": {"$in": trip.get("order_ids") or []}}))
    progress, completion = _evaluate_delivery_progress_and_completion(trip, orders)
    if not completion["can_complete_deliveries"]:
        return jsonify({
            "error": completion["reason"] or "All assigned deliveries must be successfully completed before ending deliveries.",
            "delivery_progress": progress,
            "completion_eligibility": completion,
        }), 409

    now = utc_now()
    # Keep vehicle & driver assigned until post-trip inspection, handover, WM receipt & Admin final close!
    res = db.trips.update_one(
        {"_id": oid, "company_id": cid, "status": "in_transit"},
        {"$set": {
            "status": "returning_to_warehouse",
            "delivery_phase_status": "completed",
            "deliveries_completed_at": now,
            "route_ended_at": now,
            "tracking_active": True,
            "updated_at": now,
        }},
    )
    if res.modified_count == 0:
        return jsonify({"error": "Trip state changed concurrently. Refresh and retry."}), 409

    if trip.get("vehicle_id") and to_object_id(trip["vehicle_id"]):
        db.vehicles.update_one(
            {"_id": to_object_id(trip["vehicle_id"]), "company_id": cid},
            {"$set": {"status": "returning", "updated_at": now}},
        )

    _record_event(
        db, cid, str(trip["_id"]), "deliveries_completed",
        f"All {progress['delivered_count']}/{progress['total_orders']} deliveries completed. Returning to warehouse.",
    )
    push_notification(
        cid,
        f"Deliveries completed: {trip['trip_code']}",
        f"All {progress['delivered_count']}/{progress['total_orders']} deliveries completed. Driver is returning to warehouse for post-trip inspection & handover.",
        "success",
        "return",
        ["admin", "warehouse_manager"],
        trip.get("warehouse_id"),
        link_path=f"/overview?trip_id={trip['trip_code']}",
    )
    log_activity("deliveries_completed", "trip", str(oid), f"Completed {progress['label']} deliveries on {trip['trip_code']}")
    return jsonify({
        "message": "Delivery phase completed — return to your assigned warehouse for post-trip inspection and handover.",
        "status": "returning_to_warehouse",
        "delivery_phase_status": "completed",
        "trip": _sync_trip_from_route(db, db.trips.find_one({"_id": oid, "company_id": cid})),
    })


@trip_bp.post("/trips/<trip_id>/end-route")
@require_roles("driver", require_company=True)
def end_delivery_route(trip_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip or str(trip.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Authorized trip not found."}), 403
    if trip.get("status") != "in_transit":
        return jsonify({"error": f"Trip must be 'in_transit' to end delivery route (current: '{trip.get('status')}')."}), 409

    orders = list(db.orders.find({"company_id": cid, "order_id": {"$in": trip.get("order_ids") or []}}))
    progress, _ = _evaluate_delivery_progress_and_completion(trip, orders)
    if progress["pending_count"] > 0:
        return jsonify({"error": f"Resolve all {progress['pending_count']} remaining delivery order(s) before ending the route."}), 409

    now = utc_now()
    updates = {"status": "returning_to_warehouse", "route_ended_at": now, "tracking_active": True, "updated_at": now}
    if progress["all_delivered_successfully"]:
        updates["delivery_phase_status"] = "completed"
        updates["deliveries_completed_at"] = now
    db.trips.update_one({"_id": oid}, {"$set": updates})
    if trip.get("vehicle_id") and to_object_id(trip["vehicle_id"]):
        db.vehicles.update_one({"_id": to_object_id(trip["vehicle_id"])}, {"$set": {"status": "returning", "updated_at": now}})
    summary_txt = "All stops completed. Driver returning to assigned warehouse." if progress["all_delivered_successfully"] else "All stops resolved (with failed deliveries for return). Driver returning to assigned warehouse."
    _record_event(db, cid, str(trip["_id"]), "returning_to_warehouse", summary_txt)
    push_notification(cid, f"Returning to warehouse: {trip['trip_code']}", summary_txt, "info", "return", ["admin", "warehouse_manager"], trip.get("warehouse_id"), link_path=f"/overview?trip_id={trip['trip_code']}")
    return jsonify({"message": "Route ended. Return to your assigned warehouse and submit the vehicle.", "status": "returning_to_warehouse"})


@trip_bp.post("/trips/<trip_id>/submit-vehicle")
@require_roles("driver", require_company=True)
def submit_vehicle(trip_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip or str(trip.get("driver_id")) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Authorized trip not found."}), 403
    if trip.get("status") != "returning_to_warehouse":
        return jsonify({"error": "Select 'End Delivery Route' before submitting the vehicle."}), 409

    data = request.get_json(silent=True) or {}
    post_insp = db.vehicle_inspections.find_one({"company_id": cid, "$or": [{"trip_id": str(trip["_id"])}, {"route_id": str(trip.get("route_id"))}], "stage": "post_delivery"})
    if not post_insp:
        return jsonify({"error": "Upload your post-trip vehicle inspection photos before submitting the vehicle."}), 409

    returned_orders = data.get("returned_order_ids") or []
    odometer = safe_float(data.get("odometer_km"))
    remarks = str(data.get("remarks", "")).strip()
    now = utc_now()

    ret_doc = {
        "company_id": cid,
        "trip_id": str(trip["_id"]),
        "trip_code": trip["trip_code"],
        "warehouse_id": trip.get("warehouse_id"),
        "vehicle_id": trip.get("vehicle_id"),
        "driver_id": trip.get("driver_id"),
        "returned_order_ids": returned_orders,
        "odometer_km": odometer,
        "driver_remarks": remarks,
        "wm_received": False,
        "admin_final_approved": False,
        "submitted_at": now,
        "created_at": now,
    }
    db.vehicle_returns.update_one({"company_id": cid, "trip_id": str(trip["_id"])}, {"$set": ret_doc}, upsert=True)
    db.trips.update_one({"_id": oid}, {"$set": {"status": "vehicle_submitted", "tracking_active": False, "vehicle_submitted_at": now, "updated_at": now}})
    db.vehicles.update_one({"_id": to_object_id(trip["vehicle_id"])}, {"$set": {"status": "awaiting_inspection", "updated_at": now}})
    _record_event(db, cid, str(trip["_id"]), "vehicle_submitted", f"Driver submitted vehicle with {len(returned_orders)} returned order(s).")
    push_notification(cid, f"Vehicle submitted: {trip['trip_code']}", "Awaiting Warehouse Manager physical receipt & inspection.", "info", "return", ["admin", "warehouse_manager"], trip.get("warehouse_id"), link_path="/inspections")
    return jsonify({"message": "Vehicle submitted. Awaiting Warehouse Manager receipt and final inspection.", "status": "vehicle_submitted"})


@trip_bp.post("/trips/<trip_id>/wm-receive-vehicle")
@require_roles("warehouse_manager", "admin", require_company=True)
def wm_receive_vehicle(trip_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip:
        return jsonify({"error": "Trip not found."}), 404
    allowed_wh = get_allowed_warehouse_ids()
    if allowed_wh is not None and str(trip.get("warehouse_id", "")) not in allowed_wh:
        return jsonify({"error": "Trip belongs to an unassigned warehouse."}), 403
    if trip.get("status") != "vehicle_submitted":
        return jsonify({"error": "Vehicle must be submitted by driver first."}), 409

    data = request.get_json(silent=True) or {}
    notes = str(data.get("notes", "")).strip()
    defects_found = bool(data.get("defects_found", False))
    now = utc_now()

    db.vehicle_returns.update_one(
        {"company_id": cid, "trip_id": str(trip["_id"])},
        {"$set": {
            "wm_received": True,
            "wm_received_by": g.current_user.get("name", ""),
            "wm_received_at": now,
            "wm_notes": notes,
            "defects_found": defects_found,
        }},
    )
    # Mark returned orders cleanly
    ret = db.vehicle_returns.find_one({"company_id": cid, "trip_id": str(trip["_id"])}) or {}
    for roid in (ret.get("returned_order_ids") or []):
        db.orders.update_one({"company_id": cid, "order_id": roid}, {"$set": {"status": "returned", "updated_at": now}})

    db.trips.update_one({"_id": oid}, {"$set": {"status": "awaiting_final_inspection", "wm_received_at": now, "updated_at": now}})
    _record_event(db, cid, str(trip["_id"]), "wm_vehicle_received", f"Warehouse Manager received vehicle (defects={defects_found}).")
    push_notification(cid, f"Vehicle received: {trip['trip_code']}", "Awaiting Admin final inspection approval to close trip.", "info", "inspection", ["admin"], trip.get("warehouse_id"), link_path="/inspections")
    return jsonify({"message": "Vehicle receipt confirmed. Submitted to Admin for final inspection approval.", "status": "awaiting_final_inspection"})


@trip_bp.post("/trips/<trip_id>/admin-close")
@require_roles("admin", require_company=True)
def admin_close_trip(trip_id):
    db = get_db()
    cid = g.current_company_id
    oid = to_object_id(trip_id)
    trip = db.trips.find_one({"_id": oid, "company_id": cid}) if oid else None
    if not trip:
        return jsonify({"error": "Trip not found."}), 404
    if trip.get("status") == "completed":
        return jsonify({"message": "Trip already closed.", "idempotent": True})
    if trip.get("status") != "awaiting_final_inspection":
        return jsonify({"error": "Warehouse Manager receipt must precede Admin final trip closure."}), 409

    data = request.get_json(silent=True) or {}
    keep_vehicle_unavailable = bool(data.get("keep_vehicle_unavailable", False))
    notes = str(data.get("notes", "")).strip()
    ret = db.vehicle_returns.find_one({"company_id": cid, "trip_id": str(trip["_id"])}) or {}
    has_defects = keep_vehicle_unavailable or bool(ret.get("defects_found", False))
    now = utc_now()

    db.vehicle_returns.update_one({"company_id": cid, "trip_id": str(trip["_id"])}, {"$set": {"admin_final_approved": True, "admin_approved_by": g.current_user.get("name", ""), "admin_approved_at": now, "admin_notes": notes}})
    db.trips.update_one({"_id": oid}, {"$set": {"status": "completed", "completed_at": now, "tracking_active": False, "updated_at": now}})
    if trip.get("route_id") and to_object_id(trip["route_id"]):
        db.routes.update_one({"_id": to_object_id(trip["route_id"])}, {"$set": {"status": "completed", "completed_at": now, "tracking_active": False, "updated_at": now}})

    veh_new_status = "unavailable" if has_defects else "available"
    db.vehicles.update_one({"_id": to_object_id(trip["vehicle_id"])}, {"$set": {"status": veh_new_status, "current_trip_id": None, "updated_at": now}})
    db.drivers.update_one({"_id": to_object_id(trip["driver_id"])}, {"$set": {"availability": "available", "updated_at": now}})

    # Persist driver trip statement
    orders = list(db.orders.find({"company_id": cid, "order_id": {"$in": trip.get("order_ids") or []}}))
    delivered_n = sum(1 for o in orders if o.get("status") == "delivered")
    failed_n = sum(1 for o in orders if o.get("status") == "failed")
    stmt_doc = {
        "company_id": cid,
        "trip_id": str(trip["_id"]),
        "trip_code": trip["trip_code"],
        "driver_id": trip.get("driver_id"),
        "vehicle_id": trip.get("vehicle_id"),
        "warehouse_id": trip.get("warehouse_id"),
        "departure_at": trip.get("started_at"),
        "returned_at": now,
        "assigned_orders": len(orders),
        "delivered_count": delivered_n,
        "failed_count": failed_n,
        "distance_km": trip.get("distance_km", 0.0),
        "duration_min": trip.get("duration_min", 0.0),
        "toll_charges": trip.get("toll_charges"),
        "toll_status": trip.get("toll_status", "unavailable"),
        "status": "completed",
        "created_at": now,
    }
    db.trip_statements.update_one({"company_id": cid, "trip_id": str(trip["_id"])}, {"$set": stmt_doc}, upsert=True)
    _record_event(db, cid, str(trip["_id"]), "trip_completed", f"Trip closed by Admin. Vehicle status -> {veh_new_status}.")
    push_notification(cid, f"Trip completed: {trip['trip_code']}", f"Closed by Admin. {delivered_n}/{len(orders)} delivered. Vehicle {veh_new_status}.", "success", "trip", ["admin", "warehouse_manager", "driver"], trip.get("warehouse_id"), link_path="/invoices")
    return jsonify({"message": f"Trip closed. Vehicle marked '{veh_new_status}'.", "status": "completed", "vehicle_status": veh_new_status})


# ---------- 10. DRIVER TRIP STATEMENTS (PDF) ----------
@trip_bp.get("/statements")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def list_statements():
    db = get_db()
    cid = g.current_company_id
    q: dict = {"company_id": cid}
    if g.current_role == "driver":
        q["driver_id"] = str(g.current_user.get("driver_id") or "")
    elif g.current_role == "warehouse_manager":
        q["warehouse_id"] = {"$in": list(get_allowed_warehouse_ids() or [])}
    items = list(db.trip_statements.find(q).sort("created_at", -1).limit(50))
    return jsonify({"statements": serialize_doc(items)})


@trip_bp.get("/statements/<trip_id>/pdf")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def download_statement_pdf(trip_id):
    db = get_db()
    cid = g.current_company_id
    stmt = db.trip_statements.find_one({"company_id": cid, "trip_id": trip_id})
    trip = db.trips.find_one({"_id": to_object_id(trip_id), "company_id": cid}) if to_object_id(trip_id) else None
    if not stmt and not trip:
        return jsonify({"error": "Trip statement not found."}), 404
    target_driver = (stmt or trip).get("driver_id")
    if g.current_role == "driver" and str(target_driver) != str(g.current_user.get("driver_id") or ""):
        return jsonify({"error": "Drivers can only download their own trip statements."}), 403

    data = stmt or trip
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=f"Trip Statement {data.get('trip_code', '')}")
    styles = getSampleStyleSheet()
    story = [
        Paragraph("RouteMind — Driver Trip Statement", styles["Title"]),
        Paragraph(f"Trip: <b>{data.get('trip_code', '')}</b> &nbsp;|&nbsp; Status: {data.get('status', '')} &nbsp;|&nbsp; Generated: {format_ist(utc_now())}", styles["Normal"]),
        Spacer(1, 12),
    ]
    rows = [
        ["Field", "Value"],
        ["Departure", format_ist(data.get("departure_at") or data.get("started_at")) if (data.get("departure_at") or data.get("started_at")) else "—"],
        ["Returned", format_ist(data.get("returned_at") or data.get("completed_at")) if (data.get("returned_at") or data.get("completed_at")) else "—"],
        ["Assigned Orders", str(data.get("assigned_orders") or len(data.get("order_ids") or []))],
        ["Delivered / Failed", f"{data.get('delivered_count', 0)} / {data.get('failed_count', 0)}"],
        ["Distance (km)", str(data.get("distance_km", 0))],
        ["Duration (min)", str(data.get("duration_min", 0))],
        ["Toll Charges", f"INR {data['toll_charges']:.2f} (verified)" if data.get("toll_charges") is not None else "Toll information unavailable"],
    ]
    t = Table(rows, colWidths=[220, 260])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#203B32")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#DFE5DF")),
        ("PADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(t)
    story.append(Spacer(1, 10))
    story.append(Paragraph("Note: This operational statement excludes unrelated company-wide billing data.", styles["Normal"]))
    doc.build(story)
    buf.seek(0)
    return Response(buf.getvalue(), mimetype="application/pdf", headers={"Content-Disposition": f"attachment; filename=statement_{data.get('trip_code', 'trip')}.pdf"})
