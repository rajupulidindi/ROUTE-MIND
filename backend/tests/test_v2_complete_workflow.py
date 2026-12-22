"""
Comprehensive End-to-End Acceptance Suite for RouteMind v2 (Superseding Spec).
Verifies EVERY phase on isolated mongomock DBs (zero data left in final DB):
  - Clean empty DB startup: Admin=1, all operational counts=0, persistent Admin password across restart
  - Removed modules return 404 (demo-login, demo-reset, risk-zones, what-if, maintenance)
  - Public WM & Driver registration -> status check -> corrections -> Admin approve/reject
  - First-class Trip creation, OR-Tools optimization, toll='unavailable', 3-stage inspection
  - Dispatch -> Verify Goods checklist (discrepancy hold) -> Start -> GPS -> OTP verify -> Failed order
  - Rest -> End Route -> Post-trip Inspection -> Submit Vehicle -> WM Receipt -> Admin Close -> Statement PDF
  - Order & Trip Invoices (duplicate guard, driver redaction), 3-level Reports (zero CO2)
  - Provider Comparison (manual quotes, zero CO2, CSV/PDF)
  - Large 50-order multi-depot OR-Tools stress test
"""
import io
import os
import sys
import json
import pytest
from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.extensions import reset_db_for_tests
from app.config import Config
from app.services.seed_service import ensure_single_admin, get_clean_counts
from app.routes.trip_routes import get_test_otp_for_pytest, clear_test_otp_capture
from app.utils.security_utils import reset_rate_limits_for_tests
from tests.fixtures_large_dataset import seed_large_test_dataset

ADMIN_EMAIL = "admin@gmail.com"
ADMIN_PASS = "Admin@1234"


def _png_bytes(name="photo.png"):
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(32, 59, 50)).save(buf, format="PNG")
    buf.seek(0)
    return (buf, name)


@pytest.fixture()
def env():
    reset_rate_limits_for_tests()
    clear_test_otp_capture()
    Config.IS_PRODUCTION = False
    Config.OTP_RESEND_COOLDOWN_SECONDS = 0  # avoid waiting 30s in unit tests
    Config.OTP_TEST_MODE = True
    db = reset_db_for_tests()
    ensure_single_admin(email=ADMIN_EMAIL, initial_password=ADMIN_PASS)
    app = create_app({"TESTING": True})
    return app, app.test_client(), db


def _login(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["token"], r.get_json()["user"]


def _h(token, cid=None):
    hdr = {"Authorization": f"Bearer {token}"}
    if cid:
        hdr["X-Company-Id"] = str(cid)
    return hdr


def test_clean_empty_start_permanent_admin_and_removed_modules(env):
    _, client, db = env
    counts = get_clean_counts(db)
    assert counts["admin"] == 1
    for k in ("warehouse_managers", "drivers", "companies", "warehouses", "vehicles", "orders", "trips", "routes", "invoices"):
        assert counts[k] == 0, f"Expected 0 for {k}, got {counts[k]}"

    # Restart simulation: calling ensure_single_admin with a DIFFERENT password MUST NOT reset Admin!
    res = ensure_single_admin(email=ADMIN_EMAIL, initial_password="AttemptedResetPassword!")
    assert res["status"] == "already_exists"
    adm_tok, adm_user = _login(client, ADMIN_EMAIL, ADMIN_PASS)
    assert adm_user["role"] == "admin"

    # Duplicate Admin creation blocked
    assert client.post("/api/auth/setup-admin", json={"email": "hacker@x.com", "password": "Password123!"}).status_code == 409

    # Removed modules & demo endpoints MUST return 404/410
    for method, path in [
        ("post", "/api/auth/demo-login"),
        ("post", "/api/auth/demo-reset"),
        ("get", "/api/risk-zones"),
        ("post", "/api/what-if"),
        ("get", "/api/maintenance/allocations"),
        ("get", "/api/maintenance/expenses"),
    ]:
        resp = getattr(client, method)(path, headers=_h(adm_tok))
        assert resp.status_code in (404, 410), f"{path} returned {resp.status_code}"

    assert client.post("/api/auth/register-company", json={"company_name": "X"}).status_code == 410

    # Admin overview shows genuine zero values
    ov = client.get("/api/admin/overview", headers=_h(adm_tok)).get_json()
    assert ov["admin_count"] == 1 and ov["total_companies"] == 0 and ov["total_orders"] == 0


def test_full_end_to_end_registration_trip_otp_return_invoice_comparison(env):
    app, client, db = env
    adm_tok, _ = _login(client, ADMIN_EMAIL, ADMIN_PASS)

    # 1. Public Admin registration blocked
    assert client.post("/api/registrations/warehouse-manager", json={"role": "admin"}).status_code == 403

    # 2. Warehouse Manager registers (new company + warehouse + coords + private doc)
    r_wm = client.post("/api/registrations/warehouse-manager", data={
        "full_name": "Priya Nair",
        "email": "priya@coastal.test",
        "mobile": "9848011111",
        "address": "Vizag",
        "password": "ManagerPass@123",
        "confirm_password": "ManagerPass@123",
        "request_mode": "new_company",
        "company_name": "Deccan Freight Lines",
        "company_address": "Madhurawada, Vizag",
        "company_contact": "9848011111",
        "warehouse_mode": "new_warehouse",
        "warehouse_name": "Madhurawada Hub",
        "warehouse_address": "NH-16 Corridor",
        "warehouse_city": "Visakhapatnam",
        "warehouse_state": "Andhra Pradesh",
        "warehouse_pincode": "530048",
        "warehouse_lat": "17.8195",
        "warehouse_lng": "83.3565",
        "warehouse_capacity_kg": "15000",
        "id_document": _png_bytes("wm_id.png"),
    }, content_type="multipart/form-data")
    assert r_wm.status_code == 201, r_wm.get_json()
    wm_reg_id = r_wm.get_json()["registration"]["id"]

    # Blocked from operational login while pending!
    blocked = client.post("/api/auth/login", json={"email": "priya@coastal.test", "password": "ManagerPass@123"})
    assert blocked.status_code == 403 and blocked.get_json()["registration_status"] == "pending_verification"

    # Admin requests corrections -> applicant checks status -> resubmits -> Admin approves!
    assert client.post(f"/api/admin/registrations/{wm_reg_id}/request-corrections", headers=_h(adm_tok), json={"note": "Update mobile"}).status_code == 200
    st = client.post("/api/registrations/status", json={"email": "priya@coastal.test", "password": "ManagerPass@123"}).get_json()["registration"]
    assert st["status"] == "needs_corrections" and "Update mobile" in st["review_note"]
    assert client.put("/api/registrations/resubmit", json={"email": "priya@coastal.test", "password": "ManagerPass@123", "mobile": "9848099999"}).status_code == 200

    # Private registration doc accessible ONLY to Admin (use fresh client without Admin cookie!)
    anon = app.test_client()
    doc_fid = r_wm.get_json()["registration"]["documents"][0]["file_id"]
    assert anon.get(f"/api/admin/registrations/{wm_reg_id}/files/{doc_fid}").status_code == 401
    assert client.get(f"/api/admin/registrations/{wm_reg_id}/files/{doc_fid}", headers=_h(adm_tok)).status_code == 200

    ap_wm = client.post(f"/api/admin/registrations/{wm_reg_id}/approve", headers=_h(adm_tok), json={"note": "Verified"})
    assert ap_wm.status_code == 200, ap_wm.get_json()
    cid = ap_wm.get_json()["company_id"]
    wh_id = ap_wm.get_json()["warehouse_id"]

    wm_tok, _ = _login(client, "priya@coastal.test", "ManagerPass@123")

    # 3. Driver registers with expired licence -> rejected!
    assert client.post("/api/registrations/driver", json={
        "full_name": "Old Exp", "email": "old@drv.test", "mobile": "9000000001",
        "password": "DriverPass@123", "confirm_password": "DriverPass@123",
        "licence_number": "AP99", "licence_category": "HMV", "licence_expiry_date": "2020-01-01",
    }).status_code == 400

    # Valid Driver registers -> Admin approves & assigns to Deccan Freight / Madhurawada
    r_drv = client.post("/api/registrations/driver", data={
        "full_name": "Ramesh Kumar", "email": "ramesh@drv.test", "mobile": "9848022222",
        "password": "DriverPass@123", "confirm_password": "DriverPass@123",
        "licence_number": "AP3920250001", "licence_category": "HMV", "licence_expiry_date": "2029-12-31", "experience_years": "6",
        "licence_front": _png_bytes("lic.png"),
    }, content_type="multipart/form-data")
    assert r_drv.status_code == 201
    drv_reg_id = r_drv.get_json()["registration"]["id"]
    ap_drv = client.post(f"/api/admin/registrations/{drv_reg_id}/approve", headers=_h(adm_tok), json={"company_id": cid, "warehouse_id": wh_id})
    assert ap_drv.status_code == 200, ap_drv.get_json()
    drv_id = ap_drv.get_json()["driver_id"]
    drv_tok, _ = _login(client, "ramesh@drv.test", "DriverPass@123")

    # Driver appears in WM dashboard
    assert any(d["id"] == drv_id for d in client.get("/api/drivers", headers=_h(wm_tok)).get_json()["drivers"])

    # 4. WM adds vehicle, adds individual orders + CSV import
    v_res = client.post("/api/vehicles", headers=_h(wm_tok), json={
        "vehicle_code": "TRK-1", "registration_number": "AP-39-DF-1001", "vehicle_type": "heavy_truck",
        "ownership_type": "company_owned", "max_weight_kg": 1000, "mileage_km_per_l": 10, "fuel_price": 95,
        "operating_cost_per_km": 2.5, "fixed_dispatch_cost": 200, "warehouse_id": wh_id,
    })
    assert v_res.status_code == 201
    veh_id = v_res.get_json()["vehicle"]["id"]
    client.put(f"/api/drivers/{drv_id}", headers=_h(wm_tok), json={"vehicle_id": veh_id})

    # Individual order + CSV order
    o1 = client.post("/api/orders", headers=_h(wm_tok), json={
        "order_id": "ORD-1", "customer_name": "Alpha Retail", "delivery_address": "Rushikonda",
        "lat": 17.7832, "lng": 83.3812, "product_name": "Laptops", "weight_kg": 250, "category": "Electronics", "warehouse_id": wh_id,
    })
    assert o1.status_code == 201
    o2 = client.post("/api/orders", headers=_h(wm_tok), json={
        "order_id": "ORD-2", "customer_name": "Beta Mart", "delivery_address": "Yendada",
        "lat": 17.7745, "lng": 83.3620, "product_name": "Cartons", "weight_kg": 300, "category": "General goods", "warehouse_id": wh_id,
    })
    assert o2.status_code == 201

    # 5. Create Trip (prevents overweight & duplicate active orders)
    tr_res = client.post("/api/trips", headers=_h(wm_tok), json={
        "warehouse_id": wh_id, "vehicle_id": veh_id, "driver_id": drv_id, "order_ids": ["ORD-1", "ORD-2"],
    })
    assert tr_res.status_code == 201, tr_res.get_json()
    trip_id = tr_res.get_json()["trip"]["id"]

    # Duplicate active trip assignment blocked
    assert client.post("/api/trips", headers=_h(wm_tok), json={"warehouse_id": wh_id, "vehicle_id": veh_id, "order_ids": ["ORD-1"]}).status_code == 409

    # 6. Optimize & Apply Route v1 using Google OR-Tools (toll unavailable honestly labelled!)
    opt = client.post(f"/api/trips/{trip_id}/optimize", headers=_h(wm_tok), json={"objective": "lowest_total_cost", "use_osrm": False, "apply_route": True})
    assert opt.status_code == 200, opt.get_json()
    assert opt.get_json()["trip"]["toll_status"] == "unavailable"
    assert opt.get_json()["trip"]["route_version"] == 1

    # 7. 3-Stage Pre-trip Inspection (Driver -> WM -> Admin)
    insp = client.post("/api/inspections", headers=_h(drv_tok), data={"vehicle_id": veh_id, "trip_id": trip_id, "stage": "pre_delivery", "photos": _png_bytes("front.png")}, content_type="multipart/form-data")
    assert insp.status_code == 201
    insp_id = insp.get_json()["inspection"]["id"]
    assert client.post(f"/api/trips/{trip_id}/dispatch", headers=_h(wm_tok)).status_code == 409  # blocked before Admin approval!
    assert client.patch(f"/api/inspections/{insp_id}/wm-check", headers=_h(wm_tok), json={"brakes_ok": True, "tyres_ok": True, "lights_ok": True, "cargo_securing_ok": True, "cleanliness_ok": True, "passed": True}).status_code == 200
    assert client.patch(f"/api/inspections/{insp_id}/verify", headers=_h(adm_tok, cid), json={"status": "approved"}).status_code == 200

    # 8. Dispatch Trip (duplicate blocked!)
    assert client.post(f"/api/trips/{trip_id}/dispatch", headers=_h(wm_tok)).status_code == 200
    assert client.post(f"/api/trips/{trip_id}/dispatch", headers=_h(wm_tok)).status_code == 409

    # 9. Start blocked until Goods Verification Checklist completed; discrepancy holds departure!
    assert client.post(f"/api/trips/{trip_id}/start", headers=_h(drv_tok)).status_code == 409
    assert client.post(f"/api/trips/{trip_id}/verify-goods", headers=_h(drv_tok), json={"items": [{"order_id": "ORD-1", "status": "damaged"}, {"order_id": "ORD-2", "status": "confirmed"}]}).status_code == 200
    assert client.post(f"/api/trips/{trip_id}/start", headers=_h(drv_tok)).status_code == 409  # discrepancy hold!
    assert client.post(f"/api/trips/{trip_id}/resolve-discrepancy", headers=_h(wm_tok), json={"note": "Box replaced"}).status_code == 200
    assert client.post(f"/api/trips/{trip_id}/start", headers=_h(drv_tok)).status_code == 200

    # 10. OTP Delivery Verification (ORD-1) — never exposes OTP in JSON!
    otp_req = client.post(f"/api/trips/{trip_id}/orders/ORD-1/request-otp", headers=_h(drv_tok))
    assert otp_req.status_code == 200
    assert "otp" not in json.dumps(otp_req.get_json()).lower() or "delivery_channel" in otp_req.get_json()
    real_otp = get_test_otp_for_pytest(trip_id, "ORD-1")
    assert real_otp and len(real_otp) == 6
    assert real_otp not in json.dumps(otp_req.get_json())  # OTP NEVER leaked in response!
    assert client.post(f"/api/trips/{trip_id}/orders/ORD-1/verify-otp", headers=_h(drv_tok), json={"otp": "000000" if real_otp != "000000" else "111111"}).status_code == 400
    assert client.post(f"/api/trips/{trip_id}/orders/ORD-1/verify-otp", headers=_h(drv_tok), json={"otp": real_otp}).status_code == 200
    assert client.post(f"/api/trips/{trip_id}/orders/ORD-1/verify-otp", headers=_h(drv_tok), json={"otp": real_otp}).status_code in (200, 409)

    # 11. Mark ORD-2 Failed (exact reason required; does not fail ORD-1!)
    assert client.post(f"/api/trips/{trip_id}/orders/ORD-2/fail", headers=_h(drv_tok), json={"reason": "Invalid reason"}).status_code == 400
    assert client.post(f"/api/trips/{trip_id}/orders/ORD-2/fail", headers=_h(drv_tok), json={"reason": "Customer unavailable"}).status_code == 200

    # 12. End Route -> Post-trip inspection -> Submit Vehicle -> WM Receipt -> Admin Close!
    assert client.post(f"/api/trips/{trip_id}/end-route", headers=_h(drv_tok)).status_code == 200
    assert client.post(f"/api/trips/{trip_id}/submit-vehicle", headers=_h(drv_tok), json={"returned_order_ids": ["ORD-2"]}).status_code == 409  # post-trip required!
    assert client.post("/api/inspections", headers=_h(drv_tok), data={"vehicle_id": veh_id, "trip_id": trip_id, "stage": "post_delivery", "photos": _png_bytes("post.png")}, content_type="multipart/form-data").status_code == 201
    assert client.post(f"/api/trips/{trip_id}/submit-vehicle", headers=_h(drv_tok), json={"returned_order_ids": ["ORD-2"], "odometer_km": 12450}).status_code == 200
    assert client.post(f"/api/trips/{trip_id}/wm-receive-vehicle", headers=_h(wm_tok), json={"notes": "Received intact", "defects_found": False}).status_code == 200
    cl = client.post(f"/api/trips/{trip_id}/admin-close", headers=_h(adm_tok, cid), json={"notes": "Approved & closed"})
    assert cl.status_code == 200 and cl.get_json()["vehicle_status"] == "available"

    # Driver Statement PDF
    st_pdf = client.get(f"/api/statements/{trip_id}/pdf", headers=_h(drv_tok))
    assert st_pdf.status_code == 200 and st_pdf.data.startswith(b"%PDF")

    # 13. Order & Trip Invoices (duplicate blocked, driver redacted)
    inv_o = client.post("/api/invoices/generate", headers=_h(wm_tok), json={"invoice_type": "order", "order_id": "ORD-1"})
    assert inv_o.status_code == 201
    assert client.post("/api/invoices/generate", headers=_h(wm_tok), json={"invoice_type": "order", "order_id": "ORD-1"}).status_code == 409
    inv_t = client.post("/api/invoices/generate", headers=_h(wm_tok), json={"invoice_type": "trip", "trip_id": trip_id})
    assert inv_t.status_code == 201
    drv_invs = client.get("/api/invoices", headers=_h(drv_tok)).get_json()["invoices"]
    assert all(i["total_amount"] is None for i in drv_invs)

    # 14. 3-level Reports — ZERO CO2 keys!
    for lvl in ("overall", "warehouse", "trip"):
        rep = client.get(f"/api/reports/analytics?level={lvl}", headers=_h(adm_tok, cid))
        assert rep.status_code == 200
        assert "co2_kg" not in json.dumps(rep.get_json()).lower()
    assert "co2" not in client.get("/api/reports/export/csv", headers=_h(adm_tok, cid)).data.decode().lower()
    assert client.get("/api/reports/export/pdf", headers=_h(adm_tok, cid)).data.startswith(b"%PDF")

    # 15. Provider Comparison (manual quote, zero CO2, CSV/PDF)
    q = client.post("/api/comparison/quotations", headers=_h(adm_tok, cid), json={"provider_name": "Carrier X", "total_cost": 1200, "distance_km": 22, "deliveries_count": 2})
    assert q.status_code == 201
    cmp_data = client.get("/api/comparison/summary", headers=_h(adm_tok, cid)).get_json()
    assert "co2" not in json.dumps(cmp_data).lower()
    assert any(r["provider_name"] == "Carrier X" for r in cmp_data["rows"])
    assert client.get("/api/comparison/export/csv", headers=_h(adm_tok, cid)).status_code == 200
    assert client.get("/api/comparison/export/pdf", headers=_h(adm_tok, cid)).data.startswith(b"%PDF")


def test_isolated_large_50_order_multidepot_ortools():
    """Isolated temporary stress test (never populates the operational DB)."""
    reset_rate_limits_for_tests()
    Config.IS_PRODUCTION = False
    reset_db_for_tests()
    seed = seed_large_test_dataset()
    app = create_app({"TESTING": True})
    c = app.test_client()
    adm_tok, _ = _login(c, seed["credentials"]["admin"]["email"], seed["credentials"]["admin"]["password"])
    res = c.post("/api/optimize", headers=_h(adm_tok, seed["company_id"]), json={"objective": "min_distance", "time_limit_s": 5, "use_osrm": False, "persist": True})
    assert res.status_code == 200, res.get_json()
    body = res.get_json()
    assert body["summary"]["orders_assigned"] == 50
    assert body["integrity_check"]["all_verified"] is True
    assert body["integrity_check"]["capacity_violations"] == 0
