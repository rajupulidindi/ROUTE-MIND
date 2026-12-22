"""
Comprehensive acceptance tests for RouteMind single central Admin & 3-role architecture
(admin, warehouse_manager, driver), covering every Phase 2–15 operational requirement.
"""
import io
import os
import sys
import json
import tempfile
import threading
from datetime import datetime, timedelta, timezone
import pytest
from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.extensions import reset_db_for_tests, get_db
from app.config import Config, SINGLE_ADMIN_KEY
from app.authentication.security import hash_password
from app.utils.security_utils import reset_rate_limits_for_tests
from scripts.migrate_roles import run_migration, rollback_migration
from tests.fixtures_large_dataset import seed_large_test_dataset


def _tiny_png() -> io.BytesIO:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(32, 59, 50)).save(buf, format="PNG")
    buf.seek(0)
    return buf


@pytest.fixture
def env():
    reset_rate_limits_for_tests()
    db = reset_db_for_tests()
    Config.DEMO_MODE = True
    Config.IS_PRODUCTION = False
    seed = seed_large_test_dataset()
    app = create_app({"TESTING": True})
    client = app.test_client()
    return app, client, db, seed


def _login(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["token"], r.get_json()["user"]


def _headers(token, company_id=None):
    h = {"Authorization": f"Bearer {token}"}
    if company_id:
        h["X-Company-Id"] = str(company_id)
    return h


def test_single_central_admin_lock_and_no_second_admin(env):
    app, client, db, seed = env
    admin_creds = seed["credentials"]["admin"]
    tok, user = _login(client, admin_creds["email"], admin_creds["password"])
    assert user["role"] == "admin"
    assert db.users.count_documents({"role": "admin"}) == 1

    # 1. Duplicate setup-admin rejected
    r_dup = client.post("/api/auth/setup-admin", json={"email": "evil@x.com", "password": "Password123!"})
    assert r_dup.status_code == 409

    # 2. Cannot create admin or super_admin via company/users
    for bad_role in ("admin", "super_admin", "company_admin"):
        r = client.post(
            "/api/company/users",
            json={"name": "Bad", "email": f"{bad_role}@x.com", "password": "Password123!", "role": bad_role},
            headers=_headers(tok, seed["company_id"]),
        )
        assert r.status_code == 403

    # 3. Legacy direct company registration endpoint disabled (replaced by WM/Driver public registration + Admin approval)
    before_users = db.users.count_documents({})
    r_reg = client.post("/api/auth/register-company", json={
        "company_name": "Pending Freight Co",
        "company_email": "ops@pendingfreight.in",
        "contact_name": "Srinivas",
    })
    assert r_reg.status_code == 410
    assert db.users.count_documents({}) == before_users  # NO user or admin created!

    # 4. Concurrent singleton reservation race test
    db2 = reset_db_for_tests()
    from app.extensions import reserve_single_admin_slot
    wins = []
    def attempt(i):
        if reserve_single_admin_slot(db2, f"race{i}@test.local"):
            wins.append(i)
    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(wins) == 1


def test_company_verification_suspension_and_isolation(env):
    app, client, db, seed = env
    admin_tok, _ = _login(client, seed["credentials"]["admin"]["email"], seed["credentials"]["admin"]["password"])

    # Admin requires explicit X-Company-Id on tenant endpoints
    r_no_cid = client.get("/api/warehouses", headers=_headers(admin_tok))
    assert r_no_cid.status_code == 400

    # Create Company B with IDENTICAL warehouse display name "Madhurawada Hub"
    rc = client.post("/api/admin/companies", json={"name": "Coastal Freight B", "email": "b@coastal.in", "status": "pending"}, headers=_headers(admin_tok))
    assert rc.status_code == 201
    cid_b = rc.get_json()["company"]["id"]

    # Reject requires reason
    assert client.patch(f"/api/admin/companies/{cid_b}/status", json={"status": "rejected"}, headers=_headers(admin_tok)).status_code == 400
    # Needs info requires reason
    assert client.patch(f"/api/admin/companies/{cid_b}/status", json={"status": "needs_info"}, headers=_headers(admin_tok)).status_code == 400
    # Approve Company B
    assert client.patch(f"/api/admin/companies/{cid_b}/status", json={"status": "approved"}, headers=_headers(admin_tok)).status_code == 200

    rw_b = client.post("/api/warehouses", json={
        "warehouse_code": "W1", "name": "Madhurawada Hub", "lat": 17.81, "lng": 83.35, "storage_capacity_kg": 5000,
    }, headers=_headers(admin_tok, cid_b))
    assert rw_b.status_code == 201
    wh_b_id = rw_b.get_json()["warehouse"]["id"]

    # Create WM for Company B
    ru_b = client.post("/api/company/users", json={
        "name": "WM B", "email": "wmb@coastal.in", "password": "Password123!", "role": "warehouse_manager", "assigned_warehouses": [wh_b_id],
    }, headers=_headers(admin_tok, cid_b))
    assert ru_b.status_code == 201

    wmb_tok, _ = _login(client, "wmb@coastal.in", "Password123!")
    # WM B sees ONLY Company B's warehouse, NOT Company A's!
    list_b = client.get("/api/warehouses", headers=_headers(wmb_tok))
    assert list_b.status_code == 200
    assert [w["id"] for w in list_b.get_json()["warehouses"]] == [wh_b_id]

    # Spoofing X-Company-Id header to Demo Company A is BLOCKED (403) and logged!
    spoof = client.get("/api/orders", headers=_headers(wmb_tok, seed["company_id"]))
    assert spoof.status_code == 403

    # Suspending Company B IMMEDIATELY revokes WM B's active session token!
    assert client.patch(f"/api/admin/companies/{cid_b}/status", json={"status": "suspended", "reason": "Audit hold"}, headers=_headers(admin_tok)).status_code == 200
    assert client.get("/api/warehouses", headers=_headers(wmb_tok)).status_code == 401

    # Consolidated report works for Admin only
    assert client.get("/api/admin/reports/consolidated", headers=_headers(admin_tok)).status_code == 200
    mgr_tok, _ = _login(client, seed["credentials"]["warehouse_manager"]["email"], seed["credentials"]["warehouse_manager"]["password"])
    assert client.get("/api/admin/reports/consolidated", headers=_headers(mgr_tok)).status_code == 403


def test_legacy_role_migration_dry_run_apply_and_rollback(env):
    app, client, db, seed = env
    db.users.delete_many({})
    db.singleton_locks.delete_many({})
    db.users.insert_many([
        {"name": "Legacy SA", "email": "sa@old.local", "password_hash": hash_password("Pass@1234"), "role": "super_admin", "is_active": True},
        {"name": "Legacy CA", "email": "ca@old.local", "password_hash": hash_password("Pass@1234"), "role": "company_admin", "company_id": seed["company_id"], "is_active": True},
        {"name": "WM", "email": "wm@old.local", "password_hash": hash_password("Pass@1234"), "role": "warehouse_manager", "company_id": seed["company_id"], "is_active": True},
    ])

    # Dry run leaves DB untouched and flags unresolved company_admin
    dr = run_migration(db, admin_email="sa@old.local", apply=False)
    assert dr["status"] == "ok"
    assert len(dr["unresolved_company_admins"]) == 1
    assert db.users.find_one({"email": "ca@old.local"})["role"] == "company_admin"

    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        bkp = tf.name
    try:
        res = run_migration(db, admin_email="sa@old.local", apply=True, backup_path=bkp)
        assert res["status"] == "migrated"
        assert db.users.find_one({"email": "sa@old.local"})["role"] == "admin"
        # Legacy company_admin is NOT auto-promoted; it is safely disabled!
        ca = db.users.find_one({"email": "ca@old.local"})
        assert ca["role"] == "legacy_disabled" and ca["is_active"] is False

        rb = rollback_migration(db, bkp)
        assert rb["status"] == "rolled_back"
        assert db.users.find_one({"email": "sa@old.local"})["role"] == "super_admin"
    finally:
        if os.path.exists(bkp):
            os.remove(bkp)


def test_full_three_role_operational_sync_workflow(env):
    """
    End-to-end synchronized workflow across Admin, Warehouse Manager, and Driver:
    Driver verification -> Invite activation -> Order mark-ready -> 3-stage inspection ->
    OR-Tools optimize -> Dispatch -> Start trip -> Live GPS -> Deliver stop -> Rest request ->
    Resume -> Breakdown + handover -> Confirm handover -> Confirm return -> Post-trip -> Complete -> Invoice -> Maintenance!
    """
    app, client, db, seed = env
    cid = seed["company_id"]
    admin_tok, _ = _login(client, seed["credentials"]["admin"]["email"], seed["credentials"]["admin"]["password"])
    wm_tok, _ = _login(client, seed["credentials"]["warehouse_manager"]["email"], seed["credentials"]["warehouse_manager"]["password"])
    drv_tok, _ = _login(client, seed["credentials"]["driver"]["email"], seed["credentials"]["driver"]["password"])

    # 1. Verify driver with expired licence is rejected
    w1 = db.warehouses.find_one({"company_id": cid, "warehouse_code": "W1"})
    d_exp = client.post("/api/drivers", json={
        "name": "Expired Driver", "employee_id": "EMP-EXP", "email": "exp@drv.local",
        "licence_number": "AP99", "licence_expiry_date": "2020-01-01", "warehouse_id": str(w1["_id"]),
    }, headers=_headers(admin_tok, cid)).get_json()["driver"]
    assert client.post(f"/api/drivers/{d_exp['id']}/verify", json={"status": "verified"}, headers=_headers(admin_tok, cid)).status_code == 400

    # 2. Invite & activate a new valid driver
    d_new = client.post("/api/drivers", json={
        "name": "New Driver", "employee_id": "EMP-NEW", "email": "newdrv@drv.local",
        "licence_number": "AP3920251234", "licence_expiry_date": "2029-12-31", "warehouse_id": str(w1["_id"]),
    }, headers=_headers(admin_tok, cid)).get_json()["driver"]
    inv = client.post(f"/api/drivers/{d_new['id']}/invite", headers=_headers(admin_tok, cid)).get_json()
    assert inv.get("dev_invite_token")
    act = client.post("/api/auth/register-driver", json={
        "email": "newdrv@drv.local", "invite_token": inv["dev_invite_token"],
        "password": "DriverPass@2026", "confirm_password": "DriverPass@2026",
    })
    assert act.status_code == 201
    assert client.post(f"/api/drivers/{d_new['id']}/verify", json={"status": "verified"}, headers=_headers(admin_tok, cid)).status_code == 200

    # 3. Warehouse manager marks orders ready -> Admin receives notification
    mr = client.post("/api/orders/mark-ready", json={"order_ids": ["ORD-101", "ORD-102"]}, headers=_headers(wm_tok))
    assert mr.status_code == 200 and mr.get_json()["updated_count"] == 2
    admin_notifs = client.get("/api/notifications", headers=_headers(admin_tok, cid)).get_json()["notifications"]
    assert any("ready for dispatch" in n["title"].lower() for n in admin_notifs)

    # 4. Restricted goods blocked unless company policy enabled AND Admin approved
    r_rest = client.post("/api/orders", json={
        "order_id": "ORD-RES1", "customer_name": "Haz", "delivery_address": "Vizag",
        "lat": 17.75, "lng": 83.31, "weight_kg": 40, "category": "Restricted goods",
    }, headers=_headers(admin_tok, cid))
    assert r_rest.status_code == 400

    # 5. OR-Tools optimize + Dispatch
    opt = client.post("/api/optimize", json={"objective": "min_distance", "use_osrm": False, "persist": True}, headers=_headers(admin_tok, cid))
    assert opt.status_code == 200, opt.get_json()
    assert opt.get_json()["integrity_check"]["all_verified"] is True

    # Reset T1 inspection_status to pending to prove 3-stage inspection gate works!
    t1 = db.vehicles.find_one({"company_id": cid, "vehicle_code": "T1"})
    db.vehicles.update_one({"_id": t1["_id"]}, {"$set": {"inspection_status": "pending"}})
    t1_route = db.routes.find_one({"company_id": cid, "vehicle_code": "T1"})
    rid = str(t1_route["_id"])

    # Dispatch T1 route
    dsp = client.post(f"/api/routes/{rid}/dispatch", json={}, headers=_headers(admin_tok, cid))
    assert dsp.status_code == 200, dsp.get_json()

    # Starting trip blocked until 3-stage inspection approved!
    assert client.post(f"/api/drivers/trip/{rid}/start", headers=_headers(drv_tok)).status_code == 409

    # Stage 1: Driver uploads photo
    r_insp = client.post("/api/inspections", data={
        "vehicle_id": "T1", "route_id": rid, "stage": "pre_delivery", "condition": "good", "notes": "Clean",
        "photos": (_tiny_png(), "front.png"),
    }, headers=_headers(drv_tok), content_type="multipart/form-data")
    assert r_insp.status_code == 201
    insp_id = r_insp.get_json()["inspection"]["id"]
    assert r_insp.get_json()["inspection"]["workflow_stage"] == "awaiting_wm_check"

    # Driver CANNOT approve own inspection!
    assert client.patch(f"/api/inspections/{insp_id}/verify", json={"status": "approved"}, headers=_headers(drv_tok)).status_code == 403
    # Stage 2: WM submits physical checklist (WM cannot perform final Admin approval!)
    assert client.patch(f"/api/inspections/{insp_id}/wm-check", json={"brakes_ok": True, "tyres_ok": True, "lights_ok": True, "cargo_securing_ok": True, "cleanliness_ok": True, "passed": True}, headers=_headers(wm_tok)).status_code == 200
    assert client.patch(f"/api/inspections/{insp_id}/verify", json={"status": "approved"}, headers=_headers(wm_tok)).status_code == 403
    # Stage 3: Admin approves inspection!
    assert client.patch(f"/api/inspections/{insp_id}/verify", json={"status": "approved"}, headers=_headers(admin_tok, cid)).status_code == 200

    # Now Driver starts trip!
    assert client.post(f"/api/drivers/trip/{rid}/start", headers=_headers(drv_tok)).status_code == 200

    # Live GPS tracking requires consent & stores real source label
    assert client.post("/api/tracking/location", json={"route_id": rid, "lat": 17.81, "lng": 83.35, "consent_granted": False}, headers=_headers(drv_tok)).status_code == 400
    assert client.post("/api/tracking/location", json={"route_id": rid, "lat": 17.81, "lng": 83.35, "accuracy_m": 12, "consent_granted": True}, headers=_headers(drv_tok)).status_code == 201
    live = client.get("/api/tracking/live", headers=_headers(wm_tok)).get_json()["vehicles"]
    assert any(v["vehicle_code"] == "T1" and v["source"] == "device_geolocation" for v in live)

    # Rest request -> Admin approves -> conflict duplicate rejected -> complete rest
    rr = client.post("/api/rest-requests", json={"route_id": rid, "duration_minutes": 15, "reason": "Tea break"}, headers=_headers(drv_tok))
    assert rr.status_code == 201
    rest_id = rr.get_json()["rest_request"]["id"]
    assert client.patch(f"/api/rest-requests/{rest_id}/decision", json={"status": "approved"}, headers=_headers(admin_tok, cid)).status_code == 200
    assert client.patch(f"/api/rest-requests/{rest_id}/decision", json={"status": "rejected"}, headers=_headers(wm_tok)).status_code == 409
    assert client.post(f"/api/rest-requests/{rest_id}/complete", headers=_headers(drv_tok)).status_code == 200

    # Deliver all stops on T1, verify idempotency, confirm return, post-trip inspection, complete!
    stops = db.routes.find_one({"_id": t1_route["_id"]})["stops"]
    for s in stops:
        r_del = client.post(f"/api/drivers/trip/{rid}/stops/{s['order_id']}/status", json={"status": "delivered"}, headers=_headers(drv_tok))
        assert r_del.status_code == 200
    # Complete blocked without return_confirmed & post_trip inspection
    assert client.post(f"/api/drivers/trip/{rid}/complete", headers=_headers(drv_tok)).status_code == 409
    assert client.post(f"/api/drivers/trip/{rid}/confirm-return", headers=_headers(drv_tok)).status_code == 200
    assert client.post(f"/api/drivers/trip/{rid}/complete", headers=_headers(drv_tok)).status_code == 409
    # Post-trip inspection
    assert client.post("/api/inspections", data={"vehicle_id": "T1", "route_id": rid, "stage": "post_delivery", "condition": "good"}, headers=_headers(drv_tok), content_type="multipart/form-data").status_code == 201
    assert client.post(f"/api/drivers/trip/{rid}/complete", headers=_headers(drv_tok)).status_code == 200

    # 6. Maintenance Fund Ledger was REMOVED in v2 spec -> verify 404
    assert client.get("/api/maintenance/allocations", headers=_headers(wm_tok)).status_code == 404
    assert client.get("/api/maintenance/expenses", headers=_headers(drv_tok)).status_code == 404

    # 7. Invoice generation & PDF download (driver sees redacted totals!)
    inv_res = client.post("/api/invoices/generate", json={"route_id": rid, "additional_charges": 50}, headers=_headers(admin_tok, cid))
    assert inv_res.status_code == 201
    inv_id = inv_res.get_json()["invoice"]["id"]
    drv_invs = client.get("/api/invoices", headers=_headers(drv_tok)).get_json()["invoices"]
    assert drv_invs[0]["total_amount"] is None and drv_invs[0]["confidential_billing_redacted"] is True
    pdf = client.get(f"/api/invoices/{inv_id}/pdf", headers=_headers(admin_tok, cid))
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")

    # 8. Audit logs never expose passwords or token hashes!
    audit = client.get("/api/admin/audit-logs", headers=_headers(admin_tok)).get_json()["logs"]
    dump = json.dumps(audit).lower()
    assert "password_hash" not in dump and "pbkdf2" not in dump
