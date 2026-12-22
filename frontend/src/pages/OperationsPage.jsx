import React, { useEffect, useState } from 'react'
import { Radio, Coffee, ArrowLeftRight, CheckCircle2, XCircle, RefreshCw } from 'lucide-react'
import api from '../services/api'
import { StatusBadge } from '../components/UIComponents'
import { RouteMap } from '../components/RouteMap'
import { useToast } from '../context/ToastContext'

export default function OperationsPage() {
  const { addToast } = useToast()
  const [tab, setTab] = useState('tracking')
  const [tracking, setTracking] = useState([])
  const [browserNote, setBrowserNote] = useState('')
  const [rests, setRests] = useState([])
  const [handovers, setHandovers] = useState([])

  const load = async () => {
    try {
      const [tr, rs, ho] = await Promise.all([
        api.get('/tracking/live'),
        api.get('/rest-requests'),
        api.get('/handovers'),
      ])
      setTracking(tr.data.vehicles || [])
      setBrowserNote(tr.data.browser_note || '')
      setRests(rs.data.rest_requests || [])
      setHandovers(ho.data.handovers || [])
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not load live operations.', 'error')
    }
  }

  useEffect(() => {
    load()
    const timer = setInterval(() => {
      if (tab === 'tracking') api.get('/tracking/live').then((r) => setTracking(r.data.vehicles || [])).catch(() => {})
    }, 15000)
    return () => clearInterval(timer)
  }, [tab])

  const decideRest = async (id, status) => {
    try {
      await api.patch(`/rest-requests/${id}/decision`, { status })
      addToast(`Rest request ${status}.`, 'success')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Action failed.', 'error')
    }
  }

  const confirmHandover = async (id) => {
    try {
      await api.post(`/handovers/${id}/confirm`, { notes: 'Confirmed by operations desk.' })
      addToast('Physical cargo handover confirmed.', 'success')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not confirm handover.', 'error')
    }
  }

  const trackingOrders = tracking
    .filter((t) => t.last_location)
    .map((t) => ({
      id: t.route_id,
      order_id: t.vehicle_code,
      customer_name: `${t.driver_name} (${t.is_stale ? 'STALE' : 'LIVE'})`,
      locality: t.warehouse_name,
      lat: t.last_location.lat,
      lng: t.last_location.lng,
      weight_kg: 0,
      status: t.is_stale ? 'pending' : 'in_transit',
    }))

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl sm:text-3xl font-bold text-[var(--rm-text)]">Tracking, Rest & Handovers</h1>
          <p className="text-sm text-[var(--rm-text-muted)]">Real device geolocation (with driver consent), planned/safety breaks, and physical cargo transfers</p>
        </div>
        <button onClick={load} className="rm-btn-secondary py-2 text-xs">
          <RefreshCw className="w-3.5 h-3.5" /> Refresh
        </button>
      </div>

      <div className="flex flex-wrap gap-1.5 border-b border-[var(--rm-border)] pb-2">
        {[
          { id: 'tracking', label: `Live Tracking (${tracking.length})`, icon: Radio },
          { id: 'rest', label: `Rest Requests (${rests.filter((r) => r.status === 'pending').length} pending)`, icon: Coffee },
          { id: 'handovers', label: `Cargo Handovers (${handovers.filter((h) => h.status === 'pending').length} pending)`, icon: ArrowLeftRight },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold transition ${
              tab === t.id ? 'bg-[var(--rm-primary)] text-[var(--rm-primary-contrast)]' : 'text-[var(--rm-text-muted)] hover:bg-[var(--rm-surface-alt)] hover:text-[var(--rm-text)]'
            }`}
          >
            <t.icon className="w-3.5 h-3.5" /> {t.label}
          </button>
        ))}
      </div>

      {tab === 'tracking' && (
        <div className="space-y-4">
          <div className="p-3 rounded-xl bg-[var(--rm-info-bg)] border border-[var(--rm-border)] text-xs text-[var(--rm-info-text)]">
            {browserNote || 'Updates come exclusively from drivers’ browser geolocation with explicit consent during active trips.'}
          </div>
          <div className="grid lg:grid-cols-12 gap-5 min-w-0">
            <div className="lg:col-span-7 rm-card p-3 min-w-0">
              <RouteMap orders={trackingOrders} height="380px" />
            </div>
            <div className="lg:col-span-5 rm-card p-4 space-y-3 min-w-0">
              <h2 className="font-bold text-sm text-[var(--rm-text)]">Active Dispatched Vehicles</h2>
              {tracking.length === 0 ? (
                <p className="text-xs text-[var(--rm-text-muted)]">No active dispatched or in-transit trips right now.</p>
              ) : (
                tracking.map((v) => (
                  <div key={v.route_id} className="p-3 rounded-lg border border-[var(--rm-border)] bg-[var(--rm-bg)] text-xs space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-[var(--rm-text)]">{v.vehicle_code} · {v.driver_name}</span>
                      <StatusBadge status={v.is_stale ? 'pending' : 'in_transit'} />
                    </div>
                    <div className="text-[var(--rm-text-muted)]">{v.warehouse_name} · Stops: {v.stops_completed}/{v.stops_total}</div>
                    <div className="text-[var(--rm-text-muted)]">
                      {v.last_location
                        ? `Last GPS: ${v.last_location.lat.toFixed(4)}, ${v.last_location.lng.toFixed(4)} (${v.age_seconds}s ago${v.is_stale ? ' — STALE' : ''})`
                        : 'Awaiting driver geolocation permission & ping'}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {tab === 'rest' && (
        <div className="rm-card overflow-x-auto">
          <table className="w-full text-sm min-w-[680px]">
            <thead className="bg-[var(--rm-surface-alt)] text-xs font-bold text-[var(--rm-text)] border-b border-[var(--rm-border)]">
              <tr>
                <th className="px-4 py-3 text-left">Driver</th>
                <th className="px-4 py-3 text-left">Duration</th>
                <th className="px-4 py-3 text-left">Type / Reason</th>
                <th className="px-4 py-3 text-left">Status</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--rm-border)]">
              {rests.length === 0 ? (
                <tr><td colSpan={5} className="px-4 py-6 text-center text-xs text-[var(--rm-text-muted)]">No driver rest requests recorded yet.</td></tr>
              ) : (
                rests.map((r) => (
                  <tr key={r.id}>
                    <td className="px-4 py-3 font-semibold text-[var(--rm-text)]">{r.driver_name} ({r.driver_code})</td>
                    <td className="px-4 py-3 text-xs">{r.duration_minutes} min</td>
                    <td className="px-4 py-3 text-xs text-[var(--rm-text-muted)]">{r.safety_critical ? 'SAFETY STOP: ' : ''}{r.reason}</td>
                    <td className="px-4 py-3"><StatusBadge status={r.status === 'approved' ? 'active' : r.status} /></td>
                    <td className="px-4 py-3 text-right">
                      {r.status === 'pending' ? (
                        <div className="inline-flex gap-1.5">
                          <button onClick={() => decideRest(r.id, 'approved')} className="rm-btn-primary py-1.5 px-2.5 text-xs"><CheckCircle2 className="w-3 h-3" /> Approve</button>
                          <button onClick={() => decideRest(r.id, 'rejected')} className="rm-btn-secondary py-1.5 px-2.5 text-xs text-[var(--rm-danger-text)]"><XCircle className="w-3 h-3" /> Reject</button>
                        </div>
                      ) : <span className="text-xs text-[var(--rm-text-muted)]">{r.reviewed_by || '—'}</span>}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'handovers' && (
        <div className="rm-card overflow-x-auto">
          <table className="w-full text-sm min-w-[660px]">
            <thead className="bg-[var(--rm-surface-alt)] text-xs font-bold text-[var(--rm-text)] border-b border-[var(--rm-border)]">
              <tr>
                <th className="px-4 py-3 text-left">Transfer</th>
                <th className="px-4 py-3 text-left">Orders</th>
                <th className="px-4 py-3 text-left">Status</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--rm-border)]">
              {handovers.length === 0 ? (
                <tr><td colSpan={4} className="px-4 py-6 text-center text-xs text-[var(--rm-text-muted)]">No cargo handovers required right now.</td></tr>
              ) : (
                handovers.map((h) => (
                  <tr key={h.id}>
                    <td className="px-4 py-3 font-semibold text-[var(--rm-text)]">{h.from_vehicle_code} → {h.to_vehicle_code}</td>
                    <td className="px-4 py-3 text-xs text-[var(--rm-text-muted)]">{(h.order_ids || []).join(', ')}</td>
                    <td className="px-4 py-3"><StatusBadge status={h.status === 'confirmed' ? 'active' : 'pending'} /></td>
                    <td className="px-4 py-3 text-right">
                      {h.status === 'pending' ? (
                        <button onClick={() => confirmHandover(h.id)} className="rm-btn-primary py-1.5 px-3 text-xs">Confirm Physical Transfer</button>
                      ) : <span className="text-xs text-[var(--rm-text-muted)]">Confirmed by {h.confirmed_by}</span>}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
