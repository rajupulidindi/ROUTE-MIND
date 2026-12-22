"""
Regression tests for the two targeted Driver Workspace fixes:
  1. ISSUE 1 — Driver Navigation shows approved optimized route (incl. existing unlinked trip/route records,
     lazy geometry backfill, stop status overlay, route metrics, diagnostics, optimize->trip & dispatch->trip sync).
  2. ISSUE 2 — Driver Vehicle Inspections (vehicle visibility via trip assignment, 15-item checklist,
     9 photo slots, magic-byte validation, mandatory damage photo, draft save, safety-critical hold,
     WM physical check w/ observations & recommendation, Admin approve/reject/needs_corrections, driver resubmit).
"""
import io
import json
import os
import sys
import pytest
from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.extensions import reset_db_for_tests, get_db
from app.config import Config
from app.authentication.security import hash_password
from app.utils.helpers import utc_now, to_object_id
from app.utils.security_utils import reset_rate_limits_for_tests
from app.services.optimization_service import run_company_optimization, verify_and_dispatch_routes


def _jpeg_file(name="photo.jpg", color=(32, 59, 50)):
    buf = io.BytesIO()
    Image.new("RGB", (96, 96), color=color).save(buf, format="JPEG")
    buf.seek(0)
    return (buf, name)


def _auth_headers(client, email, password, company_id=None):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()
    h = {"Authorization": f"Bearer {data['token']}", "X-CSRF-Token": data["csrf_token"]}
    if company_id:
        h["X-Company-Id"] = company_id
    return h


@pytest.fixture()
def world():
    reset_rate_limits_for_tests()
    Config.IS_PRODUCTION = False
    Config.USE_MOCK_DB = True
    reset_db_for_tests()
    app = create_app({"TESTING": True})
    db = get_db()
    now = utc_now()

    # Single central Admin
    db.users.insert_one({
        "name": "Central Admin",
        "email": "admin@test.local",
        "password_hash": hash_password("AdminPass@123"),
        "role": "admin",
        "is_active": True,
        "status": "active",
        "created_at": now,
    })

    # Company & Warehouse
    cid = str(db.companies.insert_one({
        "company_code": "CMP-TEST",
        "name": "Test Logistics",
        "email": "ops@test.local",
        "status": "approved",
        "plan_version": 0,
        "created_at": now,
        "updated_at": now,
    }).inserted_id)

    wid = str(db.warehouses.insert_one({
        "company_id": cid,
        "warehouse_code": "WH-1",
        "name": "Central Depot",
        "address": "Madhurawada, Visakhapatnam",
        "locality": "Madhurawada",
        "lat": 17.8100,
        "lng": 83.3500,
        "storage_capacity_kg": 10000,
        "status": "active",
        "created_at": now,
    }).inserted_id)

    # Two drivers (driver1 assigned via TRIP only; driver2 unrelated)
    d1_id = str(db.drivers.insert_one({
        "company_id": cid,
        "driver_code": "DRV-1",
        "employee_id": "EMP-1",
        "name": "Pushkar",
        "email": "pushkar@test.local",
        "phone": "9000000001",
        "licence_number": "AP39TEST0001",
        "warehouse_id": wid,
        "vehicle_id": None,  # mirrors live DB unlinked state!
        "verification_status": "verified",
        "availability": "available",
        "licence_expiry_date": "2030-12-31",
        "created_at": now,
    }).inserted_id)

    d2_id = str(db.drivers.insert_one({
        "company_id": cid,
        "driver_code": "DRV-2",
        "employee_id": "EMP-2",
        "name": "Other Driver",
        "email": "other@test.local",
        "phone": "9000000002",
        "licence_number": "AP39TEST0002",
        "warehouse_id": wid,
        "vehicle_id": None,
        "verification_status": "verified",
        "availability": "available",
        "licence_expiry_date": "2030-12-31",
        "created_at": now,
    }).inserted_id)

    # Users for WM, driver1, driver2
    db.users.insert_one({
        "company_id": cid,
        "name": "WM One",
        "email": "wm@test.local",
        "password_hash": hash_password("WmPass@123"),
        "role": "warehouse_manager",
        "assigned_warehouses": [wid],
        "is_active": True,
        "status": "active",
        "created_at": now,
    })
    db.users.insert_one({
        "company_id": cid,
        "name": "Pushkar",
        "email": "pushkar@test.local",
        "password_hash": hash_password("DriverPass@123"),
        "role": "driver",
        "driver_id": d1_id,
        "is_active": True,
        "status": "active",
        "created_at": now,
    })
    db.users.insert_one({
        "company_id": cid,
        "name": "Other Driver",
        "email": "other@test.local",
        "password_hash": hash_password("OtherPass@123"),
        "role": "driver",
        "driver_id": d2_id,
        "is_active": True,
        "status": "active",
        "created_at": now,
    })

    # Vehicle T2 (driver_id = None, mirrors live DB!)
    v_t2_id = str(db.vehicles.insert_one({
        "company_id": cid,
        "warehouse_id": wid,
        "warehouse_code": "WH-1",
        "vehicle_code": "T2",
        "vehicle_name": "Eicher 14ft",
        "registration_number": "AP39TX2002",
        "vehicle_type": "general",
        "ownership_type": "company_owned",
        "max_weight_kg": 1500,
        "mileage_km_per_l": 10,
        "fuel_type": "diesel",
        "fuel_price": 95,
        "operating_cost_per_km": 2.5,
        "fixed_dispatch_cost": 180,
        "driver_id": None,  # mirrors live DB unlinked state!
        "status": "on_delivery",
        "inspection_status": "pending",
        "goods_compatibility": ["all"],
        "created_at": now,
    }).inserted_id)

    # Orders
    db.orders.insert_many([
        {
            "company_id": cid,
            "order_id": "ORD-003",
            "customer_name": "Sita Electronics",
            "delivery_address": "Rushikonda Beach Rd",
            "locality": "Rushikonda",
            "lat": 17.7825,
            "lng": 83.3850,
            "weight_kg": 200,
            "category": "Electronics",
            "warehouse_id": wid,
            "status": "dispatched",
            "created_at": now,
        },
        {
            "company_id": cid,
            "order_id": "ORD-004",
            "customer_name": "Vizag Mart",
            "delivery_address": "Yendada Junction",
            "locality": "Yendada",
            "lat": 17.7790,
            "lng": 83.3620,
            "weight_kg": 150,
            "category": "General goods",
            "warehouse_id": wid,
            "status": "dispatched",
            "created_at": now,
        },
    ])

    # Unlinked Trip (status='draft', route_id=None) + Unlinked Dispatched Route (trip_id=None, driver_id=None)
    trip_id = str(db.trips.insert_one({
        "company_id": cid,
        "trip_code": "TRP-LEGACY-002",
        "warehouse_id": wid,
        "vehicle_id": v_t2_id,
        "driver_id": d1_id,
        "order_ids": ["ORD-003", "ORD-004"],
        "total_weight_kg": 350,
        "scheduled_date": "2026-12-22",
        "route_id": None,
        "route_version": 0,
        "goods_verified": False,
        "status": "draft",
        "created_at": now,
        "updated_at": now,
    }).inserted_id)

    route_id = str(db.routes.insert_one({
        "company_id": cid,
        "warehouse_id": wid,
        "warehouse_name": "Central Depot",
        "warehouse_lat": 17.8100,
        "warehouse_lng": 83.3500,
        "vehicle_id": v_t2_id,
        "vehicle_code": "T2",
        "driver_id": None,  # mirrors live DB!
        "trip_id": None,    # mirrors live DB!
        "order_ids": ["ORD-003", "ORD-004"],
        "distance_km": 19.43,
        "duration_min": 23.4,
        "distance_source": "osrm_road",
        "distance_source_label": "OSRM road network distances",
        "geometry_source": "osrm_road",
        "is_approximate_geometry": False,
        "geometry": [[17.81, 83.35], [17.795, 83.37], [17.7825, 83.385], [17.779, 83.362], [17.81, 83.35]],
        "stops": [
            {"order_id": "ORD-003", "sequence": 1, "lat": 17.7825, "lng": 83.3850, "weight_kg": 200, "leg_distance_km": 6.5, "eta_minutes": 10, "status": "assigned"},
            {"order_id": "ORD-004", "sequence": 2, "lat": 17.7790, "lng": 83.3620, "weight_kg": 150, "leg_distance_km": 5.2, "eta_minutes": 17, "status": "assigned"},
        ],
        "status": "dispatched",
        "created_at": now,
        "updated_at": now,
    }).inserted_id)

    c = app.test_client()
    return {
        "client": c,
        "db": db,
        "cid": cid,
        "wid": wid,
        "d1_id": d1_id,
        "d2_id": d2_id,
        "v_t2_id": v_t2_id,
        "trip_id": trip_id,
        "route_id": route_id,
        "admin_h": _auth_headers(c, "admin@test.local", "AdminPass@123", cid),
        "wm_h": _auth_headers(c, "wm@test.local", "WmPass@123"),
        "drv1_h": _auth_headers(c, "pushkar@test.local", "DriverPass@123"),
        "drv2_h": _auth_headers(c, "other@test.local", "OtherPass@123"),
    }


def test_legacy_unlinked_trip_route_resolves_for_driver_navigation(world):
    c = world["client"]

    # My Trips returns matched route info even before DB link repair
    r_list = c.get("/api/trips", headers=world["drv1_h"])
    assert r_list.status_code == 200
    trips = r_list.get_json()["trips"]
    assert len(trips) == 1
    assert trips[0]["has_route"] is True
    assert trips[0]["distance_km"] == 19.43
    assert trips[0]["geometry_points_count"] == 5

    # Trip detail resolves exact route, metrics, diagnostics, and stops
    r_det = c.get(f"/api/trips/{world['trip_id']}", headers=world["drv1_h"])
    assert r_det.status_code == 200
    t = r_det.get_json()["trip"]
    assert t["route"] is not None
    assert t["route"]["id"] == world["route_id"]
    assert len(t["route"]["geometry"]) == 5
    assert t["route_match_source"] == "matched_existing"
    assert t["route_metrics"]["total_distance_km"] == 19.43
    assert t["route_metrics"]["remaining_count"] == 2
    assert t["route_metrics"]["next_stop"]["order_id"] == "ORD-003"
    assert t["navigation_diagnostics"]["can_preview_route"] is True

    # Unrelated driver is strictly blocked (403)
    assert c.get(f"/api/trips/{world['trip_id']}", headers=world["drv2_h"]).status_code == 403


def test_lazy_geometry_backfill_preserves_existing_stop_sequence(world):
    db = world["db"]
    c = world["client"]
    db.routes.update_one({"_id": to_object_id(world["route_id"])}, {"$set": {"geometry": []}})

    r_det = c.get(f"/api/trips/{world['trip_id']}", headers=world["drv1_h"])
    assert r_det.status_code == 200
    t = r_det.get_json()["trip"]
    assert [s["order_id"] for s in t["route"]["stops"]] == ["ORD-003", "ORD-004"]
    assert len(t["route"]["geometry"]) >= 2
    # Safely persisted missing geometry back into db.routes
    persisted = db.routes.find_one({"_id": to_object_id(world["route_id"])})
    assert len(persisted["geometry"]) >= 2


def test_optimize_and_dispatch_sync_linked_trip_and_driver(world):
    db = world["db"]
    cid = world["cid"]
    wid = world["wid"]
    now = utc_now()

    v3 = str(db.vehicles.insert_one({
        "company_id": cid, "warehouse_id": wid, "warehouse_code": "WH-1",
        "vehicle_code": "T3", "vehicle_name": "Tata Ace", "registration_number": "AP39TX3003",
        "vehicle_type": "general", "ownership_type": "company_owned",
        "max_weight_kg": 1000, "mileage_km_per_l": 12, "fuel_type": "diesel", "fuel_price": 95,
        "operating_cost_per_km": 2, "fixed_dispatch_cost": 150,
        "driver_id": None, "status": "available", "inspection_status": "approved",
        "goods_compatibility": ["all"], "created_at": now,
    }).inserted_id)

    db.orders.insert_one({
        "company_id": cid, "order_id": "ORD-100", "customer_name": "Sync Test",
        "delivery_address": "MVP Colony", "lat": 17.742, "lng": 83.332,
        "weight_kg": 120, "category": "General goods", "warehouse_id": wid,
        "status": "pending", "created_at": now,
    })

    trip3_id = str(db.trips.insert_one({
        "company_id": cid, "trip_code": "TRP-SYNC-003", "warehouse_id": wid,
        "vehicle_id": v3, "driver_id": world["d2_id"], "order_ids": ["ORD-100"],
        "total_weight_kg": 120, "status": "draft", "route_id": None, "created_at": now,
    }).inserted_id)

    res = run_company_optimization(
        cid,
        options={"objective": "min_distance", "order_ids": ["ORD-100"], "use_osrm": False},
        user={"_id": "admin", "name": "Admin"},
        persist=True,
    )
    assert len(res["routes"]) == 1
    route_id = res["routes"][0]["id"]
    t_after_opt = db.trips.find_one({"_id": to_object_id(trip3_id)})
    r_after_opt = db.routes.find_one({"_id": to_object_id(route_id)})
    assert t_after_opt["route_id"] == route_id
    assert t_after_opt["status"] == "planned"
    assert r_after_opt["trip_id"] == trip3_id
    assert r_after_opt["driver_id"] == world["d2_id"]

    verify_and_dispatch_routes(cid, route_ids=[route_id], user={"_id": "admin", "name": "Admin"})
    t_after_disp = db.trips.find_one({"_id": to_object_id(trip3_id)})
    assert t_after_disp["status"] == "dispatched"


def test_driver_inspection_trip_access_checklist_photos_and_three_stage_workflow(world):
    c = world["client"]

    # 1. Driver1 CAN see T2 via TRP-LEGACY-002 even though T2.driver_id is None!
    r_v1 = c.get("/api/vehicles", headers=world["drv1_h"])
    assert r_v1.status_code == 200
    vs1 = r_v1.get_json()["vehicles"]
    assert [v["vehicle_code"] for v in vs1] == ["T2"]
    assert len(vs1[0]["eligible_trips"]) == 1

    # Driver2 CANNOT see or inspect T2 (403)
    assert c.get("/api/vehicles", headers=world["drv2_h"]).get_json()["vehicles"] == []
    r_forbid = c.post("/api/inspections", data={"vehicle_id": "T2", "stage": "pre_delivery"}, headers=world["drv2_h"], content_type="multipart/form-data")
    assert r_forbid.status_code == 403

    # 2. Spoofed non-image bytes rejected (400)
    r_spoof = c.post("/api/inspections", data={
        "vehicle_id": "T2", "trip_id": world["trip_id"], "stage": "pre_delivery",
        "photos": [(io.BytesIO(b"not an image"), "fake.jpg")],
        "photo_labels": ["front_view"],
    }, headers=world["drv1_h"], content_type="multipart/form-data")
    assert r_spoof.status_code == 400 and "valid jpg" in r_spoof.get_json()["error"].lower()

    # 3. Damage reported without damage photo rejected on SUBMIT (400)
    safety_cl = json.dumps({"brakes": {"status": "damaged", "comment": "Soft pedal"}})
    r_nodmg = c.post("/api/inspections", data={
        "vehicle_id": "T2", "trip_id": world["trip_id"], "stage": "pre_delivery",
        "condition": "damaged", "new_damage": "Brake issue", "checklist": safety_cl, "action": "submit",
        "photos": [_jpeg_file("front.jpg")],
        "photo_labels": ["front_view"],
    }, headers=world["drv1_h"], content_type="multipart/form-data")
    assert r_nodmg.status_code == 400 and "damage photograph" in r_nodmg.get_json()["error"].lower()

    # 4. Save DRAFT allowed without damage photo yet (201)
    r_draft = c.post("/api/inspections", data={
        "vehicle_id": "T2", "trip_id": world["trip_id"], "inspection_type": "pre_trip",
        "odometer_km": "45120.5", "fuel_level": "3/4", "condition": "damaged",
        "new_damage": "Rear scratch", "checklist": safety_cl, "action": "draft",
        "photos": [_jpeg_file("front.jpg")],
        "photo_labels": ["front_view"],
    }, headers=world["drv1_h"], content_type="multipart/form-data")
    assert r_draft.status_code == 201
    insp_id = r_draft.get_json()["inspection"]["id"]
    assert r_draft.get_json()["inspection"]["workflow_stage"] == "draft"
    assert r_draft.get_json()["inspection"]["safety_hold"] is True

    # 5. Update draft -> SUBMIT with damage photo -> awaiting_wm_check + safety hold
    r_sub = c.put(f"/api/inspections/{insp_id}", data={
        "action": "submit",
        "photos": [_jpeg_file("damage.jpg", color=(200, 40, 40))],
        "photo_labels": ["damage"],
    }, headers=world["drv1_h"], content_type="multipart/form-data")
    assert r_sub.status_code == 200
    ins_sub = r_sub.get_json()["inspection"]
    assert ins_sub["workflow_stage"] == "awaiting_wm_check"
    assert {p["label"] for p in ins_sub["photos"]} == {"front_view", "damage"}

    # Unrelated driver cannot view private inspection photo
    photo_url = ins_sub["photos"][0]["url"]
    assert c.get(photo_url, headers=world["drv2_h"]).status_code == 403
    assert c.get(photo_url, headers=world["drv1_h"]).status_code == 200
    assert c.get(photo_url, headers=world["wm_h"]).status_code == 200

    # 6. WM physical check with observations & recommendation
    r_wm = c.patch(f"/api/inspections/{insp_id}/wm-check", json={
        "brakes_ok": False, "tyres_ok": True, "lights_ok": True,
        "cargo_securing_ok": True, "cleanliness_ok": True,
        "observations": "Confirmed brake pad wear.", "recommendation": "needs_corrections",
    }, headers=world["wm_h"])
    assert r_wm.status_code == 200
    assert r_wm.get_json()["inspection"]["workflow_stage"] == "awaiting_admin_approval"

    # 7. Admin silent approve blocked by safety_hold (409)
    assert c.patch(f"/api/inspections/{insp_id}/verify", json={"status": "approved"}, headers=world["admin_h"]).status_code == 409

    # 8. Admin requests corrections -> note required, then driver resubmits clean inspection
    assert c.patch(f"/api/inspections/{insp_id}/verify", json={"status": "needs_corrections"}, headers=world["admin_h"]).status_code == 400
    r_corr = c.patch(f"/api/inspections/{insp_id}/verify", json={"status": "needs_corrections", "reason": "Repair brakes and resubmit"}, headers=world["admin_h"])
    assert r_corr.status_code == 200

    clean_cl = json.dumps({"brakes": {"status": "good", "comment": "Pads replaced"}})
    r_resub = c.put(f"/api/inspections/{insp_id}", data={
        "condition": "good", "new_damage": "", "damage_report": "", "checklist": clean_cl, "action": "submit",
    }, headers=world["drv1_h"], content_type="multipart/form-data")
    assert r_resub.status_code == 200
    ins_resub = r_resub.get_json()["inspection"]
    assert ins_resub["safety_hold"] is False
    assert len(ins_resub["previous_reviews"]) == 1

    # 9. Admin approves -> vehicle inspection_status becomes approved
    r_ok = c.patch(f"/api/inspections/{insp_id}/verify", json={"status": "approved", "notes": "Cleared for dispatch"}, headers=world["admin_h"])
    assert r_ok.status_code == 200
    veh = world["db"].vehicles.find_one({"_id": to_object_id(world["v_t2_id"])})
    assert veh["inspection_status"] == "approved"

    # 10. Post-trip inspection works cleanly
    r_post = c.post("/api/inspections", data={
        "vehicle_id": "T2", "trip_id": world["trip_id"], "inspection_type": "post_trip",
        "odometer_km": "45142.0", "fuel_level": "1/2", "condition": "good", "action": "submit",
        "photos": [_jpeg_file("cargo.jpg")],
        "photo_labels": ["cargo_compartment"],
    }, headers=world["drv1_h"], content_type="multipart/form-data")
    assert r_post.status_code == 201
    assert r_post.get_json()["inspection"]["stage"] == "post_delivery"
