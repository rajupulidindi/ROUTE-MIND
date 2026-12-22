import React, { useEffect, useState, useRef, useMemo } from 'react'
import { Play, Pause, RotateCcw, Package, Truck, Route as RouteIcon, Clock, CheckCircle2, AlertTriangle } from 'lucide-react'
import { PieChart, Pie, Cell, ResponsiveContainer } from 'recharts'
import api from '../services/api'
import { RouteMap } from '../components/RouteMap'
import { KpiCard, EmptyState } from '../components/UIComponents'
import { useToast } from '../context/ToastContext'

function haversineKm(lat1, lon1, lat2, lon2) {
  const R = 6371.0
  const dLat = ((lat2 - lat1) * Math.PI) / 180
  const dLon = ((lon2 - lon1) * Math.PI) / 180
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos((lat1 * Math.PI) / 180) * Math.cos((lat2 * Math.PI) / 180) * Math.sin(dLon / 2) ** 2
  return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)))
}

/** Build cumulative distance array along a polyline and project each stop onto its arc distance. */
function buildRouteArc(route) {
  const pts = route.geometry?.length
    ? route.geometry
    : [[route.warehouse_lat, route.warehouse_lng], ...(route.stops || []).map((s) => [s.lat, s.lng]), [route.warehouse_lat, route.warehouse_lng]]
  const cum = [0]
  for (let i = 1; i < pts.length; i++) {
    cum.push(cum[i - 1] + haversineKm(pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1]))
  }
  const totalLen = cum[cum.length - 1] || 0.001

  // Map each stop sequentially to the closest vertex forward along the route
  let searchStart = 0
  const stopPositions = (route.stops || []).map((s) => {
    let bestIdx = searchStart
    let bestD = Infinity
    for (let i = searchStart; i < pts.length; i++) {
      const d = haversineKm(pts[i][0], pts[i][1], s.lat, s.lng)
      if (d < bestD) {
        bestD = d
        bestIdx = i
      }
    }
    searchStart = bestIdx
    return { order_id: s.order_id, locality: s.locality || s.delivery_address, arcFraction: cum[bestIdx] / totalLen }
  })

  return { pts, cum, totalLen, stopPositions }
}

function pointAtFraction(arc, f) {
  const target = Math.max(0, Math.min(1, f)) * arc.totalLen
  for (let i = 1; i < arc.cum.length; i++) {
    if (arc.cum[i] >= target) {
      const seg = arc.cum[i] - arc.cum[i - 1] || 1
      const frac = (target - arc.cum[i - 1]) / seg
      const p1 = arc.pts[i - 1]
      const p2 = arc.pts[i]
      return [p1[0] + (p2[0] - p1[0]) * frac, p1[1] + (p2[1] - p1[1]) * frac]
    }
  }
  return arc.pts[arc.pts.length - 1]
}

export default function SimulationPage() {
  const { addToast } = useToast()
  const [warehouses, setWarehouses] = useState([])
  const [routes, setRoutes] = useState([])
  const [simHistory, setSimHistory] = useState([])
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(2)
  const [progress, setProgress] = useState(0)
  // Map of vehicle_code -> frozen progress fraction when broken down
  const [brokenAt, setBrokenAt] = useState({})
  const rafRef = useRef(null)
  const lastRef = useRef(null)

  const loadSimData = async () => {
    const [wRes, rRes, sRes] = await Promise.all([
      api.get('/warehouses'),
      api.get('/routes'),
      api.get('/simulations'),
    ])
    setWarehouses(wRes.data.warehouses || [])
    setRoutes((rRes.data.routes || []).filter((r) => r.stop_count > 0))
    setSimHistory(sRes.data.simulations || [])
  }

  useEffect(() => { loadSimData() }, [])

  const routeArcs = useMemo(() => {
    const map = {}
    routes.forEach((r) => { map[r.vehicle_code] = buildRouteArc(r) })
    return map
  }, [routes])

  useEffect(() => {
    if (!playing) {
      lastRef.current = null
      if (rafRef.current) cancelAnimationFrame(rafRef.current)
      return
    }
    const durationMs = 60000
    const tick = (now) => {
      if (lastRef.current === null) lastRef.current = now
      const dt = now - lastRef.current
      lastRef.current = now
      setProgress((prev) => {
        const next = prev + (dt * speed) / durationMs
        if (next >= 1) {
          setPlaying(false)
          return 1
        }
        return next
      })
      rafRef.current = requestAnimationFrame(tick)
    }
    rafRef.current = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(rafRef.current)
  }, [playing, speed])

  const totalOrders = routes.reduce((s, r) => s + (r.stop_count || 0), 0)
  const totalDist = routes.reduce((s, r) => s + (r.distance_km || 0), 0).toFixed(1)
  const totalMins = routes.reduce((s, r) => Math.max(s, r.duration_min || 0), 0)

  const deliveredEvents = []
  let deliveredCount = 0
  const simTrucks = routes.map((r) => {
    const arc = routeArcs[r.vehicle_code]
    const frozenAt = brokenAt[r.vehicle_code]
    const isBroken = frozenAt !== undefined
    const effProg = isBroken ? Math.min(progress, frozenAt) : progress
    const pos = pointAtFraction(arc, effProg)

    arc.stopPositions.forEach((sp) => {
      if (effProg >= sp.arcFraction) {
        deliveredCount++
        deliveredEvents.push({
          time: sp.arcFraction,
          locality: sp.locality,
          order_id: sp.order_id,
          vehicle_code: r.vehicle_code,
        })
      }
    })
    return { vehicle_code: r.vehicle_code, color: isBroken ? '#DC2626' : r.color || '#203B32', position: pos, progress: effProg, isBroken }
  })

  deliveredEvents.sort((a, b) => b.time - a.time)
  const remaining = Math.max(0, totalOrders - deliveredCount)
  const estHours = Math.floor(totalMins / 60)
  const estMins = Math.round(totalMins % 60)
  const brokenCodes = Object.keys(brokenAt)

  const triggerSimBreakdown = () => {
    const target = routes.find((r) => brokenAt[r.vehicle_code] === undefined)
    if (!target) return
    setBrokenAt((prev) => ({ ...prev, [target.vehicle_code]: progress }))
    addToast(`SIMULATION: ${target.vehicle_code} halted at ${Math.round(progress * 100)}% — stops contributing deliveries until reset.`, 'warning')
  }

  const saveSnapshot = async () => {
    try {
      await api.post('/simulations', {
        label: `Sim ${Math.round(progress * 100)}% (${speed}×)`,
        speed_multiplier: speed,
        delivered_count: deliveredCount,
        total_orders: totalOrders,
        total_distance_km: Number(totalDist),
        events: deliveredEvents.slice(0, 20),
      })
      addToast('Simulation snapshot saved (real orders untouched).', 'success')
      loadSimData()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not save simulation snapshot.', 'error')
    }
  }

  const handleReset = () => {
    setPlaying(false)
    setProgress(0)
    setBrokenAt({})
  }

  if (routes.length === 0) {
    return <EmptyState icon={Truck} title="No routes to simulate" description="Run OR-Tools optimization on the Routes page first." />
  }

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl sm:text-3xl font-extrabold text-[var(--rm-text)] dark:text-white">Delivery simulation</h1>
            <span className="px-2.5 py-0.5 rounded-full text-xs font-extrabold bg-amber-100 text-amber-800 border border-amber-300">
              SIMULATION
            </span>
          </div>
          <p className="text-sm text-[#64746D] dark:text-[#AAB8B0]">Distance-proportional playback along route geometry · Isolated from live operational records</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button onClick={triggerSimBreakdown} className="rm-btn-secondary border-red-200 text-red-600 text-xs">
            <AlertTriangle className="w-4 h-4" /> Simulate breakdown
          </button>
          <button onClick={() => setPlaying((p) => !p)} className="rm-btn-primary px-5">
            {playing ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
            {playing ? 'Pause' : progress > 0 ? 'Resume' : 'Run simulation'}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <KpiCard icon={Package} label="Planned orders" value={totalOrders} accent="blue" />
        <KpiCard icon={Truck} label="Active trucks" value={routes.length - brokenCodes.length} sub={brokenCodes.length ? `${brokenCodes.length} halted` : ''} accent="green" />
        <KpiCard icon={RouteIcon} label="Route distance" value={`${totalDist} km`} accent="slate" />
        <KpiCard icon={Clock} label="Est. longest shift" value={`${estHours}h ${estMins}m`} accent="amber" />
      </div>

      <div className="grid lg:grid-cols-12 gap-5 min-w-0">
        <div className="lg:col-span-8 rm-card p-3 space-y-3 min-w-0">
          <RouteMap warehouses={warehouses} routes={routes} simulatedTrucks={simTrucks} height="420px" />
          <div className="flex flex-wrap items-center gap-2.5 px-1 pb-1">
            <button onClick={() => setPlaying((p) => !p)} aria-label={playing ? 'Pause' : 'Play'} className="w-10 h-10 rounded-xl bg-[#203B32] text-white flex items-center justify-center shrink-0">
              {playing ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
            </button>
            <button onClick={handleReset} aria-label="Reset simulation" className="p-2.5 rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50">
              <RotateCcw className="w-4 h-4" />
            </button>
            <span className="text-xs font-bold tabular-nums text-slate-600 w-10">{Math.round(progress * 100)}%</span>
            <input type="range" min={0} max={1} step={0.005} value={progress} onChange={(e) => setProgress(Number(e.target.value))} className="flex-1 min-w-[100px] accent-[#203B32]" />
            <div className="flex items-center gap-1 bg-slate-100 dark:bg-[#222F28] p-1 rounded-xl">
              {[1, 2, 5, 10].map((s) => (
                <button key={s} onClick={() => setSpeed(s)} className={`px-2 py-1 rounded-lg text-xs font-bold ${speed === s ? 'bg-white dark:bg-slate-700 text-[#203B32] dark:text-[#91B6A2] shadow-xs' : 'text-[#64746D] dark:text-[#AAB8B0]'}`}>
                  {s}×
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="lg:col-span-4 space-y-4 min-w-0">
          <div className="rm-card p-5 flex items-center gap-4">
            <div className="w-28 h-28 relative shrink-0">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={[{ name: 'Delivered', value: deliveredCount }, { name: 'Remaining', value: remaining }]} innerRadius={34} outerRadius={48} dataKey="value" startAngle={90} endAngle={-270} stroke="none">
                    <Cell fill="#203B32" />
                    <Cell fill="var(--rm-border)" />
                  </Pie>
                </PieChart>
              </ResponsiveContainer>
              <div className="absolute inset-0 flex flex-col items-center justify-center">
                <span className="text-xs font-extrabold">{deliveredCount}/{totalOrders}</span>
                <span className="text-[10px] text-[#64746D] dark:text-[#AAB8B0]">Sim. done</span>
              </div>
            </div>
            <div className="space-y-1.5 text-sm min-w-0">
              <div>
                <div className="text-xs text-[#64746D] dark:text-[#AAB8B0]">Simulated delivered</div>
                <div className="text-xl font-extrabold">{deliveredCount}</div>
              </div>
              <div>
                <div className="text-xs text-[#64746D] dark:text-[#AAB8B0]">Remaining</div>
                <div className="text-xl font-extrabold">{remaining}</div>
              </div>
            </div>
          </div>

          <div className="rm-card p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-extrabold text-[var(--rm-text)] dark:text-white">Simulated stop completions</h3>
              <button onClick={saveSnapshot} className="text-[11px] font-bold text-[#203B32] dark:text-[#91B6A2] hover:underline">Save snapshot</button>
            </div>
            <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
              {deliveredEvents.length === 0 ? (
                <p className="text-xs text-[#64746D] dark:text-[#AAB8B0]">Press Run simulation to start distance-based playback.</p>
              ) : (
                deliveredEvents.slice(0, 12).map((ev) => (
                  <div key={`${ev.order_id}-${ev.vehicle_code}`} className="flex items-center justify-between gap-2 text-xs">
                    <div className="flex items-center gap-2 min-w-0">
                      <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                      <div className="min-w-0">
                        <div className="font-bold truncate">{ev.locality}</div>
                        <div className="text-[11px] text-[#64746D] dark:text-[#AAB8B0]">{ev.order_id}</div>
                      </div>
                    </div>
                    <span className="px-2 py-0.5 rounded-lg bg-[#F0F2EC] dark:bg-[#222F28] text-[#203B32] dark:text-[#91B6A2] font-bold shrink-0">{ev.vehicle_code}</span>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="rm-card p-4 space-y-2">
            <h3 className="text-sm font-extrabold text-[var(--rm-text)] dark:text-white">Simulation history</h3>
            {simHistory.length === 0 ? (
              <p className="text-xs text-[#64746D] dark:text-[#AAB8B0]">No saved simulation snapshots yet.</p>
            ) : (
              <div className="space-y-1.5 max-h-36 overflow-y-auto text-xs">
                {simHistory.map((h) => (
                  <div key={h.id} className="flex items-center justify-between gap-2 p-2 rounded-lg bg-slate-50 dark:bg-[#222F28]/60">
                    <span className="font-semibold truncate">{h.label}</span>
                    <span className="text-[#64746D] dark:text-[#AAB8B0] shrink-0">{h.delivered_count}/{h.total_orders}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
