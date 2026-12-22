import csv
import io
from flask import Blueprint, request, jsonify, g, Response
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from app.extensions import get_db
from app.middleware.auth import require_roles, log_activity, get_allowed_warehouse_ids
from app.optimization.cost_model import cost_assumptions_doc
from app.utils.helpers import serialize_doc, to_object_id, utc_now, format_ist, safe_ratio_pct

analytics_bp = Blueprint("analytics", __name__, url_prefix="/api")


@analytics_bp.get("/dashboard/summary")
@require_roles("admin", "warehouse_manager", "driver", require_company=True)
def dashboard_summary():
    """Company & warehouse dashboard KPIs (NO CO2 / NO Maintenance / NO Risk Zones)."""
    db = get_db()
    cid = g.current_company_id
    allowed_wh = get_allowed_warehouse_ids()
    run_id = request.args.get("run_id")

    wh_q: dict = {"company_id": cid}
    veh_q: dict = {"company_id": cid}
    drv_q: dict = {"company_id": cid}
    ord_q: dict = {"company_id": cid}
    trip_q: dict = {"company_id": cid}
    rt_q: dict = {"company_id": cid, "status": {"$in": ["planned", "dispatched", "in_transit"]}}
    if allowed_wh is not None:
        wh_list = list(allowed_wh)
        wh_q["_id"] = {"$in": [to_object_id(w) for w in wh_list if to_object_id(w)]}
        veh_q["warehouse_id"] = {"$in": wh_list}
        drv_q["warehouse_id"] = {"$in": wh_list}
        trip_q["warehouse_id"] = {"$in": wh_list}
        rt_q["warehouse_id"] = {"$in": wh_list}

    warehouses = list(db.warehouses.find(wh_q))
    vehicles = list(db.vehicles.find(veh_q))
    drivers = list(db.drivers.find(drv_q))
    orders = list(db.orders.find(ord_q))
    if allowed_wh is not None:
        wh_set = set(allowed_wh)
        orders = [o for o in orders if (o.get("assigned_warehouse_id") in wh_set or o.get("warehouse_id") in wh_set or not o.get("assigned_warehouse_id"))]
    trips = list(db.trips.find(trip_q))
    active_routes = list(db.routes.find(rt_q))
    latest_run = db.optimization_runs.find_one({"_id": to_object_id(run_id), "company_id": cid}) if (run_id and to_object_id(run_id)) else db.optimization_runs.find_one({"company_id": cid}, sort=[("created_at", -1)])
    recent_logs = list(db.activity_logs.find({"company_id": cid}).sort("created_at", -1).limit(10))

    total_cap = sum(float(v.get("max_weight_kg", 0) or 0) for v in vehicles if v.get("status") != "inactive")
    total_cargo_weight = sum(float(o.get("weight_kg", 0) or 0) for o in orders)
    pending_orders = sum(1 for o in orders if o.get("status") in ("pending", "validated", "ready", "ready_for_dispatch", "unassigned"))
    assigned_orders = sum(1 for o in orders if o.get("status") in ("assigned", "dispatched", "in_transit"))
    delivered_orders = sum(1 for o in orders if o.get("status") in ("delivered", "otp_verified"))
    failed_orders = sum(1 for o in orders if o.get("status") == "failed")

    available_vehicles = sum(1 for v in vehicles if v.get("status") == "available")
    on_delivery_vehicles = sum(1 for v in vehicles if v.get("status") in ("assigned", "dispatched", "on_delivery", "returning"))
    breakdown_vehicles = sum(1 for v in vehicles if v.get("status") == "breakdown")

    available_drivers = sum(1 for d in drivers if d.get("availability") == "available")
    drivers_on_trip = sum(1 for d in drivers if d.get("availability") in ("on_trip", "on_duty"))
    drivers_on_rest = sum(1 for d in drivers if d.get("availability") == "on_rest")

    active_trips = sum(1 for t in trips if t.get("status") in ("dispatched", "in_transit", "resting", "returning_to_warehouse", "recovery_in_progress"))
    completed_trips = sum(1 for t in trips if t.get("status") == "completed")
    pending_inspections = db.vehicle_inspections.count_documents({"company_id": cid, "verification_status": "pending"})

    run_sum = latest_run.get("summary", {}) if latest_run else {}
    comp = latest_run.get("comparison", {}) if latest_run else {}
    base_sum = latest_run.get("baseline_summary", {}) if latest_run else {}

    wh_stats = []
    for w in warehouses:
        wid = str(w["_id"])
        w_vehs = [v for v in vehicles if str(v.get("warehouse_id")) == wid]
        w_routes = [r for r in active_routes if str(r.get("warehouse_id")) == wid]
        wh_stats.append({
            "id": wid,
            "warehouse_code": w.get("warehouse_code", ""),
            "name": w.get("name", ""),
            "locality": w.get("locality", w.get("city", "")),
            "status": w.get("status", "active"),
            "color": w.get("color", "#203B32"),
            "trucks_total": len(w_vehs),
            "trucks_available": sum(1 for v in w_vehs if v.get("status") == "available"),
            "distance_km": round(sum(r.get("distance_km", 0) for r in w_routes), 2),
            "orders_assigned": sum(r.get("stop_count", 0) for r in w_routes),
            "weight_kg": round(sum(r.get("assigned_weight_kg", 0) for r in w_routes), 2),
        })

    veh_util = []
    route_by_vid = {str(r.get("vehicle_id")): r for r in active_routes}
    for v in vehicles:
        vid = str(v["_id"])
        r = route_by_vid.get(vid)
        w = float(r.get("assigned_weight_kg", 0) or 0) if r else 0.0
        cap = float(v.get("max_weight_kg", 0) or 0)
        veh_util.append({
            "vehicle_code": v.get("vehicle_code", ""),
            "assigned_weight_kg": round(w, 1),
            "max_weight_kg": cap,
            "utilization_pct": safe_ratio_pct(w, cap),
            "status": v.get("status", "available"),
            "ownership_type": v.get("ownership_type", "company_owned"),
            "color": v.get("color", "#3B5C4E"),
        })

    return jsonify({
        "kpis": {
            "total_companies": db.companies.count_documents({}) if g.current_role == "admin" else 1,
            "pending_registrations": db.registration_requests.count_documents({"status": "pending_verification"}) if g.current_role == "admin" else 0,
            "approved_managers": db.users.count_documents({"company_id": cid, "role": "warehouse_manager", "is_active": True}),
            "total_warehouses": len(warehouses),
            "total_vehicles": len(vehicles),
            "available_vehicles": available_vehicles,
            "active_vehicles": on_delivery_vehicles,
            "breakdown_vehicles": breakdown_vehicles,
            "total_drivers": len(drivers),
            "available_drivers": available_drivers,
            "drivers_on_trip": drivers_on_trip,
            "drivers_on_rest": drivers_on_rest,
            "total_orders": len(orders),
            "pending_orders": pending_orders,
            "assigned_orders": assigned_orders,
            "completed_deliveries": delivered_orders,
            "failed_deliveries": failed_orders,
            "active_trips": active_trips,
            "completed_trips": completed_trips,
            "pending_inspections": pending_inspections,
            "total_cargo_weight_kg": round(total_cargo_weight, 1),
            "total_fleet_capacity_kg": round(total_cap, 1),
            "fleet_utilization_pct": run_sum.get("fleet_utilization_pct", safe_ratio_pct(total_cargo_weight, total_cap)),
            "total_distance_km": run_sum.get("total_distance_km", 0.0),
            "estimated_fuel_l": run_sum.get("total_fuel_l", 0.0),
            "estimated_cost": run_sum.get("total_cost", 0.0),
            "total_toll_charges": run_sum.get("total_toll_charges"),
            "toll_status": run_sum.get("toll_status", "unavailable"),
            "cost_savings": comp.get("cost_saved") if comp.get("coverage_comparable") else None,
            "distance_savings_km": comp.get("distance_saved_km") if comp.get("coverage_comparable") else None,
            "distance_reduction_pct": comp.get("distance_reduction_pct") if comp.get("coverage_comparable") else None,
            "fuel_savings_l": comp.get("fuel_saved_l") if comp.get("coverage_comparable") else None,
            "savings_suppressed": bool(comp.get("savings_suppressed", not comp.get("coverage_comparable", False))),
        },
        "warehouse_performance": wh_stats,
        "vehicle_utilization": veh_util,
        "comparison": comp,
        "baseline_summary": base_sum,
        "optimized_summary": run_sum,
        "latest_run": serialize_doc(latest_run),
        "recent_activities": serialize_doc(recent_logs),
        "assumptions": cost_assumptions_doc(),
    })


def _build_filtered_report(db, cid: str):
    """Build 3-level reports (overall / warehouse / trip) with zero CO2 fields."""
    level = str(request.args.get("level", "overall")).lower()
    wh_id = request.args.get("warehouse_id")
    trip_id = request.args.get("trip_id")
    vehicle_id = request.args.get("vehicle_id")
    driver_id = request.args.get("driver_id")

    allowed_wh = get_allowed_warehouse_ids()
    ord_q: dict = {"company_id": cid}
    trip_q: dict = {"company_id": cid}
    rt_q: dict = {"company_id": cid}

    if allowed_wh is not None:
        wh_list = list(allowed_wh)
        trip_q["warehouse_id"] = {"$in": wh_list}
        rt_q["warehouse_id"] = {"$in": wh_list}
        ord_q["assigned_warehouse_id"] = {"$in": wh_list}
    if wh_id:
        trip_q["warehouse_id"] = wh_id
        rt_q["warehouse_id"] = wh_id
        ord_q["$or"] = [{"assigned_warehouse_id": wh_id}, {"warehouse_id": wh_id}]
    if trip_id and to_object_id(trip_id):
        trip_q["_id"] = to_object_id(trip_id)
        rt_q["trip_id"] = trip_id
        ord_q["trip_id"] = trip_id
    if vehicle_id:
        trip_q["vehicle_id"] = vehicle_id
        rt_q["vehicle_id"] = vehicle_id
    if driver_id:
        trip_q["driver_id"] = driver_id
        rt_q["driver_id"] = driver_id

    orders = list(db.orders.find(ord_q))
    trips = list(db.trips.find(trip_q).sort("created_at", -1))
    routes = list(db.routes.find(rt_q).sort("created_at", -1))
    breakdowns = list(db.breakdowns.find({"company_id": cid}))
    latest_run = db.optimization_runs.find_one({"company_id": cid}, sort=[("created_at", -1)])

    verified_tolls = [t.get("toll_charges") for t in trips if t.get("toll_charges") is not None]
    total_toll = round(sum(verified_tolls), 2) if verified_tolls else None

    return {
        "level": level,
        "filters": {"warehouse_id": wh_id, "trip_id": trip_id, "vehicle_id": vehicle_id, "driver_id": driver_id},
        "metrics": {
            "total_orders": len(orders),
            "completed_deliveries": sum(1 for o in orders if o.get("status") in ("delivered", "otp_verified")),
            "failed_deliveries": sum(1 for o in orders if o.get("status") == "failed"),
            "pending_deliveries": sum(1 for o in orders if o.get("status") not in ("delivered", "otp_verified", "failed", "cancelled")),
            "total_trips": len(trips),
            "total_distance_km": round(sum(float(r.get("distance_km", 0) or 0) for r in routes), 2),
            "total_fuel_l": round(sum(float(r.get("fuel_consumption_l", 0) or 0) for r in routes), 2),
            "total_fuel_cost": round(sum(float(r.get("fuel_cost", 0) or 0) for r in routes), 2),
            "total_toll_charges": total_toll,
            "toll_status": "verified" if total_toll is not None else "unavailable",
            "total_transportation_cost": round(sum(float(r.get("incremental_trip_cost", 0) or 0) for r in routes), 2),
            "breakdown_recovery_cost": round(sum(max(0.0, float(b.get("additional_cost", 0) or 0)) for b in breakdowns), 2),
        },
        "latest_run": serialize_doc(latest_run),
        "trips": serialize_doc(trips),
        "routes": serialize_doc(routes),
        "breakdown_stats": {
            "total_breakdowns": len(breakdowns),
            "resolved": sum(1 for b in breakdowns if b.get("resolved")),
            "recovery_additional_cost": round(sum(max(0.0, float(b.get("additional_cost", 0) or 0)) for b in breakdowns), 2),
        },
        "assumptions": cost_assumptions_doc(),
        "generated_at_ist": format_ist(utc_now()),
    }


@analytics_bp.get("/reports/analytics")
@require_roles("admin", "warehouse_manager", require_company=True)
def reports_analytics():
    return jsonify(_build_filtered_report(get_db(), g.current_company_id))


@analytics_bp.get("/reports/export/csv")
@require_roles("admin", "warehouse_manager", require_company=True)
def export_report_csv():
    data = _build_filtered_report(get_db(), g.current_company_id)
    m = data["metrics"]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["RouteMind Delivery & Transportation Report"])
    w.writerow(["Report Level", data["level"]])
    w.writerow(["Generated (IST)", data["generated_at_ist"]])
    w.writerow(["Total Orders", m["total_orders"]])
    w.writerow(["Completed / Failed / Pending", f"{m['completed_deliveries']} / {m['failed_deliveries']} / {m['pending_deliveries']}"])
    w.writerow(["Total Trips", m["total_trips"]])
    w.writerow(["Total Travel Distance (km)", m["total_distance_km"]])
    w.writerow(["Estimated Fuel Consumption (L)", m["total_fuel_l"]])
    w.writerow(["Estimated Fuel Cost (INR)", m["total_fuel_cost"]])
    w.writerow(["Toll Charges (INR)", m["total_toll_charges"] if m["total_toll_charges"] is not None else "Toll information unavailable"])
    w.writerow(["Total Transportation Cost (INR)", m["total_transportation_cost"]])
    w.writerow(["Breakdown Recovery Cost (INR)", m["breakdown_recovery_cost"]])
    w.writerow([])
    w.writerow(["Trip Code", "Vehicle", "Warehouse", "Driver", "Stops", "Weight (kg)", "Capacity (kg)", "Util (%)", "Distance (km)", "Fuel (L)", "Tolls (INR)", "Total Cost (INR)", "Status"])
    for r in data["routes"]:
        w.writerow([
            r.get("trip_code", ""), r.get("vehicle_code", ""), r.get("warehouse_name", ""), r.get("driver_name", ""),
            r.get("stop_count", 0), r.get("assigned_weight_kg", 0), r.get("max_weight_kg", 0), r.get("utilization_pct", 0),
            r.get("distance_km", 0), r.get("fuel_consumption_l", 0),
            r.get("toll_charges") if r.get("toll_charges") is not None else "Toll information unavailable",
            r.get("incremental_trip_cost", 0), r.get("status", ""),
        ])
    log_activity("report_exported_csv", "report", data["level"], f"Exported CSV ({data['level']})")
    return Response(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename=routemind_report_{data['level']}.csv"})


@analytics_bp.get("/reports/export/pdf")
@require_roles("admin", "warehouse_manager", require_company=True)
def export_report_pdf():
    data = _build_filtered_report(get_db(), g.current_company_id)
    m = data["metrics"]
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title="RouteMind Report")
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"RouteMind — {data['level'].title()} Transportation Report", styles["Title"]),
        Paragraph(f"Company: {(g.current_company or {}).get('name', '')} &nbsp;|&nbsp; Generated: {data['generated_at_ist']}", styles["Normal"]),
        Spacer(1, 12),
    ]
    rows = [
        ["Metric", "Value"],
        ["Total Orders (Completed / Failed / Pending)", f"{m['total_orders']} ({m['completed_deliveries']} / {m['failed_deliveries']} / {m['pending_deliveries']})"],
        ["Total Trips", str(m["total_trips"])],
        ["Total Travel Distance (km)", str(m["total_distance_km"])],
        ["Estimated Fuel Consumption (L)", str(m["total_fuel_l"])],
        ["Estimated Fuel Cost (INR)", f"{m['total_fuel_cost']:.2f}"],
        ["Toll Charges", f"INR {m['total_toll_charges']:.2f}" if m["total_toll_charges"] is not None else "Toll information unavailable"],
        ["Total Transportation Cost (INR)", f"{m['total_transportation_cost']:.2f}"],
        ["Breakdown Recovery Cost (INR)", f"{m['breakdown_recovery_cost']:.2f}"],
    ]
    tbl = Table(rows, colWidths=[260, 220])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#203B32")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#DFE5DF")),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 12))
    story.append(Paragraph("Note: Planned estimates are clearly separated from actual recorded trip outcomes. Toll charges are included only when verified.", styles["Normal"]))
    doc.build(story)
    buf.seek(0)
    log_activity("report_exported_pdf", "report", data["level"], f"Exported PDF ({data['level']})")
    return Response(buf.getvalue(), mimetype="application/pdf", headers={"Content-Disposition": f"attachment; filename=routemind_report_{data['level']}.pdf"})


@analytics_bp.post("/simulations")
@require_roles("admin", "warehouse_manager", require_company=True)
def save_simulation_record():
    data = request.get_json(silent=True) or {}
    db = get_db()
    doc = {
        "company_id": g.current_company_id,
        "trip_id": data.get("trip_id"),
        "route_id": data.get("route_id"),
        "label": str(data.get("label", "Trip Simulation")).strip(),
        "is_simulation": True,
        "speed_multiplier": data.get("speed_multiplier", 1),
        "delivered_count": int(data.get("delivered_count", 0) or 0),
        "total_orders": int(data.get("total_orders", 0) or 0),
        "total_distance_km": float(data.get("total_distance_km", 0) or 0),
        "events": data.get("events", [])[:50],
        "created_by": g.current_user_id,
        "created_at": utc_now(),
    }
    res = db.simulations.insert_one(doc)
    doc["_id"] = res.inserted_id
    return jsonify({"simulation": serialize_doc(doc)}), 201


@analytics_bp.get("/simulations")
@require_roles("admin", "warehouse_manager", require_company=True)
def list_simulations():
    db = get_db()
    items = list(db.simulations.find({"company_id": g.current_company_id}).sort("created_at", -1).limit(20))
    return jsonify({"simulations": serialize_doc(items)})
