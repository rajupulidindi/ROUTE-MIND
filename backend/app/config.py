import os
from datetime import timedelta
from dotenv import load_dotenv

_BACKEND_ENV = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".env"))
_ROOT_ENV = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))
if os.path.exists(_BACKEND_ENV):
    load_dotenv(_BACKEND_ENV, override=False)
elif os.path.exists(_ROOT_ENV):
    load_dotenv(_ROOT_ENV, override=False)
else:
    load_dotenv(override=False)


class Config:
    # Database
    MONGODB_URI = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
    DATABASE_NAME = os.getenv("DATABASE_NAME", "routemind")
    USE_MOCK_DB = os.getenv("USE_MOCK_DB", "false").lower() == "true"

    # Security
    FLASK_ENV = os.getenv("FLASK_ENV", "development")
    IS_PRODUCTION = FLASK_ENV == "production"
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-in-production-routemind-secret")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", SECRET_KEY)
    SESSION_COOKIE_NAME = "routemind_session"
    CSRF_COOKIE_NAME = "routemind_csrf"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = IS_PRODUCTION
    TOKEN_EXPIRY_HOURS = int(os.getenv("TOKEN_EXPIRY_HOURS", "24"))
    PERMANENT_SESSION_LIFETIME = timedelta(hours=TOKEN_EXPIRY_HOURS)

    # Single permanent central Admin setup (NEVER hardcode passwords in source code!)
    ADMIN_EMAIL = (os.getenv("ADMIN_EMAIL") or "").strip().lower()
    ADMIN_INITIAL_PASSWORD = os.getenv("ADMIN_INITIAL_PASSWORD") or os.getenv("ADMIN_PASSWORD") or ""
    ADMIN_SETUP_TOKEN = os.getenv("ADMIN_SETUP_TOKEN", "")

    # CORS / Frontend
    FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")

    # Routing / Optimization
    OSRM_BASE_URL = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org").rstrip("/")
    OSRM_TIMEOUT_SECONDS = int(os.getenv("OSRM_TIMEOUT_SECONDS", "8"))
    OPTIMIZATION_TIME_LIMIT = int(os.getenv("OPTIMIZATION_TIME_LIMIT", "8"))
    DISTANCE_CACHE_TTL_DAYS = int(os.getenv("DISTANCE_CACHE_TTL_DAYS", "14"))

    # Optional external integrations (honestly report unavailable when unset)
    TOLL_API_URL = os.getenv("TOLL_API_URL", "").strip()
    TOLL_API_KEY = os.getenv("TOLL_API_KEY", "").strip()
    COMPETITOR_API_URL = os.getenv("COMPETITOR_API_URL", "").strip()
    COMPETITOR_API_KEY = os.getenv("COMPETITOR_API_KEY", "").strip()

    # OTP Delivery Verification (external SMS/SMTP required for production delivery)
    OTP_EXPIRY_MINUTES = int(os.getenv("OTP_EXPIRY_MINUTES", "10"))
    OTP_MAX_ATTEMPTS = int(os.getenv("OTP_MAX_ATTEMPTS", "5"))
    OTP_RESEND_COOLDOWN_SECONDS = int(os.getenv("OTP_RESEND_COOLDOWN_SECONDS", "30"))
    OTP_TEST_MODE = os.getenv("OTP_TEST_MODE", "false").lower() == "true" and not IS_PRODUCTION
    SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER = os.getenv("SMTP_USER", "").strip()
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()
    SMTP_FROM = os.getenv("SMTP_FROM", "").strip()
    SMS_PROVIDER = os.getenv("SMS_PROVIDER", "").strip()

    # Operational defaults (overridable in platform_settings)
    DEFAULT_URGENCY_SURCHARGE = float(os.getenv("DEFAULT_URGENCY_SURCHARGE", "250.0"))
    LOCATION_STALE_SECONDS = int(os.getenv("LOCATION_STALE_SECONDS", "120"))

    # Demo mode is disabled permanently in the clean operational build
    DEMO_MODE = False

    # Uploads
    MAX_UPLOAD_SIZE_BYTES = int(os.getenv("MAX_UPLOAD_SIZE_BYTES", str(5 * 1024 * 1024)))
    MAX_COMPANY_STORAGE_BYTES = int(os.getenv("MAX_COMPANY_STORAGE_BYTES", str(50 * 1024 * 1024)))
    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
    ALLOWED_DOC_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "pdf"}

    DEFAULT_FUEL_PRICE = {
        "diesel": 95.0,
        "petrol": 108.0,
        "cng": 85.0,
        "electric": 9.0,
    }


# Exactly THREE platform roles
ROLES = {
    "ADMIN": "admin",
    "WAREHOUSE_MANAGER": "warehouse_manager",
    "DRIVER": "driver",
}

SINGLE_ADMIN_KEY = "SINGLE_CENTRAL_ADMIN"

COMPANY_STATUSES = ["pending", "approved", "needs_info", "rejected", "suspended"]

REGISTRATION_STATUSES = ["pending_verification", "needs_corrections", "approved", "rejected"]

VEHICLE_OWNERSHIP_TYPES = ["company_owned", "leased", "spot"]

VEHICLE_STATUSES = [
    "available",
    "assigned",
    "dispatched",
    "on_delivery",
    "in_transit",
    "returning",
    "awaiting_inspection",
    "breakdown",
    "unavailable",
    "inactive",
]

TRIP_STATUSES = [
    "draft",
    "planned",
    "awaiting_inspection",
    "approved",
    "dispatched",
    "in_transit",
    "resting",
    "breakdown",
    "awaiting_recovery",
    "awaiting_handover",
    "recovery_in_progress",
    "returning_to_warehouse",
    "vehicle_submitted",
    "awaiting_final_inspection",
    "completed",
    "failed",
    "cancelled",
]

ORDER_STATUSES = [
    "pending",
    "validated",
    "ready",
    "ready_for_dispatch",
    "assigned",
    "dispatched",
    "in_transit",
    "otp_verified",
    "delivered",
    "failed",
    "returned",
    "cancelled",
    "awaiting_reassignment",
    "unassigned",
]

FAILURE_REASONS = [
    "Customer unavailable",
    "Incorrect address",
    "Customer refused delivery",
    "Unable to contact customer",
    "Damaged goods",
    "OTP verification unsuccessful",
    "Other reason",
]

ORDER_CATEGORIES = [
    {"name": "Electronics", "restriction": "allowed", "requires_approval": False, "default_vehicle_type": "van"},
    {"name": "Furniture", "restriction": "allowed", "requires_approval": False, "default_vehicle_type": "heavy_truck"},
    {"name": "Groceries", "restriction": "allowed", "requires_approval": False, "default_vehicle_type": "mini_truck"},
    {"name": "Food products", "restriction": "allowed", "requires_approval": False, "default_vehicle_type": "mini_truck"},
    {"name": "Medicines", "restriction": "allowed", "requires_approval": False, "default_vehicle_type": "refrigerated"},
    {"name": "Glass products", "restriction": "allowed", "requires_approval": False, "default_vehicle_type": "van"},
    {"name": "Refrigerated goods", "restriction": "allowed", "requires_approval": False, "default_vehicle_type": "refrigerated"},
    {"name": "Industrial equipment", "restriction": "allowed", "requires_approval": False, "default_vehicle_type": "heavy_truck"},
    {"name": "General goods", "restriction": "allowed", "requires_approval": False, "default_vehicle_type": "any"},
    {"name": "Restricted goods", "restriction": "restricted", "requires_approval": True, "requires_company_authorization": True, "default_vehicle_type": "heavy_truck"},
    {"name": "Prohibited goods", "restriction": "prohibited", "requires_approval": False, "default_vehicle_type": "none"},
]

ORDER_CATEGORY_MAP = {c["name"].lower(): c for c in ORDER_CATEGORIES}
