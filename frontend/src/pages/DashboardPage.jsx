import React, { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Building2, Truck, Package, Weight, Route as RouteIcon, Fuel, IndianRupee,
  Plus, Upload, PlayCircle, FileBarChart, Clock, Users, ClipboardCheck,
  AlertTriangle, UserCheck,
} from 'lucide-react'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Cell } from 'recharts'
import api from '../services/api'
import { useAuth } from '../context/AuthContext'
import { KpiCard } from '../components/UIComponents'
import { RouteMap } from '../components/RouteMap'
import { TruckIllustration } from '../components/TruckIllustration'

export default function DashboardPage() {
  const { company, user } = useAuth()
  const [summary, setSummary] = useState(null)
  const [warehouses, setWarehouses] = useState([])
  const [orders, setOrders] = useState([])
  const [routes, setRoutes] = useState([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    Promise.all([
      api.get('/dashboard/summary'),
      api.get('/warehouses'),
      api.get('/orders'),
      api.get('/routes'),
    ])
      .then(([sRes, wRes, oRes, rRes]) => {
        setSummary(sRes.data)
        setWarehouses(wRes.data.warehouses || [])
        setOrders(oRes.data.orders || [])
        setRoutes(rRes.data.routes || [])
      })
      .catch(() => {})
      .finally(() => setLoading(false))
  }, [])

  const k = summary?.kpis || {}
  const whStats = summary?.warehouse_performance || []
  const vehUtil = summary?.vehicle_utilization || []
  const activities = summary?.recent_activities || []
  const approx = routes.some((r) => r.is_approximate_geometry)
  const hasPlan = Boolean(summary?.latest_run)
  const suppressed = Boolean(k.savings_suppressed)
  const todayStr = new Date().toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })

  if (loading) {
    return <div className="rm-card p-8 text-center text-sm text-[var(--rm-text-muted)]">Loading dashboard metrics...</div>
  }

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-[var(--rm-text)] tracking-tight">Dashboard</h1>
          <p className="text-sm text-[var(--rm-text-muted)] mt-0.5">{company?.name || 'Platform'} · {todayStr}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/orders" className="rm-btn-secondary py-2 px-4 text-sm"><Plus className="w-4 h-4" /> Orders</Link>
          <Link to="/routes" className="rm-btn-primary py-2 px-4 text-sm"><RouteIcon className="w-4 h-4" /> Plan routes</Link>
        </div>
      </div>

      {/* Primary KPI Row (every card clickable -> filtered operational page) */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Link to="/warehouses" className="block"><KpiCard icon={Building2} label="Warehouses" value={k.total_warehouses ?? 0} sub={`${whStats.filter((w) => w.status === 'active').length} active`} accent="blue" /></Link>
        <Link to="/fleet" className="block"><KpiCard icon={Truck} label="Available trucks" value={`${k.available_vehicles ?? 0}/${k.total_vehicles ?? 0}`} sub={`${k.active_vehicles ?? 0} on delivery · ${k.breakdown_vehicles ?? 0} breakdown`} accent="green" /></Link>
        <Link to="/orders" className="block"><KpiCard icon={Package} label="Pending orders" value={k.pending_orders ?? 0} sub={`${k.assigned_orders ?? 0} assigned · ${k.completed_deliveries ?? 0} delivered · ${k.failed_deliveries ?? 0} failed`} accent="amber" /></Link>
        <Link to="/overview" className="block"><KpiCard icon={Weight} label="Active trips" value={k.active_trips ?? 0} sub={`${k.completed_trips ?? 0} completed · ${Number(k.total_cargo_weight_kg || 0).toLocaleString()} kg`} accent="slate" /></Link>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Link to="/drivers" className="block"><KpiCard icon={Users} label="Drivers" value={k.total_drivers ?? 0} sub={`${k.available_drivers ?? 0} available · ${k.drivers_on_trip ?? 0} on trip · ${k.drivers_on_rest ?? 0} resting`} accent="blue" /></Link>
        <Link to="/inspections" className="block"><KpiCard icon={ClipboardCheck} label="Pending inspections" value={k.pending_inspections ?? 0} sub="Pre/post-trip review queue" accent="amber" /></Link>
        <Link to="/breakdown" className="block"><KpiCard icon={AlertTriangle} label="Breakdowns" value={k.breakdown_vehicles ?? 0} sub="Vehicles awaiting recovery" accent={k.breakdown_vehicles > 0 ? 'red' : 'slate'} /></Link>
        {user?.role === 'admin' ? (
          <Link to="/registrations" className="block"><KpiCard icon={UserCheck} label="Pending registrations" value={k.pending_registrations ?? 0} sub={`${k.approved_managers ?? 0} approved managers`} accent="green" /></Link>
        ) : (
          <Link to="/reports" className="block"><KpiCard icon={FileBarChart} label="Total orders" value={k.total_orders ?? 0} sub={`Capacity ${Number(k.total_fleet_capacity_kg || 0).toLocaleString()} kg`} accent="green" /></Link>
        )}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <KpiCard
          icon={RouteIcon}
          label="Planned distance"
          value={`${k.total_distance_km ?? 0} km`}
          sub={!hasPlan ? 'No saved route plan yet' : suppressed ? 'Savings suppressed (sets differ)' : `${k.distance_savings_km ?? 0} km saved (${k.distance_reduction_pct ?? 0}%)`}
          accent="blue"
        />
        <KpiCard
          icon={Fuel}
          label="Est. fuel consumption"
          value={`${k.estimated_fuel_l ?? 0} L`}
          sub={!hasPlan ? 'Run optimization first' : suppressed ? 'Compare identical order IDs' : `${k.fuel_savings_l ?? 0} L saved vs baseline`}
          accent="amber"
        />
        <KpiCard
          icon={IndianRupee}
          label="Est. transportation cost"
          value={`₹${Number(k.estimated_cost || 0).toLocaleString('en-IN')}`}
          sub={k.total_toll_charges != null ? `Tolls: ₹${k.total_toll_charges} (verified)` : 'Tolls: unavailable'}
          accent="green"
        />
      </div>

      <div className="grid lg:grid-cols-12 gap-5 min-w-0">
        <div className="lg:col-span-8 rm-card p-4 min-w-0">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-base font-extrabold">Delivery locations</h2>
            {routes.length > 0 && <span className="text-xs font-semibold text-[var(--rm-primary)]">{routes.length} active route(s)</span>}
          </div>
          <RouteMap warehouses={warehouses} orders={orders} routes={routes} height="380px" approximateNotice={approx} />
        </div>

        <div className="lg:col-span-4 rm-card p-4 flex flex-col min-w-0">
          <h2 className="text-base font-extrabold mb-3">Fleet availability</h2>
          <div className="space-y-3 flex-1">
            {whStats.length === 0 ? (
              <p className="text-sm text-[var(--rm-text-muted)]">No warehouses registered yet. Add a warehouse and vehicles to begin dispatching.</p>
            ) : (
              whStats.map((w, i) => (
                <Link to={`/warehouses/${w.id}`} key={w.id} className="flex items-center justify-between gap-3 p-3 rounded-xl border border-[var(--rm-border)] bg-[var(--rm-surface-alt)] hover:border-[var(--rm-primary)] transition">
                  <TruckIllustration color={w.color || ['#203B32', '#0D9488', '#EA580C'][i % 3]} code={w.warehouse_code} className="w-24 h-12 shrink-0" />
                  <div className="text-right min-w-0">
                    <div className="font-bold text-sm truncate">{w.name}</div>
                    <span className="inline-block mt-1 px-2.5 py-0.5 rounded-full bg-[var(--rm-surface)] text-[var(--rm-primary)] border border-[var(--rm-border)] text-xs font-bold">
                      {w.trucks_total} {w.trucks_total === 1 ? 'truck' : 'trucks'}
                    </span>
                  </div>
                </Link>
              ))
            )}
          </div>
          <div className="grid grid-cols-2 gap-2 mt-4 pt-3 border-t border-[var(--rm-border)]">
            <Link to="/warehouses" className="rm-btn-secondary py-2 text-xs"><Plus className="w-3.5 h-3.5" /> Warehouse</Link>
            {user?.role === 'admin' && (
              <Link to="/orders/import" className="rm-btn-secondary py-2 text-xs"><Upload className="w-3.5 h-3.5" /> Orders CSV</Link>
            )}
            <Link to="/simulation" className="rm-btn-secondary py-2 text-xs"><PlayCircle className="w-3.5 h-3.5" /> Simulation</Link>
            <Link to="/reports" className="rm-btn-secondary py-2 text-xs"><FileBarChart className="w-3.5 h-3.5" /> Reports</Link>
          </div>
        </div>
      </div>

      <div className="grid lg:grid-cols-12 gap-5 min-w-0">
        <div className="lg:col-span-7 rm-card p-5 min-w-0">
          <h3 className="text-base font-extrabold mb-4">Vehicle capacity utilization (%)</h3>
          {vehUtil.length === 0 ? (
            <p className="text-sm text-[var(--rm-text-muted)] py-12 text-center">No vehicles added yet.</p>
          ) : (
            <div className="h-60">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={vehUtil}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--rm-border)" vertical={false} />
                  <XAxis dataKey="vehicle_code" tick={{ fill: 'var(--rm-text-muted)', fontSize: 12 }} stroke="var(--rm-border)" />
                  <YAxis domain={[0, 100]} tick={{ fill: 'var(--rm-text-muted)', fontSize: 12 }} stroke="var(--rm-border)" unit="%" />
                  <Tooltip formatter={(val) => [`${val}%`, 'Utilization']} contentStyle={{ backgroundColor: 'var(--rm-surface)', borderColor: 'var(--rm-border)', color: 'var(--rm-text)', borderRadius: 12 }} />
                  <Bar dataKey="utilization_pct" radius={[8, 8, 0, 0]}>
                    {vehUtil.map((v) => <Cell key={v.vehicle_code} fill={v.color || '#3B5C4E'} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="lg:col-span-5 rm-card p-5 min-w-0">
          <h3 className="text-base font-extrabold mb-3">Recent activity</h3>
          <div className="space-y-3 max-h-60 overflow-y-auto pr-1">
            {activities.length === 0 ? (
              <p className="text-sm text-[var(--rm-text-muted)]">No activities recorded yet.</p>
            ) : (
              activities.map((a) => (
                <div key={a.id} className="flex items-start gap-2.5 text-xs">
                  <div className="w-7 h-7 rounded-lg bg-[var(--rm-surface-alt)] text-[var(--rm-primary)] flex items-center justify-center shrink-0">
                    <Clock className="w-3.5 h-3.5" />
                  </div>
                  <div className="min-w-0">
                    <div className="font-bold capitalize">{String(a.action || '').replace(/_/g, ' ')}</div>
                    <div className="text-[var(--rm-text-muted)] truncate">{a.details} · {a.user_name}</div>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
