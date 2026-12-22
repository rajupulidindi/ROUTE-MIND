import React, { useEffect, useState } from 'react'
import { Package, Truck, Route as RouteIcon, Send, MapPin } from 'lucide-react'
import api from '../services/api'
import { KpiCard, StatusBadge, EmptyState } from '../components/UIComponents'
import { TruckIllustration } from '../components/TruckIllustration'
import { useToast } from '../context/ToastContext'

export default function DispatchBoardPage() {
  const { addToast } = useToast()
  const [routes, setRoutes] = useState([])
  const [loading, setLoading] = useState(true)

  const load = async () => {
    try {
      const { data } = await api.get('/routes')
      setRoutes(data.routes || [])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [])

  const handleDispatchAll = async () => {
    try {
      const { data } = await api.post('/routes/dispatch-all')
      addToast(data.message, 'success')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not dispatch fleet.', 'error')
    }
  }

  const handleDispatchSingle = async (r) => {
    try {
      const { data } = await api.post(`/routes/${r.id}/dispatch`)
      addToast(data.message, 'success')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Dispatch failed.', 'error')
    }
  }

  const totalOrders = routes.reduce((s, r) => s + (r.stop_count || 0), 0)
  const totalDist = routes.reduce((s, r) => s + (r.distance_km || 0), 0).toFixed(1)

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-[var(--rm-text)] dark:text-white">Dispatch board</h1>
          <p className="text-sm text-[#64746D] dark:text-[#AAB8B0]">Review truck assignments, loads, and dispatch fleet routes</p>
        </div>
        <button onClick={handleDispatchAll} disabled={!routes.some((r) => r.status === 'planned')} className="rm-btn-primary px-6 py-3 shadow-soft">
          <Send className="w-4 h-4" /> Dispatch all
        </button>
      </div>

      {/* KPI Strip matching Reference 09 */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <KpiCard icon={Package} label="Orders assigned" value={totalOrders} accent="blue" />
        <KpiCard icon={Truck} label="Active trucks" value={routes.length} accent="green" />
        <KpiCard icon={RouteIcon} label="Total route distance" value={`${totalDist} km`} accent="slate" />
      </div>

      {!loading && routes.length === 0 ? (
        <EmptyState icon={Truck} title="No planned routes yet" description="Run the OR-Tools optimizer from the Routes page first." />
      ) : (
        <div className="rm-card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 dark:bg-[#222F28]/70 text-xs font-bold text-slate-600 dark:text-slate-300 border-b border-slate-200 dark:border-[#303D35]">
              <tr>
                <th className="px-4 py-3 text-left">Truck</th>
                <th className="px-4 py-3 text-left">Depot</th>
                <th className="px-4 py-3 text-left">Orders</th>
                <th className="px-4 py-3 text-left">Load</th>
                <th className="px-4 py-3 text-left">Status</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {routes.map((r) => (
                <tr key={r.id || r.vehicle_code} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                  <td className="px-4 py-3 flex items-center gap-3">
                    <TruckIllustration color={r.color} code={r.vehicle_code} className="w-20 h-11 shrink-0" />
                    <div>
                      <div className="font-extrabold text-[var(--rm-text)] dark:text-white">{r.vehicle_code}</div>
                      <div className="text-[11px] text-[#64746D] dark:text-[#AAB8B0]">{r.driver_name}</div>
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <span className="inline-flex items-center gap-1.5 font-medium text-slate-700 dark:text-slate-200">
                      <MapPin className="w-3.5 h-3.5 text-slate-400" /> {r.warehouse_name}
                    </span>
                  </td>
                  <td className="px-4 py-3 font-bold"><Package className="w-3.5 h-3.5 inline mr-1 text-slate-400" />{r.stop_count}</td>
                  <td className="px-4 py-3 min-w-[200px]">
                    <div className="text-xs font-bold mb-1">{r.assigned_weight_kg} / {r.max_weight_kg} kg ({r.utilization_pct}%)</div>
                    <div className="h-2.5 bg-slate-100 dark:bg-[#222F28] rounded-full overflow-hidden">
                      <div className="h-full bg-[#203B32] rounded-full" style={{ width: `${Math.min(100, r.utilization_pct || 0)}%` }} />
                    </div>
                  </td>
                  <td className="px-4 py-3"><StatusBadge status={r.status === 'planned' ? 'ready' : r.status} /></td>
                  <td className="px-4 py-3 text-right">
                    {r.status === 'planned' && (
                      <button onClick={() => handleDispatchSingle(r)} className="rm-btn-secondary py-1.5 px-3 text-xs">
                        Dispatch
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
