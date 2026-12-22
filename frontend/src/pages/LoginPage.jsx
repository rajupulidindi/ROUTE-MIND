import React, { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Mail, Lock, KeyRound, AlertTriangle, ClipboardList } from 'lucide-react'
import { RouteMindLogo } from '../components/RouteMindLogo'
import { PasswordInput } from '../components/PasswordInput'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import api from '../services/api'

export default function LoginPage() {
  const { login, sessionExpired } = useAuth()
  const { addToast } = useToast()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [pendingInfo, setPendingInfo] = useState(null)

  const [resetStep, setResetStep] = useState(0)
  const [resetInfo, setResetInfo] = useState(null)
  const [resetToken, setResetToken] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmNewPassword, setConfirmNewPassword] = useState('')

  const showExpiredBanner = sessionExpired || searchParams.get('expired') === '1'

  const redirectForRole = (role) => {
    if (role === 'driver') navigate('/driver')
    else if (role === 'admin') navigate('/admin')
    else navigate('/dashboard')
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    setLoading(true)
    setPendingInfo(null)
    try {
      const data = await login(email, password)
      addToast(`Welcome back, ${data.user.name}!`, 'success')
      redirectForRole(data.user.role)
    } catch (err) {
      const payload = err.response?.data || {}
      if (payload.registration_status) {
        setPendingInfo(payload)
      }
      addToast(payload.error || 'Sign in failed.', 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleRequestReset = async (e) => {
    e.preventDefault()
    setLoading(true)
    try {
      const { data } = await api.post('/auth/request-password-reset', { email })
      setResetInfo(data)
      if (data.dev_reset_token) setResetToken(data.dev_reset_token)
      setResetStep(2)
      addToast('Reset request processed. Enter your token and new password.', 'info')
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not process reset request.', 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleConfirmReset = async (e) => {
    e.preventDefault()
    if (newPassword.length < 8) {
      addToast('Password must be at least 8 characters long.', 'error')
      return
    }
    if (newPassword !== confirmNewPassword) {
      addToast('Passwords do not match.', 'error')
      return
    }
    setLoading(true)
    try {
      const { data } = await api.post('/auth/reset-password', {
        email,
        token: resetToken.trim(),
        new_password: newPassword,
      })
      addToast(data.message || 'Password updated. You may now sign in.', 'success')
      setResetStep(0)
      setResetInfo(null)
      setResetToken('')
      setNewPassword('')
      setConfirmNewPassword('')
      setPassword('')
    } catch (err) {
      addToast(err.response?.data?.error || 'Invalid or expired reset token.', 'error')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-[var(--rm-bg)] text-[var(--rm-text)] flex flex-col">
      <header className="bg-[var(--rm-surface)] border-b border-[var(--rm-border)] px-4 sm:px-6 h-16 flex items-center justify-between gap-3">
        <Link to="/" className="shrink-0"><RouteMindLogo size={30} /></Link>
        <nav aria-label="Authentication navigation" className="flex items-center gap-3 sm:gap-5 text-xs sm:text-sm font-semibold">
          <Link to="/" className="text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] hidden sm:inline">Home</Link>
          <Link to="/registration-status" className="text-[var(--rm-text-muted)] hover:text-[var(--rm-text)]">
            <span className="sm:hidden">Status</span>
            <span className="hidden sm:inline">Application Status</span>
          </Link>
          <Link to="/login" aria-current="page" className="text-[var(--rm-primary)] font-bold">Sign In</Link>
          <Link to="/register" className="text-[var(--rm-text-muted)] hover:text-[var(--rm-text)]">Register</Link>
        </nav>
      </header>

      <div className="flex-1 flex items-center justify-center max-w-6xl w-full mx-auto px-4 sm:px-6 py-10">
        <div className="rm-card p-7 sm:p-9 max-w-md w-full mx-auto">
          {showExpiredBanner && (
            <div className="mb-4 p-3 rounded-xl bg-[var(--rm-warning-bg)] border border-amber-400/50 text-xs font-semibold text-[var(--rm-warning-text)] flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              Your session has expired. Please sign in again.
            </div>
          )}

          {pendingInfo && (
            <div className="mb-4 p-3.5 rounded-xl bg-[var(--rm-info-bg)] border border-[var(--rm-border)] text-xs text-[var(--rm-info-text)] space-y-1">
              <div className="font-bold flex items-center gap-1.5">
                <ClipboardList className="w-4 h-4" />
                Application status: {String(pendingInfo.registration_status).replace(/_/g, ' ')}
              </div>
              {pendingInfo.review_note && <p>Reviewer note: {pendingInfo.review_note}</p>}
              <Link to="/registration-status" className="underline font-semibold inline-block mt-1">
                Open Registration Status page →
              </Link>
            </div>
          )}

          <h1 className="text-3xl font-extrabold text-[var(--rm-text)]">
            {resetStep === 0 ? 'Sign in' : resetStep === 1 ? 'Reset password' : 'Set new password'}
          </h1>
          <p className="text-sm text-[var(--rm-text-muted)] mt-1 mb-6">
            {resetStep === 0
              ? 'Access your Admin, Warehouse Manager, or Driver workspace'
              : resetStep === 1
              ? 'Enter your registered email to receive a single-use reset token.'
              : 'Enter the reset token and choose a new password.'}
          </p>

          {resetStep === 0 && (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label className="rm-label" htmlFor="login-email">Email address</label>
                <div className="relative">
                  <Mail className="w-4 h-4 text-[var(--rm-text-muted)] absolute left-3.5 top-3" />
                  <input id="login-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" className="rm-input pl-10" />
                </div>
              </div>
              <div>
                <label className="rm-label" htmlFor="login-password">Password</label>
                <PasswordInput
                  id="login-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  autoComplete="current-password"
                  leftIcon={Lock}
                />
              </div>
              <div className="flex justify-end">
                <button type="button" onClick={() => setResetStep(1)} className="text-xs font-semibold text-[var(--rm-primary)] hover:underline">
                  Forgot password?
                </button>
              </div>
              <button type="submit" disabled={loading} className="rm-btn-primary w-full py-3">
                {loading ? 'Signing in...' : 'Sign in'}
              </button>
            </form>
          )}

          {resetStep === 1 && (
            <form onSubmit={handleRequestReset} className="space-y-4">
              <div>
                <label className="rm-label" htmlFor="reset-email">Registered email</label>
                <input id="reset-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className="rm-input" placeholder="you@company.com" />
              </div>
              <button type="submit" disabled={loading} className="rm-btn-primary w-full py-3">
                {loading ? 'Processing...' : 'Send Reset Token'}
              </button>
              <button type="button" onClick={() => setResetStep(0)} className="rm-btn-secondary w-full py-2.5">
                Back to Sign In
              </button>
            </form>
          )}

          {resetStep === 2 && (
            <form onSubmit={handleConfirmReset} className="space-y-4">
              {resetInfo?.dev_reset_token && (
                <div className="p-3 rounded-xl bg-[var(--rm-warning-bg)] border border-amber-400/50 text-xs text-[var(--rm-warning-text)]">
                  <b>Development mode token (hidden in production):</b>
                  <code className="block mt-1 break-all font-mono">{resetInfo.dev_reset_token}</code>
                </div>
              )}
              <div>
                <label className="rm-label" htmlFor="reset-token">Reset token</label>
                <div className="relative">
                  <KeyRound className="w-4 h-4 text-[var(--rm-text-muted)] absolute left-3.5 top-3" />
                  <input id="reset-token" required value={resetToken} onChange={(e) => setResetToken(e.target.value)} className="rm-input pl-10" placeholder="Paste single-use token" />
                </div>
              </div>
              <div>
                <label className="rm-label" htmlFor="reset-new-pw">New password (min 8 chars)</label>
                <PasswordInput id="reset-new-pw" required minLength={8} value={newPassword} onChange={(e) => setNewPassword(e.target.value)} autoComplete="new-password" />
              </div>
              <div>
                <label className="rm-label" htmlFor="reset-confirm-pw">Confirm new password</label>
                <PasswordInput id="reset-confirm-pw" required minLength={8} value={confirmNewPassword} onChange={(e) => setConfirmNewPassword(e.target.value)} autoComplete="new-password" />
              </div>
              <button type="submit" disabled={loading} className="rm-btn-primary w-full py-3">
                {loading ? 'Updating...' : 'Update Password'}
              </button>
              <button type="button" onClick={() => setResetStep(0)} className="rm-btn-secondary w-full py-2.5">
                Back to Sign In
              </button>
            </form>
          )}

          {resetStep === 0 && (
            <div className="mt-6 pt-5 border-t border-[var(--rm-border)] text-center space-y-2 text-xs text-[var(--rm-text-muted)]">
              <p>Need an account?</p>
              <div className="flex items-center justify-center gap-4 font-semibold">
                <Link to="/register?role=warehouse_manager" className="text-[var(--rm-primary)] hover:underline">Register as Warehouse Manager</Link>
                <span>·</span>
                <Link to="/register?role=driver" className="text-[var(--rm-primary)] hover:underline">Register as Driver</Link>
              </div>
              <p className="pt-1">
                <Link to="/registration-status" className="underline">Check pending registration status</Link>
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
