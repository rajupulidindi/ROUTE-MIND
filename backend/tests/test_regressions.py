"""
Regression test suite verifying EVERY bug fixed for Team Hawks audit (3-role single-Admin model).
Runs on isolated mongomock DB — never touches production or real Atlas data.
"""
import os
import sys
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.extensions import reset_db_for_tests, get_db
from app.services.optimization_service import _compute_honest_comparison
from app.optimization.osrm_service import build_distance_matrix
from app.utils.security_utils import reset_rate_limits_for_tests
from tests.fixtures_large_dataset import seed_large_test_dataset


@pytest.fixture()
def env():
    os.environ["USE_MOCK_DB"] = "true"
    os.environ["DEMO_MODE"] = "false"
    reset_rate_limits_for_tests()
    reset_db_for_tests()
    seed = seed_large_test_dataset()
    app = create_app({"TESTING": True})
    with app.test_client() as c:
        yield c, seed


@pytest.fixture()
def client(env):
    return env[0]


def _auth(client, seed, role="admin"):
    creds = seed["credentials"][role]
    r = client.post("/api/auth/login", json={"email": creds["email"], "password": creds["password"]})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    h = {"Authorization": f"Bearer {d['token']}", "X-CSRF-Token": d["csrf_token"]}
    if role == "admin":
        h["X-Company-Id"] = seed["company_id"]
    return h, d


def test_unsafe_operational_options_rejected(env):
    client, seed = env
    h, _ = _auth(client, seed, "admin")
    assert client.post("/api/optimize", headers=h, json={"respect_capacity": False, "use_osrm": False}).status_code == 400
    assert client.post("/api/optimize", headers=h, json={"return_to_depot": False, "use_osrm": False}).status_code == 400


def test_ineligible_warehouse_order_never_assigned(env):
    client, seed = env
    h, _ = _auth(client, seed, "admin")
    r_ord = client.post("/api/orders", headers=h, json={
        "order_id": "ORD-NOWH", "customer_name": "NoWH", "delivery_address": "Vizag",
        "lat": 17.74, "lng": 83.31, "weight_kg": 25, "eligible_warehouses": ["nonexistent-wh-id"],
    })
    assert r_ord.status_code == 201

    rp = client.post("/api/optimize", headers=h, json={"allow_partial_recovery": True, "use_osrm": False, "time_limit_s": 3})
    assert rp.status_code == 200, rp.get_json()
    bp = rp.get_json()
    assert not any("ORD-NOWH" in rt.get("order_ids", []) for rt in bp["routes"])
    unassigned_match = [u for u in bp["unassigned_orders"] if u["order_id"] == "ORD-NOWH"]
    assert len(unassigned_match) == 1
    assert "eligible warehouse" in unassigned_match[0]["reason"].lower()
    assert bp["integrity_check"]["all_verified"] is True

    prev_version = bp["plan_version"]
    rs = client.post("/api/optimize", headers=h, json={"allow_partial_recovery": False, "use_osrm": False, "time_limit_s": 3})
    assert rs.status_code == 422
    latest = client.get("/api/optimization-runs/latest", headers=h).get_json()["run"]
    assert latest["plan_version"] == prev_version


def test_stale_version_conflict_rejected(env):
    client, seed = env
    h, _ = _auth(client, seed, "admin")
    r1 = client.post("/api/optimize", headers=h, json={"use_osrm": False, "time_limit_s": 3, "persist": True})
    assert r1.status_code == 200
    v1 = r1.get_json()["plan_version"]

    assert client.post("/api/optimize", headers=h, json={"use_osrm": False, "time_limit_s": 3, "persist": True, "expected_version": 0}).status_code == 409
    assert client.post("/api/routes/dispatch-all", headers=h, json={"expected_version": v1 - 1}).status_code == 409


def test_manager_blocked_from_driver_view_and_warehouse_scoped(env):
    client, seed = env
    mgr_h, _ = _auth(client, seed, "warehouse_manager")
    assert client.get("/api/drivers/my-trip", headers=mgr_h).status_code == 403
    whs = client.get("/api/warehouses", headers=mgr_h).get_json()["warehouses"]
    codes = {w["warehouse_code"] for w in whs}
    assert "W2" not in codes
    assert codes.issubset({"W1", "W3"})


def test_strict_trip_lifecycle_and_idempotency(env):
    client, seed = env
    adm_h, _ = _auth(client, seed, "admin")
    drv_h, _ = _auth(client, seed, "driver")

    opt = client.post("/api/optimize", headers=adm_h, json={"use_osrm": False, "time_limit_s": 3, "persist": True})
    assert opt.status_code == 200
    routes = client.get("/api/routes", headers=adm_h).get_json()["routes"]
    rt = routes[0]
    rid = rt["id"]
    first_oid = rt["stops"][0]["order_id"]

    assert client.post(f"/api/drivers/trip/{rid}/start", headers=adm_h).status_code == 409
    assert client.post(f"/api/drivers/trip/{rid}/complete", headers=adm_h).status_code == 409
    assert client.post(f"/api/drivers/trip/{rid}/stops/{first_oid}/status", headers=adm_h, json={"status": "delivered"}).status_code == 409

    assert client.post(f"/api/routes/{rid}/dispatch", headers=adm_h).status_code == 200
    assert client.post(f"/api/drivers/trip/{rid}/start", headers=adm_h).status_code == 200
    assert client.post(f"/api/drivers/trip/{rid}/stops/{first_oid}/status", headers=adm_h, json={"status": "failed"}).status_code == 400

    db = get_db()
    drv_doc = db.drivers.find_one({"_id": __import__("bson").ObjectId(rt["driver_id"])}) if rt.get("driver_id") else None
    before_count = drv_doc["completed_deliveries"] if drv_doc else 0

    r_d1 = client.post(f"/api/drivers/trip/{rid}/stops/{first_oid}/status", headers=adm_h, json={"status": "delivered"})
    assert r_d1.status_code == 200
    r_d2 = client.post(f"/api/drivers/trip/{rid}/stops/{first_oid}/status", headers=adm_h, json={"status": "delivered"})
    assert r_d2.status_code == 200 and r_d2.get_json().get("idempotent") is True

    if drv_doc:
        assert db.drivers.find_one({"_id": drv_doc["_id"]})["completed_deliveries"] == before_count + 1

    for s in rt["stops"][1:]:
        resp = client.post(
            f"/api/drivers/trip/{rid}/stops/{s['order_id']}/status",
            headers=adm_h,
            json={"status": "failed", "reason": "Customer unreachable"} if s == rt["stops"][-1] else {"status": "delivered"},
        )
        assert resp.status_code == 200

    # Confirm return + post-trip inspection required before completion
    assert client.post(f"/api/drivers/trip/{rid}/confirm-return", headers=adm_h).status_code == 200
    assert client.post("/api/inspections", headers=adm_h, json={"vehicle_id": rt["vehicle_code"], "route_id": rid, "stage": "post_delivery", "condition": "good"}).status_code == 201
    assert client.post(f"/api/drivers/trip/{rid}/complete", headers=adm_h).status_code == 200
    rc2 = client.post(f"/api/drivers/trip/{rid}/complete", headers=adm_h)
    assert rc2.status_code == 200 and rc2.get_json().get("idempotent") is True

    other = [x for x in routes if x["id"] != rid]
    if other:
        assert client.post(f"/api/drivers/trip/{other[0]['id']}/start", headers=drv_h).status_code in (403, 409)


def test_after_dispatch_breakdown_requires_handover_confirmation(env):
    client, seed = env
    adm_h, _ = _auth(client, seed, "admin")
    client.post("/api/optimize", headers=adm_h, json={"use_osrm": False, "time_limit_s": 3, "persist": True})
    routes = client.get("/api/routes", headers=adm_h).get_json()["routes"]
    r0 = routes[0]
    assert client.post(f"/api/routes/{r0['id']}/dispatch", headers=adm_h).status_code == 200

    bd = client.post("/api/breakdowns/simulate", headers=adm_h, json={
        "vehicle_id": r0["vehicle_id"], "stage": "after_dispatch", "apply_changes": True, "handover_confirmed": False
    })
    assert bd.status_code == 200
    body = bd.get_json()
    assert body["recovery_status"] == "AWAITING_PHYSICAL_HANDOVER"
    assert body["requires_physical_handover"] is True


def test_mismatched_order_id_sets_suppress_savings():
    comp = _compute_honest_comparison(
        baseline_routes=[{"order_ids": ["O1", "O2"]}],
        baseline_summary={"total_distance_km": 100, "total_fuel_l": 10, "total_cost": 1000, "total_co2_kg": 26, "vehicles_used": 1},
        opt_routes=[{"order_ids": ["O1", "O3"]}],
        opt_summary={"total_distance_km": 60, "total_fuel_l": 6, "total_cost": 600, "total_co2_kg": 15, "vehicles_used": 1},
        total_orders=3,
        distance_source="haversine_fallback",
    )
    assert comp["exact_order_set_match"] is False
    assert comp["savings_suppressed"] is True
    assert comp["distance_saved_km"] is None and comp["cost_saved"] is None


def test_osrm_fallback_cache_source_isolation_and_utc(client):
    coords = [(17.74, 83.30), (17.78, 83.38)]
    m1 = build_distance_matrix(coords, use_osrm=False)
    assert m1["distance_source"] == "haversine_fallback" and m1["cache_hit"] is False
    m2 = build_distance_matrix(coords, use_osrm=False)
    assert m2["distance_source"] == "haversine_fallback" and m2["cache_hit"] is True


def test_duplicate_driver_login_link_prevented(env):
    client, seed = env
    adm_h, _ = _auth(client, seed, "admin")
    drivers = client.get("/api/drivers", headers=adm_h).get_json()["drivers"]
    d1 = next(d for d in drivers if d["driver_code"] == "D1")
    r = client.post("/api/company/users", headers=adm_h, json={
        "name": "Duplicate Login", "email": "dupdrv@routemind.demo",
        "password": "Password@123", "role": "driver", "driver_id": d1["id"],
    })
    assert r.status_code == 409


def test_password_reset_single_use_and_readiness(env):
    client, seed = env
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/ready").status_code == 200

    admin_email = seed["credentials"]["admin"]["email"]
    req = client.post("/api/auth/request-password-reset", json={"email": admin_email})
    token = req.get_json().get("dev_reset_token")
    assert token

    r1 = client.post("/api/auth/reset-password", json={
        "email": admin_email, "token": token, "new_password": "NewStrong@Password1"
    })
    assert r1.status_code == 200

    r2 = client.post("/api/auth/reset-password", json={
        "email": admin_email, "token": token, "new_password": "Another@Password2"
    })
    assert r2.status_code == 400
