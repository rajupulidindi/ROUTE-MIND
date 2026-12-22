import React, { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Plus, Trash2, Truck, Edit2, ShieldCheck, XCircle, Mail } from 'lucide-react'
import api from '../services/api'
import { StatusBadge, Modal } from '../components/UIComponents'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'

const EMPTY_D = {
  driver_code: '', employee_id: '', name: '', phone: '', email: '',
  licence_number: '', licence_expiry_date: '2028-12-31', experience_years: 2,
  warehouse_id: '', vehicle_id: '', availability: 'available',
}

export default function DriversPage() {
  const { user } = useAuth()
  const { addToast } = useToast()
  const isAdmin = user?.role === 'admin'
  const [drivers, setDrivers] = useState([])
  const [warehouses, setWarehouses] = useState([])
  const [vehicles, setVehicles] = useState([])
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState(null)
  const [form, setForm] = useState(EMPTY_D)
  const [inviteInfo, setInviteInfo] = useState(null)
  const [rejectTarget, setRejectTarget] = useState(null)
  const [rejectReason, setRejectReason] = useState('')

  const load = async () => {
    const [dRes, wRes, vRes] = await Promise.all([
      api.get('/drivers'),
      api.get('/warehouses'),
      api.get('/vehicles'),
    ])
    setDrivers(dRes.data.drivers || [])
    setWarehouses(wRes.data.warehouses || [])
    setVehicles(vRes.data.vehicles || [])
  }

  useEffect(() => { load() }, [])

  const openCreate = () => {
    setEditing(null)
    setForm({ ...EMPTY_D, warehouse_id: warehouses[0]?.id || '' })
    setOpen(true)
  }

  const openEdit = (d) => {
    setEditing(d)
    setForm({
      driver_code: d.driver_code || '',
      employee_id: d.employee_id || '',
      name: d.name || '',
      phone: d.phone || '',
      email: d.email || '',
      licence_number: d.licence_number || '',
      licence_expiry_date: d.licence_expiry_date || '',
      experience_years: d.experience_years || 0,
      warehouse_id: d.warehouse_id || '',
      vehicle_id: d.vehicle_id || '',
      availability: d.availability || 'available',
    })
    setOpen(true)
  }

  const handleSave = async (e) => {
    e.preventDefault()
    try {
      if (editing) {
        await api.put(`/drivers/${editing.id}`, form)
        addToast('Driver updated successfully.', 'success')
      } else {
        await api.post('/drivers', form)
        addToast('Driver registered (awaiting manual verification).', 'success')
      }
      setOpen(false)
      setEditing(null)
      setForm(EMPTY_D)
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not save driver.', 'error')
    }
  }

  const verifyDriver = async (d, status, reason = '') => {
    try {
      const { data } = await api.post(`/drivers/${d.id}/verify`, { status, reason })
      addToast(data.message, status === 'verified' ? 'success' : 'warning')
      setRejectTarget(null)
      setRejectReason('')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Verification failed.', 'error')
    }
  }

  const sendInvite = async (d) => {
    try {
      const { data } = await api.post(`/drivers/${d.id}/invite`)
      setInviteInfo(data)
      addToast('Driver invitation token generated.', 'success')
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not generate invite.', 'error')
    }
  }

  const handleDelete = async (d) => {
    try {
      await api.delete(`/drivers/${d.id}`)
      addToast(`Removed driver ${d.name}.`, 'info')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Delete failed.', 'error')
    }
  }

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl sm:text-3xl font-bold text-[var(--rm-text)]">Drivers</h1>
          <p className="text-sm text-[var(--rm-text-muted)]">Manual licence verification (not government API verified), conflict-free vehicle assignments & rest status</p>
        </div>
        <button onClick={openCreate} className="rm-btn-primary">
          <Plus className="w-4 h-4" /> Add driver
        </button>
      </div>

      <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {drivers.map((d) => (
          <div key={d.id} className="rm-card p-5 space-y-3 min-w-0">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-3 min-w-0">
                <div className="w-11 h-11 rounded-full bg-[var(--rm-surface-alt)] text-[var(--rm-primary)] font-bold text-sm flex items-center justify-center shrink-0">
                  {d.name.split(' ').map((x) => x[0]).join('').slice(0, 2).toUpperCase()}
                </div>
                <div className="min-w-0">
                  <Link to={`/drivers/${d.id}`} className="font-bold text-[var(--rm-text)] hover:text-[var(--rm-primary)] hover:underline truncate block">{d.name}</Link>
                  <div className="text-xs text-[var(--rm-text-muted)] truncate">{d.employee_id} · {d.warehouse_name || 'Unassigned'}</div>
                </div>
              </div>
              <div className="flex items-center gap-1 shrink-0">
                <button onClick={() => openEdit(d)} aria-label={`Edit ${d.name}`} className="p-1.5 rounded-lg text-[var(--rm-text-muted)] hover:bg-[var(--rm-surface-alt)]">
                  <Edit2 className="w-4 h-4" />
                </button>
                {isAdmin && (
                  <button onClick={() => handleDelete(d)} aria-label={`Delete ${d.name}`} className="p-1.5 rounded-lg text-[var(--rm-text-muted)] hover:text-[var(--rm-danger-text)]">
                    <Trash2 className="w-4 h-4" />
                  </button>
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 text-xs pt-2 border-t border-[var(--rm-border)]">
              <span className="inline-flex items-center gap-1 font-bold text-[var(--rm-primary)]">
                <Truck className="w-3.5 h-3.5" /> {d.vehicle_code || 'Unassigned'}
              </span>
              <div className="flex gap-1.5">
                <StatusBadge status={d.on_approved_rest ? 'on_rest' : d.availability} />
                <StatusBadge status={d.verification_status === 'verified' ? 'approved' : d.verification_status === 'rejected' ? 'failed' : 'pending'} />
              </div>
            </div>

            <div className="text-xs text-[var(--rm-text-muted)] space-y-0.5">
              <div>Licence: {d.licence_number || '—'} · Exp: <b className={d.licence_expired ? 'text-[var(--rm-danger-text)]' : 'text-[var(--rm-text)]'}>{d.licence_expiry_date || 'Unset'}{d.licence_expired ? ' (EXPIRED)' : ''}</b></div>
              <div>Phone: {d.phone || '—'} · Completed: <b className="text-[var(--rm-text)]">{d.completed_deliveries ?? 0}</b></div>
              <div>Login: {d.linked_login_email || <span className="text-[var(--rm-warning-text)] font-semibold">Not linked</span>}</div>
              {d.reported_breakdown && <div className="text-[var(--rm-danger-text)] font-semibold">Active breakdown reported</div>}
            </div>

            {isAdmin && (
              <div className="flex flex-wrap gap-1.5 pt-2 border-t border-[var(--rm-border)]">
                {d.verification_status !== 'verified' && (
                  <button onClick={() => verifyDriver(d, 'verified')} className="rm-btn-primary py-1.5 px-2.5 text-xs">
                    <ShieldCheck className="w-3.5 h-3.5" /> Verify (Manual)
                  </button>
                )}
                {d.verification_status !== 'rejected' && (
                  <button onClick={() => setRejectTarget(d)} className="rm-btn-secondary py-1.5 px-2.5 text-xs text-[var(--rm-danger-text)]">
                    <XCircle className="w-3.5 h-3.5" /> Reject
                  </button>
                )}
                {!d.linked_login_email && d.email && (
                  <button onClick={() => sendInvite(d)} className="rm-btn-secondary py-1.5 px-2.5 text-xs">
                    <Mail className="w-3.5 h-3.5" /> Invite
                  </button>
                )}
              </div>
            )}
          </div>
        ))}
      </div>

      <Modal open={open} onClose={() => { setOpen(false); setEditing(null) }} title={editing ? `Edit ${editing.name}` : 'Add Driver'}>
        <form onSubmit={handleSave} className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
          <div><label className="rm-label">Full name *</label><input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="rm-input" /></div>
          <div><label className="rm-label">Employee ID *</label><input required disabled={!!editing} value={form.employee_id} onChange={(e) => setForm({ ...form, employee_id: e.target.value })} className="rm-input" placeholder="EMP-201" /></div>
          <div><label className="rm-label">Email</label><input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} className="rm-input" /></div>
          <div><label className="rm-label">Phone</label><input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} className="rm-input" /></div>
          <div><label className="rm-label">Licence number</label><input value={form.licence_number} onChange={(e) => setForm({ ...form, licence_number: e.target.value })} className="rm-input" /></div>
          <div><label className="rm-label">Licence expiry date</label><input type="date" value={form.licence_expiry_date} onChange={(e) => setForm({ ...form, licence_expiry_date: e.target.value })} className="rm-input" /></div>
          <div>
            <label className="rm-label">Warehouse</label>
            <select value={form.warehouse_id} onChange={(e) => setForm({ ...form, warehouse_id: e.target.value })} className="rm-input">
              <option value="">None</option>
              {warehouses.map((w) => <option key={w.id} value={w.id}>{w.warehouse_code} — {w.locality}</option>)}
            </select>
          </div>
          <div>
            <label className="rm-label">Assigned vehicle</label>
            <select value={form.vehicle_id} onChange={(e) => setForm({ ...form, vehicle_id: e.target.value })} className="rm-input">
              <option value="">None</option>
              {vehicles.map((v) => <option key={v.id} value={v.id}>{v.vehicle_code} ({v.max_weight_kg} kg)</option>)}
            </select>
          </div>
          <div><label className="rm-label">Experience (years)</label><input type="number" min="0" value={form.experience_years} onChange={(e) => setForm({ ...form, experience_years: e.target.value })} className="rm-input" /></div>
          <div>
            <label className="rm-label">Availability</label>
            <select value={form.availability} onChange={(e) => setForm({ ...form, availability: e.target.value })} className="rm-input">
              <option value="available">Available</option>
              <option value="on_duty">On duty</option>
              <option value="on_rest">On rest</option>
              <option value="on_leave">On leave</option>
              <option value="inactive">Inactive</option>
            </select>
          </div>
          <div className="sm:col-span-2 flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setOpen(false)} className="rm-btn-secondary">Cancel</button>
            <button type="submit" className="rm-btn-primary">Save driver</button>
          </div>
        </form>
      </Modal>

      <Modal open={!!rejectTarget} onClose={() => { setRejectTarget(null); setRejectReason('') }} title="Reject Driver Verification" maxWidth="max-w-md">
        <form onSubmit={(e) => { e.preventDefault(); verifyDriver(rejectTarget, 'rejected', rejectReason) }} className="space-y-3">
          <label className="rm-label">Reason *</label>
          <textarea required rows={3} value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} className="rm-input" placeholder="e.g., Unclear licence scan, mismatching name..." />
          <button type="submit" className="rm-btn-primary w-full">Confirm Rejection</button>
        </form>
      </Modal>

      <Modal open={!!inviteInfo} onClose={() => setInviteInfo(null)} title="Driver Invitation Token" maxWidth="max-w-md">
        {inviteInfo && (
          <div className="space-y-3 text-xs text-[var(--rm-text)]">
            <p>Share this single-use invitation with <b>{inviteInfo.email}</b> to activate at <code>/driver-activate</code> (valid 72h).</p>
            {inviteInfo.dev_invite_token && (
              <div className="p-3 rounded-lg bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] break-all font-mono">
                {inviteInfo.dev_invite_token}
              </div>
            )}
            <button onClick={() => setInviteInfo(null)} className="rm-btn-primary w-full">Done</button>
          </div>
        )}
      </Modal>
    </div>
  )
}
