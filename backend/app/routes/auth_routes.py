from datetime import timedelta, timezone
from flask import Blueprint, request, jsonify, g, make_response
from pymongo.errors import DuplicateKeyError
from app.extensions import get_db, reserve_single_admin_slot, release_single_admin_slot
from app.config import Config, SINGLE_ADMIN_KEY
from app.authentication.security import (
    hash_password,
    verify_password,
    create_access_token,
    set_auth_cookies,
    clear_auth_cookies,
    generate_reset_token,
)
from app.middleware.auth import require_auth, log_activity, push_notification
from app.utils.helpers import utc_now, validate_email, serialize_doc, to_object_id
from app.utils.security_utils import check_rate_limit, send_reset_email

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


@auth_bp.post("/setup-admin")
def setup_central_admin():
    """Protected one-time initialization for the SINGLE permanent central Admin account."""
    db = get_db()
    if db.users.find_one({"role": "admin"}) or db.singleton_locks.find_one({"_id": SINGLE_ADMIN_KEY}):
        log_activity("second_admin_blocked", "security", "setup-admin", "Blocked duplicate central Admin initialization attempt", outcome="denied")
        return jsonify({"error": "Central Admin already exists. Only one Admin account is permitted platform-wide."}), 409

    data = request.get_json(silent=True) or {}
    setup_token = str(data.get("setup_token", "")).strip()
    if Config.IS_PRODUCTION or Config.ADMIN_SETUP_TOKEN:
        if not Config.ADMIN_SETUP_TOKEN or setup_token != Config.ADMIN_SETUP_TOKEN:
            log_activity("admin_setup_denied", "security", "setup-admin", "Invalid ADMIN_SETUP_TOKEN", outcome="denied")
            return jsonify({"error": "Valid ADMIN_SETUP_TOKEN is required to initialize the central Admin."}), 403

    name = str(data.get("name", "Central Admin")).strip()
    email = str(data.get("email") or Config.ADMIN_EMAIL or "").strip().lower()
    password = str(data.get("password", ""))
    if not validate_email(email) or len(password) < 8:
        return jsonify({"error": "Valid email and strong password (min 8 chars) are required."}), 400
    if db.users.find_one({"email": email}):
        return jsonify({"error": "An account with this email already exists."}), 409

    if not reserve_single_admin_slot(db, email):
        return jsonify({"error": "Central Admin slot is already reserved. Only one Admin is allowed."}), 409

    doc = {
        "name": name,
        "email": email,
        "password_hash": hash_password(password),
        "role": "admin",
        "company_id": None,
        "assigned_warehouses": [],
        "singleton_admin_key": SINGLE_ADMIN_KEY,
        "token_version": 1,
        "is_active": True,
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    try:
        res = db.users.insert_one(doc)
        doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        release_single_admin_slot(db)
        return jsonify({"error": "Central Admin already exists."}), 409

    log_activity("central_admin_initialized", "user", str(doc["_id"]), f"Initialized central Admin {email}", None, doc)
    token, csrf_token = create_access_token(doc)
    resp = make_response(jsonify({
        "message": "Central Admin initialized successfully.",
        "token": token,
        "csrf_token": csrf_token,
        "user": serialize_doc(doc),
        "company": None,
    }), 201)
    return set_auth_cookies(resp, token, csrf_token)


@auth_bp.post("/register-company")
def register_company_deprecated():
    """Company onboarding now happens via Warehouse Manager registration (/api/registrations/warehouse-manager)."""
    return jsonify({
        "error": "Direct company registration has been replaced. Please register as a Warehouse Manager or Driver at /register.",
    }), 410


@auth_bp.post("/register-driver")
def activate_invited_driver():
    """Single-use invitation token activation for a driver profile created by the central Admin."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    invite_token = str(data.get("invite_token", "")).strip()
    password = str(data.get("password", ""))
    confirm = str(data.get("confirm_password", password))
    if not validate_email(email) or not invite_token or len(password) < 8 or password != confirm:
        return jsonify({"error": "Valid email, invite token, and matching passwords (min 8 chars) are required."}), 400

    db = get_db()
    driver = db.drivers.find_one({"email": email})
    if not driver or not driver.get("invite_token_hash"):
        return jsonify({"error": "Invalid or expired invitation token."}), 400

    exp = driver.get("invite_expires_at")
    if exp:
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < utc_now():
            return jsonify({"error": "Invitation token has expired. Ask the Admin to issue a new invite."}), 400

    if not verify_password(driver["invite_token_hash"], invite_token):
        return jsonify({"error": "Invalid or expired invitation token."}), 400

    if db.users.find_one({"email": email}):
        return jsonify({"error": "A login account for this email already exists."}), 409

    # Atomic single-use token consumption
    consumed = db.drivers.update_one(
        {"_id": driver["_id"], "invite_token_hash": driver["invite_token_hash"]},
        {"$unset": {"invite_token_hash": "", "invite_expires_at": ""}, "$set": {"updated_at": utc_now()}},
    )
    if consumed.modified_count == 0:
        return jsonify({"error": "Invitation token has already been used."}), 409

    cid = str(driver.get("company_id", ""))
    user_doc = {
        "name": driver.get("name", "Driver"),
        "email": email,
        "password_hash": hash_password(password),
        "role": "driver",
        "company_id": cid,
        "driver_id": str(driver["_id"]),
        "assigned_warehouses": [str(driver["warehouse_id"])] if driver.get("warehouse_id") else [],
        "token_version": 1,
        "is_active": True,
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    res = db.users.insert_one(user_doc)
    user_doc["_id"] = res.inserted_id
    db.drivers.update_one({"_id": driver["_id"]}, {"$set": {"user_id": str(res.inserted_id)}})
    comp = db.companies.find_one({"_id": to_object_id(cid)}) if to_object_id(cid) else None
    log_activity("driver_invite_activated", "driver", str(driver["_id"]), f"Driver activated login for {email}", cid, user_doc)

    token, csrf_token = create_access_token(user_doc)
    resp = make_response(jsonify({
        "message": "Driver account activated successfully.",
        "token": token,
        "csrf_token": csrf_token,
        "user": serialize_doc(user_doc),
        "company": serialize_doc(comp) if comp else None,
    }), 201)
    return set_auth_cookies(resp, token, csrf_token)


@auth_bp.post("/login")
def login():
    ip = request.remote_addr or "unknown"
    allowed, retry_after = check_rate_limit(f"login:{ip}", max_requests=25, window_seconds=60)
    if not allowed:
        return jsonify({"error": f"Too many login attempts. Please retry in {retry_after} seconds."}), 429

    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    db = get_db()
    user = db.users.find_one({"email": email})
    if not user:
        # Check if applicant has a pending/rejected/corrections registration request
        reg = db.registration_requests.find_one({"email": email}, sort=[("created_at", -1)])
        if reg and verify_password(reg.get("password_hash", ""), password):
            return jsonify({
                "error": f"Your {reg.get('applicant_role', '').replace('_', ' ')} application is '{reg.get('status')}'.",
                "registration_status": reg.get("status"),
                "review_note": reg.get("review_note", ""),
                "applicant_role": reg.get("applicant_role"),
            }), 403
        log_activity("login_failed", "auth", email, f"Failed sign-in attempt for {email}", outcome="failure")
        return jsonify({"error": "Invalid email or password."}), 401

    if not verify_password(user.get("password_hash", ""), password):
        log_activity("login_failed", "auth", email, f"Failed sign-in attempt for {email}", user.get("company_id"), outcome="failure")
        return jsonify({"error": "Invalid email or password."}), 401
    if not user.get("is_active", True):
        log_activity("login_blocked_inactive", "auth", str(user["_id"]), f"Inactive account sign-in attempt {email}", user.get("company_id"), user, outcome="denied")
        return jsonify({"error": "This account is suspended or awaiting Admin verification."}), 403
    if user.get("role") not in ("admin", "warehouse_manager", "driver"):
        log_activity("login_blocked_legacy_role", "auth", str(user["_id"]), f"Blocked legacy role '{user.get('role')}'", user.get("company_id"), user, outcome="denied")
        return jsonify({"error": "Invalid account role. Contact the central Admin."}), 403

    company = None
    if user.get("role") != "admin":
        comp_oid = to_object_id(user.get("company_id"))
        company = db.companies.find_one({"_id": comp_oid}) if comp_oid else None
        if not company:
            return jsonify({"error": "Company workspace not found."}), 403
        if company.get("status") != "approved":
            st = company.get("status")
            log_activity("login_blocked_company_status", "company", str(company["_id"]), f"Blocked login for company status={st}", str(company["_id"]), user, outcome="denied")
            return jsonify({"error": f"Company workspace is currently '{st}'. Access is blocked until approved."}), 403

    db.users.update_one({"_id": user["_id"]}, {"$set": {"last_login_at": utc_now()}})
    log_activity("login", "user", str(user["_id"]), f"User {email} ({user['role']}) signed in", user.get("company_id"), user)

    token, csrf_token = create_access_token(user)
    resp = make_response(jsonify({
        "token": token,
        "csrf_token": csrf_token,
        "user": serialize_doc(user),
        "company": serialize_doc(company) if company else None,
    }))
    return set_auth_cookies(resp, token, csrf_token)


@auth_bp.post("/logout")
def logout():
    resp = make_response(jsonify({"message": "Signed out successfully."}))
    return clear_auth_cookies(resp)


@auth_bp.get("/me")
@require_auth
def get_me():
    return jsonify({
        "user": serialize_doc(g.current_user),
        "company": serialize_doc(g.current_company) if g.current_company else None,
        "csrf_token": request.cookies.get(Config.CSRF_COOKIE_NAME, ""),
    })


@auth_bp.put("/profile")
@require_auth
def update_profile():
    data = request.get_json(silent=True) or {}
    updates = {"updated_at": utc_now()}
    if "name" in data and str(data["name"]).strip():
        updates["name"] = str(data["name"]).strip()
    if "phone" in data:
        updates["phone"] = str(data["phone"]).strip()
    if "address" in data:
        updates["address"] = str(data["address"]).strip()
    db = get_db()
    db.users.update_one({"_id": g.current_user["_id"]}, {"$set": updates})
    updated = db.users.find_one({"_id": g.current_user["_id"]})
    log_activity("profile_updated", "user", g.current_user_id, "Updated own profile")
    return jsonify({"user": serialize_doc(updated), "message": "Profile updated."})


@auth_bp.post("/change-password")
@require_auth
def change_password():
    data = request.get_json(silent=True) or {}
    current_pw = str(data.get("current_password", ""))
    new_pw = str(data.get("new_password", ""))
    if not verify_password(g.current_user.get("password_hash", ""), current_pw):
        return jsonify({"error": "Current password is incorrect."}), 400
    if len(new_pw) < 8:
        return jsonify({"error": "New password must be at least 8 characters long."}), 400

    db = get_db()
    db.users.update_one(
        {"_id": g.current_user["_id"]},
        {
            "$set": {
                "password_hash": hash_password(new_pw),
                "password_change_required_in_prod": False,
                "updated_at": utc_now(),
            },
            "$inc": {"token_version": 1},
        },
    )
    updated_user = db.users.find_one({"_id": g.current_user["_id"]})
    log_activity("password_changed", "user", g.current_user_id, "Changed account password")
    token, csrf_token = create_access_token(updated_user)
    resp = make_response(jsonify({"message": "Password changed. Other sessions invalidated.", "csrf_token": csrf_token}))
    return set_auth_cookies(resp, token, csrf_token)


@auth_bp.post("/request-password-reset")
def request_password_reset():
    ip = request.remote_addr or "unknown"
    allowed, retry_after = check_rate_limit(f"reset:{ip}", max_requests=10, window_seconds=60)
    if not allowed:
        return jsonify({"error": f"Too many reset requests. Please retry in {retry_after} seconds."}), 429

    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    if not validate_email(email):
        return jsonify({"error": "Enter a valid email address."}), 400

    db = get_db()
    user = db.users.find_one({"email": email})
    resp = {"message": "If an account exists for that email, a single-use reset token (valid 30 minutes) has been processed."}
    if user:
        reset_token = generate_reset_token()
        expires_at = utc_now() + timedelta(minutes=30)
        db.users.update_one(
            {"_id": user["_id"]},
            {
                "$set": {
                    "reset_token_hash": hash_password(reset_token),
                    "reset_requested_at": utc_now(),
                    "reset_expires_at": expires_at,
                }
            },
        )
        email_sent = send_reset_email(email, reset_token)
        log_activity("password_reset_requested", "user", str(user["_id"]), f"Reset requested for {email}", user.get("company_id"), user)
        if not Config.IS_PRODUCTION and not email_sent:
            resp["dev_reset_token"] = reset_token
            resp["expires_at"] = expires_at.isoformat()
            resp["delivery_mode"] = "dev_inline"
        elif email_sent:
            resp["delivery_mode"] = "smtp_email"
    return jsonify(resp)


@auth_bp.post("/reset-password")
def reset_password():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    token = str(data.get("token", "")).strip()
    new_password = str(data.get("new_password", ""))
    if not email or not token or len(new_password) < 8:
        return jsonify({"error": "Email, valid token, and password (min 8 chars) are required."}), 400

    db = get_db()
    user = db.users.find_one({"email": email})
    if not user or not user.get("reset_token_hash"):
        return jsonify({"error": "Invalid or expired reset token."}), 400

    expires = user.get("reset_expires_at")
    if expires:
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires < utc_now():
            db.users.update_one({"_id": user["_id"]}, {"$unset": {"reset_token_hash": "", "reset_requested_at": "", "reset_expires_at": ""}})
            return jsonify({"error": "Reset token has expired. Please request a new one."}), 400

    if not verify_password(user["reset_token_hash"], token):
        return jsonify({"error": "Invalid or expired reset token."}), 400

    res = db.users.update_one(
        {"_id": user["_id"], "reset_token_hash": user["reset_token_hash"]},
        {
            "$set": {
                "password_hash": hash_password(new_password),
                "password_change_required_in_prod": False,
                "updated_at": utc_now(),
            },
            "$unset": {"reset_token_hash": "", "reset_requested_at": "", "reset_expires_at": ""},
            "$inc": {"token_version": 1},
        },
    )
    if res.modified_count == 0:
        return jsonify({"error": "Reset token has already been used."}), 409

    log_activity("password_reset", "user", str(user["_id"]), "Password reset completed", user.get("company_id"), user)
    return jsonify({"message": "Password updated successfully. You may now sign in."})


@auth_bp.get("/login-history")
@require_auth
def login_history():
    db = get_db()
    q: dict = {"action": {"$in": ["login", "login_failed", "password_changed", "password_reset"]}}
    if g.current_role == "admin":
        if g.current_company_id:
            q["company_id"] = g.current_company_id
    else:
        q["user_id"] = g.current_user_id
    logs = list(db.activity_logs.find(q).sort("created_at", -1).limit(50))
    return jsonify({"logs": serialize_doc(logs)})
