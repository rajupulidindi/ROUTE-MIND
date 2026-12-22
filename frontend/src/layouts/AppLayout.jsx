import React, { useState, useEffect, useCallback } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import {
  Home, Package, Truck, Route as RouteIcon, BarChart3, Building2, Users,
  AlertTriangle, PlayCircle, ClipboardCheck, LogOut, Bell,
  Sun, Moon, Scale, Menu, X, Shield, FileText, Radio, UserCircle,
  UserCheck, Navigation, Coffee, History, Eye,
} from 'lucide-react'
import { RouteMindLogo } from '../components/RouteMindLogo'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useTheme } from '../context/ThemeContext'
import api from '../services/api'

export function AppLayout() {
  const { user, company, companies, companyContextVersion, switchCompany, loadCompaniesForAdmin, logout } = useAuth()
  const { addToast } = useToast()
  const { dark, toggleTheme } = useTheme()
  const navigate = useNavigate()
  const [notifOpen, setNotifOpen] = useState(false)
  const [notifications, setNotifications] = useState([])
  const [unread, setUnread] = useState(0)
  const [mobileMenu, setMobileMenu] = useState(false)

  const role = user?.role || 'driver'

  const loadNotifications = useCallback(async () => {
    try {
      const { data } = await api.get('/notifications')
      setNotifications(data.notifications || [])
      setUnread(data.unread_count || 0)
    } catch {
      // ignore
    }
  }, [])

  // Controlled polling keeps Admin, Warehouse Manager & Driver synchronized without logout
  useEffect(() => {
    loadNotifications()
    const timer = setInterval(loadNotifications, 20000)
    return () => clearInterval(timer)
  }, [companyContextVersion, loadNotifications])

  const handleMarkAllRead = async () => {
    try {
      await api.patch('/notifications/mark-read', {})
      setUnread(0)
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })))
    } catch {
      // ignore
    }
  }

  const handleLogout = async () => {
    await logout()
    navigate('/')
  }

  const handleCompanySelect = (cid) => {
    if (!cid) {
      switchCompany(null)
      navigate('/admin')
      return
    }
    const found = companies.find((c) => c.id === cid)
    if (found) {
      switchCompany(found)
      if (['/admin', '/registrations'].includes(window.location.pathname)) {
        navigate('/dashboard')
      }
      addToast(`Switched workspace to ${found.name}.`, 'info')
    }
  }

  const initials = (user?.name || 'RM')
    .split(' ')
    .map((s) => s[0])
    .join('')
    .toUpperCase()
    .slice(0, 2)

  const homeRoute = role === 'driver' ? '/driver' : role === 'admin' && !company ? '/admin' : '/dashboard'

  // Role-specific navigation (Maintenance, Expenses, Risk Zones & What-If Lab REMOVED)
  const primaryNav =
    role === 'driver'
      ? [
          { to: '/driver', label: 'Dashboard', icon: Home },
          { to: '/driver?tab=deliveries', label: 'My Deliveries', icon: Package },
          { to: '/driver?tab=trips', label: 'My Trips', icon: RouteIcon },
          { to: '/driver?tab=navigation', label: 'Navigation', icon: Navigation },
          { to: '/inspections', label: 'Inspections', icon: ClipboardCheck },
        ]
      : role === 'admin' && !company
      ? [
          { to: '/admin', label: 'Platform', icon: Shield },
          { to: '/registrations', label: 'Registrations', icon: UserCheck },
          { to: '/profile', label: 'Profile', icon: UserCircle },
        ]
      : [
          ...(role === 'admin' ? [{ to: '/admin', label: 'Platform', icon: Shield }] : []),
          { to: '/dashboard', label: 'Dashboard', icon: Home },
          { to: '/overview', label: 'Overview', icon: Eye },
          { to: '/orders', label: 'Orders', icon: Package },
          { to: '/fleet', label: 'Fleet', icon: Truck },
          { to: '/routes', label: 'Routes', icon: RouteIcon },
          { to: '/reports', label: 'Reports', icon: BarChart3 },
        ]

  const subNav =
    role === 'driver'
      ? [
          { to: '/driver?tab=vehicle', label: 'My Vehicle', icon: Truck },
          { to: '/driver?tab=breakdown', label: 'Breakdown', icon: AlertTriangle },
          { to: '/driver?tab=rest', label: 'Rest Requests', icon: Coffee },
          { to: '/invoices?tab=statements', label: 'Statements', icon: FileText },
          { to: '/invoices', label: 'Invoices', icon: FileText },
          { to: '/driver?tab=history', label: 'Delivery History', icon: History },
          { to: '/profile', label: 'Profile', icon: UserCircle },
        ]
      : role === 'admin' && !company
      ? []
      : role === 'admin'
      ? [
          { to: '/registrations', label: 'Registrations', icon: UserCheck },
          { to: '/warehouses', label: 'Warehouses', icon: Building2 },
          { to: '/drivers', label: 'Drivers', icon: Users },
          { to: '/users', label: 'Team & Logins', icon: Shield },
          { to: '/dispatch', label: 'Dispatch', icon: Truck },
          { to: '/operations', label: 'Tracking & Rest', icon: Radio },
          { to: '/breakdown', label: 'Breakdowns', icon: AlertTriangle },
          { to: '/inspections', label: 'Inspections', icon: ClipboardCheck },
          { to: '/simulation', label: 'Simulation', icon: PlayCircle },
          { to: '/comparison', label: 'Provider Comparison', icon: Scale },
          { to: '/profile', label: 'Profile', icon: UserCircle },
        ]
      : [
          { to: '/warehouses', label: 'My Warehouse', icon: Building2 },
          { to: '/drivers', label: 'Drivers', icon: Users },
          { to: '/users', label: 'Team & Logins', icon: Shield },
          { to: '/orders/import', label: 'CSV Import', icon: Package },
          { to: '/dispatch', label: 'Dispatch', icon: Truck },
          { to: '/operations', label: 'Tracking & Rest', icon: Radio },
          { to: '/breakdown', label: 'Breakdowns', icon: AlertTriangle },
          { to: '/inspections', label: 'Inspections', icon: ClipboardCheck },
          { to: '/invoices', label: 'Invoices', icon: FileText },
          { to: '/simulation', label: 'Simulation', icon: PlayCircle },
          { to: '/comparison', label: 'Provider Comparison', icon: Scale },
          { to: '/profile', label: 'Profile', icon: UserCircle },
        ]

  return (
    <div className="min-h-screen flex flex-col bg-[var(--rm-bg)] text-[var(--rm-text)]">
      <header className="sticky top-0 z-40 bg-[var(--rm-surface)] border-b border-[var(--rm-border)] no-print">
        <div className="max-w-[1440px] mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <NavLink to={homeRoute} className="shrink-0">
              <RouteMindLogo size={30} />
            </NavLink>
            <div className="hidden lg:flex items-center gap-1 ml-2 pl-3 border-l border-[var(--rm-border)]">
              {primaryNav.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === '/driver'}
                  className={({ isActive }) =>
                    `inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm font-semibold whitespace-nowrap transition ${
                      isActive
                        ? 'bg-[var(--rm-surface-alt)] text-[var(--rm-primary)]'
                        : 'text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)]/60'
                    }`
                  }
                >
                  <item.icon className="w-4 h-4" /> {item.label}
                </NavLink>
              ))}
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {role === 'admin' && (
              <div className="hidden sm:flex items-center gap-1.5">
                <select
                  aria-label="Select company workspace"
                  value={company?.id || ''}
                  onFocus={() => loadCompaniesForAdmin()}
                  onChange={(e) => handleCompanySelect(e.target.value)}
                  className="rounded-lg border border-[var(--rm-border)] bg-[var(--rm-surface-alt)] text-[var(--rm-text)] text-xs font-semibold px-2.5 py-1.5 max-w-[190px] focus:outline-none focus:ring-2 focus:ring-[var(--rm-accent)]"
                >
                  <option value="">All Companies (Platform)</option>
                  {companies.filter((c) => c.status === 'approved').map((c) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
              </div>
            )}

            {role === 'warehouse_manager' && company && (
              <span className="hidden sm:inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-[11px] font-semibold bg-[var(--rm-surface-alt)] text-[var(--rm-accent)] border border-[var(--rm-border)] max-w-[200px] truncate">
                {company.name}
              </span>
            )}

            <button
              onClick={toggleTheme}
              title={dark ? 'Switch to light theme' : 'Switch to dark theme'}
              aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
              className="p-2 rounded-lg text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)] transition"
            >
              {dark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>

            <div className="relative">
              <button
                onClick={() => {
                  setNotifOpen((o) => !o)
                  if (!notifOpen) loadNotifications()
                }}
                aria-label="Notifications"
                className="p-2 rounded-lg text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)] transition relative"
              >
                <Bell className="w-4 h-4" />
                {unread > 0 && (
                  <span className="absolute top-1.5 right-1.5 w-2 h-2 rounded-full bg-red-600 ring-2 ring-[var(--rm-surface)]" />
                )}
              </button>
              {notifOpen && (
                <div className="absolute right-0 mt-2 w-80 max-w-[calc(100vw-2rem)] rm-card shadow-xl z-50 overflow-hidden">
                  <div className="flex items-center justify-between px-4 py-2.5 border-b border-[var(--rm-border)]">
                    <span className="text-xs font-bold text-[var(--rm-text)]">Notifications ({unread})</span>
                    {unread > 0 && (
                      <button onClick={handleMarkAllRead} className="text-xs text-[var(--rm-primary)] font-semibold hover:underline">
                        Mark all read
                      </button>
                    )}
                  </div>
                  <div className="max-h-72 overflow-y-auto divide-y divide-[var(--rm-border)]">
                    {notifications.length === 0 ? (
                      <div className="p-4 text-xs text-[var(--rm-text-muted)] text-center">No notifications yet.</div>
                    ) : (
                      notifications.map((n) => (
                        <button
                          key={n.id}
                          onClick={() => {
                            setNotifOpen(false)
                            if (n.link_path) navigate(n.link_path)
                          }}
                          className={`w-full text-left p-3 text-xs hover:bg-[var(--rm-surface-alt)] transition ${!n.is_read ? 'bg-[var(--rm-info-bg)]/60' : ''}`}
                        >
                          <div className="font-bold text-[var(--rm-text)]">{n.title}</div>
                          <div className="text-[var(--rm-text-muted)] mt-0.5">{n.message}</div>
                        </button>
                      ))
                    )}
                  </div>
                </div>
              )}
            </div>

            <button
              onClick={() => navigate('/profile')}
              title={user?.name}
              aria-label="Open profile"
              className="w-8 h-8 rounded-full bg-[var(--rm-primary)] text-[var(--rm-primary-contrast)] text-xs font-extrabold flex items-center justify-center shrink-0"
            >
              {initials}
            </button>

            <button
              onClick={handleLogout}
              title="Sign out"
              aria-label="Sign out"
              className="hidden sm:inline-flex p-2 rounded-lg text-[var(--rm-text-muted)] hover:text-[var(--rm-danger-text)] hover:bg-[var(--rm-danger-bg)] transition"
            >
              <LogOut className="w-4 h-4" />
            </button>

            <button
              onClick={() => setMobileMenu((m) => !m)}
              aria-label="Toggle menu"
              className="lg:hidden p-2 rounded-lg text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)]"
            >
              {mobileMenu ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
            </button>
          </div>
        </div>

        {subNav.length > 0 && (
          <nav className="hidden lg:block border-t border-[var(--rm-border)] bg-[var(--rm-bg)]/70" aria-label="Secondary navigation">
            <div className="max-w-[1440px] mx-auto px-4 flex items-center gap-0.5 overflow-x-auto py-1.5">
              {subNav.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) =>
                    `inline-flex items-center gap-1 px-2 py-1.5 rounded-md text-[11px] font-semibold whitespace-nowrap transition ${
                      isActive
                        ? 'bg-[var(--rm-surface)] text-[var(--rm-primary)] border border-[var(--rm-border)]'
                        : 'text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] hover:bg-[var(--rm-surface)]/70'
                    }`
                  }
                >
                  <item.icon className="w-3.5 h-3.5 shrink-0" /> {item.label}
                </NavLink>
              ))}
            </div>
          </nav>
        )}

        {mobileMenu && (
          <div className="lg:hidden border-t border-[var(--rm-border)] bg-[var(--rm-surface)] px-4 py-3 space-y-1 max-h-[75vh] overflow-y-auto">
            {role === 'admin' && (
              <select
                aria-label="Select company workspace"
                value={company?.id || ''}
                onChange={(e) => {
                  handleCompanySelect(e.target.value)
                  setMobileMenu(false)
                }}
                className="rm-input mb-2"
              >
                <option value="">All Companies (Platform)</option>
                {companies.filter((c) => c.status === 'approved').map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
            )}
            {[...primaryNav, ...subNav].map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                onClick={() => setMobileMenu(false)}
                className={({ isActive }) =>
                  `flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm font-semibold ${
                    isActive ? 'bg-[var(--rm-surface-alt)] text-[var(--rm-primary)]' : 'text-[var(--rm-text)]'
                  }`
                }
              >
                <item.icon className="w-4 h-4" /> {item.label}
              </NavLink>
            ))}
            <button onClick={handleLogout} className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm font-semibold text-[var(--rm-danger-text)] hover:bg-[var(--rm-danger-bg)] mt-2 border-t border-[var(--rm-border)]">
              <LogOut className="w-4 h-4" /> Sign out
            </button>
          </div>
        )}
      </header>

      <main className="flex-1 max-w-[1440px] w-full mx-auto px-4 sm:px-6 py-6 min-w-0">
        <Outlet key={`${role}-${company?.id || 'global'}-${companyContextVersion}`} />
      </main>
    </div>
  )
}
