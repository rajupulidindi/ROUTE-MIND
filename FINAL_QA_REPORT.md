# RouteMind — Final QA & Acceptance Report (Clean Production-Ready Edition)

**Project:** Multi-Depot Capacitated Vehicle Routing Optimization (`PS-TRANS-03`)  
**Team:** Hawks  
**Date:** 22 Dec 2026  
**Local Runtime:** Windows 11 · Python 3.12 (`backend/.venv`) · Node 24 (`frontend`) · Flask serving freshly compiled `frontend/dist` at **`http://localhost:5000`** (`DEMO_MODE=false`, `OTP_TEST_MODE=false`, `USE_MOCK_DB=true` in-memory `mongomock`)

> **Honest Scope & External Blockers:**
> - Implements **PS-TRANS-03 (Multi-Depot Capacitated Vehicle Routing Optimization)** using Google OR-Tools and OSRM (with clearly labelled Haversine fallback).
> - **Clean initial database:** Starts strictly with **`Admin: 1`** and **`0`** across every operational collection (`warehouse_managers`, `drivers`, `companies`, `warehouses`, `vehicles`, `orders`, `trips`, `routes`, `invoices`, `registration_requests`, `optimization_runs`, `breakdowns`, `vehicle_inspections`, `notifications`, `simulations`, `provider_quotations`).
> - **Removed completely:** `Explore Demo`, `Demo Login`, `Reset Demo`, automatic demo seeding, **Maintenance**, **Driver Expenses**, **Risk Zones**, **What-If Lab**, and all **CO₂ / carbon emission** calculations & comparisons.
> - **Four honest external blockers remain open (not fabricated):**
>   1. **Real MongoDB / Atlas persistence (`BLOCKED`):** No local `mongod` binary (`C:\Program Files\MongoDB` absent) and no MongoDB Atlas URI configured. Local dev uses in-memory `mongomock`, which resets on restart. On real MongoDB (`USE_MOCK_DB=false`), `ensure_single_admin()` creates the central Admin only if missing and **never** resets an existing Admin password on restart.
>   2. **Production OTP SMS/Email delivery (`BLOCKED`):** No `SMTP_*` or `SMS_PROVIDER` credentials configured in `backend/.env`. Cryptographic OTP generation, PBKDF2 hashing, expiry, retry limits, resend cooldown, single-use consumption, and zero-leak responses are fully verified using the isolated test adapter (`OTP_TEST_MODE=true` / Flask `TESTING=True`); outside test mode, missing provider config returns HTTP `503` (`delivery_status: "blocked"`).
>   3. **External Toll API & Competitor Provider API (`BLOCKED` / unavailable):** Keys unset in `backend/.env`. The UI honestly displays `"Toll information unavailable"` (never treated as `₹0`) and `"Data unavailable"` with manual quotation entry.
>   4. **`APPLICATIONS.pdf` traceability (`BLOCKED`):** Not present in workspace (superseded by the latest explicit specification).
> - **No fabricated claims:** No invented ML accuracy, testimonials, government licence verification, live bank transfers, statutory GST tax compliance, simulated live GPS, or unverified Render deploy claims.

---

## 1. Architecture & Role Model

- **Exactly 3 roles:** `admin`, `warehouse_manager`, `driver`.
- **Single permanent central Admin:** Stored strictly in `backend/.env` (`ADMIN_EMAIL`, `ADMIN_INITIAL_PASSWORD`) — never hardcoded in source code, never displayed on `LoginPage.jsx`, never committed (`.gitignore` & `.dockerignore` exclude `backend/.env` and `backend/backups/`). Concurrent duplicate creation is blocked via MongoDB singleton lock (`singleton_locks`) and `409 Conflict`.
- **Public Registration (`/register`, `/registration-status`, `/registrations`):** Exactly two choices (**Register as Warehouse Manager** with personal/company/warehouse details + interactive Leaflet coordinate picker + private GridFS docs, and **Register as Driver** with licence details/expiry/experience + front/back & profile photos). Pending, `needs_corrections`, and `rejected` applicants are blocked from operational dashboards (`403`) until Admin approves and assigns company/warehouse.
- **No public Admin registration**, and legacy `POST /api/auth/register-company` returns `410`.

---

## 2. Final Verification Fixes Applied in This Pass

| File | Reason |
| :--- | :--- |
| [backend/app/\_\_init\_\_.py](file:///c:/Users/rajup/OneDrive/Desktop/ROUTE%20MIND/backend/app/__init__.py) | Added multi-method `/api/<path:path>` catch-all returning JSON `404` so removed `POST`/`PUT`/`DELETE` endpoints (`/api/auth/demo-login`, `/api/what-if`, etc.) return `404` instead of `405`. |
| [backend/app/routes/trip\_routes.py](file:///c:/Users/rajup/OneDrive/Desktop/ROUTE%20MIND/backend/app/routes/trip_routes.py) | Included `"draft"` in duplicate-order and duplicate-vehicle open-trip guards (`409 Conflict`), preventing an order or vehicle from being assigned to two simultaneous trips. |
| [backend/app/routes/auth\_routes.py](file:///c:/Users/rajup/OneDrive/Desktop/ROUTE%20MIND/backend/app/routes/auth_routes.py) | Restored `POST /api/auth/register-driver` (atomic single-use Admin-issued invite-token activation matching `DriverActivatePage.jsx` & `POST /api/drivers/<id>/invite`). |
| [backend/app/routes/inspection\_routes.py](file:///c:/Users/rajup/OneDrive/Desktop/ROUTE%20MIND/backend/app/routes/inspection_routes.py) | Allowed cookie-authenticated Admin `<img src="/api/inspections/files/<id>">` thumbnails without requiring `X-Company-Id`, while strictly enforcing `403` whenever `X-Company-Id` mismatches or for any non-admin role. |
| [frontend/src/pages/OrdersPage.jsx](file:///c:/Users/rajup/OneDrive/Desktop/ROUTE%20MIND/frontend/src/pages/OrdersPage.jsx) | Added eligible-order selection checkboxes, `Create Trip (N)` button, and `Create Trip` modal wired to `POST /api/trips` (warehouse, eligible vehicle, verified driver, schedule, objective, optional verified toll) navigating straight to `/overview`. |
| [frontend/src/pages/FleetPage.jsx](file:///c:/Users/rajup/OneDrive/Desktop/ROUTE%20MIND/frontend/src/pages/FleetPage.jsx) & [UIComponents.jsx](file:///c:/Users/rajup/OneDrive/Desktop/ROUTE%20MIND/frontend/src/components/UIComponents.jsx) | Replaced remaining `maintenance` status option/badge key with `unavailable`. |
| [frontend/src/layouts/AppLayout.jsx](file:///c:/Users/rajup/OneDrive/Desktop/ROUTE%20MIND/frontend/src/layouts/AppLayout.jsx), [InvoicesPage.jsx](file:///c:/Users/rajup/OneDrive/Desktop/ROUTE%20MIND/frontend/src/pages/InvoicesPage.jsx), [WarehouseDetailsPage.jsx](file:///c:/Users/rajup/OneDrive/Desktop/ROUTE%20MIND/frontend/src/pages/WarehouseDetailsPage.jsx) | Replaced undefined `--rm-primary-text` CSS variable with `--rm-primary-contrast` (fixed low-contrast dark text on dark green avatar badges and active tabs). Tightened desktop secondary-nav spacing so all 12 links (`Provider Comparison`, `Profile`) fit cleanly without clipping at `1280px`. |
| [frontend/src/pages/SuperAdminPage.jsx](file:///c:/Users/rajup/OneDrive/Desktop/ROUTE%20MIND/frontend/src/pages/SuperAdminPage.jsx) | Prevented flashing `DB Issue` before `/api/admin/overview` resolves (`Checking database...` → `DB Connected (mock_memory)`). |
| `backend/tests/test_routemind.py`, `test_regressions.py`, `test_qa_audit.py`, `test_single_admin_acceptance.py`, `test_v2_complete_workflow.py` | Migrated legacy tests from removed `demo-login`/`demo-reset`/`what-if`/`maintenance` to `fixtures_large_dataset.py` + real `/api/auth/login` + `reset_rate_limits_for_tests()`. Fixed unauthenticated GridFS test client cookie reuse in `test_v2_complete_workflow.py`. Removed superseded `test_minimal_dataset.py`. |

---

## 3. Automated Test, Lint, Build & Browser E2E Results

| Check | Command / Target | Result |
| :--- | :--- | :--- |
| **Full Backend Pytest Suite** | `backend\.venv\Scripts\pytest.exe backend/tests/ -q --tb=short` (5 suites) | **PASS — `34 passed, 0 failed`** (`95.44s`, 4 upstream warnings only) |
| **Inspection Isolation Re-check** | `pytest backend/tests/test_routemind.py -k inspection -q` | **PASS — `1 passed`** (after `inspection_routes.py` header fix) |
| **Frontend ESLint** | `npm --prefix frontend run lint` (`eslint src --max-warnings 0`) | **PASS — `0 errors, 0 warnings`** |
| **Frontend Production Build** | `npm --prefix frontend run build` | **PASS — `6.08s`, 2,146 modules** |
| **Playwright Multi-Role E2E** (`docs/screenshots/v3/e2e_v3_audit.json`) | Isolated Flask server (`127.0.0.1:5055`, `OTP_TEST_MODE=true`) · Public / Admin / WM / Mobile Driver | **PASS — `13/13 checks passed`** · **`0` console errors** · **`0` failed API calls** · **`0` CO₂ violations** · **`0px` horizontal overflow** (`1280px`, `390px`, `360px`) |
| **Live Clean Server** | `http://localhost:5000` (`backend\run.py`, `DEMO_MODE=false`) | **RUNNING** · `Admin bootstrap status: created` (clean `mongomock` DB) |

### Feature & Requirement Status Matrix

| Module / Requirement | Status | Verification Evidence |
| :--- | :---: | :--- |
| Single permanent Admin, 3-role RBAC, DB lock | **PASS** | `test_single_admin_acceptance.py`, `test_v2_complete_workflow.py` (password never reset on restart, duplicate `409`) |
| Clean empty start (`Admin: 1`, all operational `0`) | **PASS** | `e2e_v3_audit.json` (`counts_initial`), `04_admin_platform_empty.png` |
| Removed modules (`demo-*`, `risk-zones`, `what-if`, `maintenance`, CO₂) | **PASS** | All return `404`/`410`; zero CO₂ strings in reports/comparison/invoices/dashboard |
| Public WM & Driver registration + Status + Corrections + Admin Approval | **PASS** | `test_v2_complete_workflow.py` & Playwright UI flow (`03_register_wm_1280.png`, `05_admin_registrations.png`) |
| Orders → Checkbox → Create Trip → Overview (`/overview`) | **PASS** | Playwright E2E (`09_wm_overview_trip.png`), duplicate trip `409` guard |
| Google OR-Tools Multi-Depot & Trip Routing (5 objectives, capacity mandatory) | **PASS** | `test_isolated_large_50_order_multidepot_ortools` (50/50 assigned, 0 violations) + `test_regressions.py` |
| 3-stage Vehicle Inspections (Driver photo → WM checklist → Admin approval) | **PASS** | `test_v2_complete_workflow.py`, `test_routemind.py`, `13_inspections.png` (thumbnail `200 OK`) |
| Goods Verification Checklist → Discrepancy Hold → 7-gate Start Trip | **PASS** | `test_v2_complete_workflow.py`, Playwright mobile `11_driver_mobile_390.png` |
| OTP Delivery Verification (hashed, expiry, retries, cooldown, single-use, no leak) | **PASS** | Tested with isolated adapter in `test_v2_complete_workflow.py` & Playwright E2E |
| Production SMS/SMTP OTP delivery | **BLOCKED** | `SMTP_*` / `SMS_PROVIDER` unset in `.env` (returns `503` outside test mode) |
| Exact 7 failure reasons, End Route, Post-trip, Submit Vehicle, WM Receipt, Admin Close | **PASS** | `test_v2_complete_workflow.py` (incl. `trip_statements` PDF) |
| Order & Trip Invoices (duplicate `409`, Driver billing redacted, PDF) | **PASS** | `test_v2_complete_workflow.py` |
| 3-level Reports (`overall` / `warehouse` / `trip`, CSV/PDF, zero CO₂) | **PASS** | `test_v2_complete_workflow.py`, `08_reports_dark.png` |
| Provider Comparison (manual quotes, external API honest fallback, zero CO₂, CSV/PDF) | **PASS** | `test_v2_complete_workflow.py`, `07_provider_comparison.png` |
| Breakdown Recovery + Physical Handover + Simulation Isolation | **PASS** | `test_regressions.py`, `test_routemind.py` |
| Responsive layout (`1280px`, `390px`, `360px`) & contrast | **PASS** | `0px` horizontal overflow; `--rm-primary-contrast` avatar & tab fix |
| Real MongoDB / Atlas persistence across restarts | **BLOCKED** | No local `mongod` or Atlas URI (`USE_MOCK_DB=true` in-memory `mongomock`) |
| External Toll API & Competitor Provider API | **BLOCKED** | Keys unset; honestly labelled unavailable |
| Public Render deployment | **NOT TESTED** | Local verification only per instructions |

---

## 4. Captured Screenshots (`docs/screenshots/v3/`)

- `01_landing_1280.png` — Editorial hero with `logistics-hero.webp`, zero Explore Demo buttons.
- `02_login_1280.png` — Clean sign-in with zero demo buttons and zero displayed Admin credentials.
- `03_register_wm_1280.png` — Public Warehouse Manager registration (personal, company, warehouse, interactive map picker, private docs).
- `04_admin_platform_empty.png` — Clean empty Central Admin Platform (`DB Connected (mock_memory)`, `1 active Admin account`, `0` companies/orders/trips, crisp white `CA` avatar).
- `05_admin_registrations.png` — Pending WM & Driver applications awaiting Admin review.
- `06_admin_dashboard_populated.png` — Admin company workspace dashboard after approvals.
- `07_provider_comparison.png` — Provider Comparison with manual quotation (`Carrier Quote A`, `Toll info unavailable`, zero CO₂, all 12 subnav items unclipped at `1280px`).
- `08_reports_dark.png` — Dark-mode Reports (`overall`, crisp Recharts ticks, `Toll information unavailable`, zero CO₂).
- `09_wm_overview_trip.png` — Warehouse Manager Trip Overview (`TRP-261222-001`, `250 / 1000 kg`, offline-safe Leaflet map).
- `10_wm_routes.png` — Clean Plan Routes page (zero Risk Zones / demo badges).
- `11_driver_mobile_390.png` — Mobile Driver Workspace (`390×844`, `0px` overflow, crisp `RK` avatar, `Share Live GPS`, `End Delivery Route`, live toasts).
- `12_invoices.png` — Invoices & Driver Statements view.
- `13_inspections.png` — 3-stage Vehicle Inspections with rendered GridFS photo thumbnail & WM physical checklist.
- `e2e_v3_audit.json` — Machine-readable Playwright audit results.

---

## 5. PowerShell Commands & Local Server Access

- **Running Server URL:** **`http://localhost:5000`**
- **Admin Sign-In:** Read `ADMIN_EMAIL` and `ADMIN_INITIAL_PASSWORD` from local `backend/.env` (never committed or displayed on the login page).

```powershell
# Start clean local server (API + compiled frontend/dist)
backend\.venv\Scripts\python.exe backend\run.py

# Initialize Admin only (safe & idempotent on real MongoDB)
backend\.venv\Scripts\python.exe backend\scripts\init_admin.py

# Run full backend pytest suite (uses isolated mongomock DBs)
backend\.venv\Scripts\pytest.exe backend/tests/ -q --tb=short

# Frontend lint & production build
npm --prefix frontend run lint
npm --prefix frontend run build
```
