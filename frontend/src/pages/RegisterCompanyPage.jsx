import React, { useState } from 'react'
import { Link } from 'react-router-dom'
import { Building2, CheckCircle2, Clock } from 'lucide-react'
import { RouteMindLogo } from '../components/RouteMindLogo'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'

export default function RegisterCompanyPage() {
  const { registerCompany } = useAuth()
  const { addToast } = useToast()
  const [loading, setLoading] = useState(false)
  const [submittedCompany, setSubmittedCompany] = useState(null)
  const [form, setForm] = useState({
    company_name: '',
    company_email: '',
    contact_name: '',
    phone: '',
    address: '',
    city: '',
    registration_number: '',
    gstin: '',
    notes: '',
  })

  const update = (k, v) => setForm((f) => ({ ...f, [k]: v }))

  const handleSubmit = async (e) => {
    e.preventDefault()
    setLoading(true)
    try {
      const data = await registerCompany(form)
      setSubmittedCompany(data.company)
      addToast('Registration submitted for central Admin verification.', 'success')
    } catch (err) {
      addToast(err.response?.data?.error || 'Registration failed.', 'error')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-[var(--rm-bg)] text-[var(--rm-text)] flex flex-col">
      <header className="bg-[var(--rm-surface)] border-b border-[var(--rm-border)] px-6 h-16 flex items-center justify-between">
        <Link to="/"><RouteMindLogo size={30} /></Link>
        <Link to="/login" className="text-sm font-semibold text-[var(--rm-primary)] hover:underline">Sign in</Link>
      </header>

      <div className="max-w-3xl w-full mx-auto px-4 py-10">
        <div className="rm-card p-6 sm:p-8">
          {submittedCompany ? (
            <div className="space-y-4 text-center py-6">
              <div className="w-12 h-12 rounded-full bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] flex items-center justify-center mx-auto">
                <Clock className="w-6 h-6" />
              </div>
              <h1 className="text-2xl font-bold text-[var(--rm-text)]">Verification Request Submitted</h1>
              <p className="text-sm text-[var(--rm-text-muted)] max-w-md mx-auto">
                <b>{submittedCompany.name}</b> ({submittedCompany.company_code}) is now <b>pending review</b> by the single central RouteMind Admin. No Admin or user account was created automatically.
              </p>
              <div className="pt-2 flex flex-wrap justify-center gap-3">
                <Link to="/login" className="rm-btn-primary">Return to Sign In</Link>
                <Link to="/" className="rm-btn-secondary">Back to Home</Link>
              </div>
            </div>
          ) : (
            <>
              <div className="flex items-center gap-3 mb-6">
                <div className="w-11 h-11 rounded-xl bg-[var(--rm-info-bg)] text-[var(--rm-primary)] flex items-center justify-center shrink-0">
                  <Building2 className="w-5 h-5" />
                </div>
                <div>
                  <h1 className="text-2xl font-bold text-[var(--rm-text)]">Register Your Logistics Company</h1>
                  <p className="text-sm text-[var(--rm-text-muted)]">Submits a company verification request to the central RouteMind Admin.</p>
                </div>
              </div>

              <form onSubmit={handleSubmit} className="grid sm:grid-cols-2 gap-4">
                <div className="sm:col-span-2">
                  <label className="rm-label">Company name *</label>
                  <input required value={form.company_name} onChange={(e) => update('company_name', e.target.value)} className="rm-input" placeholder="Apex Freight Logistics Pvt Ltd" />
                </div>
                <div>
                  <label className="rm-label">Company email *</label>
                  <input type="email" required value={form.company_email} onChange={(e) => update('company_email', e.target.value)} className="rm-input" placeholder="ops@apexfreight.in" />
                </div>
                <div>
                  <label className="rm-label">Primary contact name *</label>
                  <input required value={form.contact_name} onChange={(e) => update('contact_name', e.target.value)} className="rm-input" placeholder="Operations Lead" />
                </div>
                <div>
                  <label className="rm-label">Contact number</label>
                  <input value={form.phone} onChange={(e) => update('phone', e.target.value)} className="rm-input" placeholder="+91 98480 00000" />
                </div>
                <div>
                  <label className="rm-label">City</label>
                  <input value={form.city} onChange={(e) => update('city', e.target.value)} className="rm-input" placeholder="Visakhapatnam" />
                </div>
                <div className="sm:col-span-2">
                  <label className="rm-label">Company address</label>
                  <input value={form.address} onChange={(e) => update('address', e.target.value)} className="rm-input" placeholder="Street, locality, state, PIN" />
                </div>
                <div>
                  <label className="rm-label">Registration number (CIN / Reg)</label>
                  <input value={form.registration_number} onChange={(e) => update('registration_number', e.target.value)} className="rm-input" placeholder="CIN / Reg No." />
                </div>
                <div>
                  <label className="rm-label">GSTIN (if applicable)</label>
                  <input value={form.gstin} onChange={(e) => update('gstin', e.target.value)} className="rm-input" placeholder="37AABCU9603R1ZM" />
                </div>
                <div className="sm:col-span-2">
                  <label className="rm-label">Verification notes (optional)</label>
                  <textarea rows={2} value={form.notes} onChange={(e) => update('notes', e.target.value)} className="rm-input" placeholder="Briefly describe fleet size or operating regions." />
                </div>
                <div className="sm:col-span-2 pt-2 flex flex-col sm:flex-row items-center justify-between gap-3">
                  <div className="text-xs text-[var(--rm-text-muted)] flex items-center gap-1.5">
                    <CheckCircle2 className="w-4 h-4 text-[var(--rm-success-text)] shrink-0" />
                    Single central Admin model: no separate Admin account is created.
                  </div>
                  <button type="submit" disabled={loading} className="rm-btn-primary w-full sm:w-auto px-8 py-3">
                    {loading ? 'Submitting...' : 'Submit for Verification'}
                  </button>
                </div>
              </form>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
