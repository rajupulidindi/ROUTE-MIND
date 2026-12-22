import logging
import smtplib
import threading
import time
from collections import defaultdict, deque
from email.message import EmailMessage
import os

logger = logging.getLogger("routemind.security_utils")

_rate_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


def check_rate_limit(bucket_key: str, max_requests: int = 12, window_seconds: int = 60) -> tuple[bool, int]:
    """Simple in-memory sliding-window rate limiter suitable for single-node hackathon deployments."""
    now = time.monotonic()
    with _rate_lock:
        q = _rate_buckets[bucket_key]
        while q and (now - q[0]) > window_seconds:
            q.popleft()
        if len(q) >= max_requests:
            retry_after = max(1, int(window_seconds - (now - q[0])))
            return False, retry_after
        q.append(now)
        return True, 0


def reset_rate_limits_for_tests():
    with _rate_lock:
        _rate_buckets.clear()


def send_reset_email(to_email: str, reset_token: str) -> bool:
    """
    Send password reset token via SMTP when SMTP_HOST is configured.
    Returns True if email was delivered, False if SMTP is not configured.
    Never logs credentials or tokens.
    """
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    if not smtp_host:
        return False

    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASSWORD", "")
    smtp_from = os.getenv("SMTP_FROM", smtp_user or "noreply@routemind.local")
    use_tls = os.getenv("SMTP_USE_TLS", "true").lower() == "true"

    msg = EmailMessage()
    msg["Subject"] = "RouteMind Password Reset Token"
    msg["From"] = smtp_from
    msg["To"] = to_email
    msg.set_content(
        f"You requested a password reset for your RouteMind account.\n\n"
        f"Single-use reset token (valid for 30 minutes):\n{reset_token}\n\n"
        f"If you did not request this, you can safely ignore this email."
    )

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            if use_tls:
                server.starttls()
            if smtp_user and smtp_pass:
                server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        logger.info("Password reset email dispatched via SMTP.")
        return True
    except Exception as exc:
        logger.warning("SMTP password reset delivery failed: %s", type(exc).__name__)
        return False
