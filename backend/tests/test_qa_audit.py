"""
Production-readiness QA audit tests covering security, RBAC, inspections,
demo reset isolation, rate limiting, production startup guards, and blob exports.
"""
import io
import os
import sys
import pytest
from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.extensions import reset_db_for_tests, get_db
from app.utils.security_utils import reset_rate_limits_for_tests
from app.config import Config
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


def _login_role(client, seed, role="admin"):
    creds = seed["credentials"][role]
    r = client.post("/api/auth/login", json={"email": creds["email"], "password": creds["password"]})
    assert r.status_code == 200, r.get_json()
    data = r.get_json()
    h = {"Authorization": f"Bearer {data['token']}", "X-CSRF-Token": data["csrf_token"]}
    if role == "admin":
        h["X-Company-Id"] = seed["company_id"]
    return h, data


def test_inspection_approve_and_reject_rbac_and_validation(env):
    client, seed = env
    adm_h, _ = _login_role(client, seed, "admin")
    drv_h, _ = _login_role(client, seed, "driver")

    img = Image.new("RGB", (32, 32), color=(32, 59, 50))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    up = client.post(
        "/api/inspections", headers=drv_h,
        data={"vehicle_id": "T1", "stage": "pre_delivery", "condition": "good", "photos": (buf, "bay.png")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    insp_id = up.get_json()["inspection"]["id"]

    assert client.patch(f"/api/inspections/{insp_id}/verify", headers=drv_h, json={"status": "approved"}).status_code == 403
    assert client.patch(f"/api/inspections/{insp_id}/verify", headers=adm_h, json={"status": "rejected"}).status_code == 400
    rej = client.patch(f"/api/inspections/{insp_id}/verify", headers=adm_h, json={"status": "rejected", "reason": "Blurry photo"})
    assert rej.status_code == 200 and rej.get_json()["verification_status"] == "rejected"
    app_r = client.patch(f"/api/inspections/{insp_id}/verify", headers=adm_h, json={"status": "approved"})
    assert app_r.status_code == 200 and app_r.get_json()["verified"] is True


def test_driver_edit_and_conflict_guard(env):
    client, seed = env
    adm_h, _ = _login_role(client, seed, "admin")
    drivers = client.get("/api/drivers", headers=adm_h).get_json()["drivers"]
    d1 = next(d for d in drivers if d["driver_code"] == "D1")
    d2 = next(d for d in drivers if d["driver_code"] == "D2")

    ru = client.put(f"/api/drivers/{d1['id']}", headers=adm_h, json={"phone": "+91 90000 12345", "availability": "on_duty"})
    assert ru.status_code == 200 and ru.get_json()["driver"]["phone"] == "+91 90000 12345"
    assert client.put(f"/api/drivers/{d1['id']}", headers=adm_h, json={"vehicle_id": d2["vehicle_id"]}).status_code == 409


def test_demo_reset_removed_returns_404(env):
    client, seed = env
    adm_h, _ = _login_role(client, seed, "admin")
    assert client.post("/api/auth/demo-reset", headers=adm_h).status_code in (404, 410)
    assert client.post("/api/auth/demo-login", json={"role": "admin"}).status_code in (404, 410)


def test_warehouse_deactivation_blocks_planned_dispatch(env):
    client, seed = env
    adm_h, _ = _login_role(client, seed, "admin")
    client.post("/api/optimize", headers=adm_h, json={"use_osrm": False, "time_limit_s": 3, "persist": True})
    whs = client.get("/api/warehouses", headers=adm_h).get_json()["warehouses"]
    routes = client.get("/api/routes", headers=adm_h).get_json()["routes"]
    used_wh_id = routes[0]["warehouse_id"]
    client.put(f"/api/warehouses/{used_wh_id}", headers=adm_h, json={"status": "inactive"})
    assert client.post(f"/api/routes/{routes[0]['id']}/dispatch", headers=adm_h).status_code == 409
    assert len(whs) == 3


def test_suspended_company_blocked_and_blob_exports_cookie_auth(env):
    client, seed = env
    adm_h, _ = _login_role(client, seed, "admin")
    cid = seed["company_id"]
    client.post("/api/optimize", headers=adm_h, json={"use_osrm": False, "time_limit_s": 3, "persist": True})

    csv_r = client.get("/api/reports/export/csv", headers={"X-Company-Id": cid})
    assert csv_r.status_code == 200 and "text/csv" in csv_r.content_type
    pdf_r = client.get("/api/reports/export/pdf", headers={"X-Company-Id": cid})
    assert pdf_r.status_code == 200 and "application/pdf" in pdf_r.content_type

    # Suspend company -> Warehouse Manager session immediately returns 401/403!
    wm_h, _ = _login_role(client, seed, "warehouse_manager")
    db = get_db()
    from app.utils.helpers import to_object_id
    db.companies.update_one({"_id": to_object_id(cid)}, {"$set": {"status": "suspended"}})
    assert client.get("/api/warehouses", headers=wm_h).status_code in (401, 403)


def test_login_rate_limiting_enforced(client):
    hit_429 = False
    for _ in range(30):
        r = client.post("/api/auth/login", json={"email": "nobody@test.com", "password": "wrongpassword"})
        if r.status_code == 429:
            hit_429 = True
            break
    assert hit_429 is True


def test_production_startup_rejects_insecure_config():
    orig_prod, orig_secret, orig_mock = Config.IS_PRODUCTION, Config.SECRET_KEY, Config.USE_MOCK_DB
    try:
        Config.IS_PRODUCTION = True
        Config.SECRET_KEY = "dev-only-short"
        Config.USE_MOCK_DB = False
        with pytest.raises(RuntimeError):
            create_app({"TESTING": False})
    finally:
        Config.IS_PRODUCTION, Config.SECRET_KEY, Config.USE_MOCK_DB = orig_prod, orig_secret, orig_mock
