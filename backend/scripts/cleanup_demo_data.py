"""
Safe Demo Data Removal Script (Backup-First) for RouteMind.
Removes ONLY explicitly marked demo records (is_demo=True or legacy RM-DEMO / RM-COASTAL / RM-EASTERN)
and leaves the permanent Admin account, security audit logs, and any real non-demo data intact.

If real vs demo records cannot be safely distinguished, use a clean DATABASE_NAME instead.

Usage:
  python backend/scripts/cleanup_demo_data.py --dry-run
  python backend/scripts/cleanup_demo_data.py --apply --backup backend/backups/pre_clean.json
  python backend/scripts/cleanup_demo_data.py --rollback backend/backups/pre_clean.json
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from bson import ObjectId
from app.config import Config
from app.extensions import init_db, get_db
from app.services.seed_service import OPERATIONAL_COLLECTIONS, ensure_single_admin, get_clean_counts

LEGACY_DEMO_CODES = ("RM-DEMO", "RM-COASTAL", "RM-EASTERN")
BACKUP_COLLECTIONS = ("companies", "users") + OPERATIONAL_COLLECTIONS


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


def create_backup(db, backup_path: str) -> dict:
    parent = os.path.dirname(os.path.abspath(backup_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    payload = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "database_name": Config.DATABASE_NAME,
        "collections": {},
    }
    summary = {}
    for coll in BACKUP_COLLECTIONS:
        docs = list(db[coll].find({}))
        payload["collections"][coll] = docs
        summary[coll] = len(docs)
    with open(backup_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, default=_json_default, indent=2)
    return {"backup_path": backup_path, "counts": summary}


def rollback_backup(db, backup_path: str) -> dict:
    if Config.IS_PRODUCTION:
        raise RuntimeError("Refusing to run rollback in production.")
    with open(backup_path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)
    restored = {}
    for coll, docs in payload.get("collections", {}).items():
        if coll not in BACKUP_COLLECTIONS:
            continue
        db[coll].delete_many({})
        restored_docs = [_restore_types(d) for d in docs]
        if restored_docs:
            db[coll].insert_many(restored_docs)
        restored[coll] = len(restored_docs)
    return {"status": "rolled_back", "backup_path": backup_path, "restored": restored}


def purge_demo_records_keep_admin_and_real(db, apply: bool = False, backup_path: str | None = None) -> dict:
    if Config.IS_PRODUCTION:
        raise RuntimeError("Refusing to run demo purge in production.")

    demo_companies = list(db.companies.find({
        "$or": [{"is_demo": True}, {"company_code": {"$in": list(LEGACY_DEMO_CODES)}}]
    }))
    demo_cids = [str(c["_id"]) for c in demo_companies]

    real_companies = list(db.companies.find({
        "is_demo": {"$ne": True},
        "company_code": {"$nin": list(LEGACY_DEMO_CODES)},
    }))

    summary = {
        "mode": "apply" if apply else "dry_run",
        "demo_companies_found": len(demo_companies),
        "real_companies_preserved": len(real_companies),
        "admin_preserved": db.users.count_documents({"role": "admin"}),
        "audit_logs_preserved": db.activity_logs.count_documents({}),
        "removed": {},
    }

    for coll in OPERATIONAL_COLLECTIONS:
        if coll == "companies":
            continue
        q = {"$or": [{"company_id": {"$in": demo_cids}}, {"is_sample": True}]} if demo_cids else {"is_sample": True}
        summary["removed"][coll] = db[coll].count_documents(q)
    summary["removed"]["demo_users"] = db.users.count_documents({
        "company_id": {"$in": demo_cids}, "role": {"$ne": "admin"}
    }) if demo_cids else 0

    if not apply:
        summary["current_counts"] = get_clean_counts(db)
        return summary

    if backup_path:
        summary["backup"] = create_backup(db, backup_path)

    for coll in OPERATIONAL_COLLECTIONS:
        if coll == "companies":
            continue
        q = {"$or": [{"company_id": {"$in": demo_cids}}, {"is_sample": True}]} if demo_cids else {"is_sample": True}
        db[coll].delete_many(q)

    if demo_cids:
        db.users.delete_many({"company_id": {"$in": demo_cids}, "role": {"$ne": "admin"}})
        db.companies.delete_many({"_id": {"$in": [c["_id"] for c in demo_companies]}})

    ensure_single_admin()
    summary["after_counts"] = get_clean_counts(db)
    return summary


def main():
    parser = argparse.ArgumentParser(description="Safely purge all demo data while preserving Admin, audit logs, and real records.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=str, default="")
    parser.add_argument("--rollback", type=str, default="")
    args = parser.parse_args()

    init_db()
    db = get_db()
    if args.rollback:
        print(json.dumps(rollback_backup(db, args.rollback), indent=2))
        return
    if args.apply and not args.backup:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        args.backup = os.path.join(os.path.dirname(__file__), "..", "backups", f"pre_clean_{stamp}.json")
    print(json.dumps(purge_demo_records_keep_admin_and_real(db, apply=args.apply, backup_path=args.backup or None), indent=2, default=str))


if __name__ == "__main__":
    main()
