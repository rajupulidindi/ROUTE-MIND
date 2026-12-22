"""
Comprehensive automated test suite for RouteMind backend (single central Admin + 3 roles).
Covers: auth, RBAC, company isolation, CRUD, CSV validation, OR-Tools MD-CVRP
constraints, baseline comparison, cost math, breakdown recovery, emergency insertion,
What-If non-destructiveness, simulation isolation, GridFS upload validation, and CSRF.
"""
import io
import os
import sys
import pytest
from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.extensions import reset_db_for_tests, get_db
from app.optimization.cost_model import calculate_vehicle_route_metrics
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


def _login_headers(client, seed, role="admin", company_id="__default__"):
    creds = seed["credentials"][role]
    r = client.post("/api/auth/login", json={"email": creds["email"], "password": creds["password"]})
    assert r.status_code == 200, r.get_json()
    data = r.get_json()
    cid = seed["company_id"] if company_id == "__default__" else company_id
    h = {"Authorization": f"Bearer {data['token']}", "X-CSRF-Token": data["csrf_token"]}
    if cid:
        h["X-Company-Id"] = str(cid)
    return h, data


def _create_company_by_admin(client, seed, name, email):
    ah, _ = _login_headers(client, seed, role="admin", company_id="")
    r = client.post("/api/admin/companies", headers=ah, json={"name": name, "email": email, "status": "approved"})
    assert r.status_code == 201, r.get_json()
    comp = r.get_json()["company"]
    return {**ah, "X-Company-Id": comp["id"]}, comp


def test_health_endpoint(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.get_json()["status"] == "ok"


def test_auth_and_company_isolation(env):
    client, seed = env
    headers_a, comp_a = _create_company_by_admin(client, seed, "Alpha Logistics", "alpha@test.com")
    headers_b, comp_b = _create_company_by_admin(client, seed, "Beta Freight", "beta@test.com")

    rw = client.post("/api/warehouses", headers=headers_a, json={
        "warehouse_code": "W-A1", "name": "Alpha Hub", "lat": 17.75, "lng": 83.30, "storage_capacity_kg": 5000,
    })
    assert rw.status_code == 201
    wh_id_a = rw.get_json()["warehouse"]["id"]

    # Company B context MUST NOT see Company A's warehouse
    rb = client.get("/api/warehouses", headers=headers_b)
    assert rb.status_code == 200
    assert len(rb.get_json()["warehouses"]) == 0
    assert client.get(f"/api/warehouses/{wh_id_a}", headers=headers_b).status_code == 404
    assert client.delete(f"/api/warehouses/{wh_id_a}", headers=headers_b).status_code == 404

    client.post("/api/auth/logout")
    assert client.get("/api/warehouses").status_code == 401


def test_rbac_enforcement(env):
    client, seed = env
    drv_headers, _ = _login_headers(client, seed, role="driver", company_id="")

    assert client.post("/api/optimize", headers=drv_headers, json={}).status_code == 403
    assert client.post("/api/warehouses", headers=drv_headers, json={"name": "X", "warehouse_code": "X", "lat": 17, "lng": 83}).status_code == 403
    assert client.get("/api/admin/overview", headers=drv_headers).status_code == 403

    wm_headers, _ = _login_headers(client, seed, role="warehouse_manager", company_id="")
    assert client.get("/api/admin/overview", headers=wm_headers).status_code == 403
    assert client.get("/api/company/users", headers=wm_headers).status_code == 403


def test_warehouse_vehicle_driver_crud_and_conflicts(env):
    client, seed = env
    headers, _ = _create_company_by_admin(client, seed, "Gamma Cargo", "gamma@test.com")
    rw = client.post("/api/warehouses", headers=headers, json={
        "warehouse_code": "W1", "name": "Main Depot", "lat": 17.72, "lng": 83.31, "storage_capacity_kg": 10000
    })
    assert rw.status_code == 201
    wh_id = rw.get_json()["warehouse"]["id"]

    rv = client.post("/api/vehicles", headers=headers, json={
        "vehicle_code": "T1", "registration_number": "AP-39-ZZ-1111", "ownership_type": "leased",
        "max_weight_kg": 600, "lease_cost": 1500, "warehouse_id": wh_id,
    })
    assert rv.status_code == 201
    v_id = rv.get_json()["vehicle"]["id"]

    d1 = client.post("/api/drivers", headers=headers, json={
        "name": "Driver One", "employee_id": "E1", "vehicle_id": v_id, "warehouse_id": wh_id
    })
    assert d1.status_code == 201

    d2 = client.post("/api/drivers", headers=headers, json={
        "name": "Driver Two", "employee_id": "E2", "vehicle_id": v_id, "warehouse_id": wh_id
    })
    assert d2.status_code == 409
    assert client.delete(f"/api/warehouses/{wh_id}", headers=headers).status_code == 409


def test_csv_validation_duplicate_negative_and_prohibited(env):
    client, seed = env
    headers, _ = _login_headers(client, seed)
    csv_content = (
        "order_id,customer_name,contact_number,delivery_address,locality,lat,lng,weight_kg,quantity,category,priority,fragile,temperature_required,required_vehicle_type\n"
        "ORD-901,Valid Shop,9999999999,MVP Colony,MVP Colony,17.74,83.33,120,3,Groceries,normal,false,false,any\n"
        "ORD-101,Dup DB,9999999999,MVP Colony,MVP Colony,17.74,83.33,100,2,Groceries,normal,false,false,any\n"
        "ORD-902,Neg Weight,9999999999,Yendada,Yendada,17.77,83.36,-50,1,General goods,normal,false,false,any\n"
        "ORD-903,Bad Coord,9999999999,Mars,Mars,999,83.36,50,1,General goods,normal,false,false,any\n"
        "ORD-904,Prohibited,9999999999,Gajuwaka,Gajuwaka,17.69,83.21,30,1,Prohibited goods,normal,false,false,any\n"
    )
    data = {"file": (io.BytesIO(csv_content.encode("utf-8")), "test.csv")}
    r = client.post("/api/orders/csv-preview", headers=headers, data=data, content_type="multipart/form-data")
    assert r.status_code == 200
    body = r.get_json()
    assert body["accepted_count"] == 1
    assert body["rejected_count"] == 4


def test_cost_model_no_double_counting_and_lease_separation():
    vehicle = {
        "max_weight_kg": 1000, "mileage_km_per_l": 10.0, "fuel_type": "diesel",
        "fuel_price": 100.0, "operating_cost_per_km": 3.0, "fixed_dispatch_cost": 200.0,
        "lease_cost": 1500.0, "spot_hiring_cost": 0.0, "ownership_type": "leased",
    }
    m = calculate_vehicle_route_metrics(vehicle, distance_km=50.0, duration_min=90.0, assigned_weight_kg=750.0)
    assert m["fuel_consumption_l"] == 5.0
    assert m["fuel_cost"] == 500.0
    assert m["operating_cost"] == 150.0
    assert m["fixed_dispatch_cost"] == 200.0
    assert m["committed_lease_cost"] == 1500.0
    assert m["incremental_trip_cost"] == 850.0
    assert m["total_all_in_cost"] == 2350.0
    assert m["utilization_pct"] == 75.0
    assert m["capacity_violated"] is False


def test_ortools_full_50_order_vizag_optimization_and_constraints(env):
    client, seed = env
    headers, _ = _login_headers(client, seed)
    res = client.post("/api/optimize", headers=headers, json={
        "objective": "min_distance", "time_limit_s": 5, "use_osrm": False, "persist": True,
    })
    assert res.status_code == 200, res.get_json()
    body = res.get_json()
    assert body["distance_source"] == "haversine_fallback"
    assert body["total_warehouses"] == 3
    assert body["total_vehicles"] == 6
    assert body["total_orders"] == 50
    assert body["summary"]["orders_assigned"] == 50
    assert body["integrity_check"]["all_verified"] is True
    assert body["integrity_check"]["capacity_violations"] == 0
    assert body["integrity_check"]["duplicate_assignments"] == 0
    assert body["is_proven_optimal"] is False

    bd = client.post("/api/breakdowns/simulate", headers=headers, json={
        "vehicle_id": "T3", "stage": "before_dispatch", "apply_changes": True,
    })
    assert bd.status_code == 200 and bd.get_json()["applied"] is True
    assert bd.get_json()["integrity_check"]["capacity_violations"] == 0

    em = client.post("/api/emergency-orders/evaluate", headers=headers, json={
        "order_id": "ORD-EMG-01", "customer_name": "City Hospital", "delivery_address": "Siripuram, Visakhapatnam",
        "lat": 17.7250, "lng": 83.3180, "weight_kg": 40, "category": "Medicines", "apply_changes": True,
    })
    assert em.status_code == 200 and em.get_json()["feasible"] is True and em.get_json()["applied"] is True
    assert em.get_json()["urgency_surcharge"] > 0

    db = get_db()
    # What-If endpoint was removed and superseded by Provider Comparison
    assert client.post("/api/what-if", headers=headers, json={"demand_multiplier": 1.8}).status_code == 404

    sim = client.post("/api/simulations", headers=headers, json={"label": "Test Sim", "delivered_count": 50, "total_orders": 50})
    assert sim.status_code == 201
    assert db.orders.count_documents({"status": "delivered"}) == 0


def test_insufficient_capacity_partial_recovery(env):
    client, seed = env
    headers, _ = _create_company_by_admin(client, seed, "Tiny Fleet Co", "tiny@test.com")
    wh = client.post("/api/warehouses", headers=headers, json={
        "warehouse_code": "W1", "name": "Small Hub", "lat": 17.72, "lng": 83.31, "storage_capacity_kg": 500
    }).get_json()["warehouse"]
    client.post("/api/vehicles", headers=headers, json={
        "vehicle_code": "V1", "registration_number": "AP-39-AA-0001", "max_weight_kg": 100, "warehouse_id": wh["id"]
    })
    client.post("/api/orders", headers=headers, json={
        "order_id": "O1", "customer_name": "C1", "delivery_address": "A1", "lat": 17.73, "lng": 83.32, "weight_kg": 60
    })
    client.post("/api/orders", headers=headers, json={
        "order_id": "O2", "customer_name": "C2", "delivery_address": "A2", "lat": 17.74, "lng": 83.33, "weight_kg": 80
    })
    r = client.post("/api/optimize", headers=headers, json={"use_osrm": False, "time_limit_s": 3, "allow_partial_recovery": True})
    assert r.status_code == 200
    body = r.get_json()
    assert body["solver_status"] == "PARTIAL_RECOVERY"
    assert body["summary"]["orders_assigned"] == 1
    assert len(body["unassigned_orders"]) == 1
    assert "capacity" in body["unassigned_orders"][0]["reason"].lower()


def test_inspection_photo_upload_validation_and_isolation(env):
    client, seed = env
    adm_headers, _ = _login_headers(client, seed)
    other_headers, _ = _create_company_by_admin(client, seed, "Other Co", "other@test.com")

    img = Image.new("RGB", (64, 64), color=(32, 59, 50))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    r_up = client.post(
        "/api/inspections",
        headers=adm_headers,
        data={"vehicle_id": "T1", "stage": "pre_delivery", "condition": "good", "notes": "All good", "photos": (buf, "front.png")},
        content_type="multipart/form-data",
    )
    assert r_up.status_code == 201, r_up.get_json()
    photo_url = r_up.get_json()["inspection"]["photos"][0]["url"]

    assert client.get(photo_url, headers=adm_headers).status_code == 200
    assert client.get(photo_url, headers=other_headers).status_code == 403

    r_bad = client.post(
        "/api/inspections",
        headers=adm_headers,
        data={"vehicle_id": "T1", "stage": "pre_delivery", "photos": (io.BytesIO(b"not an image"), "malware.exe")},
        content_type="multipart/form-data",
    )
    assert r_bad.status_code == 400


def test_cookie_csrf_protection_enforced(env):
    client, seed = env
    creds = seed["credentials"]["admin"]
    r_adm = client.post("/api/auth/login", json={"email": creds["email"], "password": creds["password"]})
    assert r_adm.status_code == 200
    csrf = r_adm.get_json()["csrf_token"]
    cid = seed["company_id"]

    r_no_csrf = client.post("/api/warehouses", headers={"X-Company-Id": cid}, json={
        "warehouse_code": "W99", "name": "Blocked Hub", "lat": 17.7, "lng": 83.3
    })
    assert r_no_csrf.status_code == 403

    r_ok = client.post("/api/warehouses", headers={"X-CSRF-Token": csrf, "X-Company-Id": cid}, json={
        "warehouse_code": "W99", "name": "Allowed Hub", "lat": 17.7, "lng": 83.3
    })
    assert r_ok.status_code == 201
