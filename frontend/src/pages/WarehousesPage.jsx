import React, { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Building2, Plus, Truck, Edit2, Trash2, MapPin } from 'lucide-react'
import api from '../services/api'
import { StatusBadge, Modal, ConfirmDialog, EmptyState } from '../components/UIComponents'
import { RouteMap } from '../components/RouteMap'
import { CurrentLocationButton } from '../components/CurrentLocationButton'
import { useToast } from '../context/ToastContext'

const EMPTY_WH = {
  warehouse_code: '', name: '', locality: '', address: '', lat: 17.74, lng: 83.30,
  storage_capacity_kg: 10000, contact_phone: '', contact_email: '', status: 'active', color: '#203B32',
}

export default function WarehousesPage() {
  const { addToast } = useToast()
  const [warehouses, setWarehouses] = useState([])
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState(null)
  const [form, setForm] = useState(EMPTY_WH)
  const [deleteTarget, setDeleteTarget] = useState(null)
  const [picking, setPicking] = useState(false)

  const load = async () => {
    const { data } = await api.get('/warehouses')
    setWarehouses(data.warehouses || [])
  }

  useEffect(() => { load() }, [])

  const openCreate = () => {
    setEditing(null)
    setForm(EMPTY_WH)
    setModalOpen(true)
  }

  const openEdit = (w) => {
    setEditing(w)
    setForm({ ...EMPTY_WH, ...w })
    setModalOpen(true)
  }

  const handleSave = async (e) => {
    e.preventDefault()
    try {
      if (editing) {
        await api.put(`/warehouses/${editing.id}`, form)
        addToast('Warehouse updated.', 'success')
      } else {
        await api.post('/warehouses', form)
        addToast('Warehouse created.', 'success')
      }
      setModalOpen(false)
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not save warehouse.', 'error')
    }
  }

  const handleDelete = async (w) => {
    try {
      await api.delete(`/warehouses/${w.id}`)
      addToast('Warehouse deleted.', 'success')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Cannot delete warehouse.', 'error')
    }
  }

  const toggleStatus = async (w) => {
    const next = w.status === 'active' ? 'inactive' : 'active'
    try {
      await api.put(`/warehouses/${w.id}`, { status: next })
      addToast(`${w.warehouse_code} marked ${next}.`, 'info')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Status update failed.', 'error')
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-[var(--rm-text)] dark:text-white">Warehouses</h1>
          <p className="text-sm text-[#64746D] dark:text-[#AAB8B0]">Multi-depot hubs · Click the map when adding to pick coordinates</p>
        </div>
        <button onClick={openCreate} className="rm-btn-primary">
          <Plus className="w-4 h-4" /> Add warehouse
        </button>
      </div>

      {warehouses.length === 0 ? (
        <EmptyState
          icon={Building2}
          title="No warehouses yet"
          description="Register your first depot hub so vehicles and routes can start and return there."
          action={<button onClick={openCreate} className="rm-btn-primary">Add warehouse</button>}
        />
      ) : (
        <div className="grid lg:grid-cols-12 gap-5 min-w-0">
          {/* Warehouse cards list matching Reference 04 */}
          <div className="lg:col-span-5 space-y-4 min-w-0">
            {warehouses.map((w) => (
              <div key={w.id} className="rm-card p-3.5 sm:p-4 flex gap-3 sm:gap-4 items-center min-w-0 overflow-hidden">
                <div
                  className="w-16 h-16 sm:w-20 sm:h-20 rounded-2xl flex flex-col items-center justify-center text-white font-extrabold shrink-0 shadow-sm"
                  style={{ background: w.status === 'inactive' ? '#94A3B8' : w.color || '#203B32' }}
                >
                  <Building2 className="w-6 h-6 sm:w-7 sm:h-7 mb-0.5" />
                  <span className="text-[11px] tracking-wider">{w.warehouse_code}</span>
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-start justify-between gap-2">
                    <Link to={`/warehouses/${w.id}`} className="font-extrabold text-[var(--rm-text)] hover:text-[var(--rm-primary)] hover:underline truncate">
                      {w.warehouse_code} {w.locality || w.name}
                    </Link>
                    <div className="flex items-center gap-1">
                      <button onClick={() => openEdit(w)} className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-[#64746D] dark:text-[#AAB8B0]"><Edit2 className="w-3.5 h-3.5" /></button>
                      <button onClick={() => setDeleteTarget(w)} className="p-1.5 rounded-lg hover:bg-red-50 text-red-500"><Trash2 className="w-3.5 h-3.5" /></button>
                    </div>
                  </div>
                  <div className="text-xs text-[#64746D] dark:text-[#AAB8B0] truncate mt-0.5">{w.address || `${w.lat}, ${w.lng}`}</div>
                  <div className="flex flex-wrap items-center gap-2 mt-2.5">
                    <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[#F0F2EC] dark:bg-[#222F28] text-[#203B32] text-xs font-bold">
                      <Truck className="w-3 h-3" /> {w.vehicle_count ?? 0} trucks
                    </span>
                    <button onClick={() => toggleStatus(w)} title="Click to toggle active/closed">
                      <StatusBadge status={w.status} />
                    </button>
                  </div>
                  <div className="text-[11px] text-[#64746D] dark:text-[#AAB8B0] mt-1.5">
                    Cap: {Number(w.storage_capacity_kg || 0).toLocaleString()} kg · Pending: {w.pending_orders ?? 0} orders
                  </div>
                </div>
              </div>
            ))}
          </div>

          <div className="lg:col-span-7 rm-card p-3 min-w-0">
            <RouteMap
              warehouses={warehouses}
              height="440px"
              onMapClick={picking ? (pt) => {
                setForm((f) => ({ ...f, lat: pt.lat, lng: pt.lng }))
                setPicking(false)
                setModalOpen(true)
                addToast(`Picked coordinates: ${pt.lat}, ${pt.lng}`, 'info')
              } : null}
            />
            {picking && (
              <div className="mt-2 text-xs font-bold text-[#203B32] flex items-center gap-1.5">
                <MapPin className="w-3.5 h-3.5" /> Click anywhere on the map to set warehouse coordinates.
              </div>
            )}
          </div>
        </div>
      )}

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editing ? `Edit ${editing.warehouse_code}` : 'Add Warehouse'}>
        <form onSubmit={handleSave} className="grid grid-cols-2 gap-3.5">
          <div>
            <label className="rm-label">Code *</label>
            <input required disabled={!!editing} value={form.warehouse_code} onChange={(e) => setForm({ ...form, warehouse_code: e.target.value })} className="rm-input" placeholder="W4" />
          </div>
          <div>
            <label className="rm-label">Name *</label>
            <input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="rm-input" placeholder="Anakappalle Hub" />
          </div>
          <div className="col-span-2">
            <label className="rm-label">Address</label>
            <input value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Latitude *</label>
            <input type="number" step="any" required value={form.lat} onChange={(e) => setForm({ ...form, lat: Number(e.target.value) })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Longitude *</label>
            <input type="number" step="any" required value={form.lng} onChange={(e) => setForm({ ...form, lng: Number(e.target.value) })} className="rm-input" />
          </div>
          <div className="col-span-2 flex flex-wrap items-center gap-2">
            <button type="button" onClick={() => { setModalOpen(false); setPicking(true) }} className="rm-btn-secondary flex-1 py-2 text-xs">
              <MapPin className="w-3.5 h-3.5 text-[#203B32]" /> Pick coordinates on map
            </button>
            <CurrentLocationButton
              compact
              onLocation={(loc) => {
                setForm((f) => ({
                  ...f,
                  lat: loc.lat,
                  lng: loc.lng,
                  ...(loc.address ? { address: loc.address } : {}),
                  ...(loc.locality ? { locality: loc.locality } : {}),
                }))
                addToast(loc.geocodeError ? 'Coordinates detected. Enter address manually.' : 'Warehouse location updated from GPS.', loc.geocodeError ? 'warning' : 'success')
              }}
            />
          </div>
          <div>
            <label className="rm-label">Storage capacity (kg)</label>
            <input type="number" value={form.storage_capacity_kg} onChange={(e) => setForm({ ...form, storage_capacity_kg: Number(e.target.value) })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Status</label>
            <select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })} className="rm-input">
              <option value="active">Active</option>
              <option value="inactive">Inactive (Closed)</option>
            </select>
          </div>
          <div>
            <label className="rm-label">Contact phone</label>
            <input value={form.contact_phone} onChange={(e) => setForm({ ...form, contact_phone: e.target.value })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Marker color</label>
            <input type="color" value={form.color} onChange={(e) => setForm({ ...form, color: e.target.value })} className="w-full h-10 rounded-xl border border-slate-200 cursor-pointer" />
          </div>
          <div className="col-span-2 flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setModalOpen(false)} className="rm-btn-secondary">Cancel</button>
            <button type="submit" className="rm-btn-primary">Save warehouse</button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => handleDelete(deleteTarget)}
        title="Delete warehouse?"
        message={`Are you sure you want to delete ${deleteTarget?.name}? Warehouses with active vehicles cannot be deleted.`}
        confirmText="Delete"
        danger
      />
    </div>
  )
}
