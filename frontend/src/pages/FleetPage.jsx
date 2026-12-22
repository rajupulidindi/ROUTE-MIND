import React, { useEffect, useState } from 'react'
import { Plus, Edit2, Search, Weight, MapPin, RotateCcw, Fuel } from 'lucide-react'
import api from '../services/api'
import { StatusBadge, Modal } from '../components/UIComponents'
import { TruckIllustration } from '../components/TruckIllustration'
import { useToast } from '../context/ToastContext'

const EMPTY_V = {
  vehicle_code: '', vehicle_name: '', registration_number: '', vehicle_type: 'van',
  ownership_type: 'company_owned', max_weight_kg: 800, mileage_km_per_l: 10,
  fuel_type: 'diesel', fuel_price: 95, operating_cost_per_km: 2.5, fixed_dispatch_cost: 180,
  lease_cost: 0, spot_hiring_cost: 0, warehouse_id: '', color: '#203B32', status: 'available',
}

export default function FleetPage() {
  const { addToast } = useToast()
  const [vehicles, setVehicles] = useState([])
  const [warehouses, setWarehouses] = useState([])
  const [selected, setSelected] = useState(null)
  const [search, setSearch] = useState('')
  const [ownershipFilter, setOwnershipFilter] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState(null)
  const [form, setForm] = useState(EMPTY_V)

  const load = async () => {
    const [vRes, wRes] = await Promise.all([
      api.get('/vehicles', { params: { search: search || undefined, ownership_type: ownershipFilter || undefined } }),
      api.get('/warehouses'),
    ])
    const list = vRes.data.vehicles || []
    setVehicles(list)
    setWarehouses(wRes.data.warehouses || [])
    if (!selected && list.length > 0) setSelected(list[0])
    else if (selected) {
      const updated = list.find((x) => x.id === selected.id)
      if (updated) setSelected(updated)
    }
  }

  useEffect(() => { load() }, [search, ownershipFilter])

  const openCreate = () => {
    setEditing(null)
    setForm({ ...EMPTY_V, warehouse_id: warehouses[0]?.id || '' })
    setModalOpen(true)
  }

  const openEdit = (v) => {
    setEditing(v)
    setForm({ ...EMPTY_V, ...v })
    setModalOpen(true)
  }

  const handleSave = async (e) => {
    e.preventDefault()
    try {
      if (editing) {
        await api.put(`/vehicles/${editing.id}`, form)
        addToast('Vehicle updated.', 'success')
      } else {
        await api.post('/vehicles', form)
        addToast('Vehicle added to fleet.', 'success')
      }
      setModalOpen(false)
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not save vehicle.', 'error')
    }
  }

  const handleRestore = async (v) => {
    try {
      await api.post(`/vehicles/${v.id}/restore`)
      addToast(`${v.vehicle_code} restored to available.`, 'success')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not restore vehicle.', 'error')
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-[var(--rm-text)] dark:text-white">Vehicle fleet</h1>
          <p className="text-sm text-[#64746D] dark:text-[#AAB8B0]">Company-owned, leased & spot vehicles with strict capacity enforcement</p>
        </div>
        <button onClick={openCreate} className="rm-btn-primary">
          <Plus className="w-4 h-4" /> Add vehicle
        </button>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[200px] max-w-sm">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-3" />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search truck code or reg no..." className="rm-input pl-10" />
        </div>
        <select value={ownershipFilter} onChange={(e) => setOwnershipFilter(e.target.value)} className="rm-input w-auto">
          <option value="">All ownership types</option>
          <option value="company_owned">Company owned</option>
          <option value="leased">Leased</option>
          <option value="spot">Spot hired</option>
        </select>
      </div>

      <div className="grid lg:grid-cols-12 gap-5">
        {/* Table list matching Reference 05 */}
        <div className="lg:col-span-7 rm-card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 dark:bg-[#222F28]/70 text-xs font-bold text-slate-600 dark:text-slate-300 border-b border-slate-200 dark:border-[#303D35]">
              <tr>
                <th className="px-4 py-3 text-left">Truck</th>
                <th className="px-4 py-3 text-left">Depot</th>
                <th className="px-4 py-3 text-left">Capacity</th>
                <th className="px-4 py-3 text-left">Type</th>
                <th className="px-4 py-3 text-left">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {vehicles.map((v) => {
                const isSel = selected?.id === v.id
                return (
                  <tr
                    key={v.id}
                    onClick={() => setSelected(v)}
                    className={`cursor-pointer transition ${
                      isSel ? 'bg-[#F0F2EC] dark:bg-[#222F28]/70 ring-1 ring-inset ring-[#688578]/50 dark:ring-[#91B6A2]/50' : 'hover:bg-slate-50 dark:hover:bg-slate-800/40'
                    }`}
                  >
                    <td className="px-4 py-2.5 flex items-center gap-3">
                      <TruckIllustration color={v.color} code={v.vehicle_code} className="w-16 h-9 shrink-0" />
                      <span className="font-extrabold text-[var(--rm-text)] dark:text-white">{v.vehicle_code}</span>
                    </td>
                    <td className="px-4 py-2.5 text-slate-600 dark:text-slate-300">{v.warehouse_locality || v.warehouse_code}</td>
                    <td className="px-4 py-2.5 font-bold text-[var(--rm-text)] dark:text-white">{Number(v.max_weight_kg).toLocaleString()} kg</td>
                    <td className="px-4 py-2.5 capitalize text-xs text-[#64746D] dark:text-[#AAB8B0]">{String(v.ownership_type).replace(/_/g, ' ')}</td>
                    <td className="px-4 py-2.5"><StatusBadge status={v.status} /></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>

        {/* Selected Vehicle Detail Panel matching Reference 05 */}
        <div className="lg:col-span-5">
          {selected ? (
            <div className="rm-card p-5 space-y-5">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-xl font-extrabold text-[var(--rm-text)] dark:text-white">{selected.vehicle_name}</h2>
                  <p className="text-xs text-[#64746D] dark:text-[#AAB8B0]">{selected.registration_number} · Driver: {selected.driver_name || 'Unassigned'}</p>
                </div>
                <div className="flex gap-2">
                  {selected.status === 'breakdown' && (
                    <button onClick={() => handleRestore(selected)} className="rm-btn-secondary py-1.5 px-3 text-xs text-emerald-700 border-emerald-300">
                      <RotateCcw className="w-3.5 h-3.5" /> Restore
                    </button>
                  )}
                  <button onClick={() => openEdit(selected)} className="rm-btn-secondary py-1.5 px-3 text-xs">
                    <Edit2 className="w-3.5 h-3.5" /> Edit vehicle
                  </button>
                </div>
              </div>

              <div className="bg-[#F0F2EC] dark:bg-[#222F28]/70 dark:bg-[#222F28] rounded-2xl p-6 flex items-center justify-center">
                <TruckIllustration color={selected.color} code={selected.vehicle_code} className="w-60 h-32" />
              </div>

              <div className="grid grid-cols-2 gap-4 pt-1 border-t border-slate-100 dark:border-[#303D35]">
                <div className="flex items-center gap-2.5">
                  <Weight className="w-5 h-5 text-slate-400" />
                  <div>
                    <div className="text-xs text-[#64746D] dark:text-[#AAB8B0]">Capacity</div>
                    <div className="text-lg font-extrabold text-[var(--rm-text)] dark:text-white">{Number(selected.max_weight_kg).toLocaleString()} kg</div>
                  </div>
                </div>
                <div className="flex items-center gap-2.5">
                  <MapPin className="w-5 h-5 text-slate-400" />
                  <div>
                    <div className="text-xs text-[#64746D] dark:text-[#AAB8B0]">Home depot</div>
                    <div className="text-lg font-extrabold text-[var(--rm-text)] dark:text-white">{selected.warehouse_locality || selected.warehouse_code}</div>
                  </div>
                </div>
              </div>

              {/* Utilization bar */}
              <div>
                <div className="flex justify-between text-xs font-semibold mb-1.5">
                  <span>Current utilization</span>
                  <span>{selected.assigned_weight_kg ?? 0} / {selected.max_weight_kg} kg ({selected.utilization_pct ?? 0}%)</span>
                </div>
                <div className="h-2.5 bg-slate-100 dark:bg-[#222F28] rounded-full overflow-hidden">
                  <div className="h-full bg-[#203B32] rounded-full transition-all" style={{ width: `${Math.min(100, selected.utilization_pct || 0)}%` }} />
                </div>
              </div>

              {/* Cost profile */}
              <div className="grid grid-cols-3 gap-2 text-xs bg-[#F0F2EC] dark:bg-[#222F28]/60 p-3 rounded-xl">
                <div>
                  <div className="text-[#64746D] dark:text-[#AAB8B0] flex items-center gap-1"><Fuel className="w-3 h-3" /> Mileage</div>
                  <div className="font-bold text-[var(--rm-text)] dark:text-white">{selected.mileage_km_per_l} km/L</div>
                </div>
                <div>
                  <div className="text-[#64746D] dark:text-[#AAB8B0]">Operating</div>
                  <div className="font-bold text-[var(--rm-text)] dark:text-white">₹{selected.operating_cost_per_km}/km</div>
                </div>
                <div>
                  <div className="text-[#64746D] dark:text-[#AAB8B0]">Dispatch</div>
                  <div className="font-bold text-[var(--rm-text)] dark:text-white">₹{selected.fixed_dispatch_cost}</div>
                </div>
                {selected.ownership_type === 'leased' && (
                  <div className="col-span-3 pt-1 border-t border-slate-200 dark:border-[#303D35] text-amber-700 dark:text-amber-300 font-semibold">
                    Committed Lease Cost: ₹{selected.lease_cost} (tracked separately from incremental trip cost)
                  </div>
                )}
                {selected.ownership_type === 'spot' && (
                  <div className="col-span-3 pt-1 border-t border-slate-200 dark:border-[#303D35] text-[#203B32] dark:text-[#91B6A2] dark:text-blue-300 font-semibold">
                    Spot Hiring Charge: ₹{selected.spot_hiring_cost} per dispatch
                  </div>
                )}
              </div>
            </div>
          ) : null}
        </div>
      </div>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editing ? `Edit ${editing.vehicle_code}` : 'Add Vehicle'} maxWidth="max-w-xl">
        <form onSubmit={handleSave} className="grid grid-cols-2 gap-3.5">
          <div>
            <label className="rm-label">Vehicle code *</label>
            <input required disabled={!!editing} value={form.vehicle_code} onChange={(e) => setForm({ ...form, vehicle_code: e.target.value })} className="rm-input" placeholder="T7" />
          </div>
          <div>
            <label className="rm-label">Registration number *</label>
            <input required disabled={!!editing} value={form.registration_number} onChange={(e) => setForm({ ...form, registration_number: e.target.value })} className="rm-input" placeholder="AP-39-TM-7007" />
          </div>
          <div>
            <label className="rm-label">Vehicle name</label>
            <input value={form.vehicle_name} onChange={(e) => setForm({ ...form, vehicle_name: e.target.value })} className="rm-input" placeholder="Truck T7" />
          </div>
          <div>
            <label className="rm-label">Home warehouse *</label>
            <select required value={form.warehouse_id} onChange={(e) => setForm({ ...form, warehouse_id: e.target.value })} className="rm-input">
              {warehouses.map((w) => <option key={w.id} value={w.id}>{w.warehouse_code} — {w.locality || w.name}</option>)}
            </select>
          </div>
          <div>
            <label className="rm-label">Ownership category</label>
            <select value={form.ownership_type} onChange={(e) => setForm({ ...form, ownership_type: e.target.value })} className="rm-input">
              <option value="company_owned">Company owned</option>
              <option value="leased">Leased</option>
              <option value="spot">Spot hired</option>
            </select>
          </div>
          <div>
            <label className="rm-label">Vehicle type</label>
            <select value={form.vehicle_type} onChange={(e) => setForm({ ...form, vehicle_type: e.target.value })} className="rm-input">
              <option value="van">Van</option>
              <option value="mini_truck">Mini truck</option>
              <option value="heavy_truck">Heavy truck</option>
              <option value="refrigerated">Refrigerated</option>
            </select>
          </div>
          <div>
            <label className="rm-label">Max capacity (kg) *</label>
            <input type="number" required min={1} value={form.max_weight_kg} onChange={(e) => setForm({ ...form, max_weight_kg: Number(e.target.value) })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Mileage (km/litre)</label>
            <input type="number" step="0.1" value={form.mileage_km_per_l} onChange={(e) => setForm({ ...form, mileage_km_per_l: Number(e.target.value) })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Fuel price (₹/L)</label>
            <input type="number" step="0.1" value={form.fuel_price} onChange={(e) => setForm({ ...form, fuel_price: Number(e.target.value) })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Operating cost (₹/km, non-fuel)</label>
            <input type="number" step="0.1" value={form.operating_cost_per_km} onChange={(e) => setForm({ ...form, operating_cost_per_km: Number(e.target.value) })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Fixed dispatch cost (₹)</label>
            <input type="number" value={form.fixed_dispatch_cost} onChange={(e) => setForm({ ...form, fixed_dispatch_cost: Number(e.target.value) })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Status</label>
            <select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })} className="rm-input">
              <option value="available">Available</option>
              <option value="unavailable">Unavailable</option>
              <option value="breakdown">Breakdown</option>
              <option value="inactive">Inactive</option>
            </select>
          </div>
          {form.ownership_type === 'leased' && (
            <div className="col-span-2">
              <label className="rm-label">Committed lease cost (₹)</label>
              <input type="number" value={form.lease_cost} onChange={(e) => setForm({ ...form, lease_cost: Number(e.target.value) })} className="rm-input" />
            </div>
          )}
          {form.ownership_type === 'spot' && (
            <div className="col-span-2">
              <label className="rm-label">Spot hiring charge (₹)</label>
              <input type="number" value={form.spot_hiring_cost} onChange={(e) => setForm({ ...form, spot_hiring_cost: Number(e.target.value) })} className="rm-input" />
            </div>
          )}
          <div className="col-span-2 flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setModalOpen(false)} className="rm-btn-secondary">Cancel</button>
            <button type="submit" className="rm-btn-primary">Save vehicle</button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
