import React, { useEffect, useState, useCallback } from 'react'
import { Scale, Plus, Download, Trash2 } from 'lucide-react'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts'
import api from '../services/api'
import { useToast } from '../context/ToastContext'
import { EmptyState } from '../components/UIComponents'

export default function ProviderComparisonPage() {
  const { addToast } = useToast()
  const [summary, setSummary] = useState({ rows: [], external_api_message: '', winner_policy: '' })
  const [form, setForm] = useState({
    provider_name: '', source: 'manual_quotation', distance_km: '', duration_min: '',
    fuel_consumption_l: '', toll_charges: '', hiring_charges: '', total_cost: '', deliveries_count: '1', notes: '',
  })

  const load = useCallback(async () => {
    try {
      const { data } = await api.get('/comparison/summary')
      setSummary(data)
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not load comparison.', 'error')
    }
  }, [addToast])

  useEffect(() => { load() }, [load])

  const handleAdd = async (e) => {
    e.preventDefault()
    try {
      await api.post('/comparison/quotations', form)
      addToast('Provider quotation added.', 'success')
      setForm({ provider_name: '', source: 'manual_quotation', distance_km: '', duration_min: '', fuel_consumption_l: '', toll_charges: '', hiring_charges: '', total_cost: '', deliveries_count: '1', notes: '' })
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not save quotation.', 'error')
    }
  }

  const handleDelete = async (id) => {
    try {
      await api.delete(`/comparison/quotations/${id}`)
      addToast('Quotation removed.', 'info')
      load()
    } catch {
      addToast('Failed to remove quotation.', 'error')
    }
  }

  const exportFile = async (fmt) => {
    try {
      const res = await api.get(`/comparison/export/${fmt}`, { responseType: 'blob' })
      const url = window.URL.createObjectURL(res.data)
      const a = document.createElement('a')
      a.href = url
      a.download = `routemind_provider_comparison.${fmt}`
      a.click()
      window.URL.revokeObjectURL(url)
    } catch {
      addToast(`Export ${fmt.toUpperCase()} failed.`, 'error')
    }
  }

  const chartRows = (summary.rows || []).filter((r) => r.total_cost != null).map((r) => ({
    name: String(r.provider_name).slice(0, 18),
    Cost: Number(r.total_cost),
  }))

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold flex items-center gap-2"><Scale className="w-7 h-7 text-[var(--rm-primary)]" /> Provider Comparison</h1>
          <p className="text-sm text-[var(--rm-text-muted)]">Compare verified API quotes, manual provider quotations, and the internal baseline on identical delivery requirements.</p>
        </div>
        <div className="flex gap-2">
          <button onClick={() => exportFile('csv')} className="rm-btn-secondary py-2 px-3 text-xs"><Download className="w-3.5 h-3.5" /> CSV</button>
          <button onClick={() => exportFile('pdf')} className="rm-btn-primary py-2 px-3 text-xs"><Download className="w-3.5 h-3.5" /> PDF</button>
        </div>
      </div>

      <div className="p-3.5 rounded-xl bg-[var(--rm-info-bg)] border border-[var(--rm-border)] text-xs text-[var(--rm-info-text)] space-y-1">
        <div><b>External Provider API:</b> {summary.external_api_message}</div>
        <div><b>Policy:</b> {summary.winner_policy}</div>
      </div>

      <div className="grid lg:grid-cols-12 gap-5">
        <form onSubmit={handleAdd} className="lg:col-span-4 rm-card p-5 space-y-3">
          <h2 className="text-base font-extrabold flex items-center gap-1.5"><Plus className="w-4 h-4" /> Add Provider Quotation</h2>
          <div><label className="rm-label">Provider name *</label><input required className="rm-input" value={form.provider_name} onChange={(e) => setForm({ ...form, provider_name: e.target.value })} placeholder="e.g. Carrier Quote A" /></div>
          <div><label className="rm-label">Source</label>
            <select className="rm-input" value={form.source} onChange={(e) => setForm({ ...form, source: e.target.value })}>
              <option value="manual_quotation">Manual quotation</option>
              <option value="verified_external_api">Verified external API</option>
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div><label className="rm-label">Total cost (INR) *</label><input required type="number" step="0.01" min="0" className="rm-input" value={form.total_cost} onChange={(e) => setForm({ ...form, total_cost: e.target.value })} /></div>
            <div><label className="rm-label">Deliveries</label><input type="number" min="0" className="rm-input" value={form.deliveries_count} onChange={(e) => setForm({ ...form, deliveries_count: e.target.value })} /></div>
            <div><label className="rm-label">Distance (km)</label><input type="number" step="0.01" className="rm-input" value={form.distance_km} onChange={(e) => setForm({ ...form, distance_km: e.target.value })} /></div>
            <div><label className="rm-label">Est. time (min)</label><input type="number" step="0.1" className="rm-input" value={form.duration_min} onChange={(e) => setForm({ ...form, duration_min: e.target.value })} /></div>
            <div><label className="rm-label">Tolls (blank if N/A)</label><input type="number" step="0.01" className="rm-input" value={form.toll_charges} onChange={(e) => setForm({ ...form, toll_charges: e.target.value })} /></div>
            <div><label className="rm-label">Hiring (INR)</label><input type="number" step="0.01" className="rm-input" value={form.hiring_charges} onChange={(e) => setForm({ ...form, hiring_charges: e.target.value })} /></div>
          </div>
          <div><label className="rm-label">Notes</label><input className="rm-input" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></div>
          <button className="rm-btn-primary w-full py-2.5">Save Quotation</button>
        </form>

        <div className="lg:col-span-8 space-y-5 min-w-0">
          {summary.rows.length === 0 ? (
            <EmptyState icon={Scale} title="Data unavailable" description="No saved route plan or provider quotations yet. Optimize a route or enter a quotation on the left." />
          ) : (
            <>
              <div className="rm-card overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-[var(--rm-surface-alt)] text-xs uppercase text-[var(--rm-text-muted)]">
                    <tr>
                      <th className="px-4 py-3 text-left">Provider / Source</th>
                      <th className="px-4 py-3 text-right">Dist (km)</th>
                      <th className="px-4 py-3 text-right">Tolls</th>
                      <th className="px-4 py-3 text-right">Total (INR)</th>
                      <th className="px-4 py-3 text-right">Orders</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--rm-border)]">
                    {summary.rows.map((r, i) => (
                      <tr key={r.id || `${r.source}-${i}`}>
                        <td className="px-4 py-3">
                          <div className="font-bold">{r.provider_name}</div>
                          <div className="text-[11px] text-[var(--rm-text-muted)]">{r.source} · {r.quote_date || '—'}</div>
                        </td>
                        <td className="px-4 py-3 text-right">{r.distance_km != null ? r.distance_km : 'Data unavailable'}</td>
                        <td className="px-4 py-3 text-right text-xs">{r.toll_charges != null ? `₹${r.toll_charges}` : 'Toll info unavailable'}</td>
                        <td className="px-4 py-3 text-right font-bold">{r.total_cost != null ? `₹${Number(r.total_cost).toLocaleString('en-IN')}` : 'Data unavailable'}</td>
                        <td className="px-4 py-3 text-right">{r.deliveries_count}</td>
                        <td className="px-4 py-3 text-right">
                          {r.id ? (
                            <button onClick={() => handleDelete(r.id)} aria-label="Delete quotation" className="p-1.5 text-[var(--rm-danger-text)] hover:bg-[var(--rm-danger-bg)] rounded"><Trash2 className="w-4 h-4" /></button>
                          ) : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {chartRows.length > 0 && (
                <div className="rm-card p-5">
                  <h3 className="text-sm font-extrabold mb-3">Total Cost Comparison (INR)</h3>
                  <div className="h-56">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={chartRows}>
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--rm-border)" vertical={false} />
                        <XAxis dataKey="name" tick={{ fill: 'var(--rm-text-muted)', fontSize: 12 }} stroke="var(--rm-border)" />
                        <YAxis tick={{ fill: 'var(--rm-text-muted)', fontSize: 12 }} stroke="var(--rm-border)" />
                        <Tooltip contentStyle={{ backgroundColor: 'var(--rm-surface)', borderColor: 'var(--rm-border)', color: 'var(--rm-text)' }} />
                        <Bar dataKey="Cost" fill="#3B5C4E" radius={[8, 8, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
