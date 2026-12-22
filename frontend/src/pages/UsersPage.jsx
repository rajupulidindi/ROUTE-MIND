import React, { useEffect, useState } from 'react'
import { Users, Plus, CheckCircle2, Circle, ArrowRight, ShieldCheck } from 'lucide-react'
import { Link } from 'react-router-dom'
import api from '../services/api'
import { StatusBadge, Modal } from '../components/UIComponents'
import { PasswordInput } from '../components/PasswordInput'
import { useToast } from '../context/ToastContext'

const EMPTY_USER = {
  name: '', email: '', password: '', role: 'warehouse_manager', assigned_warehouses: [], driver_id: '',
}

export default function UsersPage() {
  const { addToast } = useToast()
  const [users, setUsers] = useState([])
  const [drivers, setDrivers] = useState([])
  const [warehouses, setWarehouses] = useState([])
  const [setup, setSetup] = useState(null)
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState(null)
  const [form, setForm] = useState(EMPTY_USER)

  const load = async () => {
    const [uRes, dRes, wRes, sRes] = await Promise.all([
      api.get('/company/users'),
      api.get('/drivers'),
      api.get('/warehouses'),
      api.get('/company/setup-status'),
    ])
    setUsers(uRes.data.users || [])
    setDrivers(dRes.data.drivers || [])
    setWarehouses(wRes.data.warehouses || [])
    setSetup(sRes.data)
  }

  useEffect(() => { load() }, [])

  const toggleWh = (wid) => {
    setForm((f) => ({
      ...f,
      assigned_warehouses: f.assigned_warehouses.includes(wid)
        ? f.assigned_warehouses.filter((x) => x !== wid)
        : [...f.assigned_warehouses, wid],
    }))
  }

  const openCreate = () => {
    setEditing(null)
    setForm(EMPTY_USER)
    setOpen(true)
  }

  const openEdit = (u) => {
    setEditing(u)
    setForm({
      name: u.name,
      email: u.email,
      password: '',
      role: u.role,
      assigned_warehouses: u.assigned_warehouses || [],
      driver_id: u.driver_id || '',
      is_active: u.is_active !== false,
    })
    setOpen(true)
  }

  const handleSave = async (e) => {
    e.preventDefault()
    try {
      if (editing) {
        await api.put(`/company/users/${editing.id}`, {
          name: form.name,
          role: form.role,
          assigned_warehouses: form.assigned_warehouses,
          driver_id: form.driver_id || null,
          is_active: form.is_active,
        })
        addToast('User updated.', 'success')
      } else {
        await api.post('/company/users', form)
        addToast('Team login created.', 'success')
      }
      setOpen(false)
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not save user.', 'error')
    }
  }

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl sm:text-3xl font-extrabold text-[var(--rm-text)] dark:text-white flex items-center gap-2">
            <Users className="w-7 h-7 text-[#203B32] dark:text-[#91B6A2] dark:text-teal-400 shrink-0" /> Team & Logins
          </h1>
          <p className="text-sm text-[#64746D] dark:text-[#AAB8B0]">Link driver accounts to driver profiles and assign warehouse managers to authorized depots</p>
        </div>
        <button onClick={openCreate} className="rm-btn-primary">
          <Plus className="w-4 h-4" /> Add login
        </button>
      </div>

      {/* Live Company Setup Checklist */}
      {setup && (
        <div className="rm-card p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-extrabold text-sm text-[var(--rm-text)] dark:text-white">
              <ShieldCheck className="w-4 h-4 text-[#203B32] dark:text-[#91B6A2]" />
              Workspace Setup ({setup.complete_count}/{setup.total_steps} complete)
            </div>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
            {setup.steps.map((s) => (
              <Link
                key={s.key}
                to={s.path}
                className={`p-3 rounded-xl border text-xs flex items-center justify-between gap-2 transition ${
                  s.done
                    ? 'bg-emerald-50/60 border-emerald-200 text-emerald-900 dark:bg-emerald-950/40 dark:border-emerald-800 dark:text-emerald-200'
                    : 'bg-amber-50/60 border-amber-200 text-amber-900 dark:bg-amber-950/40 dark:border-amber-800 dark:text-amber-200 hover:border-amber-400'
                }`}
              >
                <div className="flex items-center gap-2 min-w-0">
                  {s.done ? <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" /> : <Circle className="w-4 h-4 shrink-0 text-amber-600" />}
                  <span className="font-semibold truncate">{s.label}</span>
                </div>
                <ArrowRight className="w-3.5 h-3.5 shrink-0 opacity-60" />
              </Link>
            ))}
          </div>
        </div>
      )}

      {/* Users Table */}
      <div className="rm-card overflow-x-auto">
        <table className="w-full text-sm min-w-[680px]">
          <thead className="bg-slate-50 dark:bg-[#222F28]/70 text-xs font-bold text-slate-600 dark:text-slate-300 border-b border-slate-200 dark:border-[#303D35]">
            <tr>
              <th className="px-4 py-3 text-left">User</th>
              <th className="px-4 py-3 text-left">Role</th>
              <th className="px-4 py-3 text-left">Authorized Warehouses</th>
              <th className="px-4 py-3 text-left">Linked Driver</th>
              <th className="px-4 py-3 text-left">Status</th>
              <th className="px-4 py-3 text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {users.map((u) => (
              <tr key={u.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                <td className="px-4 py-3">
                  <div className="font-bold text-[var(--rm-text)] dark:text-white">{u.name}</div>
                  <div className="text-xs text-[#64746D] dark:text-[#AAB8B0]">{u.email}</div>
                </td>
                <td className="px-4 py-3 capitalize text-xs font-semibold text-slate-700 dark:text-slate-300">
                  {String(u.role).replace(/_/g, ' ')}
                </td>
                <td className="px-4 py-3 text-xs">
                  {u.role === 'driver'
                    ? <span className="text-[var(--rm-text-muted)]">Via assigned vehicle</span>
                    : u.warehouse_codes?.length
                    ? u.warehouse_codes.join(', ')
                    : <span className="text-[var(--rm-warning-text)] font-semibold">None assigned</span>}
                </td>
                <td className="px-4 py-3 text-xs">
                  {u.driver_code ? `${u.driver_code} — ${u.driver_name}` : u.role === 'driver' ? <span className="text-red-600 font-semibold">Unlinked</span> : '—'}
                </td>
                <td className="px-4 py-3">
                  <StatusBadge status={u.is_active === false ? 'inactive' : 'active'} />
                </td>
                <td className="px-4 py-3 text-right">
                  <button onClick={() => openEdit(u)} className="rm-btn-secondary py-1.5 px-3 text-xs">Edit</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <Modal open={open} onClose={() => setOpen(false)} title={editing ? `Edit ${editing.email}` : 'Create Team Login'}>
        <form onSubmit={handleSave} className="space-y-4">
          <div>
            <label className="rm-label">Full name *</label>
            <input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="rm-input" />
          </div>
          {!editing && (
            <>
              <div>
                <label className="rm-label">Work email *</label>
                <input type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} className="rm-input" />
              </div>
              <div>
                <label className="rm-label">Temporary password (min 8 chars) *</label>
                <PasswordInput required minLength={8} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} autoComplete="new-password" />
              </div>
            </>
          )}
          <div>
            <label className="rm-label">Role</label>
            <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} className="rm-input">
              <option value="warehouse_manager">Warehouse manager</option>
              <option value="driver">Driver</option>
            </select>
          </div>
          {form.role === 'warehouse_manager' && (
            <div>
              <label className="rm-label">Authorized warehouses</label>
              <div className="flex flex-wrap gap-2">
                {warehouses.map((w) => (
                  <button
                    key={w.id}
                    type="button"
                    onClick={() => toggleWh(w.id)}
                    className={`px-3 py-1.5 rounded-xl text-xs font-bold border ${
                      form.assigned_warehouses.includes(w.id)
                        ? 'bg-[#203B32] text-white border-[#203B32]'
                        : 'bg-white dark:bg-[#222F28] border-slate-300 dark:border-[#303D35]'
                    }`}
                  >
                    {w.warehouse_code} — {w.locality}
                  </button>
                ))}
              </div>
            </div>
          )}
          {form.role === 'driver' && (
            <div>
              <label className="rm-label">Link to driver profile (unique)</label>
              <select value={form.driver_id} onChange={(e) => setForm({ ...form, driver_id: e.target.value })} className="rm-input">
                <option value="">Select driver...</option>
                {drivers.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.driver_code} — {d.name} ({d.vehicle_code || 'No truck'}){d.linked_login_email && d.id !== editing?.driver_id ? ` [linked: ${d.linked_login_email}]` : ''}
                  </option>
                ))}
              </select>
            </div>
          )}
          {editing && (
            <label className="flex items-center gap-2 text-sm font-semibold">
              <input type="checkbox" checked={form.is_active !== false} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} />
              Account active
            </label>
          )}
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setOpen(false)} className="rm-btn-secondary">Cancel</button>
            <button type="submit" className="rm-btn-primary">Save</button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
