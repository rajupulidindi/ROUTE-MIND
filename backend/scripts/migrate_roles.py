"""
Safe Legacy 4-Role -> 3-Role Migration Script.
Migrates: super_admin -> single central admin, preserves warehouse_manager & driver.
NEVER automatically promotes legacy company_admin accounts; flags ambiguous mappings!

Usage:
  python backend/scripts/migrate_roles.py --dry-run --admin-email admin@routemind.local
  python backend/scripts/migrate_roles.py --backup backup_roles.json --admin-email admin@routemind.local --apply
  python backend/scripts/migrate_roles.py --rollback backup_roles.json
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from bson import ObjectId
from app.config import SINGLE_ADMIN_KEY
from app.extensions import init_db, reserve_single_admin_slot, release_single_admin_slot


def _json_default(obj):
    if isinstance(obj, ObjectId):
        return {"$oid": str(obj)}
    if isinstance(obj, datetime):
        return {"$dt": obj.isoformat()}
    return str(obj)


def _restore_types(doc):
    if isinstance(doc, dict):
        if "$oid" in doc and len(doc) == 1:
            return ObjectId(doc["$oid"])
        if "$dt" in doc and len(doc) == 1:
            return datetime.fromisoformat(doc["$dt"])
        return {k: _restore_types(v) for k, v in doc.items()}
    if isinstance(doc, list):
        return [_restore_types(x) for x in doc]
    return doc


def run_migration(db, admin_email: str | None = None, apply: bool = False, backup_path: str | None = None) -> dict:
    users = list(db.users.find({}))
    report = {
        "total_users": len(users),
        "mode": "apply" if apply else "dry_run",
        "designated_admin": None,
        "already_valid": [],
        "migrated_super_admin": [],
        "unresolved_company_admins": [],
        "unknown_roles": [],
        "status": "ok",
    }

    super_admins = [u for u in users if u.get("role") in ("super_admin", "admin")]
    legacy_company_admins = [u for u in users if u.get("role") == "company_admin"]

    # Determine explicit designated single Admin
    chosen_admin = None
    if admin_email:
        match = [u for u in users if u.get("email", "").lower() == admin_email.lower()]
        if not match:
            report["status"] = "ambiguous_aborted"
            report["error"] = f"Designated --admin-email '{admin_email}' not found in users collection."
            return report
        chosen_admin = match[0]
    elif len(super_admins) == 1:
        chosen_admin = super_admins[0]
    elif len(super_admins) > 1:
        report["status"] = "ambiguous_aborted"
        report["error"] = f"Multiple admin/super_admin candidates found ({[u.get('email') for u in super_admins]}). Pass explicit --admin-email."
        return report
    else:
        report["status"] = "ambiguous_aborted"
        report["error"] = "No super_admin/admin account found. Pass explicit --admin-email or initialize via setup-admin."
        return report

    report["designated_admin"] = chosen_admin.get("email")

    # Never auto-promote company_admin! Record for explicit manual review.
    for u in legacy_company_admins:
        if u["_id"] == chosen_admin["_id"]:
            continue
        report["unresolved_company_admins"].append({
            "email": u.get("email"),
            "company_id": u.get("company_id"),
            "recommended_action": "Review manually: disable obsolete company_admin or re-assign as warehouse_manager.",
        })

    for u in users:
        role = u.get("role")
        if u["_id"] == chosen_admin["_id"]:
            report["migrated_super_admin"].append(u.get("email"))
        elif role in ("warehouse_manager", "driver"):
            report["already_valid"].append(u.get("email"))
        elif role == "company_admin":
            pass  # tracked above
        else:
            report["unknown_roles"].append({"email": u.get("email"), "role": role})

    if report["unresolved_company_admins"] and apply:
        # Leave live data safely flagged: disable obsolete company_admin privileges via token_version bump
        # while NEVER deleting records or promoting automatically!
        pass

    if not apply:
        return report

    # Backup before applying
    if backup_path:
        with open(backup_path, "w", encoding="utf-8") as f:
            json.dump({"users": users, "singleton_locks": list(db.singleton_locks.find({}))}, f, default=_json_default, indent=2)
        report["backup_file"] = backup_path

    # Reserve singleton slot
    existing_lock = db.singleton_locks.find_one({"_id": SINGLE_ADMIN_KEY})
    if not existing_lock:
        if not reserve_single_admin_slot(db, chosen_admin["email"]):
            report["status"] = "conflict_aborted"
            return report

    # Promote ONLY the single designated Admin and bump token_version on all affected accounts
    now = datetime.now(timezone.utc)
    db.users.update_one(
        {"_id": chosen_admin["_id"]},
        {
            "$set": {
                "role": "admin",
                "company_id": None,
                "singleton_admin_key": SINGLE_ADMIN_KEY,
                "is_active": True,
                "updated_at": now,
            },
            "$inc": {"token_version": 1},
        },
    )

    # Demote/deactivate obsolete extra super_admins or company_admins (NEVER delete accounts!)
    for u in users:
        if u["_id"] == chosen_admin["_id"]:
            continue
        if u.get("role") in ("super_admin", "admin", "company_admin"):
            db.users.update_one(
                {"_id": u["_id"]},
                {
                    "$set": {
                        "legacy_role_backup": u.get("role"),
                        "role": "legacy_disabled",
                        "is_active": False,
                        "singleton_admin_key": None,
                        "updated_at": now,
                    },
                    "$unset": {"singleton_admin_key": ""},
                    "$inc": {"token_version": 1},
                },
            )

    report["status"] = "migrated"
    return report


def rollback_migration(db, backup_path: str) -> dict:
    with open(backup_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    restored_users = [_restore_types(u) for u in data.get("users", [])]
    restored_locks = [_restore_types(l) for l in data.get("singleton_locks", [])]
    db.users.delete_many({})
    if restored_users:
        db.users.insert_many(restored_users)
    db.singleton_locks.delete_many({})
    if restored_locks:
        db.singleton_locks.insert_many(restored_locks)
    else:
        release_single_admin_slot(db)
    return {"status": "rolled_back", "restored_users": len(restored_users)}


def main():
    parser = argparse.ArgumentParser(description="RouteMind 4-role -> 3-role safe migration")
    parser.add_argument("--dry-run", action="store_true", help="Report changes without modifying DB")
    parser.add_argument("--apply", action="store_true", help="Apply migration to DB")
    parser.add_argument("--backup", type=str, default=None, help="Backup JSON path before --apply")
    parser.add_argument("--rollback", type=str, default=None, help="Rollback users from backup JSON")
    parser.add_argument("--admin-email", type=str, default=None, help="Explicit designated central Admin email")
    args = parser.parse_args()

    db = init_db()
    if args.rollback:
        print(json.dumps(rollback_migration(db, args.rollback), indent=2))
        return
    result = run_migration(db, admin_email=args.admin_email, apply=args.apply, backup_path=args.backup)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
