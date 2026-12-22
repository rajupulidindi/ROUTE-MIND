from functools import wraps
from flask import request, jsonify, g
from app.config import Config
from app.authentication.security import decode_access_token
from app.extensions import get_db
from app.utils.helpers import utc_now, to_object_id

STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_SENSITIVE_AUDIT_KEYS = ("password", "token", "secret", "hash", "credential", "mongodb_uri", "authorization")


def _extract_token() -> tuple[str | None, bool]:
    """Return (token, came_from_cookie). Prefer explicit Bearer header over cookies."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip(), False
    cookie_token = request.cookies.get(Config.SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token, True
    return None, False


def _sanitize_audit_text(text: str) -> str:
    s = str(text or "")
    low = s.lower()
    for key in _SENSITIVE_AUDIT_KEYS:
        if key in low:
            # Avoid accidentally persisting secret strings in details
            if "=" in s or ":" in s:
                return "[redacted sensitive details]"
    return s[:500]


def _resolve_admin_selected_company(db):
    """Read explicit company selection from X-Company-Id header or ?company_id= query param."""
    selected_cid = (request.headers.get("X-Company-Id") or request.args.get("company_id") or "").strip()
    if not selected_cid:
        return None, None
    c_oid = to_object_id(selected_cid)
    company = db.companies.find_one({"_id": c_oid}) if c_oid else None
    if not company:
        return None, "Selected company workspace not found."
    return company, None


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        token, from_cookie = _extract_token()
        if not token:
            return jsonify({"error": "Authentication required."}), 401

        payload = decode_access_token(token)
        if not payload:
            return jsonify({"error": "Invalid or expired session. Please sign in again."}), 401

        # CSRF check for cookie-authenticated state-changing requests
        if from_cookie and request.method in STATE_CHANGING_METHODS:
            header_csrf = request.headers.get("X-CSRF-Token", "")
            cookie_csrf = request.cookies.get(Config.CSRF_COOKIE_NAME, "")
            if not header_csrf or header_csrf != cookie_csrf or header_csrf != payload.get("csrf"):
                log_activity(
                    "csrf_failed",
                    "security",
                    str(payload.get("sub", "")),
                    "CSRF token mismatch on state-changing request",
                    outcome="denied",
                )
                return jsonify({"error": "CSRF validation failed."}), 403

        db = get_db()
        user_oid = to_object_id(payload.get("sub"))
        user = db.users.find_one({"_id": user_oid}) if user_oid else None
        if not user or not user.get("is_active", True):
            return jsonify({"error": "User account is inactive or no longer exists."}), 401

        # Immediate session invalidation after password change/reset or role migration
        if int(payload.get("token_version", 1) or 1) != int(user.get("token_version", 1) or 1):
            return jsonify({"error": "Session invalidated. Please sign in again."}), 401

        role = user.get("role")
        # Legacy role guard: obsolete roles are strictly rejected until migrated
        if role not in ("admin", "warehouse_manager", "driver"):
            return jsonify({"error": "Obsolete or invalid account role. Contact platform administrator."}), 403

        g.current_user = user
        g.current_user_id = str(user["_id"])
        g.current_role = role

        if role == "admin":
            company, err = _resolve_admin_selected_company(db)
            if err:
                return jsonify({"error": err}), 404
            g.current_company = company
            g.current_company_id = str(company["_id"]) if company else None
        else:
            company_id = user.get("company_id")
            if not company_id:
                return jsonify({"error": "Account is not associated with a company."}), 403

            # Reject spoofing attempts if a non-admin sends a mismatched X-Company-Id header
            req_cid = (request.headers.get("X-Company-Id") or "").strip()
            if req_cid and req_cid != str(company_id):
                log_activity(
                    "unauthorized_company_access",
                    "company",
                    req_cid,
                    f"Blocked cross-company header attempt by {user.get('email')}",
                    company_id=str(company_id),
                    user=user,
                    outcome="denied",
                )
                return jsonify({"error": "Cross-company access denied."}), 403

            comp_oid = to_object_id(company_id)
            company = db.companies.find_one({"_id": comp_oid}) if comp_oid else None
            if not company:
                return jsonify({"error": "Company workspace not found."}), 403
            comp_status = company.get("status", "pending")
            if comp_status != "approved":
                msg = (
                    "This company workspace is currently suspended."
                    if comp_status == "suspended"
                    else f"This company workspace is '{comp_status}' and not yet approved for operations."
                )
                log_activity(
                    "blocked_inactive_company",
                    "company",
                    str(company_id),
                    f"Blocked request while company status={comp_status}",
                    company_id=str(company_id),
                    user=user,
                    outcome="denied",
                )
                return jsonify({"error": msg}), 403
            g.current_company = company
            g.current_company_id = str(company["_id"])

        return fn(*args, **kwargs)

    return wrapper


def require_roles(*allowed_roles, require_company: bool = False):
    def decorator(fn):
        @wraps(fn)
        @require_auth
        def wrapper(*args, **kwargs):
            if g.current_role not in allowed_roles:
                log_activity(
                    "unauthorized_access",
                    "endpoint",
                    request.path,
                    f"Role '{g.current_role}' denied on {request.method} {request.path}",
                    outcome="denied",
                )
                return jsonify({"error": "You do not have permission to perform this action."}), 403
            if require_company and not g.current_company_id:
                return jsonify({"error": "Explicit company selection (X-Company-Id) is required."}), 400
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def require_company_scope(fn):
    """Ensure an explicit company workspace is active (selected by Admin or bound to Manager/Driver)."""
    @wraps(fn)
    @require_auth
    def wrapper(*args, **kwargs):
        if not g.current_company_id:
            return jsonify({"error": "Select a company workspace first (X-Company-Id header required)."}), 400
        return fn(*args, **kwargs)

    return wrapper


def get_allowed_warehouse_ids() -> set[str] | None:
    """
    Return None if user has full access to the selected company (central admin).
    For warehouse_manager, return set of assigned warehouse IDs within their company.
    For driver, return empty set (drivers use explicit driver-self endpoints).
    """
    role = getattr(g, "current_role", None)
    if role == "admin":
        return None
    if role == "warehouse_manager":
        user = getattr(g, "current_user", {}) or {}
        return {str(w) for w in (user.get("assigned_warehouses") or []) if w}
    return set()


def get_platform_settings() -> dict:
    db = get_db()
    doc = db.platform_settings.find_one({"_id": "global"}) or {}
    return {
        "default_urgency_surcharge": float(doc.get("default_urgency_surcharge", Config.DEFAULT_URGENCY_SURCHARGE)),
        "location_stale_seconds": int(doc.get("location_stale_seconds", Config.LOCATION_STALE_SECONDS)),
        "max_planned_rest_minutes": int(doc.get("max_planned_rest_minutes", 60)),
        "require_inspection_for_start": bool(doc.get("require_inspection_for_start", True)),
        "require_verified_driver_for_dispatch": bool(doc.get("require_verified_driver_for_dispatch", True)),
        "require_post_trip_inspection": bool(doc.get("require_post_trip_inspection", True)),
    }


def log_activity(
    action: str,
    entity_type: str,
    entity_id: str = "",
    details: str = "",
    company_id=None,
    user=None,
    outcome: str = "success",
    event_type: str | None = None,
):
    try:
        db = get_db()
        cid = company_id if company_id is not None else getattr(g, "current_company_id", None)
        u = user if user is not None else getattr(g, "current_user", None)
        db.activity_logs.insert_one({
            "company_id": str(cid) if cid else None,
            "user_id": str(u["_id"]) if u and "_id" in u else None,
            "user_name": u.get("name", "System") if u else "System",
            "actor_email": u.get("email", "") if u else "",
            "user_role": u.get("role", "system") if u else "system",
            "event_type": event_type or action,
            "action": action,
            "entity_type": entity_type,
            "entity_id": str(entity_id),
            "details": _sanitize_audit_text(details),
            "outcome": outcome,
            "ip_address": request.remote_addr if request else None,
            "created_at": utc_now(),
        })
    except Exception:
        pass


def push_notification(
    company_id: str | None,
    title: str,
    message: str,
    level: str = "info",
    category: str = "system",
    target_roles: list[str] | None = None,
    target_warehouse_id: str | None = None,
    target_user_id: str | None = None,
    link_path: str | None = None,
):
    try:
        db = get_db()
        db.notifications.insert_one({
            "company_id": str(company_id) if company_id else None,
            "title": title,
            "message": message,
            "level": level,
            "category": category,
            "target_roles": target_roles or ["admin", "warehouse_manager", "driver"],
            "target_warehouse_id": str(target_warehouse_id) if target_warehouse_id else None,
            "target_user_id": str(target_user_id) if target_user_id else None,
            "link_path": link_path,
            "is_read": False,
            "created_at": utc_now(),
        })
    except Exception:
        pass
