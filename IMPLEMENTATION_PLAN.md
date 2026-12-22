# RouteMind Implementation Plan

**Project:** Multi-Depot Capacitated Vehicle Routing Optimization (PS-TRANS-03)  
**Tagline:** Every delivery. Smarter routes. Lower costs.

## Architecture Overview
- **Frontend:** React.js (Vite) + Tailwind CSS + React Router + Axios + Lucide React + Recharts + Framer Motion + React Leaflet + OpenStreetMap
- **Backend:** Python + Flask + Flask-CORS + PyMongo + Google OR-Tools + Pandas + NumPy + Gunicorn + ReportLab (PDF export) + python-dotenv
- **Database:** MongoDB Atlas (local MongoDB supported, plus explicit `mongomock` dev/test fallback ONLY when configured via `USE_MOCK_DB=true` for zero-blocker local testing without MongoDB installed)
- **Routing:** OSRM public API with persistent `distance_cache` collection and clearly labeled Haversine fallback
- **Deployment:** Single Render Web Service (multi-stage Dockerfile building React frontend and serving compiled SPA + `/api` via Flask/Gunicorn)

## Phases & Progress

### Phase 1: Foundation
- [ ] Folder structure (`frontend/`, `backend/`, `sample_data/`, `docs/`)
- [ ] `.gitignore`, `.env.example`, `render.yaml`, `Dockerfile`
- [ ] Backend Flask app factory, config, logging, health check (`/api/health`)
- [ ] MongoDB connection manager, GridFS storage helper, indexes (company_id, compound unique, 2dsphere)
- [ ] Secure auth (Werkzeug scrypt/pbkdf2 hashing, HttpOnly session cookie + CSRF token + Bearer token support, 4 roles: `super_admin`, `company_admin`, `warehouse_manager`, `driver`, login history, password reset token flow)
- [ ] Strict multi-company isolation decorator reading `company_id` solely from authenticated session
- [ ] Frontend Vite + Tailwind setup, design tokens, light/dark mode, RouteMind SVG logo, responsive top-nav layout, loading skeletons, toast notifications, confirm dialogs

### Phase 2: Core MVP
- [ ] Warehouse Management CRUD + map coordinate picker + closure simulation + order eligibility
- [ ] Vehicle Management CRUD (Company-owned, Leased, Spot) + status guards + utilization %
- [ ] Driver Management CRUD + conflict-free assignment + PII protection
- [ ] Order Management CRUD + categories (Prohibited blocked, Restricted require approval) + CSV template/upload/preview/row-level validation/confirm import
- [ ] Sample Hackathon Dataset seed script (RouteMind Demo Logistics, Visakhapatnam: 3 warehouses W1-W3, 6 vehicles T1-T6 = 5000 kg, 50 orders ≈ 3600 kg, risk zones, demo users, edge-case scenarios)
- [ ] OSRM matrix/geometry client with batching, persistent MongoDB cache, and labeled Haversine fallback
- [ ] Google OR-Tools MD-CVRP engine (`RoutingIndexManager` depot start/end, capacity dimensions, compatibility & eligibility constraints, 4 objectives: min distance, min cost, safety-prioritized, balanced, GLS metaheuristic, feasibility vs time-limit detection, partial-delivery recovery mode)
- [ ] Separate capacity-aware Nearest-Neighbour baseline comparison (identical inputs/constraints, exact cost & emission formulas, zero-denominator safe)
- [ ] Interactive React Leaflet Map (warehouses, numbered stops, colored routes, overlays, popups, filters, fit-to-routes, fullscreen)

### Phase 3: Innovation
- [ ] Risk Zone Management (High/Moderate/Lower sample overlays, geometry intersection scoring, risk penalties, limitations notice)
- [ ] Dynamic Vehicle Breakdown Recovery (before-dispatch full re-optimization + after-dispatch physical handover workflow + restore vehicle + history)
- [ ] Emergency Order Insertion (capacity check, incremental cost/distance, preview before confirm)
- [ ] Delivery Simulation (`SIMULATION` mode, animated trucks along route geometry, play/pause/resume/reset, 1x/2x/5x/10x speed, mid-sim breakdown, isolated from real orders)
- [ ] What-If Scenario Analysis (warehouse closure, truck breakdown, demand surge, new vehicle, fuel price increase, spot hiring) — non-destructive preview

### Phase 4: Operational Features
- [ ] Dispatch Board (bulk/individual dispatch, vehicle load bars, status tracking)
- [ ] Driver Mobile-First Dashboard (assigned vehicle/trip, ordered stops, navigation link, start/deliver/fail/breakdown, complete trip)
- [ ] Vehicle Photo Verification (pre-delivery & post-delivery camera/file upload, client/server validation, GridFS storage, company/role access control)
- [ ] Notifications & Activity Logs
- [ ] Super Admin Console (approve/suspend companies, platform stats, settings, activity logs)
- [ ] Analytics & Report Generation (Recharts dashboards, date/warehouse/vehicle filters, real CSV/PDF/Print export with methodology assumptions)

### Phase 5: Finalization & Verification
- [ ] Automated pytest suite covering auth, isolation, RBAC, CRUD, CSV, OR-Tools constraints, baseline math, breakdown, emergency insertion, simulation isolation, GridFS upload validation, OSRM fallback
- [ ] Frontend production build (`npm run build`) and smoke checks
- [ ] E2E verification run on 3 warehouses, 6 vehicles, 50 orders
- [ ] Documentation (`README.md`, `docs/`) and Render deployment configuration
- [ ] Final implementation report
