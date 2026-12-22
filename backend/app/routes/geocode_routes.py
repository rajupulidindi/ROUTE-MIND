"""
Cached, usage-policy-compliant OpenStreetMap Nominatim Geocoding Proxy.
- Sets a proper User-Agent header (browsers cannot set User-Agent)
- Caches forward & reverse lookups in MongoDB (geocode_cache) with 7-day TTL
- Enforces gentle upstream spacing & IP rate limits
- Never fabricates coordinates or fake addresses on failure
"""
import hashlib
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
import requests
from flask import Blueprint, request, jsonify
from app.extensions import get_db
from app.utils.helpers import is_valid_coord, safe_float, utc_now
from app.utils.security_utils import check_rate_limit

logger = logging.getLogger("routemind.geocode")

geocode_bp = Blueprint("geocode", __name__, url_prefix="/api/geocode")

NOMINATIM_URL = "https://nominatim.openstreetmap.org"
USER_AGENT = "RouteMind-Logistics-App/2.0 (PS-TRANS-03 Hackathon)"
_LAST_UPSTREAM_CALL = 0.0
_UPSTREAM_LOCK = threading.Lock()


def _ensure_utc(dt):
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _respect_rate_limit():
    global _LAST_UPSTREAM_CALL
    with _UPSTREAM_LOCK:
        now = time.monotonic()
        wait = 1.05 - (now - _LAST_UPSTREAM_CALL)
        if wait > 0:
            time.sleep(wait)
        _LAST_UPSTREAM_CALL = time.monotonic()


def _cache_get(key: str):
    try:
        doc = get_db().geocode_cache.find_one({"cache_key": key})
        if doc:
            exp = _ensure_utc(doc.get("expires_at"))
            if exp and exp > utc_now():
                return doc.get("payload")
    except Exception:
        pass
    return None


def _cache_set(key: str, payload: dict, days: int = 7):
    try:
        get_db().geocode_cache.update_one(
            {"cache_key": key},
            {"$set": {"cache_key": key, "payload": payload, "expires_at": utc_now() + timedelta(days=days), "updated_at": utc_now()}},
            upsert=True,
        )
    except Exception:
        pass


@geocode_bp.get("/search")
def geocode_search():
    ip = request.remote_addr or "unknown"
    ok, retry = check_rate_limit(f"geocode_s:{ip}", max_requests=25, window_seconds=60)
    if not ok:
        return jsonify({"error": f"Too many address search requests. Retry in {retry}s.", "results": []}), 429

    q = str(request.args.get("q", "")).strip()
    if len(q) < 2:
        return jsonify({"results": [], "message": "Enter at least 2 characters to search."})

    key = hashlib.sha256(f"search_v1:{q.lower()}".encode("utf-8")).hexdigest()
    cached = _cache_get(key)
    if cached is not None:
        return jsonify({**cached, "cache_hit": True})

    try:
        _respect_rate_limit()
        resp = requests.get(
            f"{NOMINATIM_URL}/search",
            params={"q": q, "format": "jsonv2", "addressdetails": 1, "limit": 6},
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
            timeout=(2.5, 5.0),
        )
        if resp.status_code != 200:
            return jsonify({"results": [], "service_unavailable": True, "message": "Address search service returned an error. Enter coordinates or pick on the map manually."}), 502
        rows = resp.json() or []
        results = []
        for item in rows:
            lat = safe_float(item.get("lat"))
            lng = safe_float(item.get("lon"))
            if not is_valid_coord(lat, lng):
                continue
            addr = item.get("address") or {}
            locality = addr.get("suburb") or addr.get("neighbourhood") or addr.get("quarter") or addr.get("city_district") or addr.get("town") or addr.get("city") or ""
            results.append({
                "display_name": item.get("display_name", ""),
                "lat": round(lat, 6),
                "lng": round(lng, 6),
                "road": addr.get("road", ""),
                "locality": locality,
                "city": addr.get("city") or addr.get("town") or addr.get("village") or addr.get("county") or "",
                "state": addr.get("state", ""),
                "pincode": addr.get("postcode", ""),
            })
        payload = {"results": results, "service_unavailable": False}
        _cache_set(key, payload)
        return jsonify({**payload, "cache_hit": False})
    except Exception as exc:
        logger.warning("Nominatim search unavailable: %s", exc)
        return jsonify({
            "results": [],
            "service_unavailable": True,
            "message": "Address search service is temporarily unavailable. You can click on the map or enter coordinates manually.",
        }), 503


@geocode_bp.get("/reverse")
def geocode_reverse():
    ip = request.remote_addr or "unknown"
    ok, retry = check_rate_limit(f"geocode_r:{ip}", max_requests=30, window_seconds=60)
    if not ok:
        return jsonify({"address_available": False, "message": f"Too many lookup requests. Retry in {retry}s."}), 429

    lat = safe_float(request.args.get("lat"))
    lng = safe_float(request.args.get("lng"))
    if not is_valid_coord(lat, lng):
        return jsonify({"error": "Valid latitude and longitude are required."}), 400

    lat_r = round(lat, 5)
    lng_r = round(lng, 5)
    key = hashlib.sha256(f"rev_v1:{lat_r}:{lng_r}".encode("utf-8")).hexdigest()
    cached = _cache_get(key)
    if cached is not None:
        return jsonify({**cached, "cache_hit": True})

    try:
        _respect_rate_limit()
        resp = requests.get(
            f"{NOMINATIM_URL}/reverse",
            params={"lat": lat_r, "lon": lng_r, "format": "jsonv2", "addressdetails": 1},
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
            timeout=(2.5, 5.0),
        )
        if resp.status_code != 200:
            return jsonify({"address_available": False, "lat": lat, "lng": lng, "message": "Reverse geocoding unavailable. Coordinates are preserved; enter address manually."})
        data = resp.json() or {}
        addr = data.get("address") or {}
        display_name = data.get("display_name", "")
        if not display_name:
            return jsonify({"address_available": False, "lat": lat, "lng": lng, "message": "No street address found for these coordinates. Enter address manually."})
        payload = {
            "address_available": True,
            "display_name": display_name,
            "road": addr.get("road", ""),
            "locality": addr.get("suburb") or addr.get("neighbourhood") or addr.get("quarter") or addr.get("city_district") or addr.get("town") or addr.get("city") or "",
            "city": addr.get("city") or addr.get("town") or addr.get("village") or addr.get("county") or "",
            "state": addr.get("state", ""),
            "pincode": addr.get("postcode", ""),
            "lat": lat,
            "lng": lng,
        }
        _cache_set(key, payload)
        return jsonify({**payload, "cache_hit": False})
    except Exception as exc:
        logger.warning("Nominatim reverse geocode unavailable: %s", exc)
        return jsonify({
            "address_available": False,
            "lat": lat,
            "lng": lng,
            "message": "Reverse geocoding is temporarily unavailable. Coordinates are preserved; enter address manually.",
        })
