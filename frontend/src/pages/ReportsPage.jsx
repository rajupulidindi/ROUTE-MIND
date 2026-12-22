import React, { useEffect, useState, useCallback } from 'react'
import { Download, Printer, PackageCheck, Route as RouteIcon, IndianRupee, Fuel } from 'lucide-react'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend } from 'recharts'
import api from '../services/api'
import { KpiCard, StatusBadge } from '../components/UIComponents'
import { useToast } from '../context/ToastContext'

export default function ReportsPage() {
  const { addToast } = useToast()
  const [level, setLevel] = useState('overall')
  const [warehouseId, setWarehouseId] = useState('')
  const [tripId, setTripId] = useState('')
  const [warehouses, setWarehouses] = useState([])
  const [trips, setTrips] = useState([])
  const [data, setData] = useState(null)
  const [downloading, setDownloading] = useState('')

  useEffect(() => {
    api.get('/warehouses').then((r) => setWarehouses(r.data.warehouses || [])).catch(() => {})
    api.get('/trips').then((r) => setTrips(r.data.trips || [])).catch(() => {})
  }, [])

  const load = useCallback(async () => {
    const qs = new URLSearchParams({ level })
    if (level === 'warehouse' && warehouseId) qs.set('warehouse_id', warehouseId)
    if (level === 'trip' && tripId) qs.set('trip_id', tripId)
    try {
      const res = await api.get(`/reports/analytics?${qs.toString()}`)
      setData(res.data)
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not load report data.', 'error')
    }
  }, [level, warehouseId, tripId, addToast])

  useEffect(() => { load() }, [load])

  const downloadBlob = async (format) => {
    setDownloading(format)
    try {
      const qs = new URLSearchParams({ level })
      if (level === 'warehouse' && warehouseId) qs.set('warehouse_id', warehouseId)
      if (level === 'trip' && tripId) qs.set('trip_id', tripId)
      const res = await api.get(`/reports/export/${format}?${qs.toString()}`, { responseType: 'blob' })
      const url = window.URL.createObjectURL(new Blob([res.data]))
      const link = document.createElement('a')
      link.href = url
      link.download = `routemind_report_${level}.${format}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)
      addToast(`${format.toUpperCase()} report downloaded.`, 'success')
    } catch {
      addToast(`Failed to download ${format.toUpperCase()} report.`, 'error')
    } finally {
      setDownloading('')
    }
  }

  const m = data?.metrics || {}
  const run = data?.latest_run
  const b = run?.baseline_summary || {}
  const s = run?.summary || {}
  const assumptions = data?.assumptions || {}

  // NO CO2 / carbon emissions in chart or tables
  const compareChart = [
    { metric: 'Distance (km)', Baseline: b.total_distance_km || 0, Optimized: s.total_distance_km || 0 },
    { metric: 'Fuel (L)', Baseline: b.total_fuel_l || 0, Optimized: s.total_fuel_l || 0 },
  ]

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-4 no-print">
        <div className="min-w-0">
          <h1 className="text-2xl sm:text-3xl font-extrabold">Reports</h1>
          <p className="text-sm text-[var(--rm-text-muted)]">Generated: {data?.generated_at_ist || '—'} · Level: {level}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <select className="rm-input w-auto text-xs" value={level} onChange={(e) => setLevel(e.target.value)}>
            <option value="overall">Overall (all warehouses)</option>
            <option value="warehouse">Warehouse report</option>
            <option value="trip">Individual trip report</option>
          </select>
          {level === 'warehouse' && (
            <select className="rm-input w-auto text-xs" value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)}>
              <option value="">Select warehouse</option>
              {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
          )}
          {level === 'trip' && (
            <select className="rm-input w-auto text-xs" value={tripId} onChange={(e) => setTripId(e.target.value)}>
              <option value="">Select trip</option>
              {trips.map((t) => <option key={t.id} value={t.id}>{t.trip_code}</option>)}
            </select>
          )}
          <button onClick={() => downloadBlob('csv')} disabled={downloading === 'csv'} className="rm-btn-secondary py-2 px-3 text-xs"><Download className="w-3.5 h-3.5" /> CSV</button>
          <button onClick={() => window.print()} className="rm-btn-secondary py-2 px-3 text-xs"><Printer className="w-3.5 h-3.5" /> Print</button>
          <button onClick={() => downloadBlob('pdf')} disabled={downloading === 'pdf'} className="rm-btn-primary py-2 px-3 text-xs"><Download className="w-3.5 h-3.5" /> PDF</button>
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard icon={PackageCheck} label="Total orders" value={m.total_orders ?? 0} sub={`${m.completed_deliveries ?? 0} delivered · ${m.failed_deliveries ?? 0} failed · ${m.pending_deliveries ?? 0} pending`} accent="blue" />
        <KpiCard icon={RouteIcon} label="Distance & trips" value={`${m.total_distance_km ?? 0} km`} sub={`${m.total_trips ?? 0} trip(s)`} accent="slate" />
        <KpiCard icon={Fuel} label="Est. fuel & cost" value={`${m.total_fuel_l ?? 0} L`} sub={`₹${Number(m.total_fuel_cost || 0).toLocaleString('en-IN')}`} accent="amber" />
        <KpiCard
          icon={IndianRupee}
          label="Transportation cost"
          value={`₹${Number(m.total_transportation_cost || 0).toLocaleString('en-IN')}`}
          sub={m.total_toll_charges != null ? `Tolls: ₹${m.total_toll_charges}` : 'Toll information unavailable'}
          accent="green"
        />
      </div>

      <div className="grid lg:grid-cols-12 gap-5 min-w-0">
        <div className="lg:col-span-7 rm-card p-5 space-y-3 min-w-0">
          <h2 className="text-base font-extrabold">Baseline vs OR-Tools (Distance &amp; Fuel)</h2>
          <div className="h-60">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={compareChart}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--rm-border)" vertical={false} />
                <XAxis dataKey="metric" tick={{ fill: 'var(--rm-text-muted)', fontSize: 12 }} stroke="var(--rm-border)" />
                <YAxis tick={{ fill: 'var(--rm-text-muted)', fontSize: 12 }} stroke="var(--rm-border)" />
                <Tooltip contentStyle={{ backgroundColor: 'var(--rm-surface)', borderColor: 'var(--rm-border)', color: 'var(--rm-text)', borderRadius: 12 }} />
                <Legend formatter={(value) => <span style={{ color: 'var(--rm-text)', fontWeight: 600 }}>{value}</span>} />
                <Bar dataKey="Baseline" fill="#64748B" radius={[8, 8, 0, 0]} />
                <Bar dataKey="Optimized" fill="#3B5C4E" radius={[8, 8, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="lg:col-span-5 rm-card p-5 space-y-2 text-xs text-[var(--rm-text-muted)]">
          <h3 className="text-sm font-extrabold text-[var(--rm-text)]">Assumptions &amp; Toll Policy</h3>
          <p>• <b>Fuel consumption:</b> {assumptions.fuel_consumption_formula}</p>
          <p>• <b>Fuel cost:</b> {assumptions.fuel_cost_formula}</p>
          <p>• <b>Operating cost:</b> {assumptions.non_fuel_operating_cost}</p>
          <p>• <b>Lease vs incremental:</b> {assumptions.lease_vs_incremental}</p>
          <p>• <b>Tolls:</b> {assumptions.toll_policy}</p>
        </div>
      </div>

      <div className="rm-card overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-[var(--rm-surface-alt)] text-xs uppercase text-[var(--rm-text-muted)]">
            <tr><th className="px-4 py-2.5 text-left">Trip</th><th className="px-4 py-2.5 text-left">Vehicle</th><th className="px-4 py-2.5 text-right">Dist (km)</th><th className="px-4 py-2.5 text-right">Fuel (L)</th><th className="px-4 py-2.5 text-right">Tolls</th><th className="px-4 py-2.5 text-right">Cost (INR)</th><th className="px-4 py-2.5 text-left">Status</th></tr>
          </thead>
          <tbody className="divide-y divide-[var(--rm-border)]">
            {(data?.routes || []).length === 0 ? (
              <tr><td colSpan={7} className="px-4 py-6 text-center text-xs text-[var(--rm-text-muted)]">No route records match this filter.</td></tr>
            ) : (
              data.routes.map((r) => (
                <tr key={r.id}>
                  <td className="px-4 py-2.5 font-bold">{r.trip_code || '—'}</td>
                  <td className="px-4 py-2.5 text-xs">{r.vehicle_code} · {r.driver_name}</td>
                  <td className="px-4 py-2.5 text-right text-xs">{r.distance_km}</td>
                  <td className="px-4 py-2.5 text-right text-xs">{r.fuel_consumption_l}</td>
                  <td className="px-4 py-2.5 text-right text-xs">{r.toll_charges != null ? `₹${r.toll_charges}` : 'Unavailable'}</td>
                  <td className="px-4 py-2.5 text-right font-semibold text-xs">₹{r.incremental_trip_cost}</td>
                  <td className="px-4 py-2.5"><StatusBadge status={r.status} /></td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
