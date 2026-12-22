import React, { useEffect, useState } from 'react'
import { useParams, Link } from 'react-router-dom'
import { Building2, ArrowLeft, MapPin } from 'lucide-react'
import api from '../services/api'
import { RouteMap } from '../components/RouteMap'
import { StatusBadge } from '../components/UIComponents'
import { useAuth } from '../context/AuthContext'

const TABS = ['Overview', 'Orders', 'Fleet', 'Drivers', 'Trips', 'Routes', 'Inspections', 'Invoices', 'Reports']

export default function WarehouseDetailsPage() {
  const { warehouseId } = useParams()
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const visibleTabs = isAdmin ? TABS.filter((t) => t !== 'Invoices') : TABS
  const [tab, setTab] = useState('Overview')
  const [wh, setWh] = useState(null)
  const [orders, setOrders] = useState([])
  const [vehicles, setVehicles] = useState([])
  const [drivers, setDrivers] = useState([])
  const [trips, setTrips] = useState([])
  const [routes, setRoutes] = useState([])
  const [inspections, setInspections] = useState([])
  const [invoices, setInvoices] = useState([])
  const [report, setReport] = useState(null)

  useEffect(() => {
    api.get(`/warehouses/${warehouseId}`).then((r) => setWh(r.data.warehouse)).catch(() => setWh(null))
    api.get('/orders').then((r) => setOrders((r.data.orders || []).filter((o) => o.assigned_warehouse_id === warehouseId || o.warehouse_id === warehouseId))).catch(() => {})
    api.get('/vehicles').then((r) => setVehicles((r.data.vehicles || []).filter((v) => String(v.warehouse_id) === warehouseId))).catch(() => {})
    api.get('/drivers').then((r) => setDrivers((r.data.drivers || []).filter((d) => String(d.warehouse_id) === warehouseId))).catch(() => {})
    api.get(`/trips?warehouse_id=${warehouseId}`).then((r) => setTrips(r.data.trips || [])).catch(() => {})
    api.get('/routes').then((r) => setRoutes((r.data.routes || []).filter((rt) => String(rt.warehouse_id) === warehouseId))).catch(() => {})
    api.get('/inspections').then((r) => setInspections((r.data.inspections || []).filter((i) => String(i.warehouse_id) === warehouseId))).catch(() => {})
    if (!isAdmin) {
      api.get(`/invoices?warehouse_id=${warehouseId}`).then((r) => setInvoices(r.data.invoices || [])).catch(() => {})
    }
    api.get(`/reports/analytics?level=warehouse&warehouse_id=${warehouseId}`).then((r) => setReport(r.data)).catch(() => {})
  }, [warehouseId, isAdmin])

  if (!wh) {
    return <div className="rm-card p-6 text-sm text-[var(--rm-text-muted)]">Loading warehouse details...</div>
  }

  return (
    <div className="space-y-5 min-w-0">
      <div>
        <Link to="/warehouses" className="inline-flex items-center gap-1 text-xs font-semibold text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] mb-1">
          <ArrowLeft className="w-3.5 h-3.5" /> Back to Warehouses
        </Link>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl sm:text-3xl font-extrabold flex items-center gap-2"><Building2 className="w-7 h-7 text-[var(--rm-primary)]" /> {wh.name}</h1>
            <p className="text-sm text-[var(--rm-text-muted)] flex items-center gap-1"><MapPin className="w-3.5 h-3.5" /> {wh.address || wh.locality} ({wh.warehouse_code})</p>
          </div>
          <StatusBadge status={wh.status} />
        </div>
      </div>

      <div className="flex gap-1.5 overflow-x-auto pb-1">
        {visibleTabs.map((t) => (
          <button key={t} onClick={() => setTab(t)} className={`px-3 py-1.5 rounded-lg text-xs font-semibold whitespace-nowrap border ${tab === t ? 'bg-[var(--rm-primary)] text-[var(--rm-primary-contrast)] border-[var(--rm-primary)]' : 'bg-[var(--rm-surface)] text-[var(--rm-text)] border-[var(--rm-border)]'}`}>
            {t}
          </button>
        ))}
      </div>

      {tab === 'Overview' && (
        <div className="grid lg:grid-cols-12 gap-5">
          <div className="lg:col-span-5 rm-card p-5 grid grid-cols-2 gap-3 text-xs">
            <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Capacity</div><div className="font-extrabold text-base">{Number(wh.storage_capacity_kg || 0).toLocaleString()} kg</div></div>
            <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Vehicles</div><div className="font-extrabold text-base">{vehicles.length}</div></div>
            <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Drivers</div><div className="font-extrabold text-base">{drivers.length}</div></div>
            <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Orders / Trips</div><div className="font-extrabold text-base">{orders.length} / {trips.length}</div></div>
            <div className="col-span-2 pt-2 text-[var(--rm-text-muted)]">Contact: {wh.contact_phone || '—'} · Managers: {(wh.assigned_managers || []).join(', ') || '—'}</div>
          </div>
          <div className="lg:col-span-7 rm-card p-3">
            <RouteMap warehouses={[wh]} orders={orders} routes={routes} height="280px" />
          </div>
        </div>
      )}

      {tab === 'Orders' && <SimpleTable rows={orders} empty="No orders linked to this warehouse." cols={[['Order', (o) => o.order_id], ['Customer', (o) => o.customer_name], ['Weight', (o) => `${o.weight_kg} kg`], ['Status', (o) => <StatusBadge status={o.status} />]]} />}
      {tab === 'Fleet' && <SimpleTable rows={vehicles} empty="No vehicles assigned to this warehouse." cols={[['Code', (v) => v.vehicle_code], ['Reg #', (v) => v.registration_number], ['Capacity', (v) => `${v.max_weight_kg} kg`], ['Status', (v) => <StatusBadge status={v.status} />]]} />}
      {tab === 'Drivers' && <SimpleTable rows={drivers} empty="No drivers assigned to this warehouse." cols={[['Name', (d) => <Link className="text-[var(--rm-primary)] font-bold hover:underline" to={`/drivers/${d.id}`}>{d.name}</Link>], ['Licence', (d) => d.licence_number], ['Verified', (d) => <StatusBadge status={d.verification_status} />], ['Status', (d) => <StatusBadge status={d.availability} />]]} />}
      {tab === 'Trips' && <SimpleTable rows={trips} empty="No trips for this warehouse." cols={[['Trip', (t) => t.trip_code], ['Date', (t) => t.scheduled_date], ['Weight', (t) => `${t.total_weight_kg} kg`], ['Status', (t) => <StatusBadge status={t.status} />]]} />}
      {tab === 'Routes' && <SimpleTable rows={routes} empty="No saved routes for this warehouse." cols={[['Vehicle', (r) => r.vehicle_code], ['Stops', (r) => r.stop_count], ['Distance', (r) => `${r.distance_km} km`], ['Status', (r) => <StatusBadge status={r.status} />]]} />}
      {tab === 'Inspections' && <SimpleTable rows={inspections} empty="No inspections for this warehouse." cols={[['Vehicle', (i) => i.vehicle_code], ['Stage', (i) => i.stage], ['Condition', (i) => i.condition], ['Status', (i) => <StatusBadge status={i.verification_status} />]]} />}
      {!isAdmin && tab === 'Invoices' && <SimpleTable rows={invoices} empty="No invoices for this warehouse." cols={[['Invoice', (i) => i.invoice_number], ['Type', (i) => i.invoice_type], ['Total', (i) => `₹${i.total_amount}`], ['Tolls', (i) => i.toll_charges != null ? `₹${i.toll_charges}` : 'Unavailable']]} />}
      {tab === 'Reports' && (
        <div className="rm-card p-5 grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
          <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Orders</div><div className="font-extrabold text-base">{report?.metrics?.total_orders ?? 0}</div></div>
          <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Delivered / Failed</div><div className="font-extrabold text-base">{report?.metrics?.completed_deliveries ?? 0} / {report?.metrics?.failed_deliveries ?? 0}</div></div>
          <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Distance</div><div className="font-extrabold text-base">{report?.metrics?.total_distance_km ?? 0} km</div></div>
          <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Total Cost</div><div className="font-extrabold text-base">₹{report?.metrics?.total_transportation_cost ?? 0}</div></div>
        </div>
      )}
    </div>
  )
}

function SimpleTable({ rows, cols, empty }) {
  if (!rows.length) return <div className="rm-card p-6 text-sm text-[var(--rm-text-muted)]">{empty}</div>
  return (
    <div className="rm-card overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="bg-[var(--rm-surface-alt)] text-xs uppercase text-[var(--rm-text-muted)]">
          <tr>{cols.map(([h]) => <th key={h} className="px-4 py-2.5 text-left">{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-[var(--rm-border)]">
          {rows.map((r, i) => (
            <tr key={r.id || r.order_id || i}>
              {cols.map(([h, fn]) => <td key={h} className="px-4 py-2.5 text-xs">{fn(r)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
