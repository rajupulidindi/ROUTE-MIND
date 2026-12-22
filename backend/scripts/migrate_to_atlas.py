"""
RouteMind Safe MongoDB Atlas Migration Utility (Phase 2).

Reads a verified backup directory produced by export_live_backup.py
(live_export.json + files_manifest.json + files/) and migrates all records
and GridFS uploaded files into MongoDB Atlas WITHOUT overwriting conflicts,
dropping collections, seeding demo data, or printing any credentials/URIs.

Usage (dry run — default, zero writes):
  $env:ATLAS_MONGODB_URI="mongodb+srv://..."
  backend\\.venv\\Scripts\\python.exe backend/scripts/migrate_to_atlas.py --backup-dir "C:\\Users\\rajup\\RouteMindBackups\\live_backup_YYYYMMDD_HHMMSS"

Usage (apply after reviewing dry-run output):
  backend\\.venv\\Scripts\\python.exe backend/scripts/migrate_to_atlas.py --backup-dir "C:\\Users\\rajup\\RouteMindBackups\\live_backup_YYYYMMDD_HHMMSS" --apply
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import gridfs
from bson import ObjectId
from dotenv import dotenv_values
from pymongo import MongoClient, ASCENDING, DESCENDING, GEOSPHERE
from pymongo.errors import PyMongoError, DuplicateKeyError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.authentication.security import hash_password
from app.config import SINGLE_ADMIN_KEY

DATE_KEYS = {
    "created_at", "updated_at", "reviewed_at", "dispatched_at", "started_at",
    "completed_at", "verified_at", "approved_at", "resolved_at", "timestamp",
    "last_login_at", "goods_verified_at", "delivered_at", "failed_at",
    "route_ended_at", "deliveries_completed_at", "vehicle_submitted_at",
    "wm_received_at", "otp_verified_at", "recorded_at", "confirmed_at",
}


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def parse_dates(obj: Any) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in DATE_KEYS and isinstance(v, str) and "T" in v:
                try:
                    dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
                    out[k] = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
                    continue
                except Exception:
                    pass
            out[k] = parse_dates(v)
        return out
    if isinstance(obj, list):
        return [parse_dates(x) for x in obj]
    return obj


def to_oid(val: Any) -> ObjectId | None:
    if isinstance(val, ObjectId):
        return val
    if isinstance(val, str) and ObjectId.is_valid(val) and len(val) == 24:
        return ObjectId(val)
    return None


def to_mongo_doc(raw: dict) -> dict:
    d = parse_dates(dict(raw))
    rid = d.pop("id", None)
    oid = to_oid(rid)
    if oid:
        d["_id"] = oid
    return d


def valid_geo_point(doc: dict) -> bool:
    loc = doc.get("location")
    if loc is None:
        return True
    if not isinstance(loc, dict) or loc.get("type") != "Point":
        return False
    coords = loc.get("coordinates")
    if not isinstance(coords, list) or len(coords) != 2:
        return False
    try:
        lng, lat = float(coords[0]), float(coords[1])
        return -180.0 <= lng <= 180.0 and -90.0 <= lat <= 90.0
    except Exception:
        return False


def ensure_geo_field(doc: dict):
    if "location" in doc and valid_geo_point(doc):
        return
    try:
        if doc.get("lat") is not None and doc.get("lng") is not None:
            lat, lng = float(doc["lat"]), float(doc["lng"])
            if -90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0:
                doc["location"] = {"type": "Point", "coordinates": [lng, lat]}
    except Exception:
        pass


def collect_documents(export: dict, env_vals: dict) -> dict[str, list[dict]]:
    colls: dict[str, list[dict]] = {}

    def add(name: str, doc: dict):
        colls.setdefault(name, []).append(doc)

    # Companies
    for c in export.get("companies") or []:
        add("companies", to_mongo_doc(c))

    # Registration requests
    for r in export.get("registration_requests") or []:
        doc = to_mongo_doc(r)
        if not doc.get("password_hash"):
            doc["password_hash"] = hash_password(secrets.token_urlsafe(32))
            doc["_password_reset_required"] = True
        add("registration_requests", doc)

    # Audit logs
    for a in export.get("audit_logs") or []:
        add("activity_logs", to_mongo_doc(a))

    # Admin user from private backend/.env (NEVER printed!)
    admin_email = (env_vals.get("ADMIN_EMAIL") or "").strip().lower()
    admin_pw = env_vals.get("ADMIN_INITIAL_PASSWORD") or env_vals.get("ADMIN_PASSWORD") or ""
    admin_me = (export.get("admin_me") or {}).get("user") or {}
    if admin_email:
        admin_doc = to_mongo_doc(admin_me) if admin_me else {}
        admin_doc.update({
            "email": admin_email,
            "role": "admin",
            "company_id": None,
            "singleton_admin_key": SINGLE_ADMIN_KEY,
            "is_active": True,
            "status": "active",
            "name": admin_doc.get("name") or "Central Admin",
        })
        if admin_pw:
            admin_doc["password_hash"] = hash_password(admin_pw)
        add("users", admin_doc)
        add("singleton_locks", {"_id": SINGLE_ADMIN_KEY, "email": admin_email, "role": "admin"})

    # Platform settings
    settings = (export.get("settings") or {}).get("settings") or export.get("settings")
    if isinstance(settings, dict) and "_error_status" not in settings:
        sdoc = to_mongo_doc(settings)
        sdoc.setdefault("_id", "platform_settings")
        add("platform_settings", sdoc)

    # Per-company records
    seen_cats: set[str] = set()
    for cid, cd in (export.get("by_company") or {}).items():
        if isinstance(cd.get("company_admin_detail"), dict) and "_error_status" not in cd["company_admin_detail"]:
            pass  # already in companies list

        for u in (cd.get("users") or {}).get("users") or []:
            udoc = to_mongo_doc(u)
            udoc.setdefault("company_id", cid)
            if not udoc.get("password_hash"):
                # API exports never expose password hashes; lock with random secret so reset is required
                udoc["password_hash"] = hash_password(secrets.token_urlsafe(32))
                udoc["_password_reset_required"] = True
            add("users", udoc)

        for w in (cd.get("warehouses") or {}).get("warehouses") or []:
            wdoc = to_mongo_doc(w)
            wdoc.setdefault("company_id", cid)
            ensure_geo_field(wdoc)
            add("warehouses", wdoc)

        for v in (cd.get("vehicles") or {}).get("vehicles") or []:
            vdoc = to_mongo_doc(v)
            vdoc.setdefault("company_id", cid)
            add("vehicles", vdoc)

        for d in (cd.get("drivers") or {}).get("drivers") or []:
            ddoc = to_mongo_doc(d)
            ddoc.setdefault("company_id", cid)
            add("drivers", ddoc)

        for cat in (cd.get("order_categories") or {}).get("categories") or []:
            cname = str(cat.get("name") or "").strip()
            if cname and cname.lower() not in seen_cats:
                seen_cats.add(cname.lower())
                add("order_categories", to_mongo_doc(cat))

        for o in (cd.get("orders") or {}).get("orders") or []:
            odoc = to_mongo_doc(o)
            odoc.setdefault("company_id", cid)
            ensure_geo_field(odoc)
            add("orders", odoc)

        # Prefer full trip_details (preserves events, checklist, etc.)
        trip_details = cd.get("trip_details") or []
        trip_list = trip_details if trip_details else ((cd.get("trips") or {}).get("trips") or [])
        seen_events: set[str] = set()
        for t in trip_list:
            tdoc = to_mongo_doc(t)
            events = tdoc.pop("events", []) or []
            tdoc.pop("orders", None)
            tdoc.pop("warehouse", None)
            tdoc.pop("vehicle", None)
            tdoc.pop("driver", None)
            tdoc.pop("route", None)
            tdoc.pop("breakdowns", None)
            tdoc.setdefault("company_id", cid)
            add("trips", tdoc)
            for ev in events:
                if isinstance(ev, dict):
                    evdoc = to_mongo_doc(ev)
                    eid = str(evdoc.get("_id") or f"{tdoc.get('_id')}:{evdoc.get('event_type')}:{evdoc.get('created_at')}")
                    if eid not in seen_events:
                        seen_events.add(eid)
                        evdoc.setdefault("company_id", cid)
                        evdoc.setdefault("trip_id", str(tdoc.get("_id") or ""))
                        add("delivery_events", evdoc)

        for rt in (cd.get("routes") or {}).get("routes") or []:
            rdoc = to_mongo_doc(rt)
            rdoc.setdefault("company_id", cid)
            add("routes", rdoc)

        for key, coll in [
            ("optimization_runs", "optimization_runs"),
            ("vehicle_inspections", "vehicle_inspections"),
            ("breakdowns", "breakdowns"),
            ("cargo_handovers", "cargo_handovers"),
            ("driver_rest_requests", "driver_rest_requests"),
            ("invoices", "invoices"),
            ("trip_statements", "trip_statements"),
            ("provider_quotations", "provider_quotations"),
            ("notifications", "notifications"),
            ("simulations", "simulations"),
        ]:
            body = cd.get(key) or {}
            items = []
            if isinstance(body, dict):
                for list_key in (key, "runs", "inspections", "handovers", "rest_requests", "statements", "quotations", "logs"):
                    if isinstance(body.get(list_key), list):
                        items = body[list_key]
                        break
            for item in items:
                idoc = to_mongo_doc(item)
                idoc.setdefault("company_id", cid)
                add(coll, idoc)

    return colls


def main():
    ap = argparse.ArgumentParser(description="Safe RouteMind Atlas migration utility")
    ap.add_argument("--backup-dir", required=True, help="Path to verified live_backup_<timestamp> directory")
    ap.add_argument("--env-file", default=str(ROOT / "backend" / ".env"), help="Backend .env path (read privately)")
    ap.add_argument("--atlas-env-file", default="", help="Optional private env file holding ATLAS_MONGODB_URI")
    ap.add_argument("--db-name", default="routemind", help="Target Atlas database name")
    ap.add_argument("--apply", action="store_true", help="Execute migration (default is dry run)")
    args = ap.parse_args()

    bdir = Path(args.backup_dir)
    export_path = bdir / "live_export.json"
    manifest_path = bdir / "files_manifest.json"
    files_dir = bdir / "files"

    if not export_path.exists() or not manifest_path.exists():
        print("ERROR: Backup directory missing live_export.json or files_manifest.json")
        sys.exit(2)

    export = json.loads(export_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    env_vals = dotenv_values(Path(args.env_file)) if Path(args.env_file).exists() else {}
    atlas_vals = dotenv_values(Path(args.atlas_env_file)) if args.atlas_env_file and Path(args.atlas_env_file).exists() else {}

    atlas_uri = (
        os.environ.get("ATLAS_MONGODB_URI")
        or atlas_vals.get("ATLAS_MONGODB_URI")
        or env_vals.get("ATLAS_MONGODB_URI")
        or ""
    ).strip()

    if not atlas_uri:
        print("BLOCKED: ATLAS_MONGODB_URI is not set.")
        print("Set it privately in PowerShell before running:")
        print('  $env:ATLAS_MONGODB_URI="<your mongodb+srv Atlas connection string>"')
        print("Or place ATLAS_MONGODB_URI=... inside a private file outside git (e.g. C:\\Users\\rajup\\RouteMindBackups\\atlas.env) and pass --atlas-env-file.")
        sys.exit(3)

    colls = collect_documents(export, env_vals)

    # Validate geo fields & file checksums BEFORE connecting/writing
    geo_errors = []
    for gcoll in ("warehouses", "orders"):
        for d in colls.get(gcoll, []):
            if not valid_geo_point(d):
                geo_errors.append(f"{gcoll}:{d.get('_id') or d.get('order_id')}")
    file_errors = []
    for fm in manifest:
        fp = files_dir / fm["filename"]
        if not fp.exists() or sha256_bytes(fp.read_bytes()) != fm["sha256"]:
            file_errors.append(fm["filename"])

    if geo_errors:
        print("ERROR: Invalid geospatial coordinates detected:", geo_errors)
        sys.exit(4)
    if file_errors:
        print("ERROR: File checksum mismatch or missing files:", file_errors)
        sys.exit(4)

    # Connect to Atlas (never print URI!)
    try:
        client = MongoClient(atlas_uri, serverSelectionTimeoutMS=8000, connectTimeoutMS=8000)
        client.admin.command("ping")
        db = client[args.db_name]
        fs = gridfs.GridFS(db, collection="uploaded_files")
        stats = db.command("dbStats")
    except PyMongoError as exc:
        print(f"BLOCKED: MongoDB Atlas connectivity/permission check failed: {type(exc).__name__}")
        sys.exit(5)

    print(f"Atlas connected OK (db='{args.db_name}', dataSize={stats.get('dataSize', 0)} bytes, mode={'APPLY' if args.apply else 'DRY-RUN'})")

    conflicts = []
    report_rows = []
    for cname in sorted(colls.keys()):
        docs = colls[cname]
        existing_count = db[cname].count_documents({})
        inserted = 0
        skipped_same = 0
        for doc in docs:
            oid = doc.get("_id")
            if oid is not None:
                found = db[cname].find_one({"_id": oid})
                if found:
                    skipped_same += 1
                    continue
            if args.apply:
                try:
                    db[cname].insert_one(doc)
                    inserted += 1
                except DuplicateKeyError:
                    conflicts.append(f"{cname}:duplicate_key:{doc.get('_id') or doc.get('email') or doc.get('order_id')}")
            else:
                inserted += 1
        atlas_count = db[cname].count_documents({}) if args.apply else existing_count
        status = "READY" if not args.apply else ("OK" if atlas_count >= len(docs) else "CHECK")
        report_rows.append((cname, len(docs), atlas_count, status))

    # GridFS files migration (preserving original ObjectId references!)
    fs_existing = db["uploaded_files.files"].count_documents({})
    fs_inserted = 0
    for fm in manifest:
        fid = to_oid(fm.get("file_id"))
        if fid and db["uploaded_files.files"].find_one({"_id": fid}):
            continue
        raw = (files_dir / fm["filename"]).read_bytes()
        if args.apply:
            kwargs = {
                "filename": fm.get("orig_filename") or fm["filename"],
                "content_type": fm.get("content_type") or "application/octet-stream",
                "metadata": {
                    "source": fm.get("source"),
                    "record_id": fm.get("record_id"),
                    "slot": fm.get("slot"),
                    "field": fm.get("field"),
                    "sha256": fm.get("sha256"),
                },
            }
            if fid:
                kwargs["_id"] = fid
            fs.put(raw, **kwargs)
        fs_inserted += 1

    fs_atlas = db["uploaded_files.files"].count_documents({}) if args.apply else fs_existing
    report_rows.append(("uploaded_files (GridFS)", len(manifest), fs_atlas, "READY" if not args.apply else ("OK" if fs_atlas >= len(manifest) else "CHECK")))

    if args.apply:
        from app.extensions import ensure_indexes
        ensure_indexes(db, is_mock=False)

    print("\nCollection | Source Count | Atlas Count | Verification")
    print("--- | --- | --- | ---")
    for cname, src_c, dst_c, st in report_rows:
        print(f"{cname} | {src_c} | {dst_c} | {st}")
    if conflicts:
        print("\nCONFLICTS (not overwritten):", conflicts)
    if not args.apply:
        print(f"\nDRY-RUN complete. Planned GridFS uploads: {fs_inserted}. Re-run with --apply to migrate.")


if __name__ == "__main__":
    main()
