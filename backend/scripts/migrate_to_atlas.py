"""
RouteMind Safe MongoDB Atlas Migration Utility (Phase 2).

Reads a verified backup directory produced by export_live_backup.py
(live_export.json + files_manifest.json + files/) and migrates all records
and GridFS uploaded files into MongoDB Atlas WITHOUT overwriting conflicts,
dropping collections, seeding demo data, generating random fallback passwords,
or printing/logging any credentials, plaintext passwords, hashes, or URIs.

Usage (dry run — default, zero writes):
  backend\\.venv\\Scripts\\python.exe backend/scripts/migrate_to_atlas.py --backup-dir "C:\\Users\\rajup\\RouteMindBackups\\live_backup_YYYYMMDD_HHMMSS"

Usage (apply — privately prompts for any missing non-Admin account passwords via getpass):
  backend\\.venv\\Scripts\\python.exe backend/scripts/migrate_to_atlas.py --backup-dir "C:\\Users\\rajup\\RouteMindBackups\\live_backup_YYYYMMDD_HHMMSS" --apply
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import gridfs
import requests
from bson import ObjectId
from dotenv import dotenv_values
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.authentication.security import hash_password, verify_password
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


def verify_login_against_live_server(live_base_url: str, email: str, password: str) -> str:
    """
    Verify entered credentials against the running server's normal /api/auth/login endpoint.
    Returns: 'ok' | 'invalid' | 'unavailable'
    Never logs or prints the password or response tokens.
    """
    if not live_base_url:
        return "unavailable"
    base = live_base_url.rstrip("/")
    sess = requests.Session()
    try:
        r = sess.post(f"{base}/api/auth/login", json={"email": email, "password": password}, timeout=6)
        if r.status_code == 200:
            try:
                sess.post(f"{base}/api/auth/logout", timeout=4)
            except Exception:
                pass
            return "ok"
        if r.status_code in (401, 403):
            return "invalid"
        return "unavailable"
    except requests.RequestException:
        return "unavailable"


def _prompt_verified_hash(email: str, role_label: str, live_base_url: str, skip_live_check: bool) -> str:
    """
    Privately request and confirm an account password via getpass.getpass(),
    verify against the running server login where reachable, generate a compatible
    hash via hash_password(), and verify it via verify_password().
    Never stores, prints, or returns the plaintext password.
    """
    print(f"\nPassword required for {role_label} account: {email}")
    for attempt in range(1, 4):
        pw1 = getpass.getpass(f"  Enter existing password for {email} (input hidden): ")
        if not pw1:
            print("  ERROR: Password cannot be empty.")
            continue
        pw2 = getpass.getpass(f"  Confirm password for {email} (input hidden): ")
        if pw1 != pw2:
            print(f"  ERROR: Passwords did not match (attempt {attempt}/3).")
            continue

        if not skip_live_check and live_base_url:
            check = verify_login_against_live_server(live_base_url, email, pw1)
            if check == "invalid":
                print(f"  ERROR: Entered password was rejected by the running server login (attempt {attempt}/3).")
                continue
            if check == "ok":
                print("  Verified against running server login.")
            else:
                print("  NOTE: Running server login check unavailable; proceeding with local hash verification.")

        pw_hash = hash_password(pw1)
        if not verify_password(pw_hash, pw1):
            raise RuntimeError(f"Generated password hash failed verify_password() check for {email}.")
        del pw1, pw2
        print("  Password hash generated and verified.")
        return pw_hash

    raise RuntimeError(f"Failed to obtain a valid confirmed password for {email} after 3 attempts.")


def collect_documents(export: dict, env_vals: dict) -> tuple[dict[str, list[dict]], list[tuple[str, str]]]:
    """
    Collect all documents from every live exported collection (deduplicating merged logs/events).
    Does NOT generate random fallback passwords; returns list of (email, role_label) missing hashes.
    """
    colls: dict[str, list[dict]] = {}
    seen_ids: dict[str, set[str]] = {}
    missing_pw_accounts: dict[str, str] = {}

    def add(name: str, doc: dict):
        bucket = seen_ids.setdefault(name, set())
        key = str(doc.get("_id")) if doc.get("_id") is not None else ""
        if key and key in bucket:
            return
        if key:
            bucket.add(key)
        colls.setdefault(name, []).append(doc)

    # Companies
    for c in export.get("companies") or []:
        add("companies", to_mongo_doc(c))

    # Registration requests
    for r in export.get("registration_requests") or []:
        doc = to_mongo_doc(r)
        email = str(doc.get("email") or "").strip().lower()
        role_label = str(doc.get("applicant_role") or "applicant").replace("_", " ").title()
        if email and not doc.get("password_hash"):
            missing_pw_accounts.setdefault(email, role_label)
        add("registration_requests", doc)

    # Activity / audit / login history logs (merged & deduplicated by _id)
    for a in export.get("audit_logs") or []:
        if isinstance(a, dict):
            add("activity_logs", to_mongo_doc(a))
    login_hist = export.get("login_history") or {}
    if isinstance(login_hist, dict):
        for ldoc in login_hist.get("logs") or []:
            if isinstance(ldoc, dict):
                add("activity_logs", to_mongo_doc(ldoc))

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
            pw_hash = hash_password(admin_pw)
            if not verify_password(pw_hash, admin_pw):
                raise RuntimeError("Admin password hash verification failed.")
            admin_doc["password_hash"] = pw_hash
        elif not admin_doc.get("password_hash"):
            missing_pw_accounts.setdefault(admin_email, "Central Admin")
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
        # Company-scoped activity logs (omitted in earlier version)
        comp_logs = cd.get("activity_logs") or {}
        if isinstance(comp_logs, dict):
            for ldoc in comp_logs.get("logs") or []:
                if isinstance(ldoc, dict):
                    doc = to_mongo_doc(ldoc)
                    doc.setdefault("company_id", cid)
                    add("activity_logs", doc)

        # Users (never invent random fallback passwords!)
        for u in (cd.get("users") or {}).get("users") or []:
            udoc = to_mongo_doc(u)
            udoc.setdefault("company_id", cid)
            email = str(udoc.get("email") or "").strip().lower()
            role_label = str(udoc.get("role") or "user").replace("_", " ").title()
            if email and not udoc.get("password_hash"):
                missing_pw_accounts[email] = role_label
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

        # Full trip_details (preserves delivery_events, vehicle_returns if present, etc.)
        trip_details = cd.get("trip_details") or []
        trip_list = trip_details if trip_details else ((cd.get("trips") or {}).get("trips") or [])
        for t in trip_list:
            tdoc = to_mongo_doc(t)
            events = tdoc.pop("events", []) or []
            vret = tdoc.pop("vehicle_return", None)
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
                    evdoc.setdefault("company_id", cid)
                    evdoc.setdefault("trip_id", str(tdoc.get("_id") or ""))
                    add("delivery_events", evdoc)
            if isinstance(vret, dict):
                vrdoc = to_mongo_doc(vret)
                vrdoc.setdefault("company_id", cid)
                vrdoc.setdefault("trip_id", str(tdoc.get("_id") or ""))
                add("vehicle_returns", vrdoc)

        # Live GPS tracking snapshots (omitted in earlier version)
        t_live = cd.get("tracking_live") or {}
        if isinstance(t_live, dict):
            for tv in t_live.get("vehicles") or []:
                last_loc = tv.get("last_location") if isinstance(tv, dict) else None
                if isinstance(last_loc, dict) and last_loc.get("lat") is not None and last_loc.get("lng") is not None:
                    trdoc = to_mongo_doc(last_loc)
                    trdoc.setdefault("company_id", cid)
                    add("tracking", trdoc)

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

    # Clear missing flag for any email that already carries a valid hash
    for coll_name in ("users", "registration_requests"):
        for d in colls.get(coll_name) or []:
            em = str(d.get("email") or "").strip().lower()
            if em and d.get("password_hash"):
                missing_pw_accounts.pop(em, None)

    return colls, sorted(missing_pw_accounts.items())


def resolve_missing_passwords(
    colls: dict[str, list[dict]],
    missing_accounts: list[tuple[str, str]],
    target_db,
    live_base_url: str,
    skip_live_check: bool,
    apply_mode: bool,
) -> dict[str, str]:
    """
    Preserve existing valid password hashes in source docs or target Atlas DB.
    During --apply, prompt privately via getpass.getpass() for any account still
    missing a hash; abort BEFORE writing anything if any required hash is missing.
    """
    resolved_hashes: dict[str, str] = {}
    still_missing: list[tuple[str, str]] = []

    for email, role_label in missing_accounts:
        existing_hash = None
        for cname in ("users", "registration_requests"):
            found = target_db[cname].find_one({"email": email}, {"password_hash": 1}) if target_db is not None else None
            if found and found.get("password_hash"):
                existing_hash = found["password_hash"]
                break
        if existing_hash:
            resolved_hashes[email] = existing_hash
        else:
            still_missing.append((email, role_label))

    if apply_mode and still_missing:
        print("\nAccounts requiring existing password confirmation before migration:")
        for email, role_label in still_missing:
            print(f"  - {role_label}: {email}")
        for email, role_label in still_missing:
            resolved_hashes[email] = _prompt_verified_hash(email, role_label, live_base_url, skip_live_check)

    # Apply resolved hashes to matching users & registration_requests docs (never overwriting valid existing hashes)
    for cname in ("users", "registration_requests"):
        for doc in colls.get(cname) or []:
            em = str(doc.get("email") or "").strip().lower()
            if not doc.get("password_hash") and em in resolved_hashes:
                doc["password_hash"] = resolved_hashes[em]

    # Strict gate in --apply mode: STOP before writing anything if any account lacks password_hash
    if apply_mode:
        unresolved = []
        for cname in ("users", "registration_requests"):
            for doc in colls.get(cname) or []:
                if not doc.get("password_hash"):
                    unresolved.append(f"{cname}:{doc.get('email')}")
        if unresolved:
            raise RuntimeError(f"Missing required password_hash (no random fallback allowed): {unresolved}")

    return resolved_hashes


def main():
    ap = argparse.ArgumentParser(description="Safe RouteMind Atlas migration utility")
    ap.add_argument("--backup-dir", required=True, help="Path to verified live_backup_<timestamp> directory")
    ap.add_argument("--env-file", default=str(ROOT / "backend" / ".env"), help="Backend .env path (read privately)")
    ap.add_argument("--atlas-env-file", default="", help="Optional private env file holding ATLAS_MONGODB_URI")
    ap.add_argument("--db-name", default="routemind", help="Target Atlas database name")
    ap.add_argument("--live-url", default="http://127.0.0.1:5000", help="Running backend URL for login password verification")
    ap.add_argument("--skip-live-check", action="store_true", help="Skip live server login verification")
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

    colls, missing_accounts = collect_documents(export, env_vals)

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

    # Resolve & verify missing password hashes BEFORE any write occurs!
    try:
        resolve_missing_passwords(
            colls=colls,
            missing_accounts=missing_accounts,
            target_db=db,
            live_base_url=args.live_url,
            skip_live_check=args.skip_live_check,
            apply_mode=args.apply,
        )
    except RuntimeError as exc:
        print(f"ABORTED (zero records written): {exc}")
        sys.exit(6)

    if not args.apply and missing_accounts:
        print("\nAccounts with password_hash unavailable in backup (will prompt securely via getpass on --apply):")
        for email, role_label in missing_accounts:
            print(f"  - {role_label}: {email}")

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
