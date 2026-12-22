import React, { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, ArrowRight, RotateCcw } from 'lucide-react'
import api from '../services/api'
import { RouteMap } from '../components/RouteMap'
import { StatusBadge } from '../components/UIComponents'
import { useToast } from '../context/ToastContext'

export default function BreakdownRecoveryPage() {
  const { addToast } = useToast()
  const [vehicles, setVehicles] = useState([])
  const [warehouses, setWarehouses] = useState([])
  const [history, setHistory] = useState([])
  const [selectedVid, setSelectedVid] = useState('')
  const [stage, setStage] = useState('before_dispatch')
  const [handoverConfirmed, setHandoverConfirmed] = useState(false)
  const [preview, setPreview] = useState(null)
  const [loading, setLoading] = useState(false)

  const load = async () => {
    const [vRes, wRes, hRes] = await Promise.all([
      api.get('/vehicles'),
      api.get('/warehouses'),
      api.get('/breakdowns'),
    ])
    const vs = vRes.data.vehicles || []
    setVehicles(vs)
    setWarehouses(wRes.data.warehouses || [])
    setHistory(hRes.data.breakdowns || [])
    if (!selectedVid && vs.length) {
      const t3 = vs.find((v) => v.vehicle_code === 'T3')
      setSelectedVid(t3 ? t3.id : vs[0].id)
    }
  }

  useEffect(() => { load() }, [])

  const handleSimulate = async (apply = false) => {
    if (!selectedVid) return
    setLoading(true)
    try {
      const { data } = await api.post('/breakdowns/simulate', {
        vehicle_id: selectedVid,
        stage,
        apply_changes: apply,
        handover_confirmed: handoverConfirmed,
      })
      setPreview(data)
      if (apply) {
        addToast(`Breakdown recovery applied for ${data.broken_vehicle.vehicle_code}.`, 'warning')
        load()
      } else {
        addToast(`Preview generated for ${data.broken_vehicle.vehicle_code}.`, 'info')
      }
    } catch (err) {
      addToast(err.response?.data?.error || 'Breakdown simulation failed.', 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleRestore = async (vehicleId) => {
    try {
      const { data } = await api.post(`/vehicles/${vehicleId}/restore`)
      addToast(data.message, 'success')
      setPreview(null)
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not restore vehicle.', 'error')
    }
  }

  const brokenList = vehicles.filter((v) => v.status === 'breakdown')

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-[var(--rm-text)] dark:text-white">Breakdown recovery</h1>
          <p className="text-sm text-[#64746D] dark:text-[#AAB8B0]">Simulate vehicle breakdowns before or after dispatch without losing cargo accountability</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select value={selectedVid} onChange={(e) => setSelectedVid(e.target.value)} className="rm-input w-auto">
            {vehicles.map((v) => (
              <option key={v.id} value={v.id}>{v.vehicle_code} — {v.warehouse_locality} ({v.status})</option>
            ))}
          </select>
          <select value={stage} onChange={(e) => setStage(e.target.value)} className="rm-input w-auto">
            <option value="before_dispatch">Before dispatch (Re-optimize)</option>
            <option value="after_dispatch">After dispatch (Physical handover)</option>
          </select>
          <button onClick={() => handleSimulate(false)} disabled={loading} className="rm-btn-primary">
            <AlertTriangle className="w-4 h-4" />
            {loading ? 'Calculating...' : 'Simulate Breakdown'}
          </button>
        </div>
      </div>

      {/* Broken vehicles restore strip */}
      {brokenList.length > 0 && (
        <div className="p-4 rounded-2xl bg-red-50 border border-red-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-sm font-bold text-red-800">
            <AlertTriangle className="w-5 h-5" />
            Unavailable vehicles: {brokenList.map((v) => v.vehicle_code).join(', ')}
          </div>
          <div className="flex gap-2">
            {brokenList.map((v) => (
              <button key={v.id} onClick={() => handleRestore(v.id)} className="rm-btn-secondary py-1.5 px-3 text-xs text-emerald-700 border-emerald-300">
                <RotateCcw className="w-3.5 h-3.5" /> Restore {v.vehicle_code}
              </button>
            ))}
          </div>
        </div>
      )}

      {preview && (
        <div className="space-y-4">
          <div className="p-3.5 rounded-2xl bg-red-50 border border-red-200 text-sm font-bold text-red-800 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4" />
            Truck {preview.broken_vehicle?.vehicle_code} unavailable · Stage: {preview.stage.replace('_', ' ')}
          </div>

          <div className="grid lg:grid-cols-12 gap-5">
            <div className="lg:col-span-8 rm-card p-3">
              <div className="flex items-center gap-4 text-xs font-semibold px-2 pb-2">
                <span className="inline-flex items-center gap-1.5"><span className="w-5 border-t-2 border-dashed border-slate-500" /> Original route</span>
                <span className="inline-flex items-center gap-1.5"><span className="w-5 border-t-2 border-[#203B32]" /> Updated routes</span>
              </div>
              <RouteMap
                warehouses={warehouses}
                dashedRoutes={preview.original_routes || []}
                routes={preview.new_routes || preview.original_routes || []}
                height="430px"
              />
            </div>

            <div className="lg:col-span-4 rm-card p-5 space-y-4">
              <h2 className="text-lg font-extrabold text-[var(--rm-text)] dark:text-white">
                {preview.requires_physical_handover ? 'Handover Protocol' : 'Reassignment preview'}
              </h2>

              {preview.requires_physical_handover ? (
                <div className="space-y-3 text-xs">
                  <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900">
                    Onboard cargo is <b>not</b> teleported between trucks. Follow physical handover steps before redistributing:
                  </div>
                  <ul className="space-y-2 list-disc pl-4 text-slate-600 dark:text-slate-300">
                    {(preview.handover_protocol || []).map((s, i) => <li key={i}>{s}</li>)}
                  </ul>
                  <div className="font-bold pt-2 border-t">
                    Delivered preserved: {preview.preserved_delivered_orders?.length || 0} · Onboard pending handover: {preview.onboard_cargo_requiring_handover?.length || 0}
                  </div>
                  <label className="flex items-start gap-2 pt-2 cursor-pointer font-semibold text-slate-700 dark:text-slate-200">
                    <input type="checkbox" checked={handoverConfirmed} onChange={(e) => setHandoverConfirmed(e.target.checked)} className="mt-0.5 rounded" />
                    I confirm physical cargo handover has been completed and inspected
                  </label>
                </div>
              ) : (
                <>
                  <div className="max-h-52 overflow-y-auto space-y-2">
                    {(preview.reassignments || []).length === 0 ? (
                      <div className="text-xs text-[#64746D] dark:text-[#AAB8B0]">No orders were assigned to this truck.</div>
                    ) : (
                      preview.reassignments.map((r) => (
                        <div key={r.order_id} className="p-2.5 rounded-xl border border-slate-200 dark:border-[#303D35] flex items-center justify-between gap-2 text-xs">
                          <div>
                            <div className="font-bold text-[var(--rm-text)] dark:text-white">{r.locality} · {r.weight_kg} kg</div>
                            <div className="text-[#64746D] dark:text-[#AAB8B0]">{r.order_id}</div>
                          </div>
                          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#F0F2EC] dark:bg-[#222F28] text-[#203B32] font-bold">
                            {r.from_vehicle} <ArrowRight className="w-3 h-3" /> {r.to_vehicle}
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                  <div className="space-y-1.5 text-xs font-semibold pt-2 border-t border-slate-100 dark:border-[#303D35]">
                    <div className="flex items-center gap-1.5 text-emerald-700">
                      <CheckCircle2 className="w-4 h-4" />
                      {preview.new_summary?.orders_assigned ?? 0} orders covered · {preview.unassigned_orders?.length || 0} unassigned
                    </div>
                    <div className="flex items-center gap-1.5 text-emerald-700">
                      <CheckCircle2 className="w-4 h-4" />
                      {preview.integrity_check?.capacity_violations ? `${preview.integrity_check.capacity_violations} overloaded` : 'No overloaded trucks'}
                    </div>
                    <div className="text-slate-600 pt-1">
                      Additional distance: <b>{preview.additional_distance_km >= 0 ? `+${preview.additional_distance_km}` : preview.additional_distance_km} km</b> · Cost: <b>₹{preview.additional_cost}</b>
                    </div>
                  </div>
                </>
              )}

              {!preview.applied && (
                <button onClick={() => handleSimulate(true)} disabled={loading} className="rm-btn-primary w-full py-3">
                  Apply new routes
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Breakdown History */}
      <div className="rm-card p-5">
        <h3 className="text-base font-extrabold text-[var(--rm-text)] dark:text-white mb-3">Breakdown history</h3>
        {history.length === 0 ? (
          <p className="text-sm text-[#64746D] dark:text-[#AAB8B0]">No breakdowns recorded yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-xs font-bold text-[#64746D] dark:text-[#AAB8B0] border-b">
                <tr>
                  <th className="py-2 text-left">Truck</th>
                  <th className="py-2 text-left">Stage</th>
                  <th className="py-2 text-left">Affected</th>
                  <th className="py-2 text-left">Replacements</th>
                  <th className="py-2 text-left">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {history.map((h) => (
                  <tr key={h.id}>
                    <td className="py-2.5 font-extrabold">{h.vehicle_code}</td>
                    <td className="py-2.5 capitalize text-xs">{String(h.stage).replace('_', ' ')}</td>
                    <td className="py-2.5">{h.affected_order_ids?.length || 0} orders</td>
                    <td className="py-2.5 font-semibold text-[#203B32]">{(h.replacement_vehicles || []).join(', ') || '—'}</td>
                    <td className="py-2.5"><StatusBadge status={h.resolved ? 'completed' : 'breakdown'} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
