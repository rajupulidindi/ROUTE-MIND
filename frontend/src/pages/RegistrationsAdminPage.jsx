import React, { useEffect, useState, useCallback } from 'react'
import { UserCheck, FileText, CheckCircle2, XCircle, AlertCircle, MapPin } from 'lucide-react'
import api from '../services/api'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { StatusBadge, EmptyState } from '../components/UIComponents'

export default function RegistrationsAdminPage() {
  const { loadCompaniesForAdmin } = useAuth()
  const { addToast } = useToast()
  const [items, setItems] = useState([])
  const [companies, setCompanies] = useState([])
  const [warehouses, setWarehouses] = useState([])
  const [roleFilter, setRoleFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [selected, setSelected] = useState(null)
  const [assignCompany, setAssignCompany] = useState('')
  const [assignWarehouse, setAssignWarehouse] = useState('')
  const [reviewNote, setReviewNote] = useState('')

  const load = useCallback(async () => {
    try {
      const qs = new URLSearchParams()
      if (roleFilter) qs.set('role', roleFilter)
      if (statusFilter) qs.set('status', statusFilter)
      const [regRes, compRes] = await Promise.all([
        api.get(`/admin/registrations?${qs.toString()}`),
        api.get('/admin/companies'),
      ])
      setItems(regRes.data.registrations || [])
      setCompanies(compRes.data.companies || [])
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not load registrations.', 'error')
    }
  }, [roleFilter, statusFilter, addToast])

  useEffect(() => { load() }, [load])

  useEffect(() => {
    if (!assignCompany) { setWarehouses([]); return }
    api.get('/warehouses', { headers: { 'X-Company-Id': assignCompany } })
      .then((res) => setWarehouses(res.data.warehouses || []))
      .catch(() => setWarehouses([]))
  }, [assignCompany])

  const openFile = async (regId, doc) => {
    try {
      const res = await api.get(`/admin/registrations/${regId}/files/${doc.file_id}`, { responseType: 'blob' })
      const url = window.URL.createObjectURL(res.data)
      window.open(url, '_blank', 'noopener,noreferrer')
    } catch {
      addToast('Could not open document.', 'error')
    }
  }

  const handleApprove = async () => {
    if (!selected) return
    try {
      const body = { note: reviewNote || 'Approved by central Admin.' }
      if (assignCompany) body.company_id = assignCompany
      if (assignWarehouse) body.warehouse_id = assignWarehouse
      const { data } = await api.post(`/admin/registrations/${selected.id}/approve`, body)
      addToast(data.message || 'Approved!', 'success')
      setSelected(null)
      setReviewNote('')
      setAssignCompany('')
      setAssignWarehouse('')
      await loadCompaniesForAdmin()
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Approval failed.', 'error')
    }
  }

  const handleReject = async () => {
    if (!selected || !reviewNote.trim()) return addToast('Enter a rejection reason first.', 'error')
    try {
      await api.post(`/admin/registrations/${selected.id}/reject`, { reason: reviewNote })
      addToast('Registration rejected.', 'info')
      setSelected(null)
      setReviewNote('')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Rejection failed.', 'error')
    }
  }

  const handleCorrections = async () => {
    if (!selected || !reviewNote.trim()) return addToast('Enter correction instructions first.', 'error')
    try {
      await api.post(`/admin/registrations/${selected.id}/request-corrections`, { note: reviewNote })
      addToast('Correction request saved.', 'info')
      setSelected(null)
      setReviewNote('')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not request corrections.', 'error')
    }
  }

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold flex items-center gap-2"><UserCheck className="w-7 h-7 text-[var(--rm-primary)]" /> Registrations &amp; Approvals</h1>
          <p className="text-sm text-[var(--rm-text-muted)]">Review Warehouse Manager and Driver applications, private documents, and assign companies &amp; warehouses.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <select className="rm-input w-auto text-xs" value={roleFilter} onChange={(e) => setRoleFilter(e.target.value)}>
            <option value="">All roles</option>
            <option value="warehouse_manager">Warehouse Managers</option>
            <option value="driver">Drivers</option>
          </select>
          <select className="rm-input w-auto text-xs" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="">All statuses</option>
            <option value="pending_verification">Pending Verification</option>
            <option value="needs_corrections">Needs Corrections</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
          </select>
        </div>
      </div>

      {items.length === 0 ? (
        <EmptyState icon={UserCheck} title="No registration applications" description="New Warehouse Manager and Driver registrations submitted from /register will appear here for review." />
      ) : (
        <div className="grid lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7 rm-card overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-[var(--rm-surface-alt)] text-xs uppercase text-[var(--rm-text-muted)]">
                <tr>
                  <th className="px-4 py-3 text-left">Applicant</th>
                  <th className="px-4 py-3 text-left">Role</th>
                  <th className="px-4 py-3 text-left">Status</th>
                  <th className="px-4 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--rm-border)]">
                {items.map((r) => (
                  <tr key={r.id} className={selected?.id === r.id ? 'bg-[var(--rm-surface-alt)]/70' : ''}>
                    <td className="px-4 py-3">
                      <div className="font-bold">{r.full_name}</div>
                      <div className="text-xs text-[var(--rm-text-muted)]">{r.email} · {r.mobile}</div>
                    </td>
                    <td className="px-4 py-3 text-xs font-semibold capitalize">{String(r.applicant_role).replace(/_/g, ' ')}</td>
                    <td className="px-4 py-3"><StatusBadge status={r.status} /></td>
                    <td className="px-4 py-3 text-right">
                      <button onClick={() => { setSelected(r); setReviewNote(r.review_note || ''); setAssignCompany(''); setAssignWarehouse('') }} className="rm-btn-secondary py-1.5 px-3 text-xs">
                        Review
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="lg:col-span-5 rm-card p-5 space-y-4">
            {!selected ? (
              <p className="text-sm text-[var(--rm-text-muted)]">Select an application from the table to inspect details, documents, and approve or reject.</p>
            ) : (
              <>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h2 className="text-lg font-extrabold">{selected.full_name}</h2>
                    <p className="text-xs text-[var(--rm-text-muted)] capitalize">{String(selected.applicant_role).replace(/_/g, ' ')} · {selected.email}</p>
                  </div>
                  <StatusBadge status={selected.status} />
                </div>

                {selected.applicant_role === 'warehouse_manager' ? (
                  <div className="text-xs space-y-1.5 p-3 rounded-xl bg-[var(--rm-surface-alt)]">
                    <div><b>Company:</b> {selected.company_info?.company_name || selected.existing_company_code || '—'}</div>
                    <div><b>Warehouse:</b> {selected.warehouse_info?.name} ({selected.warehouse_info?.storage_capacity_kg} kg)</div>
                    <div className="flex items-center gap-1"><MapPin className="w-3.5 h-3.5" /> {selected.warehouse_info?.city}, {selected.warehouse_info?.state} ({selected.warehouse_info?.lat}, {selected.warehouse_info?.lng})</div>
                  </div>
                ) : (
                  <div className="text-xs space-y-1.5 p-3 rounded-xl bg-[var(--rm-surface-alt)]">
                    <div><b>Licence #:</b> {selected.driver_info?.licence_number} ({selected.driver_info?.licence_category})</div>
                    <div><b>Expiry:</b> {selected.driver_info?.licence_expiry_date} · <b>Exp:</b> {selected.driver_info?.experience_years} yrs</div>
                    <div className="text-[var(--rm-text-muted)]">Manual Admin review only (not government API verified).</div>
                  </div>
                )}

                <div className="space-y-1.5">
                  <div className="text-xs font-bold">Uploaded Documents ({selected.documents?.length || 0})</div>
                  {(selected.documents || []).length === 0 ? (
                    <p className="text-xs text-[var(--rm-text-muted)]">No documents uploaded.</p>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {selected.documents.map((d) => (
                        <button key={d.file_id} onClick={() => openFile(selected.id, d)} className="rm-btn-secondary py-1 px-2.5 text-xs">
                          <FileText className="w-3.5 h-3.5" /> {d.label || d.filename}
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                {selected.status !== 'approved' && (
                  <div className="space-y-3 pt-3 border-t border-[var(--rm-border)]">
                    <div>
                      <label className="rm-label">Assign company {selected.applicant_role === 'driver' ? '*' : '(optional — creates new if blank)'}</label>
                      <select className="rm-input" value={assignCompany} onChange={(e) => setAssignCompany(e.target.value)}>
                        <option value="">{selected.applicant_role === 'driver' ? 'Select company...' : 'Auto-create / match submitted company'}</option>
                        {companies.filter((c) => c.status === 'approved').map((c) => (
                          <option key={c.id} value={c.id}>{c.name} ({c.company_code})</option>
                        ))}
                      </select>
                    </div>
                    {assignCompany && (
                      <div>
                        <label className="rm-label">Assign warehouse {selected.applicant_role === 'driver' ? '*' : '(optional)'}</label>
                        <select className="rm-input" value={assignWarehouse} onChange={(e) => setAssignWarehouse(e.target.value)}>
                          <option value="">{selected.applicant_role === 'driver' ? 'Select warehouse...' : 'Auto-create submitted warehouse'}</option>
                          {warehouses.map((w) => (
                            <option key={w.id} value={w.id}>{w.name} ({w.warehouse_code})</option>
                          ))}
                        </select>
                      </div>
                    )}
                    <div>
                      <label className="rm-label">Reviewer note / rejection reason</label>
                      <textarea rows={2} className="rm-input" placeholder="Required for reject or request corrections" value={reviewNote} onChange={(e) => setReviewNote(e.target.value)} />
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button onClick={handleApprove} className="rm-btn-primary py-2 px-3 text-xs"><CheckCircle2 className="w-3.5 h-3.5" /> Approve</button>
                      <button onClick={handleCorrections} className="rm-btn-secondary py-2 px-3 text-xs"><AlertCircle className="w-3.5 h-3.5" /> Request Corrections</button>
                      <button onClick={handleReject} className="rm-btn-secondary py-2 px-3 text-xs text-[var(--rm-danger-text)]"><XCircle className="w-3.5 h-3.5" /> Reject</button>
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
