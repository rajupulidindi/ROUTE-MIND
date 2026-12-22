import React, { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Plus, Upload, Search, Trash2, Zap, CheckCircle2, AlertTriangle, Truck, Edit2 } from 'lucide-react'
import api from '../services/api'
import { StatusBadge, Modal, ConfirmDialog } from '../components/UIComponents'
import { OrderLocationPicker } from '../components/OrderLocationPicker'
import { useToast } from '../context/ToastContext'
import { useAuth } from '../context/AuthContext'

const EMPTY_ORDER = {
  order_id: '', customer_name: '', contact_number: '', delivery_address: '', house_number: '',
  landmark: '', delivery_instructions: '', locality: '',
  lat: '', lng: '', location_confirmed: false,
  weight_kg: 50, quantity: 1, category: 'General goods',
  priority: 'normal', fragile: false, temperature_required: false, required_vehicle_type: 'any',
}

const ELIGIBLE_TRIP_STATUSES = ['pending', 'approved', 'ready_for_dispatch', 'unassigned', 'failed']

export default function OrdersPage() {
  const { addToast } = useToast()
  const { user } = useAuth()
  const navigate = useNavigate()
  const [orders, setOrders] = useState([])
  const [categories, setCategories] = useState([])
  const [warehouses, setWarehouses] = useState([])
  const [vehicles, setVehicles] = useState([])
  const [drivers, setDrivers] = useState([])
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [scheduleFilter, setScheduleFilter] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [emergencyOpen, setEmergencyOpen] = useState(false)
  const [tripModalOpen, setTripModalOpen] = useState(false)
  const [selectedOrderIds, setSelectedOrderIds] = useState([])
  const [tripForm, setTripForm] = useState({
    warehouse_id: '', vehicle_id: '', driver_id: '',
    scheduled_date: new Date().toISOString().slice(0, 10),
    objective: 'min_distance', verified_toll_charges: '',
  })
  const [creatingTrip, setCreatingTrip] = useState(false)
  const [editingOrder, setEditingOrder] = useState(null)
  const [form, setForm] = useState(EMPTY_ORDER)
  const [emPreview, setEmPreview] = useState(null)
  const [deleteTarget, setDeleteTarget] = useState(null)

  const load = async () => {
    const [oRes, cRes, wRes, vRes, dRes] = await Promise.all([
      api.get('/orders', { params: { search: search || undefined, status: statusFilter || undefined, schedule_filter: scheduleFilter || undefined } }),
      api.get('/orders/categories'),
      api.get('/warehouses'),
      api.get('/vehicles'),
      api.get('/drivers'),
    ])
    setOrders(oRes.data.orders || [])
    setCategories(cRes.data.categories || [])
    setWarehouses(wRes.data.warehouses || [])
    setVehicles(vRes.data.vehicles || [])
    setDrivers(dRes.data.drivers || [])
  }

  useEffect(() => { load() }, [search, statusFilter, scheduleFilter])

  const eligibleOrders = orders.filter((o) => ELIGIBLE_TRIP_STATUSES.includes(String(o.status || '').toLowerCase()) && !o.trip_id)
  const toggleOrderSelect = (oid) => {
    setSelectedOrderIds((prev) => prev.includes(oid) ? prev.filter((x) => x !== oid) : [...prev, oid])
  }
  const toggleSelectAll = () => {
    if (selectedOrderIds.length === eligibleOrders.length && eligibleOrders.length > 0) {
      setSelectedOrderIds([])
    } else {
      setSelectedOrderIds(eligibleOrders.map((o) => o.order_id))
    }
  }
  const openCreateTripModal = () => {
    const firstOrder = orders.find((o) => selectedOrderIds.includes(o.order_id))
    const defaultWh = firstOrder?.warehouse_id || warehouses.find((w) => w.status === 'active')?.id || ''
    setTripForm({
      warehouse_id: defaultWh,
      vehicle_id: '',
      driver_id: '',
      scheduled_date: new Date().toISOString().slice(0, 10),
      objective: 'min_distance',
      verified_toll_charges: '',
    })
    setTripModalOpen(true)
  }
  const handleCreateTrip = async (e) => {
    e.preventDefault()
    if (!selectedOrderIds.length || !tripForm.warehouse_id) return
    setCreatingTrip(true)
    try {
      const payload = {
        warehouse_id: tripForm.warehouse_id,
        vehicle_id: tripForm.vehicle_id || undefined,
        driver_id: tripForm.driver_id || undefined,
        order_ids: selectedOrderIds,
        scheduled_date: tripForm.scheduled_date,
        objective: tripForm.objective,
        verified_toll_charges: tripForm.verified_toll_charges === '' ? null : Number(tripForm.verified_toll_charges),
      }
      const { data } = await api.post('/trips', payload)
      const created = data.trip
      addToast(`Created trip ${created.trip_code} with ${selectedOrderIds.length} order(s).`, 'success')
      setTripModalOpen(false)
      setSelectedOrderIds([])
      await load()
      navigate('/overview')
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not create trip.', 'error')
    } finally {
      setCreatingTrip(false)
    }
  }

  const handleMarkReadyAll = async () => {
    const pendingIds = orders.filter((o) => o.status === 'pending' || o.status === 'approved').map((o) => o.order_id)
    if (!pendingIds.length) {
      addToast('No pending orders to mark ready.', 'info')
      return
    }
    try {
      const { data } = await api.post('/orders/mark-ready', { order_ids: pendingIds })
      addToast(data.message, 'success')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not mark orders ready.', 'error')
    }
  }

  const openCreateOrder = () => {
    setEditingOrder(null)
    setForm(EMPTY_ORDER)
    setModalOpen(true)
  }

  const openEditOrder = (o) => {
    setEditingOrder(o)
    setForm({
      order_id: o.order_id || '',
      customer_name: o.customer_name || '',
      contact_number: o.contact_number || '',
      delivery_address: o.delivery_address || '',
      house_number: o.house_number || '',
      landmark: o.landmark || '',
      delivery_instructions: o.delivery_instructions || '',
      locality: o.locality || '',
      lat: o.lat ?? '',
      lng: o.lng ?? '',
      location_confirmed: o.lat !== undefined && o.lat !== null && o.lng !== undefined && o.lng !== null,
      weight_kg: o.weight_kg ?? 50,
      quantity: o.quantity ?? 1,
      category: o.category || 'General goods',
      priority: o.priority || 'normal',
      fragile: Boolean(o.fragile),
      temperature_required: Boolean(o.temperature_required),
      required_vehicle_type: o.required_vehicle_type || 'any',
    })
    setModalOpen(true)
  }

  const handleSaveOrder = async (e) => {
    e.preventDefault()
    const latNum = Number(form.lat)
    const lngNum = Number(form.lng)
    if (form.lat === '' || form.lng === '' || !Number.isFinite(latNum) || !Number.isFinite(lngNum) || latNum < -90 || latNum > 90 || lngNum < -180 || lngNum > 180) {
      addToast('Select a valid delivery location on the map or enter valid latitude/longitude coordinates.', 'error')
      return
    }
    const payload = { ...form, lat: latNum, lng: lngNum }
    try {
      if (editingOrder) {
        await api.put(`/orders/${editingOrder.id}`, payload)
        addToast(`Order ${form.order_id} updated.`, 'success')
      } else {
        await api.post('/orders', payload)
        addToast(`Order ${form.order_id} created.`, 'success')
      }
      setModalOpen(false)
      setEditingOrder(null)
      setForm(EMPTY_ORDER)
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not save order.', 'error')
    }
  }

  const handleApproveRestricted = async (o) => {
    try {
      await api.put(`/orders/${o.id}`, { restricted_approved: true, status: 'approved' })
      addToast(`Approved restricted order ${o.order_id}.`, 'success')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Approval failed.', 'error')
    }
  }

  const handleEmergencyPreview = async (e) => {
    e.preventDefault()
    try {
      const { data } = await api.post('/emergency-orders/evaluate', { ...form, apply_changes: false })
      setEmPreview(data)
      if (!data.feasible) addToast(data.message || 'Not feasible.', 'warning')
    } catch (err) {
      addToast(err.response?.data?.error || 'Evaluation failed.', 'error')
    }
  }

  const handleEmergencyApply = async () => {
    try {
      await api.post('/emergency-orders/evaluate', { ...form, apply_changes: true })
      addToast(`Emergency order ${form.order_id} inserted!`, 'success')
      setEmergencyOpen(false)
      setEmPreview(null)
      setForm(EMPTY_ORDER)
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not apply emergency order.', 'error')
    }
  }

  const handleDelete = async (o) => {
    try {
      await api.delete(`/orders/${o.id}`)
      addToast(`Deleted ${o.order_id}.`, 'info')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Delete failed.', 'error')
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-[var(--rm-text)] dark:text-white">Orders</h1>
          <p className="text-sm text-[#64746D] dark:text-[#AAB8B0]">{orders.length} orders · Total {orders.reduce((s, o) => s + Number(o.weight_kg || 0), 0).toLocaleString()} kg</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {selectedOrderIds.length > 0 && (
            <button onClick={openCreateTripModal} className="rm-btn-primary">
              <Truck className="w-4 h-4" /> Create Trip ({selectedOrderIds.length})
            </button>
          )}
          <button onClick={handleMarkReadyAll} className="rm-btn-secondary">
            <CheckCircle2 className="w-4 h-4" /> Mark Ready
          </button>
          <button onClick={() => { setForm({ ...EMPTY_ORDER, order_id: `ORD-E${Math.floor(100 + Math.random() * 900)}`, priority: 'urgent' }); setEmPreview(null); setEmergencyOpen(true) }} className="rm-btn-secondary text-[var(--rm-warning-text)]">
            <Zap className="w-4 h-4" /> Urgent order
          </button>
          {user?.role !== 'admin' && (
            <Link to="/orders/import" className="rm-btn-secondary">
              <Upload className="w-4 h-4" /> Import CSV
            </Link>
          )}
          <button onClick={openCreateOrder} className="rm-btn-primary">
            <Plus className="w-4 h-4" /> Add order
          </button>
        </div>
      </div>

      <div className="flex flex-wrap gap-3">
        <div className="relative flex-1 min-w-[220px] max-w-sm">
          <Search className="w-4 h-4 text-[var(--rm-text-muted)] absolute left-3.5 top-3" />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search order ID, customer, locality..." className="rm-input pl-10" />
        </div>
        <select aria-label="Filter by schedule" value={scheduleFilter} onChange={(e) => setScheduleFilter(e.target.value)} className="rm-input w-auto">
          <option value="">All dates</option>
          <option value="today">Today (IST)</option>
          <option value="upcoming">Upcoming</option>
          <option value="overdue">Overdue</option>
          <option value="completed">Completed</option>
        </select>
        <select aria-label="Filter by status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="rm-input w-auto">
          <option value="">All statuses</option>
          {['pending', 'approved', 'ready_for_dispatch', 'assigned', 'dispatched', 'in_transit', 'delivered', 'failed', 'unassigned'].map((s) => (
            <option key={s} value={s} className="capitalize">{s.replace(/_/g, ' ')}</option>
          ))}
        </select>
      </div>

      <div className="rm-card overflow-x-auto">
        <table className="w-full text-sm min-w-[820px]">
          <thead className="bg-[var(--rm-surface-alt)] text-xs font-bold text-[var(--rm-text)] border-b border-[var(--rm-border)]">
            <tr>
              <th className="px-3 py-3 text-left w-10">
                <input
                  type="checkbox"
                  aria-label="Select all eligible orders"
                  checked={eligibleOrders.length > 0 && selectedOrderIds.length === eligibleOrders.length}
                  onChange={toggleSelectAll}
                  className="rounded border-[var(--rm-border)]"
                />
              </th>
              <th className="px-4 py-3 text-left">Order ID</th>
              <th className="px-4 py-3 text-left">Customer</th>
              <th className="px-4 py-3 text-left">Destination</th>
              <th className="px-4 py-3 text-left">Date</th>
              <th className="px-4 py-3 text-left">Weight</th>
              <th className="px-4 py-3 text-left">Category</th>
              <th className="px-4 py-3 text-left">Truck</th>
              <th className="px-4 py-3 text-left">Status</th>
              <th className="px-4 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--rm-border)]">
            {orders.map((o) => {
              const canSelect = ELIGIBLE_TRIP_STATUSES.includes(String(o.status || '').toLowerCase()) && !o.trip_id
              return (
              <tr key={o.id} className="hover:bg-[var(--rm-surface-alt)]/50">
                <td className="px-3 py-3">
                  <input
                    type="checkbox"
                    aria-label={`Select order ${o.order_id}`}
                    disabled={!canSelect}
                    checked={selectedOrderIds.includes(o.order_id)}
                    onChange={() => toggleOrderSelect(o.order_id)}
                    className="rounded border-[var(--rm-border)] disabled:opacity-30"
                  />
                </td>
                <td className="px-4 py-3 font-extrabold text-[var(--rm-text)]">{o.order_id}</td>
                <td className="px-4 py-3 text-[var(--rm-text)]">{o.customer_name}</td>
                <td className="px-4 py-3 text-[var(--rm-text-muted)]">{o.locality || o.delivery_address}</td>
                <td className="px-4 py-3 text-xs text-[var(--rm-text-muted)] whitespace-nowrap">{o.delivery_date || '—'}</td>
                <td className="px-4 py-3 font-bold text-[var(--rm-text)]">{o.weight_kg} kg</td>
                <td className="px-4 py-3 text-xs">
                  <span className="px-2 py-0.5 rounded-lg bg-[var(--rm-surface-alt)] text-[var(--rm-text)] font-medium">{o.category}</span>
                </td>
                <td className="px-4 py-3 text-xs font-bold text-[var(--rm-primary)]">{o.assigned_vehicle_code || '—'}</td>
                <td className="px-4 py-3">
                  <StatusBadge status={o.status} />
                  {o.unassigned_reason && (
                    <div className="text-[10px] text-red-600 mt-0.5 max-w-[160px] truncate" title={o.unassigned_reason}>
                      {o.unassigned_reason}
                    </div>
                  )}
                </td>
                <td className="px-4 py-3 text-right whitespace-nowrap">
                  {o.category === 'Restricted goods' && !o.restricted_approved && (
                    <button onClick={() => handleApproveRestricted(o)} className="text-xs font-bold text-emerald-700 hover:underline mr-2">
                      Approve
                    </button>
                  )}
                  <button onClick={() => openEditOrder(o)} className="p-1.5 rounded-lg text-[var(--rm-text-muted)] hover:bg-[var(--rm-surface-alt)] mr-1" aria-label={`Edit order ${o.order_id}`}>
                    <Edit2 className="w-4 h-4" />
                  </button>
                  <button onClick={() => setDeleteTarget(o)} className="p-1.5 rounded-lg text-red-500 hover:bg-red-50" aria-label={`Delete order ${o.order_id}`}>
                    <Trash2 className="w-4 h-4" />
                  </button>
                </td>
              </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* Add / Edit Order Modal with Interactive Delivery Location Map */}
      <Modal open={modalOpen} onClose={() => { setModalOpen(false); setEditingOrder(null) }} title={editingOrder ? `Edit Order ${editingOrder.order_id}` : 'Add Delivery Order'} maxWidth="max-w-3xl">
        <form onSubmit={handleSaveOrder} className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
          <div>
            <label className="rm-label">Order ID *</label>
            <input required disabled={Boolean(editingOrder)} value={form.order_id} onChange={(e) => setForm({ ...form, order_id: e.target.value })} className="rm-input" placeholder="ORD-201" />
          </div>
          <div>
            <label className="rm-label">Customer name *</label>
            <input required value={form.customer_name} onChange={(e) => setForm({ ...form, customer_name: e.target.value })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Contact number</label>
            <input value={form.contact_number} onChange={(e) => setForm({ ...form, contact_number: e.target.value })} className="rm-input" placeholder="+91 98480 00000" />
          </div>
          <div>
            <label className="rm-label">Weight (kg) *</label>
            <input type="number" step="0.1" min="0.1" required value={form.weight_kg} onChange={(e) => setForm({ ...form, weight_kg: Number(e.target.value) })} className="rm-input" />
          </div>

          <div className="sm:col-span-2">
            <OrderLocationPicker
              lat={form.lat}
              lng={form.lng}
              address={form.delivery_address}
              locality={form.locality}
              confirmed={form.location_confirmed}
              hasExistingSavedLocation={Boolean(editingOrder && editingOrder.lat !== undefined && editingOrder.lng !== undefined)}
              onChange={(patch) => setForm((prev) => ({ ...prev, ...patch }))}
              onConfirm={() => {
                setForm((prev) => ({ ...prev, location_confirmed: true }))
                addToast('Delivery location confirmed.', 'success')
              }}
              onClear={() => setForm((prev) => ({ ...prev, lat: '', lng: '', delivery_address: '', locality: '', location_confirmed: false }))}
            />
          </div>

          <div className="sm:col-span-2">
            <label className="rm-label">Delivery address *</label>
            <input required value={form.delivery_address} onChange={(e) => setForm({ ...form, delivery_address: e.target.value })} className="rm-input" placeholder="MVP Colony, Visakhapatnam" />
          </div>
          <div>
            <label className="rm-label">House / Flat number</label>
            <input value={form.house_number} onChange={(e) => setForm({ ...form, house_number: e.target.value })} className="rm-input" placeholder="Flat 4B, Plot 12" />
          </div>
          <div>
            <label className="rm-label">Landmark</label>
            <input value={form.landmark} onChange={(e) => setForm({ ...form, landmark: e.target.value })} className="rm-input" placeholder="Near Metro Station / Park" />
          </div>
          <div>
            <label className="rm-label">Locality</label>
            <input value={form.locality} onChange={(e) => setForm({ ...form, locality: e.target.value })} className="rm-input" placeholder="MVP Colony" />
          </div>
          <div>
            <label className="rm-label">Delivery notes</label>
            <input value={form.delivery_instructions} onChange={(e) => setForm({ ...form, delivery_instructions: e.target.value })} className="rm-input" placeholder="Call before arrival, gate code..." />
          </div>
          <div>
            <label className="rm-label">Latitude *</label>
            <input type="number" step="any" required value={form.lat} onChange={(e) => setForm({ ...form, lat: e.target.value, location_confirmed: false })} className="rm-input" placeholder="17.7420" />
          </div>
          <div>
            <label className="rm-label">Longitude *</label>
            <input type="number" step="any" required value={form.lng} onChange={(e) => setForm({ ...form, lng: e.target.value, location_confirmed: false })} className="rm-input" placeholder="83.3120" />
          </div>
          <div>
            <label className="rm-label">Category</label>
            <select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} className="rm-input">
              {categories.map((c) => <option key={c.name} value={c.name}>{c.name}{c.restriction === 'prohibited' ? ' (Blocked)' : c.restriction === 'restricted' ? ' (Approval req.)' : ''}</option>)}
            </select>
          </div>
          <div>
            <label className="rm-label">Priority</label>
            <select value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })} className="rm-input">
              <option value="low">Low</option>
              <option value="normal">Normal</option>
              <option value="high">High</option>
              <option value="urgent">Urgent</option>
            </select>
          </div>
          <div className="sm:col-span-2">
            <label className="rm-label">Required vehicle type</label>
            <select value={form.required_vehicle_type} onChange={(e) => setForm({ ...form, required_vehicle_type: e.target.value })} className="rm-input">
              <option value="any">Any compatible</option>
              <option value="van">Van</option>
              <option value="mini_truck">Mini truck</option>
              <option value="heavy_truck">Heavy truck</option>
              <option value="refrigerated">Refrigerated</option>
            </select>
          </div>
          <div className="sm:col-span-2 flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => { setModalOpen(false); setEditingOrder(null) }} className="rm-btn-secondary">Cancel</button>
            <button type="submit" className="rm-btn-primary">{editingOrder ? 'Update order' : 'Save order'}</button>
          </div>
        </form>
      </Modal>

      {/* Emergency Order Insertion Modal */}
      <Modal open={emergencyOpen} onClose={() => setEmergencyOpen(false)} title="Urgent / Emergency Order Insertion" maxWidth="max-w-xl">
        <form onSubmit={handleEmergencyPreview} className="grid grid-cols-2 gap-3">
          <div>
            <label className="rm-label">Order ID *</label>
            <input required value={form.order_id} onChange={(e) => setForm({ ...form, order_id: e.target.value })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Customer *</label>
            <input required value={form.customer_name} onChange={(e) => setForm({ ...form, customer_name: e.target.value })} className="rm-input" placeholder="Apollo Hospital" />
          </div>
          <div className="col-span-2">
            <label className="rm-label">Address *</label>
            <input required value={form.delivery_address} onChange={(e) => setForm({ ...form, delivery_address: e.target.value })} className="rm-input" placeholder="Siripuram, Visakhapatnam" />
          </div>
          <div>
            <label className="rm-label">Latitude</label>
            <input type="number" step="any" required value={form.lat} onChange={(e) => setForm({ ...form, lat: Number(e.target.value) })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Longitude</label>
            <input type="number" step="any" required value={form.lng} onChange={(e) => setForm({ ...form, lng: Number(e.target.value) })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Weight (kg) *</label>
            <input type="number" min="1" required value={form.weight_kg} onChange={(e) => setForm({ ...form, weight_kg: Number(e.target.value) })} className="rm-input" />
          </div>
          <div>
            <label className="rm-label">Category</label>
            <select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} className="rm-input">
              <option value="General goods">General goods</option>
              <option value="Medicines">Medicines</option>
              <option value="Electronics">Electronics</option>
              <option value="Food products">Food products</option>
            </select>
          </div>
          <div className="col-span-2">
            <button type="submit" className="rm-btn-secondary w-full">Evaluate best active vehicle</button>
          </div>
        </form>

        {emPreview && (
          <div className={`mt-4 p-4 rounded-xl border text-sm ${emPreview.feasible ? 'bg-emerald-50 border-emerald-200 text-emerald-950' : 'bg-red-50 border-red-200 text-red-900'}`}>
            {emPreview.feasible ? (
              <div className="space-y-2">
                <div className="font-bold flex items-center gap-1.5"><CheckCircle2 className="w-4 h-4 text-emerald-600" /> Best match: {emPreview.vehicle_code} (Stop #{emPreview.insert_position})</div>
                <div className="text-xs">Warehouse: {emPreview.warehouse_name} · +{emPreview.additional_distance_km} km · +₹{emPreview.additional_cost}</div>
                <div className="text-xs">Remaining capacity after insert: {emPreview.available_capacity_after_kg} kg (Util {emPreview.new_utilization_pct}%)</div>
                <button onClick={handleEmergencyApply} className="rm-btn-primary w-full mt-2">Confirm & Insert Order</button>
              </div>
            ) : (
              <div className="flex items-start gap-2"><AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" /> {emPreview.message}</div>
            )}
          </div>
        )}
      </Modal>

      {/* Create Trip Modal */}
      <Modal open={tripModalOpen} onClose={() => setTripModalOpen(false)} title="Create Trip from Selected Orders" maxWidth="max-w-lg">
        <form onSubmit={handleCreateTrip} className="space-y-4">
          <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)] text-xs text-[var(--rm-text)]">
            <div className="font-bold">Selected: {selectedOrderIds.length} order(s)</div>
            <div className="text-[var(--rm-text-muted)] mt-0.5">
              Total cargo weight: <b>{orders.filter((o) => selectedOrderIds.includes(o.order_id)).reduce((s, o) => s + Number(o.weight_kg || 0), 0).toFixed(1)} kg</b>
            </div>
          </div>
          <div>
            <label className="rm-label">Warehouse *</label>
            <select required value={tripForm.warehouse_id} onChange={(e) => setTripForm({ ...tripForm, warehouse_id: e.target.value, vehicle_id: '', driver_id: '' })} className="rm-input">
              <option value="">Select warehouse...</option>
              {warehouses.filter((w) => w.status === 'active').map((w) => (
                <option key={w.id} value={w.id}>{w.name} ({w.warehouse_code})</option>
              ))}
            </select>
          </div>
          <div>
            <label className="rm-label">Vehicle (eligible & available in warehouse)</label>
            <select value={tripForm.vehicle_id} onChange={(e) => setTripForm({ ...tripForm, vehicle_id: e.target.value })} className="rm-input">
              <option value="">Assign later (draft)</option>
              {vehicles.filter((v) => v.warehouse_id === tripForm.warehouse_id && ['available', 'assigned'].includes(v.status)).map((v) => (
                <option key={v.id} value={v.id}>{v.vehicle_code} — {v.registration_number} ({v.max_weight_kg} kg)</option>
              ))}
            </select>
          </div>
          <div>
            <label className="rm-label">Driver (verified & available)</label>
            <select value={tripForm.driver_id} onChange={(e) => setTripForm({ ...tripForm, driver_id: e.target.value })} className="rm-input">
              <option value="">Assign later / vehicle default</option>
              {drivers.filter((d) => d.verification_status === 'verified' && ['available', 'assigned', 'on_duty'].includes(d.availability) && (!tripForm.warehouse_id || d.warehouse_id === tripForm.warehouse_id)).map((d) => (
                <option key={d.id} value={d.id}>{d.name} ({d.licence_category || 'LIC'})</option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="rm-label">Scheduled date</label>
              <input type="date" value={tripForm.scheduled_date} onChange={(e) => setTripForm({ ...tripForm, scheduled_date: e.target.value })} className="rm-input" />
            </div>
            <div>
              <label className="rm-label">Objective</label>
              <select value={tripForm.objective} onChange={(e) => setTripForm({ ...tripForm, objective: e.target.value })} className="rm-input">
                <option value="min_distance">Shortest distance</option>
                <option value="lowest_fuel_cost">Lowest fuel cost</option>
                <option value="lowest_total_cost">Lowest total cost</option>
                <option value="avoid_tolls">Avoid tolls</option>
                <option value="balanced">Balanced</option>
              </select>
            </div>
          </div>
          <div>
            <label className="rm-label">Verified toll charges (₹, optional)</label>
            <input type="number" step="0.01" min="0" value={tripForm.verified_toll_charges} onChange={(e) => setTripForm({ ...tripForm, verified_toll_charges: e.target.value })} className="rm-input" placeholder="Leave blank if unavailable" />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setTripModalOpen(false)} className="rm-btn-secondary">Cancel</button>
            <button type="submit" disabled={creatingTrip} className="rm-btn-primary">{creatingTrip ? 'Creating...' : 'Create Trip'}</button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => handleDelete(deleteTarget)}
        title="Delete order?"
        message={`Remove ${deleteTarget?.order_id} (${deleteTarget?.customer_name})?`}
        confirmText="Delete"
        danger
      />
    </div>
  )
}
