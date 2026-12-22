import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Upload, Download, CheckCircle2, XCircle, FileSpreadsheet, Package, Weight, AlertTriangle } from 'lucide-react'
import api from '../services/api'
import { useToast } from '../context/ToastContext'

export default function ImportOrdersPage() {
  const { addToast } = useToast()
  const navigate = useNavigate()
  const [step, setStep] = useState(1)
  const [preview, setPreview] = useState(null)
  const [loading, setLoading] = useState(false)

  const handleDownloadTemplate = () => {
    window.open('/api/orders/csv-template', '_blank')
  }

  const handleFileChange = async (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    setLoading(true)
    const fd = new FormData()
    fd.append('file', file)
    try {
      const { data } = await api.post('/orders/csv-preview', fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      setPreview(data)
      setStep(2)
      addToast(`Parsed ${data.total_rows} rows from ${data.filename}.`, 'info')
    } catch (err) {
      addToast(err.response?.data?.error || 'CSV preview failed.', 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleConfirm = async () => {
    if (!preview) return
    const validOrders = preview.rows.filter((r) => r.valid && r.data).map((r) => r.data)
    if (validOrders.length === 0) {
      addToast('No valid rows to import.', 'warning')
      return
    }
    setLoading(true)
    try {
      const { data } = await api.post('/orders/csv-confirm', { orders: validOrders })
      setStep(3)
      addToast(data.message, 'success')
    } catch (err) {
      addToast(err.response?.data?.error || 'Import failed.', 'error')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-6">
      {/* Header + Stepper matching Reference 06 */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-[var(--rm-text)] dark:text-white">Import orders</h1>
          <p className="text-sm text-[#64746D] dark:text-[#AAB8B0]">Upload CSV, inspect row-level validation, and confirm import</p>
        </div>

        <div className="flex items-center gap-3">
          {[
            { n: 1, label: 'Upload' },
            { n: 2, label: 'Review' },
            { n: 3, label: 'Confirm' },
          ].map((s, idx) => (
            <React.Fragment key={s.n}>
              <div className="flex flex-col items-center gap-1">
                <div
                  className={`w-9 h-9 rounded-full flex items-center justify-center font-bold text-sm border-2 transition ${
                    step > s.n
                      ? 'bg-emerald-50 border-emerald-600 text-emerald-600'
                      : step === s.n
                      ? 'bg-[#203B32] border-[#203B32] text-white'
                      : 'bg-white border-slate-300 text-slate-400'
                  }`}
                >
                  {step > s.n ? <CheckCircle2 className="w-5 h-5" /> : s.n}
                </div>
                <span className={`text-xs font-bold ${step === s.n ? 'text-[#203B32]' : 'text-[#64746D] dark:text-[#AAB8B0]'}`}>{s.label}</span>
              </div>
              {idx < 2 && <div className={`w-12 sm:w-20 h-0.5 mb-5 ${step > s.n ? 'bg-[#203B32]' : 'bg-slate-200'}`} />}
            </React.Fragment>
          ))}
        </div>
      </div>

      {step === 1 && (
        <div className="rm-card p-10 text-center space-y-5 max-w-2xl mx-auto">
          <div className="w-16 h-16 rounded-2xl bg-[#F0F2EC] dark:bg-[#222F28] text-[#203B32] flex items-center justify-center mx-auto">
            <FileSpreadsheet className="w-8 h-8" />
          </div>
          <div>
            <h2 className="text-xl font-extrabold text-[var(--rm-text)] dark:text-white">Upload your delivery orders CSV</h2>
            <p className="text-sm text-[#64746D] dark:text-[#AAB8B0] mt-1">
              Validates coordinates, duplicate order IDs, negative weights, and blocks prohibited goods automatically.
            </p>
          </div>
          <div className="flex flex-wrap justify-center gap-3">
            <label className="rm-btn-primary cursor-pointer px-6 py-3">
              <Upload className="w-4 h-4" />
              {loading ? 'Validating CSV...' : 'Choose CSV File'}
              <input type="file" accept=".csv" onChange={handleFileChange} className="hidden" />
            </label>
            <button onClick={handleDownloadTemplate} className="rm-btn-secondary px-6 py-3">
              <Download className="w-4 h-4" /> Download Template
            </button>
          </div>
        </div>
      )}

      {step === 2 && preview && (
        <div className="space-y-5">
          <div className="grid lg:grid-cols-12 gap-5">
            {/* Summary Column matching Reference 06 */}
            <div className="lg:col-span-3 space-y-3">
              <div className="rm-card p-4 flex items-center gap-3">
                <FileSpreadsheet className="w-7 h-7 text-emerald-600 shrink-0" />
                <div className="min-w-0">
                  <div className="font-bold text-sm truncate">{preview.filename}</div>
                  <div className="text-xs text-emerald-600 font-semibold">Validated</div>
                </div>
              </div>
              <div className="rm-card p-4 bg-[#F0F2EC] dark:bg-[#222F28]/70 dark:bg-[#222F28]/70 flex items-center gap-3">
                <Package className="w-6 h-6 text-[#203B32]" />
                <div>
                  <div className="text-2xl font-extrabold text-[var(--rm-text)] dark:text-white">{preview.accepted_count}</div>
                  <div className="text-xs text-slate-600 font-medium">Valid orders</div>
                </div>
              </div>
              <div className="rm-card p-4 flex items-center gap-3">
                <Weight className="w-6 h-6 text-slate-600" />
                <div>
                  <div className="text-2xl font-extrabold text-[var(--rm-text)] dark:text-white">{Number(preview.total_valid_weight_kg).toLocaleString()} kg</div>
                  <div className="text-xs text-slate-600 font-medium">Total valid weight</div>
                </div>
              </div>
              <div className={`rm-card p-4 flex items-center gap-3 ${preview.rejected_count > 0 ? 'bg-red-50 border-red-200' : 'bg-emerald-50 border-emerald-200'}`}>
                <AlertTriangle className={`w-6 h-6 ${preview.rejected_count > 0 ? 'text-red-600' : 'text-emerald-600'}`} />
                <div>
                  <div className="text-2xl font-extrabold text-[var(--rm-text)]">{preview.rejected_count}</div>
                  <div className="text-xs font-medium text-slate-700">Errors</div>
                </div>
              </div>
            </div>

            {/* Preview Table matching Reference 06 */}
            <div className="lg:col-span-9 rm-card p-4 overflow-x-auto">
              <h2 className="text-lg font-extrabold text-[var(--rm-text)] dark:text-white mb-3">Preview</h2>
              <table className="w-full text-sm">
                <thead className="bg-[#F0F2EC] dark:bg-[#222F28]/60 dark:bg-[#222F28] text-xs font-bold text-slate-600 dark:text-slate-300">
                  <tr>
                    <th className="px-4 py-2.5 text-left">Row</th>
                    <th className="px-4 py-2.5 text-left">Order ID</th>
                    <th className="px-4 py-2.5 text-left">Destination</th>
                    <th className="px-4 py-2.5 text-left">Weight</th>
                    <th className="px-4 py-2.5 text-left">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {preview.rows.map((r) => (
                    <tr key={`${r.row_number}-${r.order_id}`}>
                      <td className="px-4 py-2.5 text-xs text-slate-400">#{r.row_number}</td>
                      <td className="px-4 py-2.5 font-extrabold text-[var(--rm-text)] dark:text-white">{r.order_id || '—'}</td>
                      <td className="px-4 py-2.5">{r.locality || '—'}</td>
                      <td className="px-4 py-2.5 font-semibold">{r.weight_kg} kg</td>
                      <td className="px-4 py-2.5">
                        {r.valid ? (
                          <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-700 text-xs font-bold">
                            <CheckCircle2 className="w-3.5 h-3.5" /> Valid
                          </span>
                        ) : (
                          <div>
                            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-red-50 text-red-700 text-xs font-bold">
                              <XCircle className="w-3.5 h-3.5" /> Rejected
                            </span>
                            <div className="text-[11px] text-red-600 mt-0.5">{r.errors.join(' ')}</div>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="flex justify-end gap-3">
            <button onClick={() => { setStep(1); setPreview(null) }} className="rm-btn-secondary">Upload another file</button>
            <button onClick={handleConfirm} disabled={loading || preview.accepted_count === 0} className="rm-btn-primary px-6 py-3">
              <Upload className="w-4 h-4" /> Import {preview.accepted_count} orders
            </button>
          </div>
        </div>
      )}

      {step === 3 && (
        <div className="rm-card p-10 text-center space-y-4 max-w-lg mx-auto">
          <CheckCircle2 className="w-14 h-14 text-emerald-600 mx-auto" />
          <h2 className="text-2xl font-extrabold text-[var(--rm-text)] dark:text-white">Import Complete</h2>
          <p className="text-sm text-slate-600">Your validated orders are now saved in MongoDB and ready for OR-Tools optimization.</p>
          <div className="flex justify-center gap-3 pt-2">
            <button onClick={() => navigate('/orders')} className="rm-btn-secondary">View Orders</button>
            <button onClick={() => navigate('/routes')} className="rm-btn-primary">Plan Routes</button>
          </div>
        </div>
      )}
    </div>
  )
}
