import React, { useState } from 'react'
import { Link } from 'react-router-dom'
import { RouteMindLogo } from '../components/RouteMindLogo'
import { PasswordInput } from '../components/PasswordInput'
import { useToast } from '../context/ToastContext'
import api from '../services/api'

export default function RegistrationStatusPage() {
  const { addToast } = useToast()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [reg, setReg] = useState(null)
  const [loading, setLoading] = useState(false)
  const [fixMobile, setFixMobile] = useState('')
  const [fixLicence, setFixLicence] = useState('')

  const handleCheck = async (e) => {
    e.preventDefault()
    setLoading(true)
    try {
      const { data } = await api.post('/registrations/status', { email, password })
      setReg(data.registration)
    } catch (err) {
      setReg(null)
      addToast(err.response?.data?.error || 'Could not find application.', 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleResubmit = async (e) => {
    e.preventDefault()
    setLoading(true)
    try {
      await api.put('/registrations/resubmit', {
        email,
        password,
        mobile: fixMobile || undefined,
        licence_number: fixLicence || undefined,
      })
      addToast('Corrections resubmitted for Admin review.', 'success')
      setReg((r) => ({ ...r, status: 'pending_verification' }))
    } catch (err) {
      addToast(err.response?.data?.error || 'Resubmission failed.', 'error')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-[var(--rm-bg)] text-[var(--rm-text)] flex flex-col">
      <header className="bg-[var(--rm-surface)] border-b border-[var(--rm-border)] px-6 h-16 flex items-center justify-between">
        <Link to="/"><RouteMindLogo size={30} /></Link>
        <div className="flex gap-4 text-sm font-semibold">
          <Link to="/register" className="text-[var(--rm-text-muted)] hover:text-[var(--rm-text)]">Register</Link>
          <Link to="/login" className="text-[var(--rm-primary)] hover:underline">Sign In</Link>
        </div>
      </header>
      <main className="max-w-lg w-full mx-auto px-4 py-12 space-y-6">
        <div className="rm-card p-7 space-y-5">
          <div>
            <h1 className="text-2xl font-extrabold">Registration Status</h1>
            <p className="text-sm text-[var(--rm-text-muted)]">Enter your application email and password to view verification status.</p>
          </div>
          <form onSubmit={handleCheck} className="space-y-4">
            <div><label className="rm-label">Email address</label><input type="email" required className="rm-input" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
            <div><label className="rm-label">Password</label><PasswordInput required value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></div>
            <button disabled={loading} className="rm-btn-primary w-full py-2.5">{loading ? 'Checking...' : 'Check Status'}</button>
          </form>

          {reg && (
            <div className="pt-4 border-t border-[var(--rm-border)] space-y-3 text-sm">
              <div className="flex justify-between"><span className="text-[var(--rm-text-muted)]">Applicant</span><b>{reg.full_name} ({String(reg.applicant_role).replace(/_/g, ' ')})</b></div>
              <div className="flex justify-between"><span className="text-[var(--rm-text-muted)]">Status</span><b className="uppercase">{String(reg.status).replace(/_/g, ' ')}</b></div>
              {reg.review_note && <div className="p-3 rounded-xl bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] text-xs"><b>Reviewer note:</b> {reg.review_note}</div>}
              {reg.status === 'approved' && <Link to="/login" className="rm-btn-primary w-full py-2.5 mt-2">Sign in to workspace</Link>}
              {reg.status === 'needs_corrections' && (
                <form onSubmit={handleResubmit} className="space-y-3 pt-2 border-t border-[var(--rm-border)]">
                  <div className="text-xs font-bold">Submit Corrections</div>
                  <input className="rm-input" placeholder="Updated mobile number (optional)" value={fixMobile} onChange={(e) => setFixMobile(e.target.value)} />
                  {reg.applicant_role === 'driver' && (
                    <input className="rm-input" placeholder="Updated licence number (optional)" value={fixLicence} onChange={(e) => setFixLicence(e.target.value)} />
                  )}
                  <button className="rm-btn-primary w-full py-2.5">Resubmit Application</button>
                </form>
              )}
            </div>
          )}
        </div>
      </main>
    </div>
  )
}
