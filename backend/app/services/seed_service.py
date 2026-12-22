"""
Clean Platform Bootstrap Service for RouteMind (PS-TRANS-03).

- NO demonstration data seeding!
- Maintains ONLY the reference order categories and the SINGLE permanent central Admin account
  initialized from environment variables (ADMIN_EMAIL / ADMIN_INITIAL_PASSWORD).
- NEVER resets an existing Admin account's password on server restart.
- NEVER creates any default Warehouse Manager or Driver accounts.
"""
from app.extensions import get_db, reserve_single_admin_slot
from app.config import Config, ORDER_CATEGORIES, SINGLE_ADMIN_KEY
from app.authentication.security import hash_password
from app.utils.helpers import utc_now

OPERATIONAL_COLLECTIONS = (
    "companies",
    "registration_requests",
    "warehouses",
    "vehicles",
    "vehicle_contracts",
    "drivers",
    "orders",
    "trips",
    "routes",
    "optimization_runs",
    "delivery_otps",
    "delivery_events",
    "risk_zones",
    "breakdowns",
    "vehicle_replacements",
    "notifications",
    "simulations",
    "vehicle_inspections",
    "vehicle_returns",
    "driver_rest_requests",
    "maintenance_allocations",
    "maintenance_expenses",
    "cargo_handovers",
    "invoices",
    "trip_statements",
    "provider_quotations",
    "tracking",
)


def ensure_order_categories():
    db = get_db()
    for cat in ORDER_CATEGORIES:
        db.order_categories.update_one({"name": cat["name"]}, {"$set": cat}, upsert=True)


def ensure_single_admin(email: str | None = None, initial_password: str | None = None) -> dict:
    """
    Idempotently initialize the SINGLE permanent central Admin account using env vars.
    - Reads ADMIN_EMAIL and ADMIN_INITIAL_PASSWORD (never hardcoded in source!).
    - If an Admin already exists, returns immediately WITHOUT resetting the password!
    - Concurrency-safe via singleton_locks unique _id insert.
    """
    db = get_db()
    ensure_order_categories()

    existing = db.users.find_one({"role": "admin"})
    if existing:
        return {
            "status": "already_exists",
            "admin_id": str(existing["_id"]),
            "email": existing.get("email"),
        }

    admin_email = (email or Config.ADMIN_EMAIL or "").strip().lower()
    admin_password = initial_password or Config.ADMIN_INITIAL_PASSWORD or ""
    if not admin_email or not admin_password:
        return {
            "status": "skipped_missing_env",
            "message": "Set ADMIN_EMAIL and ADMIN_INITIAL_PASSWORD in local environment to initialize the central Admin.",
        }
    if len(admin_password) < 8:
        raise ValueError("ADMIN_INITIAL_PASSWORD must be at least 8 characters long.")

    if not reserve_single_admin_slot(db, admin_email):
        return {"status": "locked_by_concurrent_startup", "email": admin_email}

    doc = {
        "name": "Central Admin",
        "email": admin_email,
        "password_hash": hash_password(admin_password),
        "role": "admin",
        "company_id": None,
        "assigned_warehouses": [],
        "singleton_admin_key": SINGLE_ADMIN_KEY,
        "token_version": 1,
        "is_active": True,
        "password_change_required_in_prod": True,
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    res = db.users.insert_one(doc)
    return {
        "status": "created",
        "admin_id": str(res.inserted_id),
        "email": admin_email,
    }


def get_clean_counts(db=None) -> dict:
    db = db if db is not None else get_db()
    return {
        "admin": db.users.count_documents({"role": "admin"}),
        "warehouse_managers": db.users.count_documents({"role": "warehouse_manager"}),
        "drivers": db.drivers.count_documents({}),
        "driver_users": db.users.count_documents({"role": "driver"}),
        "companies": db.companies.count_documents({}),
        "warehouses": db.warehouses.count_documents({}),
        "vehicles": db.vehicles.count_documents({}),
        "orders": db.orders.count_documents({}),
        "trips": db.trips.count_documents({}),
        "routes": db.routes.count_documents({}),
        "invoices": db.invoices.count_documents({}),
        "registration_requests": db.registration_requests.count_documents({}),
        "optimization_runs": db.optimization_runs.count_documents({}),
        "breakdowns": db.breakdowns.count_documents({}),
        "vehicle_inspections": db.vehicle_inspections.count_documents({}),
        "notifications": db.notifications.count_documents({}),
        "simulations": db.simulations.count_documents({}),
        "provider_quotations": db.provider_quotations.count_documents({}),
    }
