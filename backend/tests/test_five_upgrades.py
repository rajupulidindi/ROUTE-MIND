"""
Focused test & benchmark suite for the five targeted RouteMind upgrades:
  1. Registration document upload validation (PDF/PNG/JPEG/WEBP magic bytes, size, profile_photo image-only)
  2. Geocode proxy validation & graceful offline handling
  3. Order creation/edit storing house_number, landmark, delivery_instructions, validated coords -> optimizer
  4. Preview Optimized Plan pre-flight validation (missing coords, no vehicles, insufficient capacity, unavailable driver)
  5. Optimization performance benchmarks: 1, 5, 10, 20, 30, and 50 orders + objective whitelist + preview non-persistence
"""
import io
import os
import sys
import time
import pytest
from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.extensions import reset_db_for_tests, get_db
from app.config import Config
from app.utils.security_utils import reset_rate_limits_for_tests
from tests.fixtures_large_dataset import seed_large_test_dataset, LARGE_ORDERS


def _png_file(name="doc.png"):
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(32, 59, 50)).save(buf, format="PNG")
    buf.seek(0)
    return (buf, name)


def _pdf_file(name="doc.pdf"):
    raw = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"
    return (io.BytesIO(raw), name)


@pytest.fixture()
def env():
    reset_rate_limits_for_tests()
    Config.IS_PRODUCTION = False
    Config.USE_MOCK_DB = True
    reset_db_for_tests()
    seed = seed_large_test_dataset()
    app = create_app({"TESTING": True})
    c = app.test_client()
    creds = seed["credentials"]["admin"]
    r = c.post("/api/auth/login", json={"email": creds["email"], "password": creds["password"]})
    assert r.status_code == 200
    tok = r.get_json()["token"]
    csrf = r.get_json()["csrf_token"]
    hdr = {"Authorization": f"Bearer {tok}", "X-CSRF-Token": csrf, "X-Company-Id": seed["company_id"]}
    return c, hdr, seed, get_db()


def test_registration_upload_magic_bytes_and_size_validation(env):
    c, _, _, _ = env

    # Fake PDF (wrong magic bytes) MUST be rejected with 400
    r_fake = c.post("/api/registrations/driver", data={
        "full_name": "Fake Doc", "email": "fake@drv.test", "mobile": "9000011111",
        "password": "Password@123", "confirm_password": "Password@123",
        "licence_number": "AP3920251234", "licence_category": "HMV", "licence_expiry_date": "2029-12-31",
        "licence_front": (io.BytesIO(b"not really a pdf"), "fake.pdf"),
    }, content_type="multipart/form-data")
    assert r_fake.status_code == 400 and "does not match" in r_fake.get_json()["error"].lower()

    # PDF uploaded into profile_photo (image-only field) MUST be rejected
    r_img = c.post("/api/registrations/driver", data={
        "full_name": "Pdf Avatar", "email": "pdfav@drv.test", "mobile": "9000011112",
        "password": "Password@123", "confirm_password": "Password@123",
        "licence_number": "AP3920251235", "licence_category": "HMV", "licence_expiry_date": "2029-12-31",
        "profile_photo": _pdf_file("avatar.pdf"),
    }, content_type="multipart/form-data")
    assert r_img.status_code == 400

    # Valid oversized file (> 5 MB) MUST be rejected
    big_png = io.BytesIO(b"\x89PNG\r\n\x1a\n" + (b"\x00" * (5 * 1024 * 1024 + 100)))
    r_big = c.post("/api/registrations/driver", data={
        "full_name": "Big File", "email": "big@drv.test", "mobile": "9000011113",
        "password": "Password@123", "confirm_password": "Password@123",
        "licence_number": "AP3920251236", "licence_category": "HMV", "licence_expiry_date": "2029-12-31",
        "licence_front": (big_png, "big.png"),
    }, content_type="multipart/form-data")
    assert r_big.status_code == 400 and "exceeds" in r_big.get_json()["error"].lower()

    # Valid PDF + PNG MUST succeed
    r_ok = c.post("/api/registrations/driver", data={
        "full_name": "Valid Uploads", "email": "valid@drv.test", "mobile": "9000011114",
        "password": "Password@123", "confirm_password": "Password@123",
        "licence_number": "AP3920251237", "licence_category": "HMV", "licence_expiry_date": "2029-12-31",
        "licence_front": _pdf_file("licence.pdf"),
        "profile_photo": _png_file("avatar.png"),
    }, content_type="multipart/form-data")
    assert r_ok.status_code == 201 and len(r_ok.get_json()["registration"]["documents"]) == 2


def test_order_house_landmark_notes_edit_and_optimizer_coords(env):
    c, hdr, _, db = env
    # Create order with house_number, landmark, delivery_instructions & map coords
    r = c.post("/api/orders", headers=hdr, json={
        "order_id": "ORD-MAP-1",
        "customer_name": "Harbor Mart",
        "delivery_address": "Beach Road, Visakhapatnam",
        "house_number": "14-2-9B",
        "landmark": "Opposite RK Beach Park",
        "delivery_instructions": "Unload at rear gate",
        "locality": "Beach Road",
        "lat": 17.7145,
        "lng": 83.3236,
        "weight_kg": 45,
        "category": "General goods",
    })
    assert r.status_code == 201, r.get_json()
    doc = r.get_json()["order"]
    assert doc["house_number"] == "14-2-9B"
    assert doc["landmark"] == "Opposite RK Beach Park"
    assert doc["delivery_instructions"] == "Unload at rear gate"

    # Update order coords + verify MongoDB persistence
    ru = c.put(f"/api/orders/{doc['id']}", headers=hdr, json={
        "lat": 17.7188, "lng": 83.3266, "landmark": "Near Submarine Museum",
    })
    assert ru.status_code == 200
    stored = db.orders.find_one({"order_id": "ORD-MAP-1"})
    assert stored["lat"] == 17.7188 and stored["lng"] == 83.3266
    assert stored["landmark"] == "Near Submarine Museum"

    # Invalid coords blocked
    assert c.put(f"/api/orders/{doc['id']}", headers=hdr, json={"lat": 999, "lng": 83.3}).status_code == 400


def test_geocode_proxy_validation(env):
    c, _, _, _ = env
    assert c.get("/api/geocode/reverse?lat=999&lng=83.3").status_code == 400
    assert c.get("/api/geocode/search?q=a").status_code == 200


def test_optimize_preflight_validation_and_missing_coords(env):
    c, hdr, seed, db = env
    cid = seed["company_id"]

    # Inject order with missing coords -> validate & optimize MUST catch cleanly (400, NOT 500!)
    db.orders.insert_one({
        "company_id": cid, "order_id": "ORD-NOCOORD", "customer_name": "Missing",
        "delivery_address": "Unknown", "lat": None, "lng": None,
        "weight_kg": 20, "category": "General goods", "status": "pending",
    })
    rv = c.post("/api/optimize/validate", headers=hdr, json={"order_ids": ["ORD-NOCOORD"]})
    assert rv.status_code == 400
    assert any("ORD-NOCOORD" in e for e in rv.get_json()["errors"])

    ro = c.post("/api/optimize", headers=hdr, json={"order_ids": ["ORD-NOCOORD"], "use_osrm": False, "persist": False})
    assert ro.status_code == 400 and "ORD-NOCOORD" in ro.get_json()["error"]

    # Insufficient capacity in strict mode blocked immediately
    db.orders.update_one({"order_id": "ORD-NOCOORD"}, {"$set": {"lat": 17.75, "lng": 83.31, "weight_kg": 99999}})
    rcap = c.post("/api/optimize/validate", headers=hdr, json={"order_ids": ["ORD-NOCOORD"], "allow_partial_recovery": False})
    assert rcap.status_code == 400 and "capacity" in " ".join(rcap.get_json()["errors"]).lower()


@pytest.mark.parametrize("count,target_s", [(1, 3.0), (5, 3.0), (10, 5.0), (20, 10.0), (30, 10.0), (50, 20.0)])
def test_optimization_performance_benchmarks(env, count, target_s):
    c, hdr, seed, db = env
    cid = seed["company_id"]
    selected_ids = [f"ORD-{100 + i}" for i in range(1, count + 1)]
    before_assigned = db.orders.count_documents({"company_id": cid, "status": "assigned"})

    t0 = time.perf_counter()
    r = c.post("/api/optimize", headers=hdr, json={
        "order_ids": selected_ids,
        "objective": "lowest_total_cost",
        "time_limit_s": 8,
        "use_osrm": False,
        "persist": False,
    })
    elapsed = time.perf_counter() - t0
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["objective"] == "lowest_total_cost"  # NOT overwritten to min_distance!
    assert body["summary"]["orders_assigned"] == count
    assert body["integrity_check"]["all_verified"] is True
    assert body["is_preview"] is True and body["is_persisted"] is False
    # Preview MUST NOT mutate order statuses!
    assert db.orders.count_documents({"company_id": cid, "status": "assigned"}) == before_assigned
    assert elapsed < target_s, f"{count} orders took {elapsed:.2f}s (target < {target_s}s)"
    print(f"\n[BENCHMARK] {count} orders -> {elapsed:.3f}s (target < {target_s}s) | timings={body['timings']}")
