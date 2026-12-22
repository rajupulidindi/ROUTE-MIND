# RouteMind — Multi-Depot Capacitated Vehicle Routing Optimization

**Project ID:** PS-TRANS-03  
**Tagline:** *Every delivery. Smarter routes. Lower costs.*

> **Scope Clarification (PS-TRANS-03 vs. PS-TRANS-01):** This application implements **PS-TRANS-03 (Multi-Depot Capacitated Vehicle Routing Optimization)** using Google OR-Tools. Any separate presentation slides describing **PS-TRANS-01** demand forecasting are outside this codebase. The What-If Lab demand multiplier is a **deterministic scenario parameter**, *not* a trained machine-learning forecast. This repository makes no invented ML accuracy, guaranteed safety, live GPS, or live traffic claims.

RouteMind is a full-stack, multi-company logistics optimization platform. It solves **MD-CVRP** using **Google OR-Tools**, compares results honestly against a **capacity-aware Nearest-Neighbour baseline** (suppressing savings whenever exact covered order IDs differ), fetches road networks from **OSRM** (with a short-TTL Haversine × 1.28 fallback), visualizes routes on **React Leaflet / OpenStreetMap** (locally bundled CSS + tile-error notice), and enforces strict **planned → dispatched → in_transit → completed** trip lifecycles.

### Services Matrix (Local Mock vs Real)
| Service | Local Dev (`USE_MOCK_DB=true`) | Production (`USE_MOCK_DB=false`) |
| :--- | :--- | :--- |
| Database | `mongomock` (in-memory, auto-seeded on startup when `DEMO_MODE=true`) | MongoDB Atlas (`MONGODB_URI`, required) |
| Optimization | Real Google OR-Tools MD-CVRP (`GUIDED_LOCAL_SEARCH`) | Real Google OR-Tools MD-CVRP |
| Road Routing | Real OSRM table/route API + labeled Haversine × 1.28 fallback | Real OSRM (or self-hosted) + labeled fallback |
| Map Tiles | OpenStreetMap public tiles + offline notice | OpenStreetMap public tiles |
| Photo Storage | MongoDB GridFS (mock memory in dev) | MongoDB GridFS (persistent Atlas) |
| Auth / RBAC | Real PBKDF2 + JWT HttpOnly cookies + CSRF double-submit | Same (`SECRET_KEY` required) |

### Liveness vs Readiness Probes
- `GET /api/health` — Liveness check (process alive).
- `GET /api/ready` — Readiness check (`200` when MongoDB connected; `503` if disconnected or if mock mode is attempted in production).

### 90-Second Judge Demo Script
1. **0:00–0:15 (Landing & Scope):** Open `http://localhost:5173`, highlight **PS-TRANS-03** multi-depot routing, click **Explore Demo**.
2. **0:15–0:30 (Verified Optimization):** Open **Routes** (`/routes`), note mandatory capacity & home-depot locks, click **Preview Optimized Plan**, confirm exact-order-ID baseline comparison, click **Confirm & Save Plan**.
3. **0:30–0:45 (Verification & Dispatch):** Open **Dispatch Board** (`/dispatch`), click **Dispatch all** (re-verifies vehicle/driver/capacity/order states atomically).
4. **0:45–1:00 (Driver Lifecycle):** Open **Driver Preview** (`/driver`), click **Start delivery** → mark one stop **Delivered** and show **Failed** requires a reason → show incomplete trip cannot close.
5. **1:00–1:15 (Breakdown & Simulation):** Open **Breakdown Recovery** (`/breakdown`) to preview replanning around `T3` (and physical handover rule post-dispatch). Open **Simulation** (`/simulation`) at `5×` speed, halt a truck mid-route and show it stops advancing and stops completing orders.
6. **1:15–1:30 (Isolation & Reports):** Show **Team & Logins** (`/users`) setup checklist & driver login linking, then export **CSV / PDF** from **Reports** (`/reports`).

---

## Tech Stack
- **Frontend:** React 18 (Vite), Tailwind CSS, React Router v7, Axios, Lucide React, Recharts, Framer Motion, React Leaflet, OpenStreetMap
- **Backend:** Python 3.12, Flask 3.1, Flask-CORS, PyMongo, Google OR-Tools 9.11, Pandas, NumPy, Pillow, ReportLab, PyJWT, Gunicorn
- **Database:** MongoDB Atlas (or local MongoDB; optional `USE_MOCK_DB=true` in-memory fallback strictly for zero-blocker dev/tests)
- **Routing:** OSRM table & route geometry API with persistent MongoDB caching (`distance_cache`) + Haversine × 1.28 fallback
- **Deployment:** Single Render Web Service via multi-stage `Dockerfile` + `render.yaml`

---

## Project Structure
```text
RouteMind/
  frontend/
    src/
      components/   # RouteMindLogo, TruckIllustration, HeroSceneSVG, RouteMap, UIComponents
      context/      # AuthContext, ToastContext, ThemeContext
      layouts/      # AppLayout (responsive top navigation + sub-nav + notifications)
      pages/        # 16 complete screens matching RouteMind reference design
      services/     # Axios client with Bearer + CSRF cookie support
  backend/
    app/
      authentication/ # Password hashing, JWT & CSRF cookies
      middleware/     # RBAC, company_id isolation, audit logs, notifications
      optimization/   # ortools_engine, baseline, osrm_service, cost_model, risk_analysis
      routes/         # auth, admin, warehouse, vehicle, driver, order, optimization, risk, inspection, analytics
      services/       # optimization_service, seed_service
      utils/          # UTC/IST helpers, Haversine, validation, JSON serialization
    scripts/seed.py   # Standalone Visakhapatnam demo data seeder
    tests/            # Automated pytest suite
  sample_data/        # vizag_orders_50.csv & invalid_orders_demo.csv
  docs/               # Architecture & optimization notes
  Dockerfile
  render.yaml
  .env.example
```

---

## Local Setup on Windows

### 1. Configure Environment Variables
Copy `.env.example` to `backend/.env` and fill in your MongoDB Atlas URI (or local MongoDB `mongodb://localhost:27017`).  
For a quick demo without MongoDB installed locally, set `USE_MOCK_DB=true` inside `backend/.env`.

```powershell
Copy-Item .env.example backend\.env
```

### 2. Backend Setup (Python 3.12 via `uv` or `python`)
```powershell
uv venv backend/.venv --python 3.12
uv pip install --python backend/.venv/Scripts/python.exe -r backend/requirements.txt
```

### 3. Seed Sample Visakhapatnam Hackathon Data (Optional)
> Never run automatically on production databases.
```powershell
backend\.venv\Scripts\python.exe backend\scripts\seed.py
```
This creates **RouteMind Demo Logistics** with:
- **3 Warehouses:** W1 Madhurawada, W2 Gajuwaka, W3 Dwaraka Nagar
- **6 Vehicles (5,000 kg total capacity):** T1 (500 kg), T2 (1,000 kg), T3 (800 kg, leased), T4 (1,200 kg), T5 (600 kg, leased, refrigerated), T6 (900 kg, spot)
- **6 Drivers** assigned without conflicts
- **50 synthetic inland Visakhapatnam orders** (~3,580 kg total cargo)
- **4 sample risk zones** clearly labeled as synthetic demo data

Default demo accounts (override via env vars before seeding):
- **Company Admin:** `admin@routemind.demo` / `RouteMind@Demo2026`
- **Warehouse Manager:** `manager@routemind.demo` / `Manager@Demo2026`
- **Driver:** `driver@routemind.demo` / `Driver@Demo2026`

### 4. Frontend Setup
```powershell
npm --prefix frontend install
```

### 5. Run Both Servers Locally
Terminal 1 (Backend):
```powershell
backend\.venv\Scripts\python.exe backend\run.py
```
Terminal 2 (Frontend with `/api` proxy to Flask):
```powershell
npm --prefix frontend run dev
```
Open `http://localhost:5173`.

---

## Automated Testing & Production Build
```powershell
backend\.venv\Scripts\pytest.exe backend/tests/test_routemind.py -v
npm --prefix frontend run build
```

---

## Deploying on Render (Single Web Service)
1. Push this repository to GitHub (verify `.env` is ignored).
2. Create a **New → Blueprint** or **Web Service** on Render pointing to your repo.
3. Render uses `render.yaml` and `Dockerfile` (Stage 1 builds `frontend/dist`; Stage 2 runs Gunicorn serving `/api/*` and the React SPA).
4. Configure production environment variables in Render Dashboard:
   - `MONGODB_URI` (your MongoDB Atlas connection string)
   - `DATABASE_NAME` (`routemind`)
   - `USE_MOCK_DB` (`false`)
   - `FLASK_ENV` (`production`)
   - `SECRET_KEY` / `JWT_SECRET_KEY` (auto-generated by Render Blueprint)
   - `OSRM_BASE_URL` (`https://router.project-osrm.org`)
   - `OPTIMIZATION_TIME_LIMIT` (`8`)
   - `DEMO_MODE` (`true` for hackathon demos, `false` for strict production)
   - `FRONTEND_URL` (your Render public URL)
5. Health check path is `/api/health`.

---

## Recommended Hackathon Live Demo Workflow
1. Open the Landing Page (`/`), showcase the hero & architecture, click **Explore Demo**.
2. Show **Dispatch Overview** (`/dashboard`) with the Visakhapatnam map, 3 depots, 6 trucks, and 50 orders.
3. Open **CSV Import** (`/orders/import`) and upload `sample_data/invalid_orders_demo.csv` to demonstrate duplicate/negative/bad-coord/prohibited-goods rejection.
4. Go to **Plan Routes** (`/routes`), keep default *Shortest total distance*, and click **Optimize routes**.
5. Compare OR-Tools vs Nearest-Neighbour baseline directly on the map and filter by truck (`T1`–`T6`).
6. Open **Breakdown Recovery** (`/breakdown`), simulate a pre-dispatch breakdown on `T3`, preview reassignments, and restore `T3`.
7. Open **Simulation** (`/simulation`), play at `5×` speed, and trigger a mid-simulation breakdown.
8. Open **What-If Lab** (`/what-if`) and test closing a warehouse or surging demand to `1.8×`.
9. Switch to **Driver View** (`/driver`) and **Inspections** (`/inspections`), then export **CSV / PDF** from **Reports** (`/reports`).
