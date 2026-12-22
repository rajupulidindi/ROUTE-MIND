import React, { useEffect, useState } from 'react'
import { UserCircle, Lock, Clock } from 'lucide-react'
import api from '../services/api'
import { PasswordInput } from '../components/PasswordInput'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'

export default function ProfilePage() {
  const { user, refreshMe } = useAuth()
  const { addToast } = useToast()
  const [name, setName] = useState(user?.name || '')
  const [phone, setPhone] = useState(user?.phone || '')
  const [pw, setPw] = useState({ current_password: '', new_password: '', confirm: '' })
  const [history, setHistory] = useState([])

  useEffect(() => {
    setName(user?.name || '')
    setPhone(user?.phone || '')
    api.get('/auth/login-history').then((r) => setHistory(r.data.logs || [])).catch(() => {})
  }, [user])

  const saveProfile = async (e) => {
    e.preventDefault()
    try {
      await api.put('/auth/profile', { name, phone })
      await refreshMe()
      addToast('Profile updated.', 'success')
    } catch (err) {
      addToast(err.response?.data?.error || 'Update failed.', 'error')
    }
  }

  const changePassword = async (e) => {
    e.preventDefault()
    if (pw.new_password !== pw.confirm) {
      addToast('Passwords do not match.', 'error')
      return
    }
    try {
      const { data } = await api.post('/auth/change-password', { current_password: pw.current_password, new_password: pw.new_password })
      addToast(data.message || 'Password updated.', 'success')
      setPw({ current_password: '', new_password: '', confirm: '' })
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not change password.', 'error')
    }
  }

  return (
    <div className="space-y-5 max-w-4xl min-w-0">
      <div>
        <h1 className="text-2xl sm:text-3xl font-bold text-[var(--rm-text)] flex items-center gap-2">
          <UserCircle className="w-7 h-7 text-[var(--rm-primary)]" /> Profile & Security
        </h1>
        <p className="text-sm text-[var(--rm-text-muted)]">{user?.email} · Role: <b className="capitalize text-[var(--rm-text)]">{String(user?.role || '').replace('_', ' ')}</b></p>
      </div>

      <div className="grid md:grid-cols-2 gap-5">
        <form onSubmit={saveProfile} className="rm-card p-6 space-y-4">
          <h2 className="font-bold text-[var(--rm-text)]">Account Details</h2>
          <div><label className="rm-label">Full name</label><input required value={name} onChange={(e) => setName(e.target.value)} className="rm-input" /></div>
          <div><label className="rm-label">Phone</label><input value={phone} onChange={(e) => setPhone(e.target.value)} className="rm-input" /></div>
          <button type="submit" className="rm-btn-primary">Save Profile</button>
        </form>

        <form onSubmit={changePassword} className="rm-card p-6 space-y-4">
          <h2 className="font-bold text-[var(--rm-text)] flex items-center gap-2"><Lock className="w-4 h-4" /> Change Password</h2>
          <div><label className="rm-label">Current password</label><PasswordInput required value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} autoComplete="current-password" /></div>
          <div><label className="rm-label">New password (min 8 chars)</label><PasswordInput required minLength={8} value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} autoComplete="new-password" /></div>
          <div><label className="rm-label">Confirm new password</label><PasswordInput required minLength={8} value={pw.confirm} onChange={(e) => setPw({ ...pw, confirm: e.target.value })} autoComplete="new-password" /></div>
          <button type="submit" className="rm-btn-primary">Update Password</button>
        </form>
      </div>

      <div className="rm-card p-5 space-y-3">
        <h2 className="font-bold text-sm text-[var(--rm-text)] flex items-center gap-2"><Clock className="w-4 h-4" /> Recent Sign-In Activity</h2>
        <div className="space-y-2 max-h-60 overflow-y-auto">
          {history.length === 0 ? (
            <p className="text-xs text-[var(--rm-text-muted)]">No activity recorded yet.</p>
          ) : (
            history.map((h) => (
              <div key={h.id} className="flex items-center justify-between text-xs border-b border-[var(--rm-border)] pb-1.5">
                <span className="font-medium text-[var(--rm-text)]">{h.action.replace(/_/g, ' ')} — {h.details}</span>
                <span className="text-[var(--rm-text-muted)] shrink-0 ml-2">{new Date(h.created_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}</span>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  )
}
