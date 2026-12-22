import math
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from bson import ObjectId

IST = ZoneInfo("Asia/Kolkata")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_ist(dt) -> str:
    if dt is None:
        return ""
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return dt
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


def serialize_doc(doc):
    """Recursively convert MongoDB ObjectId and datetime objects to JSON-safe values."""
    if doc is None:
        return None
    if isinstance(doc, list):
        return [serialize_doc(item) for item in doc]
    if isinstance(doc, dict):
        result = {}
        for k, v in doc.items():
            if k == "password_hash":
                continue
            if k == "_id":
                result["id"] = str(v)
            elif isinstance(v, ObjectId):
                result[k] = str(v)
            elif isinstance(v, datetime):
                iso = v.astimezone(timezone.utc).isoformat() if v.tzinfo else v.replace(tzinfo=timezone.utc).isoformat()
                result[k] = iso
            else:
                result[k] = serialize_doc(v)
        return result
    if isinstance(doc, ObjectId):
        return str(doc)
    if isinstance(doc, datetime):
        return doc.astimezone(timezone.utc).isoformat() if doc.tzinfo else doc.replace(tzinfo=timezone.utc).isoformat()
    return doc


def to_object_id(value):
    try:
        return ObjectId(value)
    except Exception:
        return None


def make_geojson_point(lat: float, lng: float) -> dict:
    return {"type": "Point", "coordinates": [float(lng), float(lat)]}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points in kilometres."""
    r = 6371.0
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    d_phi = math.radians(float(lat2) - float(lat1))
    d_lambda = math.radians(float(lon2) - float(lon1))
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return r * c


def is_valid_coord(lat, lng) -> bool:
    try:
        lat_f = float(lat)
        lng_f = float(lng)
        if math.isnan(lat_f) or math.isnan(lng_f):
            return False
        return -90.0 <= lat_f <= 90.0 and -180.0 <= lng_f <= 180.0
    except (TypeError, ValueError):
        return False


def safe_pct_change(baseline: float, optimized: float) -> float:
    """Return percentage reduction (baseline - optimized) / baseline * 100 safely."""
    if baseline is None or baseline <= 0:
        return 0.0
    return round(((baseline - optimized) / baseline) * 100.0, 2)


def safe_ratio_pct(numerator: float, denominator: float) -> float:
    if denominator is None or denominator <= 0:
        return 0.0
    return round((numerator / denominator) * 100.0, 2)


def sanitize_code(prefix: str, text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "", str(text or "")).upper()
    return f"{prefix}-{cleaned[:8]}" if cleaned else f"{prefix}-ITEM"


def validate_email(email: str) -> bool:
    if not email or not isinstance(email, str):
        return False
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email.strip()))


def safe_float(value, default=None):
    try:
        if value is None or value == "":
            return default
        f = float(value)
        if math.isnan(f) or math.isinf(f):
            return default
        return f
    except (TypeError, ValueError):
        return default


def safe_int(value, default=None):
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default
