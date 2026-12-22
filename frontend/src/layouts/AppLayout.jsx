import React, { useState, useEffect, useCallback } from 'react'
import { NavLink, Outlet, useNavigate, useLocation } from 'react-router-dom'
import {
  Home, Package, Truck, Route as RouteIcon, BarChart3, Building2, Users,
  AlertTriangle, PlayCircle, ClipboardCheck, LogOut, Bell,
  Sun, Moon, Scale, Menu, X, Shield, FileText, Radio, UserCircle,
  UserCheck, Navigation, Coffee, History, Eye, PanelLeftClose, PanelLeftOpen,
} from 'lucide-react'
import { RouteMindLogo } from '../components/RouteMindLogo'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useTheme } from '../context/ThemeContext'
import api from '../services/api'

const SIDEBAR_STORAGE_KEY = 'rm_sidebar_collapsed'

export function AppLayout() {
  const { user, company, companies, companyContextVersion, switchCompany, loadCompaniesForAdmin, logout } = useAuth()
  const { addToast } = useToast()
  const { dark, toggleTheme } = useTheme()
  const navigate = useNavigate()
  const location = useLocation()
  const [notifOpen, setNotifOpen] = useState(false)
  const [notifications, setNotifications] = useState([])
  const [unread, setUnread] = useState(0)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(SIDEBAR_STORAGE_KEY) === '1'
    } catch {
      return false
    }
  })

  const role = user?.role || 'driver'

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev
      try {
        localStorage.setItem(SIDEBAR_STORAGE_KEY, next ? '1' : '0')
      } catch {
        // ignore storage errors
      }
      // Allow Leaflet maps and Recharts containers to recalculate widths smoothly
      setTimeout(() => window.dispatchEvent(new Event('resize')), 220)
      return next
    })
  }

  // Close mobile drawer whenever navigation path or query changes
  useEffect(() => {
    setMobileOpen(false)
  }, [location.pathname, location.search])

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

  const roleLabel =
    role === 'admin'
      ? 'Central Admin'
      : role === 'warehouse_manager'
      ? 'Warehouse Manager'
      : 'Driver'

  // Role-specific left sidebar navigation
  // - Admin: ALL options including CSV Import and Invoices
  // - Warehouse Manager: CSV Import and Invoices REMOVED
  // - Driver: Invoices and Statements REMOVED
  const navGroups =
    role === 'driver'
      ? [
          {
            title: 'Operations',
            items: [
              { to: '/driver', label: 'Dashboard', icon: Home, exact: true },
              { to: '/driver?tab=deliveries', label: 'My Deliveries', icon: Package },
              { to: '/driver?tab=trips', label: 'My Trips', icon: RouteIcon },
              { to: '/driver?tab=navigation', label: 'Navigation', icon: Navigation },
              { to: '/inspections', label: 'Inspections', icon: ClipboardCheck },
            ],
          },
          {
            title: 'Vehicle & Support',
            items: [
              { to: '/driver?tab=vehicle', label: 'My Vehicle', icon: Truck },
              { to: '/driver?tab=breakdown', label: 'Breakdown', icon: AlertTriangle },
              { to: '/driver?tab=rest', label: 'Rest Requests', icon: Coffee },
              { to: '/driver?tab=history', label: 'Delivery History', icon: History },
              { to: '/profile', label: 'Profile', icon: UserCircle },
            ],
          },
        ]
      : role === 'admin' && !company
      ? [
          {
            title: 'Platform',
            items: [
              { to: '/admin', label: 'Platform', icon: Shield },
              { to: '/registrations', label: 'Registrations', icon: UserCheck },
              { to: '/profile', label: 'Profile', icon: UserCircle },
            ],
          },
        ]
      : role === 'admin'
      ? [
          {
            title: 'Core',
            items: [
              { to: '/admin', label: 'Platform', icon: Shield },
              { to: '/dashboard', label: 'Dashboard', icon: Home },
              { to: '/overview', label: 'Overview', icon: Eye },
              { to: '/orders', label: 'Orders', icon: Package },
              { to: '/fleet', label: 'Fleet', icon: Truck },
              { to: '/routes', label: 'Routes', icon: RouteIcon },
              { to: '/reports', label: 'Reports', icon: BarChart3 },
            ],
          },
          {
            title: 'Operations',
            items: [
              { to: '/registrations', label: 'Registrations', icon: UserCheck },
              { to: '/warehouses', label: 'Warehouses', icon: Building2 },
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
            ],
          },
        ]
      : [
          {
            title: 'Core',
            items: [
              { to: '/dashboard', label: 'Dashboard', icon: Home },
              { to: '/overview', label: 'Overview', icon: Eye },
              { to: '/orders', label: 'Orders', icon: Package },
              { to: '/fleet', label: 'Fleet', icon: Truck },
              { to: '/routes', label: 'Routes', icon: RouteIcon },
              { to: '/reports', label: 'Reports', icon: BarChart3 },
            ],
          },
          {
            title: 'Warehouse Operations',
            items: [
              { to: '/warehouses', label: 'My Warehouse', icon: Building2 },
              { to: '/drivers', label: 'Drivers', icon: Users },
              { to: '/users', label: 'Team & Logins', icon: Shield },
              { to: '/dispatch', label: 'Dispatch', icon: Truck },
              { to: '/operations', label: 'Tracking & Rest', icon: Radio },
              { to: '/breakdown', label: 'Breakdowns', icon: AlertTriangle },
              { to: '/inspections', label: 'Inspections', icon: ClipboardCheck },
              { to: '/simulation', label: 'Simulation', icon: PlayCircle },
              { to: '/comparison', label: 'Provider Comparison', icon: Scale },
              { to: '/profile', label: 'Profile', icon: UserCircle },
            ],
          },
        ]

  const isNavItemActive = (item) => {
    const [targetPath, targetQuery] = item.to.split('?')
    if (location.pathname !== targetPath) {
      return !targetQuery && !item.exact && targetPath !== '/' && location.pathname.startsWith(`${targetPath}/`)
    }
    if (targetQuery) {
      const targetParams = new URLSearchParams(targetQuery)
      const currentParams = new URLSearchParams(location.search)
      for (const [k, v] of targetParams.entries()) {
        if (currentParams.get(k) !== v) return false
      }
      return true
    }
    if (item.exact) {
      const currentTab = new URLSearchParams(location.search).get('tab')
      return !currentTab || currentTab === 'dashboard'
    }
    return true
  }

  const renderSidebarBody = (isMobile = false) => {
    const isNarrow = !isMobile && collapsed
    return (
      <div className="flex flex-col h-full">
        {/* Brand header */}
        <div className={`h-16 px-4 flex items-center border-b border-[var(--rm-border)] shrink-0 ${isNarrow ? 'justify-center px-2' : 'justify-between'}`}>
          <NavLink to={homeRoute} className="shrink-0 overflow-hidden" onClick={() => setMobileOpen(false)}>
            <RouteMindLogo size={28} showWordmark={!isNarrow} />
          </NavLink>
          {isMobile ? (
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              aria-label="Close navigation menu"
              className="p-1.5 rounded-lg text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)]"
            >
              <X className="w-5 h-5" />
            </button>
          ) : (
            !isNarrow && (
              <button
                type="button"
                onClick={toggleCollapsed}
                title="Collapse sidebar"
                aria-label="Collapse sidebar"
                className="p-1.5 rounded-lg text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)] transition"
              >
                <PanelLeftClose className="w-4 h-4" />
              </button>
            )
          )}
        </div>

        {/* Expand button when desktop rail is collapsed */}
        {isNarrow && (
          <div className="px-2 pt-3 pb-1 flex justify-center shrink-0">
            <button
              type="button"
              onClick={toggleCollapsed}
              title="Expand sidebar"
              aria-label="Expand sidebar"
              className="p-2 rounded-lg text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)] transition"
            >
              <PanelLeftOpen className="w-4 h-4" />
            </button>
          </div>
        )}

        {/* Role & workspace badge */}
        {!isNarrow && (
          <div className="px-4 py-3 border-b border-[var(--rm-border)] shrink-0 space-y-2">
            <div className="text-[11px] font-bold uppercase tracking-wider text-[var(--rm-accent)]">
              {roleLabel}
            </div>
            {role === 'admin' && (
              <select
                aria-label="Select company workspace"
                value={company?.id || ''}
                onFocus={() => loadCompaniesForAdmin()}
                onChange={(e) => {
                  handleCompanySelect(e.target.value)
                  if (isMobile) setMobileOpen(false)
                }}
                className="w-full rounded-lg border border-[var(--rm-border)] bg-[var(--rm-surface-alt)] text-[var(--rm-text)] text-xs font-semibold px-2.5 py-2 focus:outline-none focus:ring-2 focus:ring-[var(--rm-accent)]"
              >
                <option value="">All Companies (Platform)</option>
                {companies.filter((c) => c.status === 'approved').map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
            )}
            {role === 'warehouse_manager' && company && (
              <div className="text-xs font-semibold text-[var(--rm-text)] truncate" title={company.name}>
                {company.name}
              </div>
            )}
          </div>
        )}

        {/* Independently scrollable navigation links */}
        <nav className="flex-1 overflow-y-auto px-2.5 py-3 space-y-4" aria-label="Sidebar navigation">
          {navGroups.map((group) => (
            <div key={group.title} className="space-y-1">
              {!isNarrow && (
                <div className="px-2.5 pb-1 text-[10px] font-bold uppercase tracking-wider text-[var(--rm-text-muted)]">
                  {group.title}
                </div>
              )}
              {group.items.map((item) => {
                const active = isNavItemActive(item)
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    title={isNarrow ? item.label : undefined}
                    onClick={() => setMobileOpen(false)}
                    className={`flex items-center gap-2.5 rounded-lg text-sm font-semibold transition ${
                      isNarrow ? 'justify-center p-2.5' : 'px-3 py-2'
                    } ${
                      active
                        ? 'bg-[var(--rm-primary)] text-[var(--rm-primary-contrast)] shadow-xs'
                        : 'text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)]'
                    }`}
                  >
                    <item.icon className="w-4 h-4 shrink-0" />
                    {!isNarrow && <span className="truncate">{item.label}</span>}
                  </NavLink>
                )
              })}
            </div>
          ))}
        </nav>

        {/* Bottom profile & logout controls */}
        <div className="p-2.5 border-t border-[var(--rm-border)] space-y-1.5 shrink-0">
          <button
            type="button"
            onClick={() => {
              navigate('/profile')
              setMobileOpen(false)
            }}
            title={user?.name}
            className={`w-full flex items-center gap-2.5 rounded-lg p-2 hover:bg-[var(--rm-surface-alt)] transition text-left ${isNarrow ? 'justify-center' : ''}`}
          >
            <div className="w-8 h-8 rounded-full bg-[var(--rm-primary)] text-[var(--rm-primary-contrast)] text-xs font-extrabold flex items-center justify-center shrink-0">
              {initials}
            </div>
            {!isNarrow && (
              <div className="min-w-0 flex-1">
                <div className="text-xs font-bold text-[var(--rm-text)] truncate">{user?.name || 'User'}</div>
                <div className="text-[11px] text-[var(--rm-text-muted)] truncate">{user?.email || roleLabel}</div>
              </div>
            )}
          </button>

          <button
            type="button"
            onClick={handleLogout}
            title="Sign out"
            className={`w-full flex items-center gap-2.5 rounded-lg text-xs font-semibold text-[var(--rm-danger-text)] hover:bg-[var(--rm-danger-bg)] transition ${
              isNarrow ? 'justify-center p-2.5' : 'px-3 py-2'
            }`}
          >
            <LogOut className="w-4 h-4 shrink-0" />
            {!isNarrow && <span>Sign out</span>}
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen flex bg-[var(--rm-bg)] text-[var(--rm-text)]">
      {/* Desktop vertical left sidebar */}
      <aside
        className={`hidden lg:flex flex-col shrink-0 bg-[var(--rm-surface)] border-r border-[var(--rm-border)] sticky top-0 h-screen transition-all duration-200 no-print ${
          collapsed ? 'w-[72px]' : 'w-64'
        }`}
      >
        {renderSidebarBody(false)}
      </aside>

      {/* Mobile slide-over left sidebar */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden no-print" role="dialog" aria-modal="true" aria-label="Navigation menu">
          <div className="fixed inset-0 bg-black/45" onClick={() => setMobileOpen(false)} />
          <aside className="fixed inset-y-0 left-0 w-72 max-w-[85vw] bg-[var(--rm-surface)] border-r border-[var(--rm-border)] shadow-xl flex flex-col">
            {renderSidebarBody(true)}
          </aside>
        </div>
      )}

      {/* Main right column: minimal utility bar + workspace content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 h-14 bg-[var(--rm-surface)]/95 backdrop-blur border-b border-[var(--rm-border)] px-4 sm:px-6 flex items-center justify-between gap-3 no-print">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
              className="lg:hidden p-2 -ml-2 rounded-lg text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)]"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="lg:hidden shrink-0">
              <RouteMindLogo size={24} />
            </div>
            <div className="hidden lg:flex items-center gap-2 text-xs text-[var(--rm-text-muted)] truncate">
              <span className="font-semibold text-[var(--rm-text)]">{roleLabel}</span>
              {company && (
                <>
                  <span>·</span>
                  <span className="truncate">{company.name}</span>
                </>
              )}
            </div>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
            <button
              type="button"
              onClick={toggleTheme}
              title={dark ? 'Switch to light theme' : 'Switch to dark theme'}
              aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
              className="p-2 rounded-lg text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)] transition"
            >
              {dark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>

            <div className="relative">
              <button
                type="button"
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
                      <button type="button" onClick={handleMarkAllRead} className="text-xs text-[var(--rm-primary)] font-semibold hover:underline">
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
                          type="button"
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
          </div>
        </header>

        <main className="flex-1 w-full max-w-[1440px] mx-auto px-4 sm:px-6 py-6 min-w-0">
          <Outlet key={`${role}-${company?.id || 'global'}-${companyContextVersion}`} />
        </main>
      </div>
    </div>
  )
}
