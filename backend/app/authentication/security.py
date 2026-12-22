import secrets
from datetime import datetime, timedelta, timezone
import jwt
from werkzeug.security import generate_password_hash, check_password_hash
from app.config import Config


def hash_password(password: str) -> str:
    return generate_password_hash(password, method="pbkdf2:sha256", salt_length=16)


def verify_password(password_hash: str, password: str) -> bool:
    if not password_hash or not password:
        return False
    return check_password_hash(password_hash, password)


def create_access_token(user_doc: dict) -> tuple[str, str]:
    """Create signed JWT token with token_version for immediate revocation and matching CSRF token."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=Config.TOKEN_EXPIRY_HOURS)
    csrf_token = secrets.token_urlsafe(24)
    payload = {
        "sub": str(user_doc["_id"]),
        "email": user_doc["email"],
        "role": user_doc["role"],
        "company_id": user_doc.get("company_id"),
        "name": user_doc.get("name", ""),
        "assigned_warehouses": user_doc.get("assigned_warehouses", []),
        "driver_id": user_doc.get("driver_id"),
        "token_version": int(user_doc.get("token_version", 1) or 1),
        "csrf": csrf_token,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, Config.JWT_SECRET_KEY, algorithm="HS256")
    return token, csrf_token


def decode_access_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, Config.JWT_SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


def generate_reset_token() -> str:
    return secrets.token_urlsafe(32)


def set_auth_cookies(response, token: str, csrf_token: str):
    max_age = Config.TOKEN_EXPIRY_HOURS * 3600
    response.set_cookie(
        Config.SESSION_COOKIE_NAME,
        token,
        httponly=True,
        secure=Config.SESSION_COOKIE_SECURE,
        samesite=Config.SESSION_COOKIE_SAMESITE,
        max_age=max_age,
        path="/",
    )
    response.set_cookie(
        Config.CSRF_COOKIE_NAME,
        csrf_token,
        httponly=False,
        secure=Config.SESSION_COOKIE_SECURE,
        samesite=Config.SESSION_COOKIE_SAMESITE,
        max_age=max_age,
        path="/",
    )
    return response


def clear_auth_cookies(response):
    response.delete_cookie(Config.SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(Config.CSRF_COOKIE_NAME, path="/")
    return response
