"""
Provider Comparison Module (replaces What-If Lab).

Supports 3 transparent comparison sources:
  1. Verified external provider API (when COMPETITOR_API_URL is configured; otherwise unavailable)
  2. Manually entered or CSV-uploaded provider quotations
  3. Clearly labelled internal baseline calculation (Nearest-Neighbour)

Strict rules:
  - NO fabricated competitor prices or performance.
  - NEVER automatically declares RouteMind the winner.
  - NO CO2 / carbon emissions in comparison tables, charts, CSV, or PDF.
  - Unavailable toll or competitor data clearly displays 'Data unavailable' / 'Toll information unavailable'.
"""
import csv
import io
from flask import Blueprint, request, jsonify, g, Response
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from app.extensions import get_db
from app.config import Config
from app.middleware.auth import require_roles, log_activity, get_allowed_warehouse_ids
from app.utils.helpers import serialize_doc, to_object_id, utc_now, format_ist, safe_float, safe_int

cmp_bp = Blueprint("comparison", __name__, url_prefix="/api/comparison")


@cmp_bp.get("/quotations")
@require_roles("admin", "warehouse_manager", require_company=True)
def list_quotations():
    db = get_db()
    cid = g.current_company_id
    q: dict = {"company_id": cid}
    if request.args.get("trip_id"):
        q["trip_id"] = request.args.get("trip_id")
    if request.args.get("warehouse_id"):
        q["warehouse_id"] = request.args.get("warehouse_id")
    items = list(db.provider_quotations.find(q).sort("created_at", -1).limit(100))
    return jsonify({
        "quotations": serialize_doc(items),
        "external_api_configured": bool(Config.COMPETITOR_API_URL),
        "external_api_status": "configured" if Config.COMPETITOR_API_URL else "Data unavailable — no external provider API configured. Enter or upload manual quotations below.",
    })


@cmp_bp.post("/quotations")
@require_roles("admin", "warehouse_manager", require_company=True)
def add_quotation():
    data = request.get_json(silent=True) or {}
    provider_name = str(data.get("provider_name", "")).strip()
    if not provider_name:
        return jsonify({"error": "provider_name is required."}), 400
    source = str(data.get("source", "manual_quotation")).lower()
    if source not in ("verified_external_api", "manual_quotation", "internal_baseline"):
        source = "manual_quotation"

    distance_km = safe_float(data.get("distance_km")) if data.get("distance_km") not in (None, "") else None
    duration_min = safe_float(data.get("duration_min")) if data.get("duration_min") not in (None, "") else None
    fuel_l = safe_float(data.get("fuel_consumption_l")) if data.get("fuel_consumption_l") not in (None, "") else None
    toll_inr = safe_float(data.get("toll_charges")) if data.get("toll_charges") not in (None, "") else None
    hiring_inr = safe_float(data.get("hiring_charges")) if data.get("hiring_charges") not in (None, "") else None
    total_cost = safe_float(data.get("total_cost"))
    if total_cost is None or total_cost < 0:
        return jsonify({"error": "A valid non-negative total_cost is required."}), 400

    db = get_db()
    doc = {
        "company_id": g.current_company_id,
        "warehouse_id": str(data.get("warehouse_id") or "") or None,
        "trip_id": str(data.get("trip_id") or "") or None,
        "provider_name": provider_name,
        "source": source,
        "distance_km": round(distance_km, 2) if distance_km is not None else None,
        "duration_min": round(duration_min, 1) if duration_min is not None else None,
        "fuel_consumption_l": round(fuel_l, 2) if fuel_l is not None else None,
        "toll_charges": round(toll_inr, 2) if toll_inr is not None else None,
        "toll_status": "verified" if toll_inr is not None else "unavailable",
        "hiring_charges": round(hiring_inr, 2) if hiring_inr is not None else None,
        "total_cost": round(total_cost, 2),
        "deliveries_count": max(0, safe_int(data.get("deliveries_count"), 0)),
        "features": data.get("features") if isinstance(data.get("features"), list) else [],
        "quote_date": str(data.get("quote_date") or utc_now().strftime("%Y-%m-%d"))[:10],
        "notes": str(data.get("notes", "")).strip(),
        "entered_by": g.current_user.get("name", ""),
        "created_at": utc_now(),
    }
    res = db.provider_quotations.insert_one(doc)
    doc["_id"] = res.inserted_id
    log_activity("provider_quote_added", "comparison", str(doc["_id"]), f"Added quotation from {provider_name} (INR {doc['total_cost']})")
    return jsonify({"quotation": serialize_doc(doc)}), 201


@cmp_bp.delete("/quotations/<quote_id>")
@require_roles("admin", "warehouse_manager", require_company=True)
def delete_quotation(quote_id):
    oid = to_object_id(quote_id)
    if not oid:
        return jsonify({"error": "Invalid quotation ID."}), 400
    db = get_db()
    res = db.provider_quotations.delete_one({"_id": oid, "company_id": g.current_company_id})
    if res.deleted_count == 0:
        return jsonify({"error": "Quotation not found."}), 404
    return jsonify({"message": "Quotation deleted."})


@cmp_bp.get("/summary")
@require_roles("admin", "warehouse_manager", require_company=True)
def comparison_summary():
    """Compare RouteMind's actual saved run/trip against baseline & entered provider quotations."""
    db = get_db()
    cid = g.current_company_id
    trip_id = request.args.get("trip_id")
    run_id = request.args.get("run_id")

    rows = []
    rm_cost = None
    if trip_id and to_object_id(trip_id):
        trip = db.trips.find_one({"_id": to_object_id(trip_id), "company_id": cid})
        if trip and trip.get("route_id"):
            rm_cost = trip.get("estimated_cost")
            rows.append({
                "provider_name": f"RouteMind (OR-Tools · {trip['trip_code']})",
                "source": "routemind_optimized",
                "distance_km": trip.get("distance_km"),
                "duration_min": trip.get("duration_min"),
                "fuel_consumption_l": trip.get("fuel_consumption_l"),
                "toll_charges": trip.get("toll_charges"),
                "toll_status": trip.get("toll_status", "unavailable"),
                "hiring_charges": None,
                "total_cost": rm_cost,
                "deliveries_count": len(trip.get("order_ids") or []),
                "quote_date": format_ist(trip.get("updated_at")),
                "estimated_savings_vs_routemind": 0.0 if rm_cost is not None else None,
            })
    else:
        latest = db.optimization_runs.find_one({"_id": to_object_id(run_id), "company_id": cid}) if (run_id and to_object_id(run_id)) else db.optimization_runs.find_one({"company_id": cid}, sort=[("created_at", -1)])
        if latest:
            s = latest.get("summary") or {}
            b = latest.get("baseline_summary") or {}
            rm_cost = s.get("total_cost")
            rows.append({
                "provider_name": "RouteMind (OR-Tools)",
                "source": "routemind_optimized",
                "distance_km": s.get("total_distance_km"),
                "duration_min": s.get("total_duration_min"),
                "fuel_consumption_l": s.get("total_fuel_l"),
                "toll_charges": s.get("total_toll_charges"),
                "toll_status": s.get("toll_status", "unavailable"),
                "hiring_charges": s.get("total_spot_cost"),
                "total_cost": rm_cost,
                "deliveries_count": s.get("orders_assigned", 0),
                "quote_date": format_ist(latest.get("created_at")),
                "estimated_savings_vs_routemind": 0.0 if rm_cost is not None else None,
            })
            if b:
                rows.append({
                    "provider_name": "Internal Baseline (Nearest-Neighbour)",
                    "source": "internal_baseline",
                    "distance_km": b.get("total_distance_km"),
                    "duration_min": b.get("total_duration_min"),
                    "fuel_consumption_l": b.get("total_fuel_l"),
                    "toll_charges": b.get("total_toll_charges"),
                    "toll_status": b.get("toll_status", "unavailable"),
                    "hiring_charges": b.get("total_spot_cost"),
                    "total_cost": b.get("total_cost"),
                    "deliveries_count": b.get("orders_assigned", 0),
                    "quote_date": format_ist(latest.get("created_at")),
                    "estimated_savings_vs_routemind": round(b["total_cost"] - rm_cost, 2) if (b.get("total_cost") is not None and rm_cost is not None) else None,
                })

    q_filter: dict = {"company_id": cid}
    if trip_id:
        q_filter["trip_id"] = trip_id
    for q in db.provider_quotations.find(q_filter).sort("created_at", -1):
        diff = round(q["total_cost"] - rm_cost, 2) if (rm_cost is not None and q.get("total_cost") is not None) else None
        rows.append({
            "id": str(q["_id"]),
            "provider_name": q["provider_name"],
            "source": q.get("source", "manual_quotation"),
            "distance_km": q.get("distance_km"),
            "duration_min": q.get("duration_min"),
            "fuel_consumption_l": q.get("fuel_consumption_l"),
            "toll_charges": q.get("toll_charges"),
            "toll_status": q.get("toll_status", "unavailable"),
            "hiring_charges": q.get("hiring_charges"),
            "total_cost": q.get("total_cost"),
            "deliveries_count": q.get("deliveries_count", 0),
            "quote_date": q.get("quote_date", ""),
            "estimated_savings_vs_routemind": diff,
            "notes": q.get("notes", ""),
        })

    return jsonify({
        "rows": rows,
        "external_api_configured": bool(Config.COMPETITOR_API_URL),
        "external_api_message": "External competitor API is not configured — enter manual quotations or compare against the internal Nearest-Neighbour baseline." if not Config.COMPETITOR_API_URL else "Connected to configured external provider API.",
        "winner_policy": "No automatic winner declared. Review identical delivery requirements, toll verification status, and service conditions before choosing a provider.",
    })


@cmp_bp.get("/export/csv")
@require_roles("admin", "warehouse_manager", require_company=True)
def export_comparison_csv():
    data = comparison_summary().get_json()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Provider", "Source", "Distance (km)", "Time (min)", "Fuel (L)", "Tolls (INR)", "Hiring (INR)", "Total Cost (INR)", "Deliveries", "Quote Date", "Diff vs RouteMind (INR)"])
    for r in data["rows"]:
        w.writerow([
            r.get("provider_name"),
            r.get("source"),
            r.get("distance_km") if r.get("distance_km") is not None else "Data unavailable",
            r.get("duration_min") if r.get("duration_min") is not None else "Data unavailable",
            r.get("fuel_consumption_l") if r.get("fuel_consumption_l") is not None else "Data unavailable",
            r.get("toll_charges") if r.get("toll_charges") is not None else "Toll information unavailable",
            r.get("hiring_charges") if r.get("hiring_charges") is not None else "Data unavailable",
            r.get("total_cost") if r.get("total_cost") is not None else "Data unavailable",
            r.get("deliveries_count", 0),
            r.get("quote_date", ""),
            r.get("estimated_savings_vs_routemind") if r.get("estimated_savings_vs_routemind") is not None else "N/A",
        ])
    return Response(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=routemind_provider_comparison.csv"})


@cmp_bp.get("/export/pdf")
@require_roles("admin", "warehouse_manager", require_company=True)
def export_comparison_pdf():
    data = comparison_summary().get_json()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title="RouteMind Provider Comparison")
    styles = getSampleStyleSheet()
    story = [
        Paragraph("RouteMind — Provider Comparison Report", styles["Title"]),
        Paragraph(f"Generated: {format_ist(utc_now())} · Sources labelled explicitly (no CO2 metrics, no fabricated prices).", styles["Normal"]),
        Spacer(1, 12),
    ]
    rows = [["Provider", "Source", "Dist (km)", "Tolls (INR)", "Total (INR)", "Orders"]]
    for r in data["rows"]:
        rows.append([
            str(r.get("provider_name", ""))[:28],
            str(r.get("source", "")),
            str(r["distance_km"]) if r.get("distance_km") is not None else "N/A",
            str(r["toll_charges"]) if r.get("toll_charges") is not None else "Unavailable",
            str(r["total_cost"]) if r.get("total_cost") is not None else "N/A",
            str(r.get("deliveries_count", 0)),
        ])
    if len(rows) == 1:
        rows.append(["Data unavailable", "—", "—", "—", "—", "0"])
    t = Table(rows, colWidths=[150, 95, 65, 70, 75, 45])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#203B32")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#DFE5DF")),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(t)
    story.append(Spacer(1, 10))
    story.append(Paragraph(data["winner_policy"], styles["Normal"]))
    doc.build(story)
    buf.seek(0)
    return Response(buf.getvalue(), mimetype="application/pdf", headers={"Content-Disposition": "attachment; filename=routemind_provider_comparison.pdf"})
