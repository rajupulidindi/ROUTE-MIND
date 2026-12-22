import React, { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Building2, Truck, Package, Weight, Route as RouteIcon, CheckCircle2,
  AlertTriangle, Send, SlidersHorizontal, Lock, Eye, Loader2, XCircle, RefreshCw,
} from 'lucide-react'
import api from '../services/api'
import { RouteMap } from '../components/RouteMap'
import { TruckIllustration } from '../components/TruckIllustration'
import { useToast } from '../context/ToastContext'
import { useAuth } from '../context/AuthContext'

const PROGRESS_STAGES = [
  'Validating selected orders',
  'Checking vehicle availability',
  'Calculating road distances',
  'Optimizing delivery sequence',
  'Generating route',
  'Preparing optimized plan',
]

export default function PlanRoutesPage() {
  const { addToast } = useToast()
  const { company, companyContextVersion } = useAuth()
  const navigate = useNavigate()

  const [view, setView] = useState('plan') // 'plan' | 'preview' | 'result'
  const [warehouses, setWarehouses] = useState([])
  const [vehicles, setVehicles] = useState([])
  const [orders, setOrders] = useState([])
  const [latestRun, setLatestRun] = useState(null)
  const [previewRun, setPreviewRun] = useState(null)
  const [routes, setRoutes] = useState([])
  const [selectedVehicle, setSelectedVehicle] = useState(null)
  const [running, setRunning] = useState(false)
  const [stageIdx, setStageIdx] = useState(-1)
  const [optError, setOptError] = useState('')
  const [optWarnings, setOptWarnings] = useState([])
  const abortRef = useRef(null)
  const inFlightRef = useRef(false)
  const stageTimerRef = useRef(null)

  const [settings, setSettings] = useState({
    objective: 'min_distance',
    time_limit_s: 8,
    allow_partial_recovery: true,
    use_osrm: true,
  })

  const clearProgressTimers = () => {
    if (stageTimerRef.current) {
      clearInterval(stageTimerRef.current)
      stageTimerRef.current = null
    }
  }

  useEffect(() => () => {
    clearProgressTimers()
    if (abortRef.current) abortRef.current.abort()
  }, [])

  const loadData = async () => {
    const savedRunId = sessionStorage.getItem('rm_selected_run_id')
    const [wRes, vRes, oRes, runRes] = await Promise.all([
      api.get('/warehouses'),
      api.get('/vehicles'),
      api.get('/orders'),
      api.get('/optimization-runs/latest', { params: savedRunId ? { run_id: savedRunId } : {} }),
    ])
    setWarehouses(wRes.data.warehouses || [])
    setVehicles(vRes.data.vehicles || [])
    setOrders(oRes.data.orders || [])
    if (runRes.data.run) {
      setLatestRun(runRes.data.run)
      setRoutes(runRes.data.routes || [])
      sessionStorage.setItem('rm_selected_run_id', runRes.data.run.id)
      if (runRes.data.routes?.length) setSelectedVehicle(runRes.data.routes[0].vehicle_code)
    } else {
      setLatestRun(null)
      setRoutes([])
    }
  }

  useEffect(() => { loadData() }, [companyContextVersion])

  const eligibleOrders = orders.filter((o) => ['pending', 'approved', 'ready_for_dispatch', 'unassigned', 'assigned'].includes(o.status))
  const availVehicles = vehicles.filter((v) => ['available', 'assigned'].includes(v.status))
  const activeWarehouses = warehouses.filter((w) => w.status === 'active')
  const totalCargo = eligibleOrders.reduce((s, o) => s + Number(o.weight_kg || 0), 0)
  const totalCap = availVehicles.reduce((s, v) => s + Number(v.max_weight_kg || 0), 0)

  const handleCancelOptimization = () => {
    if (abortRef.current) {
      abortRef.current.abort()
      abortRef.current = null
    }
    clearProgressTimers()
    inFlightRef.current = false
    setRunning(false)
    setStageIdx(-1)
    setOptError('Optimization cancelled. No routes were modified.')
    addToast('Optimization request cancelled.', 'info')
  }

  const handlePreview = async () => {
    if (inFlightRef.current) return
    inFlightRef.current = true
    setRunning(true)
    setOptError('')
    setOptWarnings([])
    setStageIdx(0)

    const controller = new AbortController()
    abortRef.current = controller

    try {
      // Stage 1 & 2: real backend pre-flight validation (coords, warehouse, vehicles, drivers, capacity)
      const valRes = await api.post(
        '/optimize/validate',
        { ...settings, respect_capacity: true, return_to_depot: true },
        { signal: controller.signal, timeout: 10000 }
      )
      setStageIdx(1)
      if (valRes.data.warnings?.length) setOptWarnings(valRes.data.warnings)

      // Stage 3–5: advance stage labels realistically while OR-Tools + OSRM execute
      setStageIdx(2)
      stageTimerRef.current = setInterval(() => {
        setStageIdx((prev) => (prev < 4 ? prev + 1 : prev))
      }, 900)

      const { data } = await api.post(
        '/optimize',
        {
          ...settings,
          respect_capacity: true,
          return_to_depot: true,
          persist: false,
        },
        { signal: controller.signal, timeout: 30000 }
      )

      clearProgressTimers()
      setStageIdx(5)

      if (data.solver_status === 'NO_WORK' || data.solver_status === 'INFEASIBLE') {
        setOptError(data.message || 'Optimization could not produce a feasible plan.')
        addToast(data.message || 'Optimization cannot proceed.', 'error')
        return
      }

      setPreviewRun(data)
      if (data.driver_warnings?.length) setOptWarnings(data.driver_warnings)
      setView('preview')
      if (data.routes?.length) {
        const firstActive = data.routes.find((r) => r.stop_count > 0)
        setSelectedVehicle(firstActive?.vehicle_code || null)
      }
      addToast(`Preview ready (${data.calculation_time_s}s). Review before confirming & saving.`, 'info')
    } catch (err) {
      clearProgressTimers()
      if (err.name === 'CanceledError' || err.code === 'ERR_CANCELED') {
        return
      }
      if (err.code === 'ECONNABORTED') {
        const msg = 'Optimization request timed out. Try fewer orders, disable OSRM temporarily, or retry.'
        setOptError(msg)
        addToast(msg, 'error')
        return
      }
      const errs = err.response?.data?.errors
      const msg = errs?.length ? errs.join(' ') : (err.response?.data?.error || 'Optimization preview failed.')
      setOptError(msg)
      if (err.response?.data?.warnings?.length) setOptWarnings(err.response.data.warnings)
      addToast(msg, 'error')
    } finally {
      clearProgressTimers()
      abortRef.current = null
      inFlightRef.current = false
      setRunning(false)
      setStageIdx(-1)
    }
  }

  const handleConfirmSave = async () => {
    setRunning(true)
    try {
      const expectedVersion = latestRun?.plan_version ?? previewRun?.plan_version ?? 0
      const { data } = await api.post('/optimize', {
        ...settings,
        respect_capacity: true,
        return_to_depot: true,
        expected_version: expectedVersion,
        persist: true,
      })
      setLatestRun(data)
      setRoutes(data.routes || [])
      setPreviewRun(null)
      if (data.id) sessionStorage.setItem('rm_selected_run_id', data.id)
      setView('result')
      addToast(`Plan v${data.plan_version} verified & saved (${data.summary?.orders_assigned}/${data.total_orders} orders).`, 'success')
      loadData()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not save plan (previous valid plan kept).', 'error')
    } finally {
      setRunning(false)
    }
  }

  const handleDispatchAll = async () => {
    try {
      const { data } = await api.post('/routes/dispatch-all', {
        optimization_run_id: latestRun?.id,
        expected_version: latestRun?.plan_version,
      })
      addToast(data.message, 'success')
      navigate('/dispatch')
    } catch (err) {
      const detail = err.response?.data?.errors?.[0]
      addToast(detail || err.response?.data?.error || 'Dispatch verification failed.', 'error')
    }
  }

  const activeData = view === 'preview' ? previewRun : latestRun
  const activeRoutes = view === 'preview' ? (previewRun?.routes || []) : routes
  const selectedRoute = activeRoutes.find((r) => r.vehicle_code === selectedVehicle)
  const comp = activeData?.comparison || {}
  const baseSum = activeData?.baseline_summary || {}
  const optSum = activeData?.summary || {}
  const maxBar = Math.max(baseSum.total_distance_km || 1, optSum.total_distance_km || 1)
  const comparable = Boolean(comp.exact_order_set_match ?? comp.coverage_comparable)

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl sm:text-3xl font-extrabold text-[var(--rm-text)] dark:text-white">
              {view === 'plan' ? 'Plan routes' : view === 'preview' ? 'Preview plan' : 'Optimized routes'}
            </h1>
            {view === 'preview' && (
              <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] border border-[var(--rm-border)]">
                Preview (Unsaved)
              </span>
            )}
          </div>
          <p className="text-sm text-[#64746D] dark:text-[#AAB8B0] break-words">
            {activeData && view !== 'plan'
              ? `v${activeData.plan_version ?? 0} · ${optSum.orders_assigned || 0}/${activeData.total_orders || 0} orders assigned · ${activeData.distance_source_label}`
              : `${company?.city || company?.name} · Google OR-Tools MD-CVRP`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {latestRun && view === 'plan' && (
            <button onClick={() => setView('result')} className="rm-btn-secondary">
              <Eye className="w-4 h-4" /> View saved plan
            </button>
          )}
          {view !== 'plan' && (
            <button onClick={() => setView('plan')} className="rm-btn-secondary">
              <SlidersHorizontal className="w-4 h-4" /> Settings
            </button>
          )}
          {view === 'preview' && (
            <button onClick={handleConfirmSave} disabled={running || !previewRun?.integrity_check?.all_verified} className="rm-btn-primary">
              <CheckCircle2 className="w-4 h-4" /> {running ? 'Saving...' : 'Confirm & Save Plan'}
            </button>
          )}
          {view === 'result' && (
            <button onClick={handleDispatchAll} className="rm-btn-primary">
              <Send className="w-4 h-4" /> Dispatch trucks
            </button>
          )}
        </div>
      </div>

      {/* VIEW 1: PLANNING SETTINGS */}
      {view === 'plan' && (
        <div className="grid lg:grid-cols-12 gap-5 min-w-0">
          <div className="lg:col-span-5 rm-card p-5 space-y-5 min-w-0">
            <h2 className="text-lg font-extrabold text-[var(--rm-text)] dark:text-white">Planning settings</h2>

            <div className="space-y-4">
              <div>
                <label className="rm-label">Objective</label>
                <select
                  value={settings.objective}
                  onChange={(e) => setSettings({ ...settings, objective: e.target.value })}
                  className="rm-input font-semibold"
                >
                  <option value="min_distance">Shortest total distance (Default)</option>
                  <option value="lowest_fuel_cost">Lowest estimated fuel cost</option>
                  <option value="lowest_total_cost">Lowest estimated total cost (INR)</option>
                  <option value="avoid_tolls">Avoid tolls (when supported)</option>
                  <option value="balanced">Balanced (distance + cost)</option>
                </select>
              </div>
              <div>
                <label className="rm-label">Solver time limit (seconds)</label>
                <input
                  type="number"
                  min={2}
                  max={25}
                  value={settings.time_limit_s}
                  onChange={(e) => setSettings({ ...settings, time_limit_s: Number(e.target.value) })}
                  className="rm-input"
                />
              </div>

              {/* Mandatory operational safety rules (non-disableable) */}
              <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-[#222F28]/70 border border-slate-200 dark:border-[#303D35] space-y-2 text-xs">
                <div className="font-bold text-slate-700 dark:text-slate-200 flex items-center gap-1.5">
                  <Lock className="w-3.5 h-3.5 text-[#203B32] dark:text-[#91B6A2]" /> Enforced operational rules
                </div>
                <div className="flex items-center gap-2 text-slate-600 dark:text-slate-300">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" /> Vehicle weight capacity limits (mandatory)
                </div>
                <div className="flex items-center gap-2 text-slate-600 dark:text-slate-300">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" /> Return to assigned home depot (mandatory)
                </div>
                <div className="flex items-center gap-2 text-slate-600 dark:text-slate-300">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" /> Deliver each eligible order at most once
                </div>
              </div>

              {[
                { key: 'allow_partial_recovery', label: 'Partial-delivery recovery if infeasible' },
                { key: 'use_osrm', label: 'Use OSRM road distances (labeled fallback if offline)' },
              ].map((t) => (
                <div key={t.key} className="flex items-center justify-between gap-3 py-2 border-t border-slate-100 dark:border-[#303D35]">
                  <span className="text-sm font-semibold text-[var(--rm-text)] dark:text-slate-100">{t.label}</span>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={settings[t.key]}
                    onClick={() => setSettings((s) => ({ ...s, [t.key]: !s[t.key] }))}
                    className={`w-12 h-6 shrink-0 rounded-full transition-colors relative ${settings[t.key] ? 'bg-[#203B32]' : 'bg-slate-300 dark:bg-slate-700'}`}
                  >
                    <span className={`absolute top-0.5 w-5 h-5 rounded-full bg-white shadow transition-all ${settings[t.key] ? 'left-6' : 'left-0.5'}`} />
                  </button>
                </div>
              ))}
            </div>
          </div>

          <div className="lg:col-span-7 rm-card p-5 flex flex-col justify-between gap-5 min-w-0">
            <div className="min-w-0">
              <h2 className="text-lg font-extrabold text-[var(--rm-text)] dark:text-white mb-3">Plan summary</h2>
              <div className="rounded-2xl overflow-hidden border border-slate-200 dark:border-[#303D35] mb-5">
                <RouteMap warehouses={activeWarehouses} orders={eligibleOrders} height="220px" />
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5 text-center">
                {[
                  { icon: Building2, label: 'Warehouses', val: activeWarehouses.length },
                  { icon: Truck, label: 'Trucks', val: availVehicles.length },
                  { icon: Package, label: 'Orders', val: eligibleOrders.length },
                  { icon: Weight, label: 'Cargo', val: `${Math.round(totalCargo).toLocaleString()} kg` },
                  { icon: Weight, label: 'Capacity', val: `${Math.round(totalCap).toLocaleString()} kg` },
                ].map((m) => (
                  <div key={m.label} className="p-2.5 rounded-xl bg-[#F0F2EC] dark:bg-[#222F28]/60">
                    <m.icon className="w-4 h-4 text-[#64746D] dark:text-[#AAB8B0] mx-auto mb-1" />
                    <div className="text-[11px] font-medium text-[#64746D] dark:text-[#AAB8B0]">{m.label}</div>
                    <div className="text-sm font-extrabold text-[var(--rm-text)] dark:text-white">{m.val}</div>
                  </div>
                ))}
              </div>
            </div>

            <div className="space-y-3 pt-4 border-t border-slate-100 dark:border-[#303D35]">
              {running && (
                <div className="p-3 rounded-xl bg-[var(--rm-info-bg)] border border-[var(--rm-border)] space-y-2 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-[var(--rm-info-text)] flex items-center gap-2">
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      {PROGRESS_STAGES[Math.max(0, stageIdx)] || 'Processing...'}
                    </span>
                    <button type="button" onClick={handleCancelOptimization} className="inline-flex items-center gap-1 font-bold text-[var(--rm-danger-text)] hover:underline">
                      <XCircle className="w-3.5 h-3.5" /> Cancel
                    </button>
                  </div>
                  <div className="grid grid-cols-3 sm:grid-cols-6 gap-1">
                    {PROGRESS_STAGES.map((st, idx) => (
                      <div key={st} title={st} className={`h-1.5 rounded-full transition-colors ${idx <= stageIdx ? 'bg-[var(--rm-primary)]' : 'bg-[var(--rm-border)]'}`} />
                    ))}
                  </div>
                </div>
              )}

              {optError && !running && (
                <div role="alert" className="p-3 rounded-xl bg-[var(--rm-danger-bg)] border border-red-300/60 text-xs text-[var(--rm-danger-text)] flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-start gap-2"><AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" /> {optError}</span>
                  <button type="button" onClick={handlePreview} className="inline-flex items-center gap-1 font-bold underline shrink-0">
                    <RefreshCw className="w-3 h-3" /> Retry
                  </button>
                </div>
              )}

              {optWarnings.length > 0 && !running && (
                <div className="p-3 rounded-xl bg-[var(--rm-warning-bg)] border border-amber-300/60 text-xs text-[var(--rm-warning-text)] space-y-1">
                  {optWarnings.map((w, i) => <div key={i}>{w}</div>)}
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-3">
                {totalCargo <= totalCap ? (
                  <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-emerald-50 text-emerald-700 text-xs font-bold border border-emerald-200">
                    <CheckCircle2 className="w-4 h-4" /> Ready to preview
                  </div>
                ) : (
                  <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-amber-50 text-amber-800 text-xs font-bold border border-amber-200">
                    <AlertTriangle className="w-4 h-4" /> Cargo exceeds capacity (partial recovery)
                  </div>
                )}
                <button onClick={handlePreview} disabled={running} className="rm-btn-primary px-6 py-3 disabled:opacity-60">
                  {running ? <Loader2 className="w-4 h-4 animate-spin" /> : <RouteIcon className="w-4 h-4" />}
                  {running ? 'Optimizing...' : 'Preview Optimized Plan'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* VIEW 2 & 3: PREVIEW OR SAVED RESULT */}
      {(view === 'preview' || view === 'result') && activeData && (
        <div className="space-y-4 min-w-0">
          {!comparable && (
            <div className="p-3 rounded-xl bg-amber-50 border border-amber-300 text-xs font-semibold text-amber-900 flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{comp.coverage_note}</span>
            </div>
          )}

          {activeData.unassigned_orders?.length > 0 && (
            <div className="rm-card p-4 border-red-200 bg-red-50/60 space-y-2">
              <div className="text-sm font-bold text-red-800 flex items-center gap-2">
                <AlertTriangle className="w-4 h-4" />
                {activeData.unassigned_orders.length} unassigned order(s)
              </div>
              <div className="grid sm:grid-cols-2 gap-2 text-xs">
                {activeData.unassigned_orders.slice(0, 6).map((u) => (
                  <div key={u.order_id} className="p-2 rounded-lg bg-white border border-red-200">
                    <span className="font-bold">{u.order_id}</span> ({u.weight_kg} kg): {u.reason}
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="grid lg:grid-cols-12 gap-5 min-w-0">
            <div className="lg:col-span-8 rm-card p-3 space-y-2.5 min-w-0">
              <div className="flex flex-wrap items-center justify-between gap-2 px-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    onClick={() => setSelectedVehicle(null)}
                    className={`px-2.5 py-1 rounded-full text-xs font-bold border ${!selectedVehicle ? 'bg-slate-900 text-white border-slate-900' : 'bg-white text-slate-600 border-slate-200'}`}
                  >
                    All trucks
                  </button>
                  {activeRoutes.filter((r) => r.stop_count > 0).map((r) => (
                    <button
                      key={r.vehicle_code}
                      onClick={() => setSelectedVehicle(r.vehicle_code)}
                      className={`px-2.5 py-1 rounded-full text-xs font-bold border flex items-center gap-1.5 ${
                        selectedVehicle === r.vehicle_code ? 'text-white border-transparent' : 'bg-white text-slate-700 border-slate-200'
                      }`}
                      style={selectedVehicle === r.vehicle_code ? { background: r.color } : {}}
                    >
                      <span className="w-2 h-2 rounded-full" style={{ background: selectedVehicle === r.vehicle_code ? '#fff' : r.color }} />
                      {r.vehicle_code}
                    </button>
                  ))}
                </div>
              </div>
              <RouteMap
                warehouses={warehouses}
                routes={activeRoutes}
                selectedVehicleCode={selectedVehicle}
                onSelectVehicle={setSelectedVehicle}
                height="460px"
                approximateNotice={activeData.distance_source === 'haversine_fallback'}
              />
            </div>

            <div className="lg:col-span-4 space-y-4 min-w-0">
              <div className="rm-card p-5 space-y-3">
                <h2 className="text-base font-extrabold text-[var(--rm-text)] dark:text-white">Baseline vs Planned</h2>
                <div className="space-y-2.5 text-xs">
                  <div>
                    <div className="flex justify-between font-semibold mb-1">
                      <span className="text-[#64746D] dark:text-[#AAB8B0]">Baseline (NN)</span>
                      <span className="font-bold">{baseSum.total_distance_km ?? 0} km</span>
                    </div>
                    <div className="h-3.5 bg-slate-100 dark:bg-[#222F28] rounded-md overflow-hidden">
                      <div className="h-full bg-slate-400 rounded-md" style={{ width: `${Math.min(100, ((baseSum.total_distance_km || 0) / maxBar) * 100)}%` }} />
                    </div>
                  </div>
                  <div>
                    <div className="flex justify-between font-semibold mb-1">
                      <span className="text-[var(--rm-text)] dark:text-white">OR-Tools Planned</span>
                      <span className="font-extrabold text-[#203B32] dark:text-[#91B6A2]">{optSum.total_distance_km ?? 0} km</span>
                    </div>
                    <div className="h-3.5 bg-slate-100 dark:bg-[#222F28] rounded-md overflow-hidden">
                      <div className="h-full bg-[#203B32] rounded-md" style={{ width: `${Math.min(100, ((optSum.total_distance_km || 0) / maxBar) * 100)}%` }} />
                    </div>
                  </div>
                </div>
                {comparable ? (
                  <div className={`p-2.5 rounded-xl text-xs font-bold flex items-center gap-2 ${
                    comp.distance_saved_km >= 0 ? 'bg-emerald-50 text-emerald-800' : 'bg-amber-50 text-amber-800'
                  }`}>
                    <RouteIcon className="w-4 h-4 shrink-0" />
                    {comp.distance_saved_km >= 0
                      ? `${comp.distance_saved_km} km saved · ${comp.distance_reduction_pct}%`
                      : `${Math.abs(comp.distance_saved_km)} km longer than baseline`}
                  </div>
                ) : (
                  <div className="p-2.5 rounded-xl text-xs font-semibold bg-amber-50 text-amber-900">
                    Savings suppressed — exact covered order sets differ.
                  </div>
                )}
                <div className="grid grid-cols-2 gap-1.5 text-[11px] pt-2 border-t border-[var(--rm-border)]">
                  <div><span className="text-[var(--rm-text-muted)]">Fuel:</span> <b>{optSum.total_fuel_l ?? 0} L</b> (₹{optSum.total_fuel_cost ?? 0})</div>
                  <div><span className="text-[var(--rm-text-muted)]">Operating:</span> <b>₹{optSum.total_operating_cost ?? 0}</b></div>
                  <div><span className="text-[var(--rm-text-muted)]">Dispatch:</span> <b>₹{optSum.total_fixed_cost ?? 0}</b></div>
                  <div><span className="text-[var(--rm-text-muted)]">Tolls:</span> <b>{optSum.total_toll_charges != null ? `₹${optSum.total_toll_charges}` : 'Unavailable'}</b></div>
                  <div className="col-span-2"><span className="text-[var(--rm-text-muted)]">Est. trip total:</span> <b>₹{optSum.total_cost ?? 0}</b> · Duration: <b>{optSum.total_duration_min ?? 0} min</b></div>
                </div>
                <div className="text-[11px] text-[#64746D] dark:text-[#AAB8B0]">
                  Verified: <b>{activeData.integrity_check?.all_verified ? 'Yes' : 'Failed'}</b> · Solver: <b>{activeData.solver_status}</b> · {activeData.calculation_time_s}s
                  {activeData.timings && (
                    <span> (mat {Math.round(activeData.timings.matrix_ms)}ms · solve {Math.round(activeData.timings.solve_ms)}ms · geom {Math.round(activeData.timings.geometry_ms)}ms)</span>
                  )}
                </div>
              </div>

              {selectedRoute && (
                <div className="rm-card p-5 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <h3 className="text-lg font-extrabold text-[var(--rm-text)] dark:text-white truncate">{selectedRoute.vehicle_name || selectedRoute.vehicle_code}</h3>
                      <div className="text-xs text-[#64746D] dark:text-[#AAB8B0]">
                        Driver: <b>{selectedRoute.driver_name || 'Unassigned'}</b> · {selectedRoute.assigned_weight_kg}/{selectedRoute.max_weight_kg} kg · {selectedRoute.distance_km} km · {selectedRoute.duration_min ?? 0} min
                      </div>
                    </div>
                    <TruckIllustration color={selectedRoute.color} code={selectedRoute.vehicle_code} className="w-20 h-11 shrink-0" />
                  </div>
                  <div className="flex items-center gap-2">
                    <div className="flex-1 h-2.5 bg-slate-100 dark:bg-[#222F28] rounded-full overflow-hidden">
                      <div className="h-full rounded-full" style={{ width: `${Math.min(100, selectedRoute.utilization_pct || 0)}%`, background: selectedRoute.color || '#203B32' }} />
                    </div>
                    <span className="text-xs font-extrabold">{selectedRoute.utilization_pct}%</span>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5 text-[11px] p-2.5 rounded-xl bg-[var(--rm-surface-alt)]">
                    <div>Fuel: <b>{selectedRoute.fuel_consumption_l ?? 0} L</b> (₹{selectedRoute.fuel_cost ?? 0})</div>
                    <div>Operating: <b>₹{selectedRoute.operating_cost ?? 0}</b></div>
                    <div>Fixed dispatch: <b>₹{selectedRoute.fixed_dispatch_cost ?? 0}</b></div>
                    <div>Tolls: <b>{selectedRoute.toll_charges != null ? `₹${selectedRoute.toll_charges}` : 'Unavailable'}</b></div>
                    <div className="col-span-2">Est. trip cost: <b>₹{selectedRoute.incremental_trip_cost ?? selectedRoute.estimated_cost ?? 0}</b></div>
                  </div>
                  <div className="max-h-52 overflow-y-auto space-y-2 pt-2 border-t border-slate-100 dark:border-[#303D35]">
                    <div className="flex items-center gap-2 text-xs font-bold">
                      <Building2 className="w-4 h-4 text-[#203B32] dark:text-[#91B6A2] shrink-0" /> {selectedRoute.warehouse_name} (Start)
                    </div>
                    {(selectedRoute.stops || []).map((s) => (
                      <div key={s.order_id} className="flex items-center gap-2.5 pl-1.5 text-xs">
                        <span className="w-5 h-5 rounded-full border-2 text-[10px] font-bold flex items-center justify-center shrink-0" style={{ borderColor: selectedRoute.color }}>
                          {s.sequence}
                        </span>
                        <div className="min-w-0 flex-1">
                          <div className="font-semibold truncate">{s.locality || s.delivery_address}</div>
                          <div className="text-[11px] text-[#64746D] dark:text-[#AAB8B0]">
                            {s.order_id} · {s.weight_kg} kg{s.estimated_arrival_ist ? ` · ETA ${s.estimated_arrival_ist}` : ''}
                          </div>
                        </div>
                      </div>
                    ))}
                    <div className="flex items-center gap-2 text-xs font-bold">
                      <Building2 className="w-4 h-4 text-[#203B32] dark:text-[#91B6A2] shrink-0" /> {selectedRoute.warehouse_name} (Return)
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
