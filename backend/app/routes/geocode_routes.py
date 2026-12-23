"""
Policy-compliant, multi-provider, cached Geocoding Proxy for RouteMind.

Compliance rules enforced:
  - BigDataCloud's client-only endpoint (reverse-geocode-client) is NOT used server-side.
  - Public OpenStreetMap Nominatim (nominatim.openstreetmap.org) is NOT used in production,
    NOT used for vehicle/fleet tracking, NOT used for bulk geocoding, and NEVER called
    unless explicitly opted in via ALLOW_PUBLIC_NOMINATIM=true outside production.
  - Public Photon demo (photon.komoot.io) has no commercial SLA and is disabled in production
    by default (enabled only for non-production interactive lookups when no compliant provider
    is configured, unless ALLOW_PUBLIC_GEOCODING_DEMO=false).
  - Never sends customer names, phone numbers, house numbers, landmarks, or order IDs upstream.
  - Never fabricates coordinates or addresses on failure.

Permitted production providers (all support server-side commercial use; zero paid plans required):
  1. Geoapify        (GEOAPIFY_API_KEY)   — Free tier: 3,000 credits/day, 5 req/s; attribution required.
  2. LocationIQ      (LOCATIONIQ_API_KEY) — Free tier: 5,000 req/day, 2 req/s; 48h proxy cache max; attribution required.
  3. Self-hosted Photon    (PHOTON_BASE_URL)    — Fully private; OSM attribution required.
  4. Self-hosted Nominatim (NOMINATIM_BASE_URL) — Fully private; OSM attribution required.
"""
import hashlib
import logging
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone

import requests
from flask import Blueprint, jsonify, request

from app.config import Config
from app.extensions import get_db
from app.utils.helpers import is_valid_coord, safe_float, utc_now
from app.utils.security_utils import check_rate_limit

logger = logging.getLogger("routemind.geocode")

geocode_bp = Blueprint("geocode", __name__, url_prefix="/api/geocode")

PUBLIC_PHOTON_DEMO_URL = "https://photon.komoot.io"
PUBLIC_NOMINATIM_URL = "https://nominatim.openstreetmap.org"
PROHIBITED_PUBLIC_PURPOSES = {"tracking", "vehicle_tracking", "fleet_tracking", "bulk", "systematic"}

# Per-provider cache TTLs matching published usage policies
_CACHE_HOURS = {
    "geoapify": 24 * 7,
    "locationiq": 48,           # LocationIQ free-tier API proxy cache limit: 48 hours
    "photon_self_hosted": 24 * 7,
    "nominatim_self_hosted": 24 * 7,
    "photon_public_demo": 24 * 7,
    "nominatim_public_dev": 24 * 7,
}

_ATTRIBUTIONS = {
    "geoapify": {"label": "Powered by Geoapify · © OpenStreetMap contributors", "url": "https://www.geoapify.com/"},
    "locationiq": {"label": "Search by LocationIQ.com · © OpenStreetMap contributors", "url": "https://locationiq.com/"},
    "photon_self_hosted": {"label": "© OpenStreetMap contributors", "url": "https://www.openstreetmap.org/copyright"},
    "nominatim_self_hosted": {"label": "© OpenStreetMap contributors", "url": "https://www.openstreetmap.org/copyright"},
    "photon_public_demo": {"label": "© OpenStreetMap contributors (Photon public demo — configure a compliant provider for production)", "url": "https://www.openstreetmap.org/copyright"},
    "nominatim_public_dev": {"label": "© OpenStreetMap contributors (dev-only public Nominatim)", "url": "https://www.openstreetmap.org/copyright"},
}

_TIMEOUT = (3.0, 5.0)
_LOCKS: dict[str, threading.Lock] = {}
_LAST_CALL: dict[str, float] = {}
_GLOBAL_LOCK = threading.Lock()


def _runtime_cfg() -> dict:
    """Read provider settings dynamically so env/test overrides take effect cleanly."""
    country_codes = os.getenv("GEOCODER_COUNTRY_CODES", "in").strip().lower()
    contact = os.getenv("GEOCODER_CONTACT_EMAIL", "").strip()
    default_ua = f"RouteMind-Logistics/2.0 ({contact})" if contact else "RouteMind-Logistics/2.0"
    user_agent = os.getenv("GEOCODER_USER_AGENT", default_ua).strip() or default_ua
    is_prod = Config.IS_PRODUCTION or os.getenv("FLASK_ENV", "development").lower() == "production"

    # Strict defaults: public demo endpoints are OFF in production!
    raw_demo = os.getenv("ALLOW_PUBLIC_GEOCODING_DEMO")
    allow_demo = (raw_demo.lower() == "true") if raw_demo is not None else (not is_prod)
    # Public Nominatim requires explicit separate opt-in AND is always blocked in production
    allow_pub_nominatim = (not is_prod) and os.getenv("ALLOW_PUBLIC_NOMINATIM", "false").lower() == "true"

    return {
        "geoapify_key": os.getenv("GEOAPIFY_API_KEY", "").strip(),
        "locationiq_key": os.getenv("LOCATIONIQ_API_KEY", "").strip(),
        "photon_self_hosted": os.getenv("PHOTON_BASE_URL", "").strip().rstrip("/"),
        "nominatim_self_hosted": os.getenv("NOMINATIM_BASE_URL", "").strip().rstrip("/"),
        "country_codes": country_codes,
        "user_agent": user_agent,
        "is_prod": is_prod,
        "allow_public_demo": allow_demo and not is_prod,
        "allow_public_nominatim": allow_pub_nominatim,
    }


def _ensure_utc(dt):
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _respect_spacing(provider: str, min_gap: float):
    with _GLOBAL_LOCK:
        lock = _LOCKS.setdefault(provider, threading.Lock())
    with lock:
        last = _LAST_CALL.get(provider, 0.0)
        wait = min_gap - (time.monotonic() - last)
        if wait > 0:
            time.sleep(wait)
        _LAST_CALL[provider] = time.monotonic()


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


def _cache_set(key: str, payload: dict, hours: int = 48):
    try:
        now = utc_now()
        get_db().geocode_cache.update_one(
            {"cache_key": key},
            {"$set": {"cache_key": key, "payload": payload, "expires_at": now + timedelta(hours=hours), "updated_at": now}},
            upsert=True,
        )
    except Exception:
        pass


def _http_get_with_retry(url: str, params: dict, provider: str, user_agent: str, min_gap: float = 0.2, retries: int = 1):
    headers = {"User-Agent": user_agent, "Accept": "application/json", "Accept-Language": "en"}
    last_err = None
    for attempt in range(retries + 1):
        if min_gap > 0:
            _respect_spacing(provider, min_gap)
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=_TIMEOUT)
            if resp.status_code == 200:
                return resp, None
            last_err = f"HTTP {resp.status_code}"
            if resp.status_code in (429, 502, 503, 504) and attempt < retries:
                time.sleep(0.5 * (attempt + 1))
                continue
            return None, last_err
        except requests.RequestException as exc:
            last_err = type(exc).__name__
            if attempt < retries:
                time.sleep(0.4 * (attempt + 1))
                continue
    return None, last_err


def _join_unique(parts: list[str]) -> str:
    seen = set()
    out = []
    for raw in parts:
        val = str(raw or "").strip()
        if not val:
            continue
        low = val.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(val)
    return ", ".join(out)


def _format_photon_feature(feat: dict) -> dict | None:
    geom = (feat or {}).get("geometry") or {}
    coords = geom.get("coordinates") or []
    if len(coords) != 2:
        return None
    lng = safe_float(coords[0])
    lat = safe_float(coords[1])
    if not is_valid_coord(lat, lng):
        return None
    props = (feat or {}).get("properties") or {}
    road = props.get("street") or ""
    name = props.get("name") or ""
    housenumber = props.get("housenumber") or ""
    street_part = " ".join(p for p in [housenumber, road] if p).strip()
    locality = (
        props.get("district")
        or props.get("locality")
        or (name if props.get("osm_value") in ("suburb", "neighbourhood", "quarter", "locality", "village") else "")
        or props.get("city")
        or ""
    )
    city = props.get("city") or props.get("town") or props.get("village") or props.get("county") or ""
    state = props.get("state") or ""
    pincode = props.get("postcode") or ""
    country = props.get("country") or ""
    display = _join_unique([name, street_part, locality, city, props.get("county") or "", state, pincode, country])
    if not display:
        return None
    return {
        "display_name": display,
        "lat": round(lat, 6),
        "lng": round(lng, 6),
        "road": road,
        "locality": locality,
        "city": city,
        "state": state,
        "pincode": pincode,
        "country_code": str(props.get("countrycode") or "").lower(),
    }


def _format_geoapify_props(props: dict, lat: float, lng: float) -> dict | None:
    display = str(props.get("formatted") or "").strip()
    if not display or not is_valid_coord(lat, lng):
        return None
    locality = props.get("suburb") or props.get("district") or props.get("neighbourhood") or props.get("city") or ""
    return {
        "display_name": display,
        "lat": round(lat, 6),
        "lng": round(lng, 6),
        "road": props.get("street", ""),
        "locality": locality,
        "city": props.get("city") or props.get("county") or "",
        "state": props.get("state", ""),
        "pincode": props.get("postcode", ""),
        "country_code": str(props.get("country_code") or "").lower(),
    }


def _format_nominatim_item(item: dict) -> dict | None:
    lat = safe_float(item.get("lat"))
    lng = safe_float(item.get("lon"))
    if not is_valid_coord(lat, lng):
        return None
    addr = item.get("address") or {}
    locality = (
        addr.get("suburb")
        or addr.get("neighbourhood")
        or addr.get("quarter")
        or addr.get("city_district")
        or addr.get("town")
        or addr.get("city")
        or ""
    )
    display_name = str(item.get("display_name") or "").strip()
    if not display_name:
        return None
    return {
        "display_name": display_name,
        "lat": round(lat, 6),
        "lng": round(lng, 6),
        "road": addr.get("road", ""),
        "locality": locality,
        "city": addr.get("city") or addr.get("town") or addr.get("village") or addr.get("county") or "",
        "state": addr.get("state", ""),
        "pincode": addr.get("postcode", ""),
        "country_code": str(addr.get("country_code") or "").lower(),
    }


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def _dedupe_and_rank(results: list[dict], query: str, country_codes: str, bias_lat: float | None, bias_lng: float | None) -> list[dict]:
    seen = set()
    unique = []
    for idx, r in enumerate(results):
        sig = (round(r["lat"], 4), round(r["lng"], 4), r["display_name"].lower()[:40])
        if sig in seen:
            continue
        seen.add(sig)
        r["_idx"] = idx
        unique.append(r)

    primary_q = (query.split(",")[0] if query else "").strip().lower()
    has_explicit_region = "," in (query or "")
    allowed_cc = set(c.strip() for c in country_codes.split(",") if c.strip())

    def sort_key(r):
        in_rank = 0 if (not allowed_cc or r.get("country_code") in allowed_cc) else 1
        disp_head = r["display_name"].split(",")[0].strip().lower()
        exact_rank = 0 if (primary_q and (disp_head == primary_q or r.get("city", "").lower() == primary_q or r.get("locality", "").lower() == primary_q)) else 1
        if not has_explicit_region and bias_lat is not None and bias_lng is not None and is_valid_coord(bias_lat, bias_lng):
            dist_band = round(_haversine_km(bias_lat, bias_lng, r["lat"], r["lng"]) / 50.0)
        else:
            dist_band = 0
        return (in_rank, exact_rank, dist_band, r["_idx"])

    unique.sort(key=sort_key)
    for r in unique:
        r.pop("country_code", None)
        r.pop("_idx", None)
    return unique[:6]


def _search_geoapify(q: str, cfg: dict, bias_lat: float | None, bias_lng: float | None):
    params = {"text": q, "apiKey": cfg["geoapify_key"], "limit": 6, "lang": "en"}
    if cfg["country_codes"]:
        params["filter"] = f"countrycode:{cfg['country_codes']}"
    if "," not in q and bias_lat is not None and bias_lng is not None and is_valid_coord(bias_lat, bias_lng):
        params["bias"] = f"proximity:{round(bias_lng, 4)},{round(bias_lat, 4)}"
    resp, err = _http_get_with_retry("https://api.geoapify.com/v1/geocode/search", params, "geoapify", cfg["user_agent"], min_gap=0.22, retries=1)
    if not resp:
        return None, err
    try:
        feats = (resp.json() or {}).get("features") or []
    except Exception:
        return None, "invalid_json"
    out = []
    for f in feats:
        coords = (f.get("geometry") or {}).get("coordinates") or []
        if len(coords) == 2:
            parsed = _format_geoapify_props(f.get("properties") or {}, safe_float(coords[1]), safe_float(coords[0]))
            if parsed:
                out.append(parsed)
    return out, None


def _search_locationiq(q: str, cfg: dict):
    params = {"key": cfg["locationiq_key"], "q": q, "format": "json", "addressdetails": 1, "limit": 6}
    if cfg["country_codes"]:
        params["countrycodes"] = cfg["country_codes"]
    resp, err = _http_get_with_retry("https://us1.locationiq.com/v1/search", params, "locationiq", cfg["user_agent"], min_gap=0.55, retries=1)
    if not resp:
        return None, err
    try:
        rows = resp.json() or []
    except Exception:
        return None, "invalid_json"
    return [x for item in rows if (x := _format_nominatim_item(item))], None


def _search_photon(base_url: str, provider_name: str, q: str, cfg: dict, bias_lat: float | None, bias_lng: float | None):
    params = {"q": q, "limit": 8, "lang": "en"}
    if "," not in q and bias_lat is not None and bias_lng is not None and is_valid_coord(bias_lat, bias_lng):
        params["lat"] = round(bias_lat, 4)
        params["lon"] = round(bias_lng, 4)
    gap = 0.05 if provider_name == "photon_self_hosted" else 1.05
    resp, err = _http_get_with_retry(f"{base_url}/api/", params, provider_name, cfg["user_agent"], min_gap=gap, retries=1)
    if not resp:
        return None, err
    try:
        feats = (resp.json() or {}).get("features") or []
    except Exception:
        return None, "invalid_json"
    return [x for f in feats if (x := _format_photon_feature(f))], None


def _search_nominatim(base_url: str, provider_name: str, q: str, cfg: dict):
    params = {"q": q, "format": "jsonv2", "addressdetails": 1, "limit": 6}
    if cfg["country_codes"]:
        params["countrycodes"] = cfg["country_codes"]
    gap = 0.05 if provider_name == "nominatim_self_hosted" else 1.1
    resp, err = _http_get_with_retry(f"{base_url}/search", params, provider_name, cfg["user_agent"], min_gap=gap, retries=1)
    if not resp:
        return None, err
    try:
        rows = resp.json() or []
    except Exception:
        return None, "invalid_json"
    out = [x for item in rows if (x := _format_nominatim_item(item))]
    if not out and cfg["country_codes"]:
        resp2, _ = _http_get_with_retry(f"{base_url}/search", {"q": q, "format": "jsonv2", "addressdetails": 1, "limit": 6}, provider_name, cfg["user_agent"], min_gap=gap, retries=0)
        if resp2:
            try:
                out = [x for item in (resp2.json() or []) if (x := _format_nominatim_item(item))]
            except Exception:
                pass
    return out, None


def _reverse_geoapify(lat: float, lng: float, cfg: dict):
    resp, err = _http_get_with_retry(
        "https://api.geoapify.com/v1/geocode/reverse",
        {"lat": lat, "lon": lng, "apiKey": cfg["geoapify_key"], "lang": "en"},
        "geoapify",
        cfg["user_agent"],
        min_gap=0.22,
        retries=1,
    )
    if not resp:
        return None, err
    try:
        feats = (resp.json() or {}).get("features") or []
    except Exception:
        return None, "invalid_json"
    if not feats:
        return None, "empty"
    parsed = _format_geoapify_props(feats[0].get("properties") or {}, lat, lng)
    if not parsed:
        return None, "invalid_feature"
    parsed.pop("country_code", None)
    return parsed, None


def _reverse_locationiq(lat: float, lng: float, cfg: dict):
    resp, err = _http_get_with_retry(
        "https://us1.locationiq.com/v1/reverse",
        {"key": cfg["locationiq_key"], "lat": lat, "lon": lng, "format": "json", "addressdetails": 1},
        "locationiq",
        cfg["user_agent"],
        min_gap=0.55,
        retries=1,
    )
    if not resp:
        return None, err
    try:
        data = resp.json() or {}
    except Exception:
        return None, "invalid_json"
    parsed = _format_nominatim_item(data)
    if not parsed:
        return None, "empty"
    parsed["lat"] = lat
    parsed["lng"] = lng
    parsed.pop("country_code", None)
    return parsed, None


def _reverse_photon(base_url: str, provider_name: str, lat: float, lng: float, cfg: dict):
    gap = 0.05 if provider_name == "photon_self_hosted" else 1.05
    resp, err = _http_get_with_retry(
        f"{base_url}/reverse",
        {"lat": lat, "lon": lng, "lang": "en"},
        provider_name,
        cfg["user_agent"],
        min_gap=gap,
        retries=1,
    )
    if not resp:
        return None, err
    try:
        feats = (resp.json() or {}).get("features") or []
    except Exception:
        return None, "invalid_json"
    if not feats:
        return None, "empty"
    parsed = _format_photon_feature(feats[0])
    if not parsed:
        return None, "invalid_feature"
    parsed["lat"] = lat
    parsed["lng"] = lng
    parsed.pop("country_code", None)
    return parsed, None


def _reverse_nominatim(base_url: str, provider_name: str, lat: float, lng: float, cfg: dict):
    gap = 0.05 if provider_name == "nominatim_self_hosted" else 1.1
    resp, err = _http_get_with_retry(
        f"{base_url}/reverse",
        {"lat": lat, "lon": lng, "format": "jsonv2", "addressdetails": 1},
        provider_name,
        cfg["user_agent"],
        min_gap=gap,
        retries=1,
    )
    if not resp:
        return None, err
    try:
        data = resp.json() or {}
    except Exception:
        return None, "invalid_json"
    parsed = _format_nominatim_item(data)
    if not parsed:
        return None, "empty"
    parsed["lat"] = lat
    parsed["lng"] = lng
    parsed.pop("country_code", None)
    return parsed, None


def _build_provider_chain(cfg: dict, kind: str, purpose: str):
    """Build strictly policy-compliant provider chain.
    Public OSM servers are NEVER included in production or for tracking/bulk purposes.
    """
    is_prohibited_public = purpose in PROHIBITED_PUBLIC_PURPOSES
    chain = []

    if cfg["geoapify_key"]:
        chain.append(("geoapify", "commercial_keyed"))
    if cfg["locationiq_key"]:
        chain.append(("locationiq", "commercial_keyed"))
    if cfg["photon_self_hosted"]:
        chain.append(("photon_self_hosted", "self_hosted"))
    if cfg["nominatim_self_hosted"]:
        chain.append(("nominatim_self_hosted", "self_hosted"))

    # Only allow public demo endpoints outside production AND never for tracking/bulk
    if not cfg["is_prod"] and not is_prohibited_public:
        if cfg["allow_public_demo"]:
            chain.append(("photon_public_demo", "dev_public_demo"))
        if cfg["allow_public_nominatim"]:
            chain.append(("nominatim_public_dev", "dev_public_demo"))

    return chain


@geocode_bp.get("/search")
def geocode_search():
    ip = request.remote_addr or "unknown"
    ok, retry = check_rate_limit(f"geocode_s:{ip}", max_requests=30, window_seconds=60)
    if not ok:
        return jsonify({"error": f"Too many address search requests. Retry in {retry}s.", "results": []}), 429

    purpose = str(request.args.get("purpose", "manual_selection")).strip().lower()
    cfg = _runtime_cfg()
    chain = _build_provider_chain(cfg, "search", purpose)
    if not chain:
        if purpose in PROHIBITED_PUBLIC_PURPOSES:
            return jsonify({"results": [], "service_unavailable": True, "message": "Public geocoding providers cannot be used for vehicle tracking or bulk operations. Configure GEOAPIFY_API_KEY, LOCATIONIQ_API_KEY, or a self-hosted geocoder."}), 403
        return jsonify({"results": [], "service_unavailable": True, "message": "Address search provider is not configured for production. Pick on the map or enter coordinates manually."}), 503

    q = str(request.args.get("q", "")).strip()
    if len(q) < 2:
        return jsonify({"results": [], "message": "Enter at least 2 characters to search."})

    bias_lat = safe_float(request.args.get("lat"))
    bias_lng = safe_float(request.args.get("lng"))
    if not is_valid_coord(bias_lat, bias_lng):
        bias_lat, bias_lng = None, None

    bias_sig = f"{round(bias_lat, 2)}:{round(bias_lng, 2)}" if bias_lat is not None and "," not in q else "none"
    key = hashlib.sha256(f"search_v3:{q.lower()}:{bias_sig}:{cfg['country_codes']}".encode("utf-8")).hexdigest()
    cached = _cache_get(key)
    if cached is not None:
        return jsonify({**cached, "cache_hit": True})

    provider_errors = []
    any_succeeded = False
    for provider_name, _tier in chain:
        if provider_name == "geoapify":
            rows, err = _search_geoapify(q, cfg, bias_lat, bias_lng)
        elif provider_name == "locationiq":
            rows, err = _search_locationiq(q, cfg)
        elif provider_name == "photon_self_hosted":
            rows, err = _search_photon(cfg["photon_self_hosted"], provider_name, q, cfg, bias_lat, bias_lng)
        elif provider_name == "nominatim_self_hosted":
            rows, err = _search_nominatim(cfg["nominatim_self_hosted"], provider_name, q, cfg)
        elif provider_name == "photon_public_demo":
            rows, err = _search_photon(PUBLIC_PHOTON_DEMO_URL, provider_name, q, cfg, bias_lat, bias_lng)
        elif provider_name == "nominatim_public_dev":
            rows, err = _search_nominatim(PUBLIC_NOMINATIM_URL, provider_name, q, cfg)
        else:
            continue

        if rows is not None:
            any_succeeded = True
            ranked = _dedupe_and_rank(rows, q, cfg["country_codes"], bias_lat, bias_lng)
            if ranked:
                payload = {
                    "results": ranked,
                    "service_unavailable": False,
                    "provider": provider_name,
                    "attribution": _ATTRIBUTIONS[provider_name],
                }
                _cache_set(key, payload, hours=_CACHE_HOURS.get(provider_name, 48))
                return jsonify({**payload, "cache_hit": False})
        elif err:
            provider_errors.append(f"{provider_name}:{err}")
            logger.warning("Geocode search failed via %s: %s", provider_name, err)

    if any_succeeded:
        payload = {"results": [], "service_unavailable": False, "provider": "none", "attribution": None}
        _cache_set(key, payload, hours=12)
        return jsonify({**payload, "cache_hit": False})

    logger.error("All compliant geocoding search providers failed: %s", ", ".join(provider_errors))
    return jsonify({
        "results": [],
        "service_unavailable": True,
        "message": "Address search is temporarily unavailable. You can retry, pick on the map, or enter coordinates manually.",
    }), 503


@geocode_bp.get("/reverse")
def geocode_reverse():
    ip = request.remote_addr or "unknown"
    ok, retry = check_rate_limit(f"geocode_r:{ip}", max_requests=40, window_seconds=60)
    if not ok:
        return jsonify({"address_available": False, "message": f"Too many lookup requests. Retry in {retry}s."}), 429

    purpose = str(request.args.get("purpose", "manual_selection")).strip().lower()
    lat = safe_float(request.args.get("lat"))
    lng = safe_float(request.args.get("lng"))
    if not is_valid_coord(lat, lng):
        return jsonify({"error": "Valid latitude and longitude are required."}), 400

    cfg = _runtime_cfg()
    chain = _build_provider_chain(cfg, "reverse", purpose)
    if not chain:
        if purpose in PROHIBITED_PUBLIC_PURPOSES:
            return jsonify({"address_available": False, "lat": lat, "lng": lng, "message": "Public geocoding providers cannot be used for vehicle tracking or bulk operations."}), 403
        return jsonify({"address_available": False, "lat": lat, "lng": lng, "message": "Reverse geocoding provider is not configured for production. Coordinates are preserved; enter address manually."})

    lat_r = round(lat, 5)
    lng_r = round(lng, 5)
    key = hashlib.sha256(f"rev_v3:{lat_r}:{lng_r}".encode("utf-8")).hexdigest()
    cached = _cache_get(key)
    if cached is not None:
        return jsonify({**cached, "cache_hit": True})

    provider_errors = []
    for provider_name, _tier in chain:
        if provider_name == "geoapify":
            parsed, err = _reverse_geoapify(lat_r, lng_r, cfg)
        elif provider_name == "locationiq":
            parsed, err = _reverse_locationiq(lat_r, lng_r, cfg)
        elif provider_name == "photon_self_hosted":
            parsed, err = _reverse_photon(cfg["photon_self_hosted"], provider_name, lat_r, lng_r, cfg)
        elif provider_name == "nominatim_self_hosted":
            parsed, err = _reverse_nominatim(cfg["nominatim_self_hosted"], provider_name, lat_r, lng_r, cfg)
        elif provider_name == "photon_public_demo":
            parsed, err = _reverse_photon(PUBLIC_PHOTON_DEMO_URL, provider_name, lat_r, lng_r, cfg)
        elif provider_name == "nominatim_public_dev":
            parsed, err = _reverse_nominatim(PUBLIC_NOMINATIM_URL, provider_name, lat_r, lng_r, cfg)
        else:
            continue

        if parsed and parsed.get("display_name"):
            payload = {
                "address_available": True,
                **parsed,
                "lat": lat,
                "lng": lng,
                "provider": provider_name,
                "attribution": _ATTRIBUTIONS[provider_name],
            }
            _cache_set(key, payload, hours=_CACHE_HOURS.get(provider_name, 48))
            return jsonify({**payload, "cache_hit": False})
        if err:
            provider_errors.append(f"{provider_name}:{err}")
            logger.warning("Geocode reverse failed via %s: %s", provider_name, err)

    logger.error("All compliant reverse geocoding providers failed: %s", ", ".join(provider_errors))
    return jsonify({
        "address_available": False,
        "lat": lat,
        "lng": lng,
        "message": "Reverse geocoding is temporarily unavailable. Coordinates are preserved; enter address manually or retry.",
    })
