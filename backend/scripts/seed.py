"""
Clean bootstrap helper (delegates to init_admin — NO demo data is seeded).
Usage: python backend/scripts/seed.py
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.extensions import init_db
from app.services.seed_service import ensure_single_admin, get_clean_counts


def main():
    init_db()
    res = ensure_single_admin()
    print("=== RouteMind Clean Bootstrap (No Demo Data) ===")
    print("  admin:", res)
    print("  counts:", get_clean_counts())


if __name__ == "__main__":
    main()
