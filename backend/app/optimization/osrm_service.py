import hashlib
import json
import logging
import time
from datetime import datetime, timedelta, timezone
import requests
from app.config import Config
from app.extensions import get_db
from app.utils.helpers import haversine_km, utc_now

logger = logging.getLogger("routemind.osrm")

FALLBACK_AVG_SPEED_KMPH = 28.0
FALLBACK_ROAD_FACTOR = 1.28
# Short TTL for fallback so OSRM is retried after brief outages
FALLBACK_CACHE_TTL_MINUTES = 10


def _ensure_utc(dt) -> datetime | None:
    """Normalize naive datetimes (e.g. from mongomock or older drivers) to UTC-aware."""
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _coords_key(prefix: str, coords: list[tuple[float, float]]) -> str:
    normalized = [[round(float(lat), 5), round(float(lng), 5)] for lat, lng in coords]
    raw = json.dumps({"p": prefix, "c": normalized}, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _format_osrm_coords(coords: list[tuple[float, float]]) -> str:
    # OSRM expects lon,lat
    return ";".join(f"{round(float(lng), 6)},{round(float(lat), 6)}" for lat, lng in coords)


def _haversine_matrix(coords: list[tuple[float, float]]) -> tuple[list[list[float]], list[list[float]]]:
    n = len(coords)
    dist_km = [[0.0] * n for _ in range(n)]
    dur_min = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            straight = haversine_km(coords[i][0], coords[i][1], coords[j][0], coords[j][1])
            est_road = round(straight * FALLBACK_ROAD_FACTOR, 3)
            dist_km[i][j] = est_road
            dur_min[i][j] = round((est_road / FALLBACK_AVG_SPEED_KMPH) * 60.0, 2)
    return dist_km, dur_min


def _read_valid_cache(db, cache_key: str) -> dict | None:
    try:
        cached = db.distance_cache.find_one({"cache_key": cache_key})
        if not cached:
            return None
        expires = _ensure_utc(cached.get("expires_at"))
        if expires and expires > utc_now():
            return cached
    except Exception as exc:
        logger.debug("Distance cache read error: %s", exc)
    return None


def build_distance_matrix(coords: list[tuple[float, float]], use_osrm: bool = True) -> dict:
    """
    Build NxN distance (km) and duration (minutes) matrices for coords [(lat, lng), ...].
    Source-specific cache keys ensure Haversine fallback is never served as OSRM road routing.
    """
    n = len(coords)
    if n == 0:
        return {
            "distance_matrix_km": [],
            "duration_matrix_min": [],
            "distance_source": "empty",
            "distance_source_label": "No locations",
            "cache_hit": False,
        }

    db = get_db()
    osrm_key = _coords_key("table_v2_osrm", coords)
    fallback_key = _coords_key("table_v2_haversine", coords)

    # 1. Check valid OSRM cache first when OSRM is enabled
    if use_osrm:
        cached_osrm = _read_valid_cache(db, osrm_key)
        if cached_osrm:
            return {
                "distance_matrix_km": cached_osrm["distance_matrix_km"],
                "duration_matrix_min": cached_osrm["duration_matrix_min"],
                "distance_source": "osrm_road",
                "distance_source_label": "OSRM road network distances (cached)",
                "cache_hit": True,
            }

        # Check short-lived fallback cache to avoid hammering a down OSRM server
        cached_fb = _read_valid_cache(db, fallback_key)
        if cached_fb:
            return {
                "distance_matrix_km": cached_fb["distance_matrix_km"],
                "duration_matrix_min": cached_fb["duration_matrix_min"],
                "distance_source": "haversine_fallback",
                "distance_source_label": f"Estimated road distances (Haversine × {FALLBACK_ROAD_FACTOR} fallback)",
                "cache_hit": True,
            }

        # 2. Attempt single OSRM table request with tight connect/read timeout + 1 retry
        if n <= 90:
            url = f"{Config.OSRM_BASE_URL}/table/v1/driving/{_format_osrm_coords(coords)}"
            timeout_pair = (2.5, max(3.0, min(6.0, float(Config.OSRM_TIMEOUT_SECONDS))))
            for attempt in range(2):
                try:
                    resp = requests.get(
                        url,
                        params={"annotations": "distance,duration"},
                        timeout=timeout_pair,
                        headers={"User-Agent": "RouteMind-Logistics/2.0 (PS-TRANS-03)"},
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        if data.get("code") == "Ok" and "distances" in data and "durations" in data:
                            raw_d = data["distances"]
                            raw_t = data["durations"]
                            dist_km = []
                            dur_min = []
                            had_pair_fallback = False
                            for i in range(n):
                                row_d = []
                                row_t = []
                                for j in range(n):
                                    if i == j:
                                        row_d.append(0.0)
                                        row_t.append(0.0)
                                    elif raw_d[i][j] is None or raw_t[i][j] is None:
                                        had_pair_fallback = True
                                        straight = haversine_km(coords[i][0], coords[i][1], coords[j][0], coords[j][1])
                                        est = round(straight * FALLBACK_ROAD_FACTOR, 3)
                                        row_d.append(est)
                                        row_t.append(round((est / FALLBACK_AVG_SPEED_KMPH) * 60.0, 2))
                                    else:
                                        row_d.append(round(raw_d[i][j] / 1000.0, 3))
                                        row_t.append(round(raw_t[i][j] / 60.0, 2))
                                dist_km.append(row_d)
                                dur_min.append(row_t)

                            source = "osrm_mixed" if had_pair_fallback else "osrm_road"
                            label = (
                                "OSRM road network distances (with estimated gaps)"
                                if had_pair_fallback
                                else "OSRM road network distances"
                            )
                            result = {
                                "distance_matrix_km": dist_km,
                                "duration_matrix_min": dur_min,
                                "distance_source": source,
                                "distance_source_label": label,
                                "cache_hit": False,
                            }
                            if not had_pair_fallback:
                                _save_cache(db, osrm_key, result, expires_at=utc_now() + timedelta(days=Config.DISTANCE_CACHE_TTL_DAYS))
                            return result
                    if resp.status_code < 500:
                        break
                except Exception as exc:
                    if attempt == 0:
                        time.sleep(0.25)
                        continue
                    logger.warning("OSRM table API unavailable after retry, falling back to Haversine: %s", exc)
    else:
        cached_fb = _read_valid_cache(db, fallback_key)
        if cached_fb:
            return {
                "distance_matrix_km": cached_fb["distance_matrix_km"],
                "duration_matrix_min": cached_fb["duration_matrix_min"],
                "distance_source": "haversine_fallback",
                "distance_source_label": f"Estimated road distances (Haversine × {FALLBACK_ROAD_FACTOR} fallback)",
                "cache_hit": True,
            }

    # 3. Clearly labeled Haversine fallback with SHORT TTL so OSRM retries soon
    dist_km, dur_min = _haversine_matrix(coords)
    result = {
        "distance_matrix_km": dist_km,
        "duration_matrix_min": dur_min,
        "distance_source": "haversine_fallback",
        "distance_source_label": f"Estimated road distances (Haversine × {FALLBACK_ROAD_FACTOR} fallback)",
        "cache_hit": False,
    }
    _save_cache(db, fallback_key, result, expires_at=utc_now() + timedelta(minutes=FALLBACK_CACHE_TTL_MINUTES))
    return result


def fetch_route_geometry(coords: list[tuple[float, float]], use_osrm: bool = True) -> dict:
    """
    Fetch road-following GeoJSON LineString [[lat, lng], ...] for an ordered route.
    Source-specific cache keys keep approximate fallbacks strictly labeled.
    """
    if len(coords) < 2:
        return {
            "geometry": [[float(lat), float(lng)] for lat, lng in coords],
            "geometry_source": "direct",
            "is_approximate": False,
        }

    db = get_db()
    osrm_key = _coords_key("route_v2_osrm", coords)

    if use_osrm:
        cached = _read_valid_cache(db, osrm_key)
        if cached and cached.get("geometry"):
            return {
                "geometry": cached["geometry"],
                "geometry_source": "osrm_road",
                "is_approximate": False,
            }

        if len(coords) <= 60:
            try:
                url = f"{Config.OSRM_BASE_URL}/route/v1/driving/{_format_osrm_coords(coords)}"
                timeout_pair = (2.5, max(3.0, min(5.0, float(Config.OSRM_TIMEOUT_SECONDS))))
                resp = requests.get(
                    url,
                    params={"overview": "full", "geometries": "geojson"},
                    timeout=timeout_pair,
                    headers={"User-Agent": "RouteMind-Logistics/2.0 (PS-TRANS-03)"},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    routes = data.get("routes") or []
                    if data.get("code") == "Ok" and routes:
                        geo_coords = routes[0]["geometry"]["coordinates"]  # [lng, lat]
                        latlng = [[round(pt[1], 6), round(pt[0], 6)] for pt in geo_coords]
                        result = {
                            "geometry": latlng,
                            "geometry_source": "osrm_road",
                            "is_approximate": False,
                        }
                        try:
                            db.distance_cache.update_one(
                                {"cache_key": osrm_key},
                                {
                                    "$set": {
                                        **result,
                                        "cache_key": osrm_key,
                                        "updated_at": utc_now(),
                                        "expires_at": utc_now() + timedelta(days=Config.DISTANCE_CACHE_TTL_DAYS),
                                    }
                                },
                                upsert=True,
                            )
                        except Exception:
                            pass
                        return result
            except Exception as exc:
                logger.debug("OSRM route geometry fallback: %s", exc)

    # Interpolated straight-line fallback clearly marked approximate
    fallback_pts = []
    for i in range(len(coords) - 1):
        lat1, lng1 = float(coords[i][0]), float(coords[i][1])
        lat2, lng2 = float(coords[i + 1][0]), float(coords[i + 1][1])
        steps = 8
        for s in range(steps):
            t = s / steps
            fallback_pts.append([round(lat1 + (lat2 - lat1) * t, 6), round(lng1 + (lng2 - lng1) * t, 6)])
    fallback_pts.append([round(float(coords[-1][0]), 6), round(float(coords[-1][1]), 6)])

    return {
        "geometry": fallback_pts,
        "geometry_source": "straight_line_fallback",
        "is_approximate": True,
    }


def _save_cache(db, cache_key: str, result: dict, expires_at: datetime):
    try:
        db.distance_cache.update_one(
            {"cache_key": cache_key},
            {
                "$set": {
                    "cache_key": cache_key,
                    "distance_matrix_km": result["distance_matrix_km"],
                    "duration_matrix_min": result["duration_matrix_min"],
                    "distance_source": result["distance_source"],
                    "distance_source_label": result["distance_source_label"],
                    "updated_at": utc_now(),
                    "expires_at": _ensure_utc(expires_at),
                }
            },
            upsert=True,
        )
    except Exception as exc:
        logger.debug("Distance cache write skipped: %s", exc)
