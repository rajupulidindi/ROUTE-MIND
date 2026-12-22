"""
Idempotent Central Admin Initialization Script for RouteMind.
Reads ADMIN_EMAIL and ADMIN_INITIAL_PASSWORD from environment (backend/.env).
NEVER overwrites or resets an existing Admin account password!

Usage:
    python backend/scripts/init_admin.py
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.extensions import init_db
from app.services.seed_service import ensure_single_admin, get_clean_counts


def main():
    init_db()
    res = ensure_single_admin()
    print("=== RouteMind Central Admin Initialization ===")
    print(f"  status: {res.get('status')}")
    if res.get("email"):
        print(f"  email: {res.get('email')}")
    if res.get("message"):
        print(f"  note: {res.get('message')}")
    print("  counts:", get_clean_counts())


if __name__ == "__main__":
    main()
