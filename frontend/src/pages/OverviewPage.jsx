import React, { useEffect, useState, useCallback } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Eye, Truck, MapPin, Package, CheckCircle2, AlertTriangle, ClipboardCheck } from 'lucide-react'
import api from '../services/api'
import { useToast } from '../context/ToastContext'
import { RouteMap } from '../components/RouteMap'
import { StatusBadge, EmptyState } from '../components/UIComponents'

export default function OverviewPage() {
  const [params] = useSearchParams()
  const { addToast } = useToast()
  const [trips, setTrips] = useState([])
  const [warehouses, setWarehouses] = useState([])
  const [selectedId, setSelectedId] = useState('')
  const [detail, setDetail] = useState(null)
  const [filters, setFilters] = useState({ warehouse_id: '', status: '', scheduled_date: '', trip_code: params.get('trip_id') || '' })

  const loadList = useCallback(async () => {
    try {
      const qs = new URLSearchParams()
      Object.entries(filters).forEach(([k, v]) => { if (v) qs.set(k, v) })
      const [tRes, wRes] = await Promise.all([
        api.get(`/trips?${qs.toString()}`),
        api.get('/warehouses'),
      ])
      const list = tRes.data.trips || []
      setTrips(list)
      setWarehouses(wRes.data.warehouses || [])
      if (list.length > 0 && !selectedId) setSelectedId(list[0].id)
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not load trips.', 'error')
    }
  }, [filters, selectedId, addToast])

  useEffect(() => { loadList() }, [loadList])

  useEffect(() => {
    if (!selectedId) { setDetail(null); return }
    api.get(`/trips/${selectedId}`)
      .then((res) => setDetail(res.data.trip))
      .catch(() => setDetail(null))
  }, [selectedId])

  const orders = detail?.orders || []
  const doneCount = orders.filter((o) => o.status === 'delivered' || o.status === 'otp_verified').length
  const failedCount = orders.filter((o) => o.status === 'failed').length
  const remCount = Math.max(0, orders.length - doneCount - failedCount)
  const pct = orders.length ? Math.round(((doneCount + failedCount) / orders.length) * 100) : 0

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold flex items-center gap-2"><Eye className="w-7 h-7 text-[var(--rm-primary)]" /> Trip Overview</h1>
          <p className="text-sm text-[var(--rm-text-muted)]">Detailed monitoring for a specific trip, vehicle, route, stops, and delivery progress.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <select className="rm-input w-auto text-xs" value={filters.warehouse_id} onChange={(e) => setFilters({ ...filters, warehouse_id: e.target.value })}>
            <option value="">All warehouses</option>
            {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
          <select className="rm-input w-auto text-xs" value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value })}>
            <option value="">All statuses</option>
            <option value="draft">Draft</option>
            <option value="planned">Planned</option>
            <option value="dispatched">Dispatched</option>
            <option value="in_transit">In Transit</option>
            <option value="returning_to_warehouse">Returning</option>
            <option value="vehicle_submitted">Vehicle Submitted</option>
            <option value="awaiting_final_inspection">Awaiting Final Inspection</option>
            <option value="completed">Completed</option>
          </select>
          <input type="date" className="rm-input w-auto text-xs" value={filters.scheduled_date} onChange={(e) => setFilters({ ...filters, scheduled_date: e.target.value })} />
          <input className="rm-input w-36 text-xs" placeholder="Trip ID" value={filters.trip_code} onChange={(e) => setFilters({ ...filters, trip_code: e.target.value })} />
        </div>
      </div>

      {trips.length === 0 ? (
        <EmptyState icon={Eye} title="No trips match these filters" description="Create a trip from the Orders page by selecting eligible orders, a truck, and an approved driver." />
      ) : (
        <div className="grid lg:grid-cols-12 gap-5 min-w-0">
          <div className="lg:col-span-4 rm-card divide-y divide-[var(--rm-border)] max-h-[640px] overflow-y-auto">
            {trips.map((t) => (
              <button
                key={t.id}
                onClick={() => setSelectedId(t.id)}
                className={`w-full text-left p-4 transition ${selectedId === t.id ? 'bg-[var(--rm-surface-alt)]' : 'hover:bg-[var(--rm-surface-alt)]/50'}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-extrabold text-sm">{t.trip_code}</span>
                  <StatusBadge status={t.status} />
                </div>
                <div className="text-xs text-[var(--rm-text-muted)] mt-1">
                  {t.warehouse_name || '—'} · {t.vehicle_registration || t.vehicle_code || 'Unassigned'} · {t.driver_name || 'No driver'}
                </div>
                <div className="text-xs text-[var(--rm-text-muted)] mt-0.5">{t.order_ids?.length || 0} orders · {t.total_weight_kg || 0} kg · {t.scheduled_date}</div>
              </button>
            ))}
          </div>

          <div className="lg:col-span-8 space-y-5 min-w-0">
            {detail && (
              <>
                <div className="rm-card p-5 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <h2 className="text-xl font-extrabold">{detail.trip_code}</h2>
                      <p className="text-xs text-[var(--rm-text-muted)]">
                        Warehouse: {detail.warehouse?.name || '—'} · Truck: {detail.vehicle?.registration_number || '—'} · Driver: {detail.driver?.name || '—'}
                      </p>
                    </div>
                    <StatusBadge status={detail.status} />
                  </div>

                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                    <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Cargo / Capacity</div><div className="font-extrabold text-sm mt-0.5">{detail.total_weight_kg || 0} / {detail.vehicle?.max_weight_kg || 0} kg</div></div>
                    <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Stops Done / Left / Fail</div><div className="font-extrabold text-sm mt-0.5">{doneCount} / {remCount} / {failedCount}</div></div>
                    <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Distance / Fuel</div><div className="font-extrabold text-sm mt-0.5">{detail.distance_km ?? 0} km · {detail.fuel_consumption_l ?? 0} L</div></div>
                    <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Cost / Tolls</div><div className="font-extrabold text-sm mt-0.5">₹{detail.estimated_cost ?? 0} · {detail.toll_charges != null ? `₹${detail.toll_charges}` : 'Toll N/A'}</div></div>
                  </div>

                  <div className="space-y-1">
                    <div className="flex justify-between text-xs font-semibold"><span>Trip progress</span><span>{pct}%</span></div>
                    <div className="h-2 rounded-full bg-[var(--rm-surface-alt)] overflow-hidden">
                      <div className="h-full bg-[var(--rm-primary)]" style={{ width: `${pct}%` }} />
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-3 text-xs text-[var(--rm-text-muted)]">
                    <span className="inline-flex items-center gap-1"><Truck className="w-3.5 h-3.5" /> Vehicle: <b>{detail.vehicle?.status || '—'}</b></span>
                    <span className="inline-flex items-center gap-1"><ClipboardCheck className="w-3.5 h-3.5" /> Goods Verified: <b>{detail.goods_verified ? 'Yes' : detail.goods_discrepancy_reported ? 'Discrepancy' : 'Pending'}</b></span>
                    <span className="inline-flex items-center gap-1"><AlertTriangle className="w-3.5 h-3.5" /> Breakdowns: <b>{detail.breakdowns?.length || 0}</b></span>
                    <span className="inline-flex items-center gap-1"><MapPin className="w-3.5 h-3.5" /> Tolls: <b>{detail.toll_charges != null ? `₹${detail.toll_charges} (verified)` : 'Toll information unavailable'}</b></span>
                  </div>
                </div>

                <div className="rm-card p-4">
                  <RouteMap
                    warehouses={detail.warehouse ? [detail.warehouse] : []}
                    orders={orders}
                    routes={detail.route ? [detail.route] : []}
                    height="320px"
                  />
                </div>

                <div className="rm-card overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="bg-[var(--rm-surface-alt)] text-xs uppercase text-[var(--rm-text-muted)]">
                      <tr>
                        <th className="px-4 py-2.5 text-left">Order</th>
                        <th className="px-4 py-2.5 text-left">Customer</th>
                        <th className="px-4 py-2.5 text-left">Cargo</th>
                        <th className="px-4 py-2.5 text-right">Weight</th>
                        <th className="px-4 py-2.5 text-left">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--rm-border)]">
                      {orders.map((o) => (
                        <tr key={o.order_id}>
                          <td className="px-4 py-2.5 font-bold">{o.order_id}</td>
                          <td className="px-4 py-2.5 text-xs">{o.customer_name}<div className="text-[var(--rm-text-muted)]">{o.delivery_address}</div></td>
                          <td className="px-4 py-2.5 text-xs"><Package className="w-3 h-3 inline mr-1" />{o.product_name || o.category}</td>
                          <td className="px-4 py-2.5 text-right text-xs font-semibold">{o.weight_kg} kg</td>
                          <td className="px-4 py-2.5"><StatusBadge status={o.status} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {detail.events?.length > 0 && (
                  <div className="rm-card p-4 space-y-2">
                    <h3 className="text-sm font-extrabold flex items-center gap-1.5"><CheckCircle2 className="w-4 h-4 text-[var(--rm-primary)]" /> Trip Timeline</h3>
                    <div className="space-y-1.5 max-h-48 overflow-y-auto text-xs">
                      {detail.events.map((ev) => (
                        <div key={ev.id} className="flex justify-between gap-2 py-1 border-b border-[var(--rm-border)]/50">
                          <span><b>{ev.actor_name}:</b> {ev.summary}</span>
                          <span className="text-[var(--rm-text-muted)] shrink-0">{String(ev.created_at || '').slice(11, 16)}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
