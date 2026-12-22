import React, { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Shield, Building2, Activity, Plus, CheckCircle2, XCircle, PauseCircle, RefreshCw, ArrowRight, FileBarChart, Settings, AlertCircle } from 'lucide-react'
import api from '../services/api'
import { KpiCard, StatusBadge, Modal } from '../components/UIComponents'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'

export default function SuperAdminPage() {
  const { switchCompany, loadCompaniesForAdmin } = useAuth()
  const { addToast } = useToast()
  const navigate = useNavigate()
  const [tab, setTab] = useState('companies')
  const [overview, setOverview] = useState(null)
  const [companies, setCompanies] = useState([])
  const [consolidated, setConsolidated] = useState(null)
  const [logs, setLogs] = useState([])
  const [settings, setSettings] = useState(null)
  const [statusFilter, setStatusFilter] = useState('')
  const [logOutcomeFilter, setLogOutcomeFilter] = useState('')
  const [createOpen, setCreateOpen] = useState(false)
  const [newComp, setNewComp] = useState({ name: '', email: '', contact_name: '', phone: '', city: '', gstin: '', status: 'approved' })
  const [reasonModal, setReasonModal] = useState({ open: false, company: null, status: '', reason: '' })

  const loadAll = async () => {
    try {
      const [ov, co, cons, lg, st] = await Promise.all([
        api.get('/admin/overview'),
        api.get('/admin/companies', { params: statusFilter ? { status: statusFilter } : {} }),
        api.get('/admin/reports/consolidated'),
        api.get('/admin/audit-logs', { params: logOutcomeFilter ? { outcome: logOutcomeFilter } : {} }),
        api.get('/admin/settings'),
      ])
      setOverview(ov.data)
      setCompanies(co.data.companies || [])
      setConsolidated(cons.data)
      setLogs(lg.data.logs || [])
      setSettings(st.data.settings)
      loadCompaniesForAdmin()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not load platform overview.', 'error')
    }
  }

  useEffect(() => {
    loadAll()
  }, [statusFilter, logOutcomeFilter])

  const changeStatus = async (companyId, status, reason = '') => {
    try {
      await api.patch(`/admin/companies/${companyId}/status`, { status, reason })
      addToast(`Company status updated to ${status.replace('_', ' ')}.`, 'success')
      setReasonModal({ open: false, company: null, status: '', reason: '' })
      loadAll()
    } catch (err) {
      addToast(err.response?.data?.error || 'Update failed.', 'error')
    }
  }

  const handleCreate = async (e) => {
    e.preventDefault()
    try {
      await api.post('/admin/companies', newComp)
      addToast('Company created successfully.', 'success')
      setCreateOpen(false)
      setNewComp({ name: '', email: '', contact_name: '', phone: '', city: '', gstin: '', status: 'approved' })
      loadAll()
    } catch (err) {
      addToast(err.response?.data?.error || 'Creation failed.', 'error')
    }
  }

  const saveSettings = async (e) => {
    e.preventDefault()
    try {
      const { data } = await api.put('/admin/settings', settings)
      setSettings(data.settings)
      addToast('Platform policies saved.', 'success')
    } catch (err) {
      addToast(err.response?.data?.error || 'Failed to save settings.', 'error')
    }
  }

  const openWorkspace = (c) => {
    switchCompany(c)
    navigate('/dashboard')
  }

  const health = overview?.system_health || {}

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl sm:text-3xl font-bold text-[var(--rm-text)] flex items-center gap-2">
            <Shield className="w-7 h-7 text-[var(--rm-primary)]" /> Central Admin Platform
          </h1>
          <p className="text-sm text-[var(--rm-text-muted)]">
            Single central Admin · {overview ? `${health.database_ok ? 'DB Connected' : 'DB Issue'} (${health.database_mode || 'unknown'})` : 'Checking database...'} · {overview?.admin_count ?? 1} active Admin account
          </p>
        </div>
        <button onClick={() => setCreateOpen(true)} className="rm-btn-primary">
          <Plus className="w-4 h-4" /> Register Company
        </button>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard icon={Building2} label="Companies" value={overview?.total_companies ?? 0} sub={`${overview?.approved_companies ?? 0} approved · ${overview?.pending_companies ?? 0} pending`} />
        <KpiCard icon={AlertCircle} label="Pending Reviews" value={(overview?.pending_companies ?? 0) + (overview?.pending_driver_verifications ?? 0)} sub={`${overview?.pending_inspections ?? 0} inspections · ${overview?.pending_rest_requests ?? 0} rest`} accent="amber" />
        <KpiCard icon={Activity} label="Active Trips" value={overview?.active_trips ?? 0} sub={`${overview?.open_breakdowns ?? 0} open breakdowns`} accent="green" />
        <KpiCard icon={PauseCircle} label="Suspended" value={overview?.suspended_companies ?? 0} sub={`${overview?.total_orders ?? 0} total orders`} accent="slate" />
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-1.5 border-b border-[var(--rm-border)] pb-2">
        {[
          { id: 'companies', label: 'Companies & Verification', icon: Building2 },
          { id: 'consolidated', label: 'Consolidated Report', icon: FileBarChart },
          { id: 'audit', label: 'Audit Logs', icon: Activity },
          { id: 'settings', label: 'Platform Settings', icon: Settings },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold transition ${
              tab === t.id
                ? 'bg-[var(--rm-primary)] text-[var(--rm-primary-contrast)]'
                : 'text-[var(--rm-text-muted)] hover:bg-[var(--rm-surface-alt)] hover:text-[var(--rm-text)]'
            }`}
          >
            <t.icon className="w-3.5 h-3.5" /> {t.label}
          </button>
        ))}
      </div>

      {tab === 'companies' && (
        <div className="space-y-3 min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="rm-input w-auto text-xs py-2">
              <option value="">All statuses</option>
              {['pending', 'approved', 'needs_info', 'rejected', 'suspended'].map((s) => (
                <option key={s} value={s}>{s.replace('_', ' ')}</option>
              ))}
            </select>
            <button onClick={loadAll} className="rm-btn-secondary py-2 text-xs">
              <RefreshCw className="w-3.5 h-3.5" /> Refresh
            </button>
          </div>
          <div className="rm-card overflow-x-auto">
            <table className="w-full text-sm min-w-[760px]">
              <thead className="bg-[var(--rm-surface-alt)] text-xs font-bold text-[var(--rm-text)] border-b border-[var(--rm-border)]">
                <tr>
                  <th className="px-4 py-3 text-left">Company</th>
                  <th className="px-4 py-3 text-left">Status</th>
                  <th className="px-4 py-3 text-left">Depots / Fleet / Drivers</th>
                  <th className="px-4 py-3 text-left">Orders</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--rm-border)]">
                {companies.map((c) => (
                  <tr key={c.id} className="hover:bg-[var(--rm-surface-alt)]/50">
                    <td className="px-4 py-3">
                      <div className="font-bold text-[var(--rm-text)]">{c.name} {c.is_demo && <span className="ml-1 text-[10px] px-1.5 py-0.5 rounded bg-[var(--rm-info-bg)] text-[var(--rm-info-text)] font-semibold">DEMO</span>}</div>
                      <div className="text-xs text-[var(--rm-text-muted)]">{c.company_code} · {c.email}</div>
                      {c.status_reason && <div className="text-[11px] text-[var(--rm-warning-text)] mt-0.5">Note: {c.status_reason}</div>}
                    </td>
                    <td className="px-4 py-3"><StatusBadge status={c.status} /></td>
                    <td className="px-4 py-3 text-xs text-[var(--rm-text-muted)]">
                      <b className="text-[var(--rm-text)]">{c.warehouse_count}</b> {c.warehouse_count === 1 ? 'depot' : 'depots'} · <b className="text-[var(--rm-text)]">{c.vehicle_count}</b> {c.vehicle_count === 1 ? 'truck' : 'trucks'} · <b className="text-[var(--rm-text)]">{c.driver_count}</b> {c.driver_count === 1 ? 'driver' : 'drivers'}
                    </td>
                    <td className="px-4 py-3 text-xs text-[var(--rm-text)] font-semibold">{c.delivered_count}/{c.order_count} delivered</td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex flex-wrap justify-end gap-1.5">
                        {c.status === 'approved' && (
                          <button onClick={() => openWorkspace(c)} className="rm-btn-primary py-1.5 px-2.5 text-xs">
                            Open <ArrowRight className="w-3 h-3" />
                          </button>
                        )}
                        {c.status !== 'approved' && (
                          <button onClick={() => changeStatus(c.id, 'approved')} className="rm-btn-primary py-1.5 px-2.5 text-xs">
                            <CheckCircle2 className="w-3 h-3" /> Approve
                          </button>
                        )}
                        {c.status === 'pending' && (
                          <>
                            <button onClick={() => setReasonModal({ open: true, company: c, status: 'needs_info', reason: '' })} className="rm-btn-secondary py-1.5 px-2.5 text-xs">Needs Info</button>
                            <button onClick={() => setReasonModal({ open: true, company: c, status: 'rejected', reason: '' })} className="rm-btn-secondary py-1.5 px-2.5 text-xs text-[var(--rm-danger-text)]">
                              <XCircle className="w-3 h-3" /> Reject
                            </button>
                          </>
                        )}
                        {c.status === 'approved' && (
                          <button onClick={() => setReasonModal({ open: true, company: c, status: 'suspended', reason: '' })} className="rm-btn-secondary py-1.5 px-2.5 text-xs text-[var(--rm-danger-text)]">Suspend</button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === 'consolidated' && consolidated && (
        <div className="rm-card overflow-x-auto">
          <div className="px-4 py-3 border-b border-[var(--rm-border)] text-xs text-[var(--rm-text-muted)]">
            Admin-only consolidated overview. Metrics are calculated per company independently and never mix vehicles, orders, or routes.
          </div>
          <table className="w-full text-sm min-w-[780px]">
            <thead className="bg-[var(--rm-surface-alt)] text-xs font-bold text-[var(--rm-text)] border-b border-[var(--rm-border)]">
              <tr>
                <th className="px-4 py-3 text-left">Company</th>
                <th className="px-4 py-3 text-left">Depots / Fleet</th>
                <th className="px-4 py-3 text-left">Orders</th>
                <th className="px-4 py-3 text-left">Trips</th>
                <th className="px-4 py-3 text-right">Planned km</th>
                <th className="px-4 py-3 text-right">Est. Cost (₹)</th>
                <th className="px-4 py-3 text-right">Invoiced (₹)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--rm-border)]">
              {consolidated.companies.map((r) => (
                <tr key={r.company_id}>
                  <td className="px-4 py-3 font-semibold text-[var(--rm-text)]">{r.company_name} <span className="text-xs text-[var(--rm-text-muted)]">({r.status})</span></td>
                  <td className="px-4 py-3 text-xs">{r.warehouses} / {r.vehicles}</td>
                  <td className="px-4 py-3 text-xs">{r.delivered}/{r.orders}</td>
                  <td className="px-4 py-3 text-xs">{r.trips ?? 0}</td>
                  <td className="px-4 py-3 text-right text-xs">{r.planned_distance_km}</td>
                  <td className="px-4 py-3 text-right text-xs">₹{Number(r.planned_incremental_cost || 0).toLocaleString('en-IN')}</td>
                  <td className="px-4 py-3 text-right text-xs">₹{Number(r.invoiced_amount || 0).toLocaleString('en-IN')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'audit' && (
        <div className="space-y-3">
          <div className="flex gap-2">
            <select value={logOutcomeFilter} onChange={(e) => setLogOutcomeFilter(e.target.value)} className="rm-input w-auto text-xs py-2">
              <option value="">All outcomes</option>
              <option value="success">Success</option>
              <option value="failure">Failure</option>
              <option value="denied">Denied</option>
            </select>
          </div>
          <div className="rm-card overflow-x-auto">
            <table className="w-full text-xs min-w-[700px]">
              <thead className="bg-[var(--rm-surface-alt)] font-bold text-[var(--rm-text)] border-b border-[var(--rm-border)]">
                <tr>
                  <th className="px-4 py-2.5 text-left">Event</th>
                  <th className="px-4 py-2.5 text-left">Actor</th>
                  <th className="px-4 py-2.5 text-left">Resource</th>
                  <th className="px-4 py-2.5 text-left">Details</th>
                  <th className="px-4 py-2.5 text-left">Outcome</th>
                  <th className="px-4 py-2.5 text-left">Time</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--rm-border)]">
                {logs.map((l) => (
                  <tr key={l.id}>
                    <td className="px-4 py-2 font-semibold text-[var(--rm-text)]">{l.event_type || l.action}</td>
                    <td className="px-4 py-2 text-[var(--rm-text-muted)]">{l.user_name} ({l.user_role})</td>
                    <td className="px-4 py-2 text-[var(--rm-text-muted)]">{l.entity_type}:{l.entity_id?.slice(0, 10)}</td>
                    <td className="px-4 py-2 text-[var(--rm-text-muted)] max-w-xs truncate">{l.details}</td>
                    <td className="px-4 py-2"><StatusBadge status={l.outcome === 'denied' ? 'failed' : l.outcome === 'failure' ? 'pending' : 'active'} /></td>
                    <td className="px-4 py-2 text-[var(--rm-text-muted)] whitespace-nowrap">{new Date(l.created_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === 'settings' && settings && (
        <form onSubmit={saveSettings} className="rm-card p-6 max-w-xl space-y-4">
          <h2 className="text-lg font-bold text-[var(--rm-text)]">Operational Policy Settings</h2>
          <div className="grid sm:grid-cols-2 gap-4">
            <div>
              <label className="rm-label">Default urgency surcharge (₹)</label>
              <input type="number" min="0" value={settings.default_urgency_surcharge} onChange={(e) => setSettings({ ...settings, default_urgency_surcharge: Number(e.target.value) })} className="rm-input" />
            </div>
            <div>
              <label className="rm-label">Tracking stale threshold (sec)</label>
              <input type="number" min="30" value={settings.location_stale_seconds} onChange={(e) => setSettings({ ...settings, location_stale_seconds: Number(e.target.value) })} className="rm-input" />
            </div>
          </div>
          <label className="flex items-center gap-2 text-sm text-[var(--rm-text)]">
            <input type="checkbox" checked={settings.require_verified_driver_for_dispatch} onChange={(e) => setSettings({ ...settings, require_verified_driver_for_dispatch: e.target.checked })} />
            Require manually verified driver & valid licence for dispatch
          </label>
          <label className="flex items-center gap-2 text-sm text-[var(--rm-text)]">
            <input type="checkbox" checked={settings.require_inspection_for_start} onChange={(e) => setSettings({ ...settings, require_inspection_for_start: e.target.checked })} />
            Require Admin-approved pre-trip inspection before trip start
          </label>
          <label className="flex items-center gap-2 text-sm text-[var(--rm-text)]">
            <input type="checkbox" checked={settings.require_post_trip_inspection} onChange={(e) => setSettings({ ...settings, require_post_trip_inspection: e.target.checked })} />
            Require post-trip inspection before closing trip
          </label>
          <button type="submit" className="rm-btn-primary">Save Settings</button>
        </form>
      )}

      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Register Company (Admin)">
        <form onSubmit={handleCreate} className="space-y-3">
          <div><label className="rm-label">Company name *</label><input required value={newComp.name} onChange={(e) => setNewComp({ ...newComp, name: e.target.value })} className="rm-input" /></div>
          <div><label className="rm-label">Email *</label><input type="email" required value={newComp.email} onChange={(e) => setNewComp({ ...newComp, email: e.target.value })} className="rm-input" /></div>
          <div className="grid grid-cols-2 gap-3">
            <div><label className="rm-label">Contact person</label><input value={newComp.contact_name} onChange={(e) => setNewComp({ ...newComp, contact_name: e.target.value })} className="rm-input" /></div>
            <div><label className="rm-label">City</label><input value={newComp.city} onChange={(e) => setNewComp({ ...newComp, city: e.target.value })} className="rm-input" /></div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div><label className="rm-label">GSTIN</label><input value={newComp.gstin} onChange={(e) => setNewComp({ ...newComp, gstin: e.target.value })} className="rm-input" /></div>
            <div>
              <label className="rm-label">Initial status</label>
              <select value={newComp.status} onChange={(e) => setNewComp({ ...newComp, status: e.target.value })} className="rm-input">
                <option value="approved">Approved</option>
                <option value="pending">Pending review</option>
              </select>
            </div>
          </div>
          <button type="submit" className="rm-btn-primary w-full">Create Company</button>
        </form>
      </Modal>

      <Modal open={reasonModal.open} onClose={() => setReasonModal({ open: false, company: null, status: '', reason: '' })} title={`Mark ${reasonModal.company?.name} as ${reasonModal.status.replace('_', ' ')}`}>
        <form onSubmit={(e) => { e.preventDefault(); changeStatus(reasonModal.company.id, reasonModal.status, reasonModal.reason) }} className="space-y-3">
          <div>
            <label className="rm-label">Reason (required) *</label>
            <textarea required rows={3} value={reasonModal.reason} onChange={(e) => setReasonModal({ ...reasonModal, reason: e.target.value })} className="rm-input" placeholder="Explain decision for audit trail..." />
          </div>
          <button type="submit" className="rm-btn-primary w-full">Confirm Status Change</button>
        </form>
      </Modal>
    </div>
  )
}
