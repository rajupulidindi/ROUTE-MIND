import logging
import gridfs
from pymongo import MongoClient, ASCENDING, DESCENDING, GEOSPHERE
from pymongo.errors import PyMongoError, DuplicateKeyError
from app.config import Config, SINGLE_ADMIN_KEY

logger = logging.getLogger("routemind.db")

_client = None
_db = None
_gridfs = None
_is_mock = False


def init_db(force_mock: bool = False):
    """Initialize MongoDB connection (Atlas, local, or explicit dev/test mongomock)."""
    global _client, _db, _gridfs, _is_mock

    if _db is not None:
        return _db

    use_mock = force_mock or Config.USE_MOCK_DB

    # Production safety: never silently fall back to mock DB in production!
    if Config.IS_PRODUCTION and Config.USE_MOCK_DB and not force_mock:
        raise RuntimeError("USE_MOCK_DB=true is strictly forbidden in production (FLASK_ENV=production).")

    if not use_mock:
        try:
            client = MongoClient(
                Config.MONGODB_URI,
                serverSelectionTimeoutMS=5000,
                connectTimeoutMS=5000,
            )
            client.admin.command("ping")
            _client = client
            _db = client[Config.DATABASE_NAME]
            _gridfs = gridfs.GridFS(_db, collection="uploaded_files")
            _is_mock = False
            logger.info("Connected to MongoDB database '%s'.", Config.DATABASE_NAME)
        except PyMongoError as exc:
            logger.error("MongoDB connection failed: %s", exc)
            raise
    else:
        import mongomock
        from mongomock import gridfs as mock_gridfs

        mock_gridfs.enable_gridfs_integration()
        _client = mongomock.MongoClient()
        _db = _client[Config.DATABASE_NAME]
        _gridfs = gridfs.GridFS(_db, collection="uploaded_files")
        _is_mock = True
        logger.warning(
            "Using in-memory mongomock database '%s' (USE_MOCK_DB=true). Data resets on restart.",
            Config.DATABASE_NAME,
        )

    ensure_indexes(_db, is_mock=_is_mock)
    return _db


def get_db():
    if _db is None:
        return init_db()
    return _db


def get_gridfs():
    if _gridfs is None:
        init_db()
    return _gridfs


def is_mock_db() -> bool:
    return _is_mock


def reset_db_for_tests():
    """Used strictly in automated tests to get a clean isolated mongomock instance."""
    global _client, _db, _gridfs, _is_mock
    _client = None
    _db = None
    _gridfs = None
    _is_mock = False
    return init_db(force_mock=True)


def reserve_single_admin_slot(db, email: str) -> bool:
    """Concurrency-safe DB lock enforcing EXACTLY ONE central Admin account."""
    try:
        db.singleton_locks.insert_one({
            "_id": SINGLE_ADMIN_KEY,
            "email": email.lower(),
            "role": "admin",
        })
        return True
    except DuplicateKeyError:
        return False


def release_single_admin_slot(db):
    db.singleton_locks.delete_one({"_id": SINGLE_ADMIN_KEY})


def ensure_indexes(db, is_mock: bool = False):
    """Create indexes for all operational collections including single-Admin lock and unique codes."""
    try:
        # Companies
        db.companies.create_index([("company_code", ASCENDING)], unique=True)
        db.companies.create_index([("email", ASCENDING)], unique=True)
        db.companies.create_index([("status", ASCENDING)])

        # Users + strict single central Admin partial unique index
        db.users.create_index([("email", ASCENDING)], unique=True)
        db.users.create_index([("company_id", ASCENDING), ("role", ASCENDING)])
        if not is_mock:
            db.users.create_index(
                [("singleton_admin_key", ASCENDING)],
                unique=True,
                partialFilterExpression={"singleton_admin_key": SINGLE_ADMIN_KEY},
            )

        # Public Registration Requests (WM & Driver)
        db.registration_requests.create_index([("email", ASCENDING)])
        db.registration_requests.create_index([("applicant_role", ASCENDING), ("status", ASCENDING), ("created_at", DESCENDING)])

        # Warehouses
        db.warehouses.create_index([("company_id", ASCENDING), ("warehouse_code", ASCENDING)], unique=True)
        if not is_mock:
            db.warehouses.create_index([("location", GEOSPHERE)])

        # Vehicles
        db.vehicles.create_index([("company_id", ASCENDING), ("vehicle_code", ASCENDING)], unique=True)
        db.vehicles.create_index([("company_id", ASCENDING), ("registration_number", ASCENDING)], unique=True)
        db.vehicles.create_index([("company_id", ASCENDING), ("status", ASCENDING)])

        # Drivers
        db.drivers.create_index([("company_id", ASCENDING), ("driver_code", ASCENDING)], unique=True)
        db.drivers.create_index([("company_id", ASCENDING), ("employee_id", ASCENDING)], unique=True)
        db.drivers.create_index([("company_id", ASCENDING), ("availability", ASCENDING)])
        db.drivers.create_index([("company_id", ASCENDING), ("verification_status", ASCENDING)])

        # Inspections
        db.vehicle_inspections.create_index([("company_id", ASCENDING), ("vehicle_id", ASCENDING), ("created_at", DESCENDING)])
        db.vehicle_inspections.create_index([("company_id", ASCENDING), ("trip_id", ASCENDING), ("stage", ASCENDING)])
        db.vehicle_inspections.create_index([("company_id", ASCENDING), ("route_id", ASCENDING), ("stage", ASCENDING)])

        # Orders
        db.orders.create_index([("company_id", ASCENDING), ("order_id", ASCENDING)], unique=True)
        db.orders.create_index([("company_id", ASCENDING), ("status", ASCENDING)])
        db.orders.create_index([("company_id", ASCENDING), ("warehouse_id", ASCENDING)])
        db.orders.create_index([("company_id", ASCENDING), ("delivery_date", ASCENDING)])
        if not is_mock:
            db.orders.create_index([("location", GEOSPHERE)])

        # Categories
        db.order_categories.create_index([("name", ASCENDING)], unique=True)

        # First-class Trips, Routes & Optimization Runs
        db.trips.create_index([("company_id", ASCENDING), ("trip_code", ASCENDING)], unique=True)
        db.trips.create_index([("company_id", ASCENDING), ("warehouse_id", ASCENDING), ("status", ASCENDING)])
        db.trips.create_index([("company_id", ASCENDING), ("driver_id", ASCENDING), ("status", ASCENDING)])
        db.routes.create_index([("company_id", ASCENDING), ("optimization_run_id", ASCENDING)])
        db.routes.create_index([("company_id", ASCENDING), ("trip_id", ASCENDING)])
        db.routes.create_index([("company_id", ASCENDING), ("vehicle_id", ASCENDING), ("status", ASCENDING)])
        db.routes.create_index([("company_id", ASCENDING), ("driver_id", ASCENDING), ("status", ASCENDING)])
        db.optimization_runs.create_index([("company_id", ASCENDING), ("created_at", DESCENDING)])

        # Delivery OTPs & Events
        db.delivery_otps.create_index([("company_id", ASCENDING), ("order_id", ASCENDING), ("trip_id", ASCENDING), ("created_at", DESCENDING)])
        db.delivery_events.create_index([("company_id", ASCENDING), ("trip_id", ASCENDING), ("created_at", DESCENDING)])

        # Operational collections
        db.tracking.create_index([("company_id", ASCENDING), ("vehicle_id", ASCENDING), ("recorded_at", DESCENDING)])
        db.tracking.create_index([("company_id", ASCENDING), ("route_id", ASCENDING), ("recorded_at", DESCENDING)])
        db.tracking.create_index([("company_id", ASCENDING), ("trip_id", ASCENDING), ("recorded_at", DESCENDING)])
        db.breakdowns.create_index([("company_id", ASCENDING), ("created_at", DESCENDING)])
        db.vehicle_replacements.create_index([("company_id", ASCENDING), ("trip_id", ASCENDING), ("created_at", DESCENDING)])
        db.cargo_handovers.create_index([("company_id", ASCENDING), ("status", ASCENDING), ("created_at", DESCENDING)])
        db.vehicle_returns.create_index([("company_id", ASCENDING), ("trip_id", ASCENDING)])
        db.driver_rest_requests.create_index([("company_id", ASCENDING), ("driver_id", ASCENDING), ("created_at", DESCENDING)])
        db.driver_rest_requests.create_index([("company_id", ASCENDING), ("status", ASCENDING)])

        # Invoices, Statements, Provider Quotations, Reports, Notifications, Logs
        db.invoices.create_index([("invoice_number", ASCENDING)], unique=True)
        db.invoices.create_index([("company_id", ASCENDING), ("invoice_type", ASCENDING), ("created_at", DESCENDING)])
        db.trip_statements.create_index([("company_id", ASCENDING), ("trip_id", ASCENDING)])
        db.provider_quotations.create_index([("company_id", ASCENDING), ("created_at", DESCENDING)])
        db.reports.create_index([("company_id", ASCENDING), ("created_at", DESCENDING)])
        db.notifications.create_index([("company_id", ASCENDING), ("is_read", ASCENDING), ("created_at", DESCENDING)])
        db.activity_logs.create_index([("company_id", ASCENDING), ("created_at", DESCENDING)])
        db.activity_logs.create_index([("event_type", ASCENDING), ("created_at", DESCENDING)])
        db.distance_cache.create_index([("cache_key", ASCENDING)], unique=True)
        db.simulations.create_index([("company_id", ASCENDING), ("created_at", DESCENDING)])
    except Exception as exc:
        logger.warning("Index creation warning: %s", exc)
