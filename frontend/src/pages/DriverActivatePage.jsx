import React, { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { KeyRound, Truck } from 'lucide-react'
import { RouteMindLogo } from '../components/RouteMindLogo'
import { PasswordInput } from '../components/PasswordInput'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'

export default function DriverActivatePage() {
  const { activateDriver } = useAuth()
  const { addToast } = useToast()
  const navigate = useNavigate()
  const [form, setForm] = useState({ email: '', invite_token: '', password: '', confirm_password: '' })
  const [loading, setLoading] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    if (form.password !== form.confirm_password) {
      addToast('Passwords do not match.', 'error')
      return
    }
    setLoading(true)
    try {
      await activateDriver(form)
      addToast('Driver account activated! Welcome to RouteMind.', 'success')
      navigate('/driver')
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not activate driver account.', 'error')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-[var(--rm-bg)] text-[var(--rm-text)] flex flex-col">
      <header className="bg-[var(--rm-surface)] border-b border-[var(--rm-border)] px-6 h-16 flex items-center justify-between">
        <Link to="/"><RouteMindLogo size={30} /></Link>
        <Link to="/login" className="text-sm font-semibold text-[var(--rm-primary)] hover:underline">Back to Sign In</Link>
      </header>
      <div className="max-w-md w-full mx-auto px-4 py-12">
        <div className="rm-card p-6 sm:p-8 space-y-5">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-[var(--rm-info-bg)] text-[var(--rm-primary)] flex items-center justify-center">
              <Truck className="w-5 h-5" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-[var(--rm-text)]">Activate Driver Account</h1>
              <p className="text-xs text-[var(--rm-text-muted)]">Use the single-use invitation token issued by the central Admin.</p>
            </div>
          </div>
          <form onSubmit={submit} className="space-y-4">
            <div>
              <label className="rm-label">Driver email *</label>
              <input type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} className="rm-input" placeholder="driver@company.com" />
            </div>
            <div>
              <label className="rm-label">Invitation token *</label>
              <div className="relative">
                <KeyRound className="w-4 h-4 text-[var(--rm-text-muted)] absolute left-3.5 top-3" />
                <input required value={form.invite_token} onChange={(e) => setForm({ ...form, invite_token: e.target.value })} className="rm-input pl-10" placeholder="Paste single-use invite token" />
              </div>
            </div>
            <div>
              <label className="rm-label">New password (min 8 chars) *</label>
              <PasswordInput required minLength={8} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} autoComplete="new-password" />
            </div>
            <div>
              <label className="rm-label">Confirm password *</label>
              <PasswordInput required minLength={8} value={form.confirm_password} onChange={(e) => setForm({ ...form, confirm_password: e.target.value })} autoComplete="new-password" />
            </div>
            <button type="submit" disabled={loading} className="rm-btn-primary w-full py-3">
              {loading ? 'Activating...' : 'Activate Account'}
            </button>
          </form>
        </div>
      </div>
    </div>
  )
}
