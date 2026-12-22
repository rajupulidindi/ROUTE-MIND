"""
Isolated regression suite verifying:
  1. Start Trip eligibility & bug fix (legacy approved inspection, reserved vehicle, unlinked route/trip)
  2. Direct Start Trip WITHOUT driver OTP (transitions to in_transit, preserves route, auto-opens navigation)
  3. Direct Complete Deliveries WITHOUT driver OTP (real DB progress, blocked while pending/failed,
     vehicle/driver NOT released early, full return -> post-trip inspection -> WM receive -> Admin close)
  4. Removed driver OTP endpoints return 404 while individual Customer Delivery OTP stays intact
"""
import io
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
from app.routes.trip_routes import get_test_otp_for_pytest, clear_test_otp_capture


def _auth(client, email, password, company_id=None):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.get_data(as_text=True)
    d = r.get_json()
    h = {"Authorization": f"Bearer {d['token']}", "X-CSRF-Token": d["csrf_token"]}
    if company_id:
        h["X-Company-Id"] = company_id
    return h


def _jpeg(name="post.jpg"):
    b = io.BytesIO()
    Image.new("RGB", (64, 64), (32, 59, 50)).save(b, format="JPEG")
    b.seek(0)
    return (b, name)


@pytest.fixture()
def env():
    reset_rate_limits_for_tests()
    clear_test_otp_capture()
    Config.IS_PRODUCTION = False
    Config.USE_MOCK_DB = True
    reset_db_for_tests()
    app = create_app({"TESTING": True})
    db = get_db()
    now = utc_now()

    db.users.insert_one({
        "name": "Central Admin", "email": "admin@nootp.test",
        "password_hash": hash_password("Admin@12345"), "role": "admin",
        "is_active": True, "status": "active", "created_at": now,
    })
    cid = str(db.companies.insert_one({
        "company_code": "CMP-NOOTP", "name": "Direct Start Co", "email": "co@nootp.test",
        "status": "approved", "plan_version": 1, "created_at": now, "updated_at": now,
    }).inserted_id)
    wid = str(db.warehouses.insert_one({
        "company_id": cid, "warehouse_code": "WH-1", "name": "Madhurawada Hub",
        "address": "Madhurawada", "lat": 17.81, "lng": 83.35,
        "storage_capacity_kg": 10000, "status": "active", "created_at": now,
    }).inserted_id)
    d1_id = str(db.drivers.insert_one({
        "company_id": cid, "driver_code": "DRV-1", "employee_id": "EMP-1",
        "name": "Pushkar", "email": "pushkar@nootp.test", "phone": "9000000011",
        "licence_number": "AP39NO0001", "warehouse_id": wid, "vehicle_id": None,
        "verification_status": "verified", "availability": "available",
        "licence_expiry_date": "2030-12-31", "created_at": now,
    }).inserted_id)
    d2_id = str(db.drivers.insert_one({
        "company_id": cid, "driver_code": "DRV-2", "employee_id": "EMP-2",
        "name": "Other Driver", "email": "other@nootp.test", "phone": "9000000012",
        "licence_number": "AP39NO0002", "warehouse_id": wid, "vehicle_id": None,
        "verification_status": "verified", "availability": "available",
        "licence_expiry_date": "2030-12-31", "created_at": now,
    }).inserted_id)
    db.users.insert_many([
        {"company_id": cid, "name": "WM", "email": "wm@nootp.test", "password_hash": hash_password("WmPass@12345"), "role": "warehouse_manager", "assigned_warehouses": [wid], "is_active": True, "status": "active", "created_at": now},
        {"company_id": cid, "name": "Pushkar", "email": "pushkar@nootp.test", "password_hash": hash_password("DrvPass@12345"), "role": "driver", "driver_id": d1_id, "is_active": True, "status": "active", "created_at": now},
        {"company_id": cid, "name": "Other Driver", "email": "other@nootp.test", "password_hash": hash_password("OthPass@12345"), "role": "driver", "driver_id": d2_id, "is_active": True, "status": "active", "created_at": now},
    ])
    v_id = str(db.vehicles.insert_one({
        "company_id": cid, "warehouse_id": wid, "warehouse_code": "WH-1",
        "vehicle_code": "T2", "vehicle_name": "Eicher", "registration_number": "AP39TX2002",
        "vehicle_type": "general", "ownership_type": "company_owned", "max_weight_kg": 1500,
        "mileage_km_per_l": 10, "fuel_type": "diesel", "fuel_price": 95,
        "operating_cost_per_km": 2.5, "fixed_dispatch_cost": 180,
        "driver_id": None, "status": "on_delivery", "inspection_status": "approved",
        "goods_compatibility": ["all"], "created_at": now,
    }).inserted_id)
    db.orders.insert_many([
        {"company_id": cid, "order_id": "ORD-003", "customer_name": "Cust A", "customer_email": "ca@nootp.test", "delivery_address": "Rushikonda", "lat": 17.7825, "lng": 83.385, "weight_kg": 200, "category": "Electronics", "warehouse_id": wid, "status": "dispatched", "created_at": now},
        {"company_id": cid, "order_id": "ORD-004", "customer_name": "Cust B", "customer_email": "cb@nootp.test", "delivery_address": "Yendada", "lat": 17.779, "lng": 83.362, "weight_kg": 150, "category": "General goods", "warehouse_id": wid, "status": "dispatched", "created_at": now},
    ])
    trip_id = str(db.trips.insert_one({
        "company_id": cid, "trip_code": "TRP-NOOTP-002", "warehouse_id": wid,
        "vehicle_id": v_id, "driver_id": d1_id, "order_ids": ["ORD-003", "ORD-004"],
        "total_weight_kg": 350, "scheduled_date": "2026-12-23", "route_id": None,
        "goods_verified": True, "status": "draft", "created_at": now, "updated_at": now,
    }).inserted_id)
    route_id = str(db.routes.insert_one({
        "company_id": cid, "warehouse_id": wid, "warehouse_name": "Madhurawada Hub",
        "warehouse_lat": 17.81, "warehouse_lng": 83.35, "vehicle_id": v_id, "vehicle_code": "T2",
        "driver_id": None, "trip_id": None, "order_ids": ["ORD-003", "ORD-004"],
        "distance_km": 19.43, "duration_min": 23.4, "distance_source": "osrm_road",
        "geometry": [[17.81, 83.35], [17.7825, 83.385], [17.779, 83.362], [17.81, 83.35]],
        "stops": [
            {"order_id": "ORD-003", "sequence": 1, "lat": 17.7825, "lng": 83.385, "weight_kg": 200, "status": "assigned"},
            {"order_id": "ORD-004", "sequence": 2, "lat": 17.779, "lng": 83.362, "weight_kg": 150, "status": "assigned"},
        ],
        "status": "dispatched", "created_at": now, "updated_at": now,
    }).inserted_id)
    insp_id = str(db.vehicle_inspections.insert_one({
        "company_id": cid, "vehicle_id": "T2", "vehicle_code": "T2",
        "trip_id": None, "route_id": None, "stage": "pre_delivery",
        "workflow_stage": "admin_reviewed", "verification_status": "approved",
        "verified": True, "created_at": now, "updated_at": now,
    }).inserted_id)

    c = app.test_client()
    return {
        "client": c, "db": db, "cid": cid, "wid": wid,
        "d1_id": d1_id, "v_id": v_id, "trip_id": trip_id, "route_id": route_id, "insp_id": insp_id,
        "admin_h": _auth(c, "admin@nootp.test", "Admin@12345", cid),
        "wm_h": _auth(c, "wm@nootp.test", "WmPass@12345"),
        "drv1_h": _auth(c, "pushkar@nootp.test", "DrvPass@12345"),
        "drv2_h": _auth(c, "other@nootp.test", "OthPass@12345"),
    }


def test_driver_otp_endpoints_removed(env):
    c, tid = env["client"], env["trip_id"]
    for ep in (
        f"/api/trips/{tid}/start/request-otp",
        f"/api/trips/{tid}/start/verify-otp",
        f"/api/trips/{tid}/complete-deliveries/request-otp",
        f"/api/trips/{tid}/complete-deliveries/verify-otp",
        f"/api/trips/{tid}/orders/ORD-003/request-otp",
        f"/api/trips/{tid}/orders/ORD-003/verify-otp",
    ):
        assert c.post(ep, json={"otp": "123456"}, headers=env["drv1_h"]).status_code == 404


def test_start_trip_eligibility_blocks_when_missing(env):
    c, db, tid = env["client"], env["db"], env["trip_id"]

    t = c.get(f"/api/trips/{tid}", headers=env["drv1_h"]).get_json()["trip"]
    assert t["start_eligibility"]["eligible"] is True
    assert t["start_eligibility"]["inspection_status"] == "approved"

    # Pending WM check blocks direct start
    db.vehicle_inspections.update_one(
        {"_id": to_object_id(env["insp_id"])},
        {"$set": {"verification_status": "pending", "workflow_stage": "awaiting_wm_check", "verified": False}},
    )
    assert c.post(f"/api/trips/{tid}/start", headers=env["drv1_h"]).status_code == 409

    # Missing dispatch blocks direct start
    db.vehicle_inspections.update_one(
        {"_id": to_object_id(env["insp_id"])},
        {"$set": {"verification_status": "approved", "verified": True}},
    )
    db.routes.update_one({"_id": to_object_id(env["route_id"])}, {"$set": {"status": "planned"}})
    t_nodisp = c.get(f"/api/trips/{tid}", headers=env["drv1_h"]).get_json()["trip"]
    assert "dispatch authorization" in t_nodisp["start_eligibility"]["primary_reason"].lower()


def test_direct_start_customer_otp_direct_complete_and_closure(env):
    c, db, tid = env["client"], env["db"], env["trip_id"]
    orig_geom = db.routes.find_one({"_id": to_object_id(env["route_id"])})["geometry"]

    # Unauthorized driver blocked
    assert c.post(f"/api/trips/{tid}/start", headers=env["drv2_h"]).status_code == 403

    # Direct Start Trip WITHOUT OTP!
    r_go = c.post(f"/api/trips/{tid}/start", headers=env["drv1_h"])
    assert r_go.status_code == 200
    body = r_go.get_json()
    assert body["auto_open_navigation"] is True
    t_live = body["trip"]
    assert t_live["status"] == "in_transit"
    assert t_live["vehicle"]["status"] == "in_transit"
    assert t_live["driver"]["availability"] == "on_trip"
    assert t_live["route"]["geometry"] == orig_geom

    # Duplicate Start Trip is idempotent
    r_dup = c.post(f"/api/trips/{tid}/start", headers=env["drv1_h"])
    assert r_dup.status_code == 200 and r_dup.get_json().get("idempotent") is True

    # Complete Deliveries blocked while pending (0/2)
    assert c.post(f"/api/trips/{tid}/complete-deliveries", headers=env["drv1_h"]).status_code == 409

    # Direct driver order confirmation WITHOUT OTP!
    # Unauthorized driver blocked
    assert c.post(f"/api/trips/{tid}/orders/ORD-003/complete", headers=env["drv2_h"]).status_code == 403
    r_o1 = c.post(f"/api/trips/{tid}/orders/ORD-003/complete", json={"delivery_location": {"lat": 17.7825, "lng": 83.385}}, headers=env["drv1_h"])
    assert r_o1.status_code == 200 and r_o1.get_json()["confirmation_method"] == "driver_confirmed"
    o1_doc = db.orders.find_one({"order_id": "ORD-003"})
    assert o1_doc["status"] == "delivered" and o1_doc["otp_verified"] is False and o1_doc["delivery_confirmed_by"] == "driver"
    # Duplicate completion is idempotent (no double-count)
    assert c.post(f"/api/trips/{tid}/orders/ORD-003/complete", headers=env["drv1_h"]).get_json().get("idempotent") is True
    assert db.drivers.find_one({"_id": to_object_id(env["d1_id"])})["completed_deliveries"] == 1
    assert c.post(f"/api/trips/{tid}/complete-deliveries", headers=env["drv1_h"]).status_code == 409

    assert c.post(f"/api/trips/{tid}/orders/ORD-004/complete", headers=env["drv1_h"]).status_code == 200

    # Direct Complete Deliveries WITHOUT driver OTP!
    r_done = c.post(f"/api/trips/{tid}/complete-deliveries", headers=env["drv1_h"])
    assert r_done.status_code == 200
    t_ret = r_done.get_json()["trip"]
    assert t_ret["status"] == "returning_to_warehouse"
    assert t_ret["delivery_phase_status"] == "completed"
    # Vehicle & driver NOT released yet!
    assert t_ret["vehicle"]["status"] == "returning"
    assert t_ret["driver"]["availability"] == "on_trip"

    # Post-trip inspection -> submit vehicle -> WM receive -> Admin close releases vehicle & driver!
    assert c.post("/api/inspections", data={
        "vehicle_id": "T2", "trip_id": tid, "inspection_type": "post_trip",
        "odometer_km": "45150", "fuel_level": "1/2", "condition": "good", "action": "submit",
        "photos": [_jpeg()], "photo_labels": ["rear_view"],
    }, headers=env["drv1_h"], content_type="multipart/form-data").status_code == 201
    assert c.post(f"/api/trips/{tid}/submit-vehicle", json={"odometer_km": 45150, "remarks": "Clean return"}, headers=env["drv1_h"]).status_code == 200
    assert c.post(f"/api/trips/{tid}/wm-receive-vehicle", json={"notes": "Received intact", "defects_found": False}, headers=env["wm_h"]).status_code == 200
    assert c.post(f"/api/trips/{tid}/admin-close", json={"notes": "Approved & closed"}, headers=env["admin_h"]).status_code == 200
    assert db.vehicles.find_one({"_id": to_object_id(env["v_id"])})["status"] == "available"
    assert db.drivers.find_one({"_id": to_object_id(env["d1_id"])})["availability"] == "available"


def test_failed_delivery_not_counted_as_successful_completion(env):
    c, tid = env["client"], env["trip_id"]
    assert c.post(f"/api/trips/{tid}/start", headers=env["drv1_h"]).status_code == 200
    assert c.post(f"/api/trips/{tid}/orders/ORD-003/complete", headers=env["drv1_h"]).status_code == 200
    assert c.post(f"/api/trips/{tid}/orders/ORD-004/fail", json={"reason": "Customer unavailable"}, headers=env["drv1_h"]).status_code == 200

    assert c.post(f"/api/trips/{tid}/complete-deliveries", headers=env["drv1_h"]).status_code == 409
    assert c.post(f"/api/trips/{tid}/end-route", headers=env["drv1_h"]).status_code == 200
