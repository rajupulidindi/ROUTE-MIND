"""
TEST-ONLY large Visakhapatnam multi-depot fixture (3 warehouses, 6 trucks, 50 orders).
Lives strictly under backend/tests/ — NEVER imported by app startup, seed scripts,
or demo reset! Used only against isolated mongomock test databases so multi-depot
optimization, breakdown recovery, and 50-order stress tests remain verified.
"""
import os
import secrets
from datetime import datetime
from bson import ObjectId
from app.extensions import get_db, reserve_single_admin_slot
from app.config import SINGLE_ADMIN_KEY
from app.authentication.security import hash_password
from app.services.seed_service import ensure_order_categories
from app.utils.helpers import utc_now, make_geojson_point, IST

LARGE_WAREHOUSES = [
    {"warehouse_code": "W1", "name": "Madhurawada Hub", "locality": "Madhurawada", "address": "NH-16 Logistics Corridor, Madhurawada", "lat": 17.8195, "lng": 83.3565, "storage_capacity_kg": 15000, "color": "#2563EB"},
    {"warehouse_code": "W2", "name": "Gajuwaka Depot", "locality": "Gajuwaka", "address": "Autonagar Industrial Estate, Gajuwaka", "lat": 17.6905, "lng": 83.2095, "storage_capacity_kg": 18000, "color": "#F59E0B"},
    {"warehouse_code": "W3", "name": "Dwaraka Nagar Center", "locality": "Dwaraka Nagar", "address": "Diamond Park Road, Dwaraka Nagar", "lat": 17.7295, "lng": 83.3065, "storage_capacity_kg": 12000, "color": "#0D9488"},
]

LARGE_VEHICLES = [
    {"vehicle_code": "T1", "vehicle_name": "Truck T1", "registration_number": "AP-39-TM-1001", "vehicle_type": "van", "ownership_type": "company_owned", "max_weight_kg": 500, "mileage_km_per_l": 12.0, "fuel_type": "diesel", "fuel_price": 95.0, "operating_cost_per_km": 2.2, "fixed_dispatch_cost": 150.0, "lease_cost": 0.0, "spot_hiring_cost": 0.0, "warehouse_code": "W1", "color": "#2563EB", "goods_compatibility": ["all", "electronics", "glass products", "groceries", "food products", "general goods", "medicines"]},
    {"vehicle_code": "T2", "vehicle_name": "Truck T2", "registration_number": "AP-39-TM-1002", "vehicle_type": "heavy_truck", "ownership_type": "company_owned", "max_weight_kg": 1000, "mileage_km_per_l": 9.5, "fuel_type": "diesel", "fuel_price": 95.0, "operating_cost_per_km": 2.8, "fixed_dispatch_cost": 220.0, "lease_cost": 0.0, "spot_hiring_cost": 0.0, "warehouse_code": "W1", "color": "#0D9488", "goods_compatibility": ["all", "furniture", "industrial equipment", "groceries", "general goods", "electronics"]},
    {"vehicle_code": "T3", "vehicle_name": "Truck T3", "registration_number": "AP-39-TM-2003", "vehicle_type": "mini_truck", "ownership_type": "leased", "max_weight_kg": 800, "mileage_km_per_l": 11.0, "fuel_type": "diesel", "fuel_price": 95.0, "operating_cost_per_km": 2.4, "fixed_dispatch_cost": 180.0, "lease_cost": 1200.0, "spot_hiring_cost": 0.0, "warehouse_code": "W2", "color": "#EA580C", "goods_compatibility": ["all", "groceries", "food products", "general goods", "electronics", "furniture"]},
    {"vehicle_code": "T4", "vehicle_name": "Truck T4", "registration_number": "AP-39-TM-2004", "vehicle_type": "heavy_truck", "ownership_type": "company_owned", "max_weight_kg": 1200, "mileage_km_per_l": 8.5, "fuel_type": "diesel", "fuel_price": 95.0, "operating_cost_per_km": 3.1, "fixed_dispatch_cost": 250.0, "lease_cost": 0.0, "spot_hiring_cost": 0.0, "warehouse_code": "W2", "color": "#7C3AED", "goods_compatibility": ["all", "industrial equipment", "furniture", "general goods", "groceries", "restricted goods"]},
    {"vehicle_code": "T5", "vehicle_name": "Truck T5", "registration_number": "AP-39-TM-3005", "vehicle_type": "refrigerated", "ownership_type": "leased", "max_weight_kg": 600, "mileage_km_per_l": 10.5, "fuel_type": "diesel", "fuel_price": 95.0, "operating_cost_per_km": 2.9, "fixed_dispatch_cost": 210.0, "lease_cost": 1400.0, "spot_hiring_cost": 0.0, "warehouse_code": "W3", "color": "#16A34A", "goods_compatibility": ["all", "refrigerated", "refrigerated goods", "medicines", "food products", "groceries", "general goods"]},
    {"vehicle_code": "T6", "vehicle_name": "Truck T6", "registration_number": "AP-39-TM-3006", "vehicle_type": "van", "ownership_type": "spot", "max_weight_kg": 900, "mileage_km_per_l": 10.0, "fuel_type": "diesel", "fuel_price": 95.0, "operating_cost_per_km": 2.5, "fixed_dispatch_cost": 190.0, "lease_cost": 0.0, "spot_hiring_cost": 650.0, "warehouse_code": "W3", "color": "#0284C7", "goods_compatibility": ["all", "electronics", "glass products", "general goods", "groceries", "food products", "furniture"]},
]

LARGE_DRIVERS = [
    {"driver_code": "D1", "employee_id": "EMP-101", "name": "Ravi Kumar", "phone": "+91 98480 11001", "email": "driver@coastallogistics.demo", "licence_no": "AP392019001234", "warehouse_code": "W1", "vehicle_code": "T1"},
    {"driver_code": "D2", "employee_id": "EMP-102", "name": "Suresh Babu", "phone": "+91 98480 11002", "email": "suresh@test.demo", "licence_no": "AP392018004561", "warehouse_code": "W1", "vehicle_code": "T2"},
    {"driver_code": "D3", "employee_id": "EMP-103", "name": "Prakash Rao", "phone": "+91 98480 11003", "email": "prakash@test.demo", "licence_no": "AP392020007891", "warehouse_code": "W2", "vehicle_code": "T3"},
    {"driver_code": "D4", "employee_id": "EMP-104", "name": "Mahesh Naidu", "phone": "+91 98480 11004", "email": "mahesh@test.demo", "licence_no": "AP392017003344", "warehouse_code": "W2", "vehicle_code": "T4"},
    {"driver_code": "D5", "employee_id": "EMP-105", "name": "Venkatesh K", "phone": "+91 98480 11005", "email": "venkatesh@test.demo", "licence_no": "AP392021006677", "warehouse_code": "W3", "vehicle_code": "T5"},
    {"driver_code": "D6", "employee_id": "EMP-106", "name": "Kiran Reddy", "phone": "+91 98480 11006", "email": "kiran@test.demo", "licence_no": "AP392019009911", "warehouse_code": "W3", "vehicle_code": "T6"},
]

LARGE_ORDERS = [
    ("Rushikonda", 17.7832, 83.3812, 110, "Electronics"), ("Rushikonda", 17.7885, 83.3768, 65, "Groceries"),
    ("Rushikonda", 17.7798, 83.3745, 75, "General goods"), ("Yendada", 17.7745, 83.3620, 90, "Food products"),
    ("Yendada", 17.7695, 83.3540, 55, "Medicines"), ("Yendada", 17.7780, 83.3510, 80, "Electronics"),
    ("Kommadi", 17.8260, 83.3385, 95, "Furniture"), ("Kommadi", 17.8310, 83.3470, 60, "Groceries"),
    ("Kommadi", 17.8215, 83.3490, 70, "General goods"), ("PM Palem", 17.8040, 83.3450, 85, "Glass products"),
    ("PM Palem", 17.8090, 83.3515, 50, "Food products"), ("PM Palem", 17.7985, 83.3380, 75, "Groceries"),
    ("Madhurawada", 17.8135, 83.3610, 65, "Electronics"), ("Madhurawada", 17.8240, 83.3625, 45, "Medicines"),
    ("Madhurawada", 17.8170, 83.3420, 80, "General goods"), ("MVP Colony", 17.7425, 83.3340, 75, "Groceries"),
    ("MVP Colony", 17.7375, 83.3295, 60, "Electronics"), ("MVP Colony", 17.7465, 83.3270, 90, "Furniture"),
    ("MVP Colony", 17.7330, 83.3355, 55, "Food products"), ("Seethammadhara", 17.7415, 83.3115, 70, "General goods"),
    ("Seethammadhara", 17.7480, 83.3060, 50, "Medicines"), ("Seethammadhara", 17.7385, 83.3020, 65, "Groceries"),
    ("Siripuram", 17.7240, 83.3195, 85, "Glass products"), ("Siripuram", 17.7285, 83.3245, 55, "Electronics"),
    ("Beach Road", 17.7175, 83.3240, 60, "Food products"), ("Beach Road", 17.7215, 83.3305, 50, "Groceries"),
    ("Jagadamba Junction", 17.7120, 83.3015, 95, "Electronics"), ("Jagadamba Junction", 17.7155, 83.2975, 70, "General goods"),
    ("Railway New Colony", 17.7250, 83.2895, 60, "Groceries"), ("Railway New Colony", 17.7295, 83.2845, 75, "Food products"),
    ("Akkayyapalem", 17.7355, 83.2950, 80, "General goods"), ("Akkayyapalem", 17.7395, 83.2910, 55, "Medicines"),
    ("NAD Junction", 17.7465, 83.2365, 90, "Industrial equipment"), ("NAD Junction", 17.7410, 83.2415, 75, "General goods"),
    ("NAD Junction", 17.7510, 83.2320, 65, "Groceries"), ("Duvvada", 17.6995, 83.1535, 115, "Industrial equipment"),
    ("Duvvada", 17.7055, 83.1595, 80, "General goods"), ("Duvvada", 17.6940, 83.1620, 65, "Furniture"),
    ("Kurmannapalem", 17.6845, 83.1695, 100, "Industrial equipment"), ("Kurmannapalem", 17.6790, 83.1755, 75, "Groceries"),
    ("Kurmannapalem", 17.6885, 83.1780, 60, "Food products"), ("Gajuwaka", 17.6920, 83.2140, 85, "Electronics"),
    ("Gajuwaka", 17.6865, 83.2045, 70, "General goods"), ("Gajuwaka", 17.6975, 83.2195, 95, "Furniture"),
    ("Gajuwaka", 17.6820, 83.2160, 50, "Groceries"), ("Gajuwaka", 17.6945, 83.1985, 75, "Glass products"),
    ("Duvvada", 17.7025, 83.1680, 55, "Food products"), ("NAD Junction", 17.7365, 83.2490, 60, "Electronics"),
    ("Seethammadhara", 17.7445, 83.3185, 55, "Refrigerated goods"), ("Siripuram", 17.7210, 83.3135, 60, "Refrigerated goods"),
]


def seed_large_test_dataset() -> dict:
    """Seed an isolated 3-depot / 6-truck / 50-order test company (RM-COASTAL)."""
    db = get_db()
    ensure_order_categories()

    admin_email = (os.getenv("ADMIN_EMAIL") or os.getenv("SUPER_ADMIN_EMAIL") or "admin@routemind.local").lower()
    admin_pass = os.getenv("ADMIN_PASSWORD") or os.getenv("SUPER_ADMIN_PASSWORD") or secrets.token_urlsafe(12)
    if not db.users.find_one({"role": "admin"}):
        reserve_single_admin_slot(db, admin_email)
        db.users.insert_one({
            "name": "Central Platform Admin",
            "email": admin_email,
            "password_hash": hash_password(admin_pass),
            "role": "admin",
            "company_id": None,
            "assigned_warehouses": [],
            "singleton_admin_key": SINGLE_ADMIN_KEY,
            "token_version": 1,
            "is_active": True,
            "created_at": utc_now(),
        })

    now = utc_now()
    today_ist = datetime.now(IST).strftime("%Y-%m-%d")
    mgr_email = (os.getenv("DEMO_MANAGER_EMAIL") or "manager@coastallogistics.demo").lower()
    mgr_pass = os.getenv("DEMO_MANAGER_PASSWORD") or "Manager@Demo2026"
    drv_email = (os.getenv("DEMO_DRIVER_EMAIL") or "driver@coastallogistics.demo").lower()
    drv_pass = os.getenv("DEMO_DRIVER_PASSWORD") or "Driver@Demo2026"

    comp = db.companies.insert_one({
        "company_code": "RM-COASTAL",
        "name": "Coastal Stress Test Co",
        "email": "stress@test.local",
        "status": "approved",
        "verification_status": "approved",
        "allow_restricted_cargo": False,
        "urgency_surcharge": 250.0,
        "is_demo": True,
        "plan_version": 0,
        "created_at": now,
        "updated_at": now,
    })
    cid = str(comp.inserted_id)

    wh_ids = {}
    for w in LARGE_WAREHOUSES:
        ins = db.warehouses.insert_one({
            "company_id": cid, **w, "location": make_geojson_point(w["lat"], w["lng"]),
            "status": "active", "created_at": now, "updated_at": now,
        })
        wh_ids[w["warehouse_code"]] = str(ins.inserted_id)

    veh_ids = {}
    for v in LARGE_VEHICLES:
        ins = db.vehicles.insert_one({
            "company_id": cid, **{k: val for k, val in v.items() if k != "warehouse_code"},
            "warehouse_id": wh_ids[v["warehouse_code"]], "warehouse_code": v["warehouse_code"],
            "status": "available", "inspection_status": "approved", "created_at": now, "updated_at": now,
        })
        veh_ids[v["vehicle_code"]] = str(ins.inserted_id)

    drv_ids = {}
    for d in LARGE_DRIVERS:
        ins = db.drivers.insert_one({
            "company_id": cid, "driver_code": d["driver_code"], "employee_id": d["employee_id"],
            "name": d["name"], "phone": d["phone"], "email": d["email"],
            "licence_number": d["licence_no"], "licence_expiry_date": "2028-12-31",
            "vehicle_categories": ["van", "mini_truck", "heavy_truck", "refrigerated"],
            "verification_status": "verified", "is_official_govt_verified": False,
            "warehouse_id": wh_ids[d["warehouse_code"]], "vehicle_id": veh_ids[d["vehicle_code"]],
            "availability": "available", "completed_deliveries": 0, "created_at": now, "updated_at": now,
        })
        did = str(ins.inserted_id)
        drv_ids[d["driver_code"]] = did
        db.vehicles.update_one({"_id": ObjectId(veh_ids[d["vehicle_code"]])}, {"$set": {"driver_id": did, "driver_name": d["name"]}})

    db.users.insert_one({
        "name": "Ananya Sharma", "email": mgr_email, "password_hash": hash_password(mgr_pass),
        "role": "warehouse_manager", "company_id": cid, "assigned_warehouses": [wh_ids["W1"], wh_ids["W3"]],
        "token_version": 1, "is_active": True, "created_at": now,
    })
    db.users.insert_one({
        "name": "Ravi Kumar", "email": drv_email, "password_hash": hash_password(drv_pass),
        "role": "driver", "company_id": cid, "driver_id": drv_ids["D1"],
        "assigned_warehouses": [], "token_version": 1, "is_active": True, "created_at": now,
    })

    for idx, (loc, lat, lng, wt, cat) in enumerate(LARGE_ORDERS, start=1):
        temp = cat == "Refrigerated goods"
        db.orders.insert_one({
            "company_id": cid, "order_id": f"ORD-{100 + idx}", "customer_name": f"Customer {idx}",
            "delivery_address": f"{loc}, Visakhapatnam", "locality": loc,
            "lat": lat, "lng": lng, "location": make_geojson_point(lat, lng),
            "weight_kg": float(wt), "quantity": 1, "category": cat, "priority": "normal",
            "delivery_date": today_ist, "requested_time": "14:00", "service_duration_min": 10,
            "ready_for_dispatch": True, "fragile": cat in ("Glass products", "Electronics"),
            "temperature_required": temp, "required_vehicle_type": "refrigerated" if temp else "any",
            "eligible_warehouses": [], "status": "pending", "created_at": now, "updated_at": now,
        })

    return {
        "company_id": cid,
        "credentials": {
            "admin": {"email": admin_email, "password": admin_pass},
            "warehouse_manager": {"email": mgr_email, "password": mgr_pass},
            "driver": {"email": drv_email, "password": drv_pass},
        },
    }
