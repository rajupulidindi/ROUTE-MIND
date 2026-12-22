import React, { useEffect, useState, useCallback } from 'react'
import { useSearchParams } from 'react-router-dom'
import { FileText, Download, Printer, Plus } from 'lucide-react'
import api from '../services/api'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { EmptyState } from '../components/UIComponents'

export default function InvoicesPage() {
  const { user } = useAuth()
  const { addToast } = useToast()
  const [params] = useSearchParams()
  const [tab, setTab] = useState(params.get('tab') === 'statements' ? 'statements' : 'invoices')
  const [invoices, setInvoices] = useState([])
  const [statements, setStatements] = useState([])
  const [trips, setTrips] = useState([])
  const [orders, setOrders] = useState([])
  const [genType, setGenType] = useState('trip')
  const [targetId, setTargetId] = useState('')
  const [tollCharges, setTollCharges] = useState('')
  const [extra, setExtra] = useState('0')

  const isDriver = user?.role === 'driver'

  const load = useCallback(async () => {
    try {
      const [iRes, sRes] = await Promise.all([api.get('/invoices'), api.get('/statements')])
      setInvoices(iRes.data.invoices || [])
      setStatements(sRes.data.statements || [])
      if (!isDriver) {
        const [tRes, oRes] = await Promise.all([api.get('/trips'), api.get('/orders')])
        setTrips(tRes.data.trips || [])
        setOrders(oRes.data.orders || [])
      }
    } catch {
      // ignore
    }
  }, [isDriver])

  useEffect(() => { load() }, [load])

  const generate = async (e) => {
    e.preventDefault()
    if (!targetId) return addToast('Select a trip or order.', 'error')
    try {
      const body = { invoice_type: genType, additional_charges: Number(extra || 0) }
      if (tollCharges !== '') body.toll_charges = Number(tollCharges)
      if (genType === 'trip') body.trip_id = targetId
      else body.order_id = targetId
      await api.post('/invoices/generate', body)
      addToast('Invoice generated.', 'success')
      setTargetId('')
      setTollCharges('')
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Invoice generation failed.', 'error')
    }
  }

  const downloadPdf = async (urlPath, filename) => {
    try {
      const res = await api.get(urlPath, { responseType: 'blob' })
      const url = window.URL.createObjectURL(res.data)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      a.click()
      window.URL.revokeObjectURL(url)
    } catch {
      addToast('Could not download PDF.', 'error')
    }
  }

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3 no-print">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold flex items-center gap-2"><FileText className="w-7 h-7 text-[var(--rm-primary)]" /> Invoices &amp; Trip Statements</h1>
          <p className="text-sm text-[var(--rm-text-muted)]">Generate order/trip invoices (without double counting) and download Driver trip statements.</p>
        </div>
        <div className="flex gap-2">
          <button onClick={() => setTab('invoices')} className={`px-3 py-1.5 rounded-lg text-xs font-semibold border ${tab === 'invoices' ? 'bg-[var(--rm-primary)] text-[var(--rm-primary-contrast)] border-[var(--rm-primary)]' : 'bg-[var(--rm-surface)] border-[var(--rm-border)]'}`}>Invoices ({invoices.length})</button>
          <button onClick={() => setTab('statements')} className={`px-3 py-1.5 rounded-lg text-xs font-semibold border ${tab === 'statements' ? 'bg-[var(--rm-primary)] text-[var(--rm-primary-contrast)] border-[var(--rm-primary)]' : 'bg-[var(--rm-surface)] border-[var(--rm-border)]'}`}>Statements ({statements.length})</button>
          <button onClick={() => window.print()} className="rm-btn-secondary py-1.5 px-3 text-xs"><Printer className="w-3.5 h-3.5" /> Print</button>
        </div>
      </div>

      {!isDriver && tab === 'invoices' && (
        <form onSubmit={generate} className="rm-card p-4 grid sm:grid-cols-5 gap-3 items-end no-print">
          <div><label className="rm-label">Type</label><select className="rm-input" value={genType} onChange={(e) => { setGenType(e.target.value); setTargetId('') }}><option value="trip">Trip invoice</option><option value="order">Order invoice</option></select></div>
          <div><label className="rm-label">Select {genType}</label>
            <select className="rm-input" value={targetId} onChange={(e) => setTargetId(e.target.value)}>
              <option value="">Choose...</option>
              {genType === 'trip' ? trips.map((t) => <option key={t.id} value={t.id}>{t.trip_code}</option>) : orders.map((o) => <option key={o.order_id} value={o.order_id}>{o.order_id}</option>)}
            </select>
          </div>
          <div><label className="rm-label">Verified tolls (optional)</label><input type="number" step="0.01" className="rm-input" placeholder="Blank if N/A" value={tollCharges} onChange={(e) => setTollCharges(e.target.value)} /></div>
          <div><label className="rm-label">Additional (INR)</label><input type="number" step="0.01" className="rm-input" value={extra} onChange={(e) => setExtra(e.target.value)} /></div>
          <button className="rm-btn-primary py-2.5"><Plus className="w-4 h-4" /> Generate</button>
        </form>
      )}

      {tab === 'invoices' ? (
        invoices.length === 0 ? (
          <EmptyState icon={FileText} title="No invoices yet" description="Generate an order or trip invoice above once orders/trips are created." />
        ) : (
          <div className="rm-card overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-[var(--rm-surface-alt)] text-xs uppercase text-[var(--rm-text-muted)]">
                <tr><th className="px-4 py-3 text-left">Invoice</th><th className="px-4 py-3 text-left">Type / Ref</th><th className="px-4 py-3 text-right">Tolls</th><th className="px-4 py-3 text-right">Total</th><th className="px-4 py-3 text-right">PDF</th></tr>
              </thead>
              <tbody className="divide-y divide-[var(--rm-border)]">
                {invoices.map((inv) => (
                  <tr key={inv.id}>
                    <td className="px-4 py-3 font-bold">{inv.invoice_number}</td>
                    <td className="px-4 py-3 text-xs capitalize">{inv.invoice_type} · {inv.order_id || inv.trip_code || inv.vehicle_code}</td>
                    <td className="px-4 py-3 text-right text-xs">{inv.toll_charges != null ? `₹${inv.toll_charges}` : 'Unavailable'}</td>
                    <td className="px-4 py-3 text-right font-bold">{inv.confidential_billing_redacted ? 'Redacted' : `₹${Number(inv.total_amount || 0).toFixed(2)}`}</td>
                    <td className="px-4 py-3 text-right"><button onClick={() => downloadPdf(`/invoices/${inv.id}/pdf`, `${inv.invoice_number}.pdf`)} className="rm-btn-secondary py-1 px-2.5 text-xs"><Download className="w-3.5 h-3.5" /> PDF</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : (
        statements.length === 0 ? (
          <EmptyState icon={FileText} title="No trip statements yet" description="Statements are generated automatically once a trip completes final Admin approval." />
        ) : (
          <div className="rm-card overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-[var(--rm-surface-alt)] text-xs uppercase text-[var(--rm-text-muted)]">
                <tr><th className="px-4 py-3 text-left">Trip</th><th className="px-4 py-3 text-left">Delivered / Failed</th><th className="px-4 py-3 text-right">Distance</th><th className="px-4 py-3 text-right">PDF</th></tr>
              </thead>
              <tbody className="divide-y divide-[var(--rm-border)]">
                {statements.map((st) => (
                  <tr key={st.id}>
                    <td className="px-4 py-3 font-bold">{st.trip_code}</td>
                    <td className="px-4 py-3 text-xs">{st.delivered_count} / {st.failed_count}</td>
                    <td className="px-4 py-3 text-right text-xs">{st.distance_km} km</td>
                    <td className="px-4 py-3 text-right"><button onClick={() => downloadPdf(`/statements/${st.trip_id}/pdf`, `statement_${st.trip_code}.pdf`)} className="rm-btn-secondary py-1 px-2.5 text-xs"><Download className="w-3.5 h-3.5" /> PDF</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      )}
    </div>
  )
}
