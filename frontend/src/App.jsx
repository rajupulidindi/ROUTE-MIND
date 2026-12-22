import React, { Suspense, lazy } from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { AuthProvider, useAuth } from './context/AuthContext'
import { ToastProvider } from './context/ToastContext'
import { ThemeProvider } from './context/ThemeContext'
import { AppLayout } from './layouts/AppLayout'

import LandingPage from './pages/LandingPage'
import LoginPage from './pages/LoginPage'
import RegisterPage from './pages/RegisterPage'
import RegistrationStatusPage from './pages/RegistrationStatusPage'

// Lazy-load operational pages (Maintenance, What-If Lab & Risk Zones REMOVED)
const DashboardPage = lazy(() => import('./pages/DashboardPage'))
const OverviewPage = lazy(() => import('./pages/OverviewPage'))
const WarehousesPage = lazy(() => import('./pages/WarehousesPage'))
const WarehouseDetailsPage = lazy(() => import('./pages/WarehouseDetailsPage'))
const FleetPage = lazy(() => import('./pages/FleetPage'))
const DriversPage = lazy(() => import('./pages/DriversPage'))
const DriverDetailsPage = lazy(() => import('./pages/DriverDetailsPage'))
const UsersPage = lazy(() => import('./pages/UsersPage'))
const OrdersPage = lazy(() => import('./pages/OrdersPage'))
const ImportOrdersPage = lazy(() => import('./pages/ImportOrdersPage'))
const PlanRoutesPage = lazy(() => import('./pages/PlanRoutesPage'))
const DispatchBoardPage = lazy(() => import('./pages/DispatchBoardPage'))
const BreakdownRecoveryPage = lazy(() => import('./pages/BreakdownRecoveryPage'))
const DriverDashboardPage = lazy(() => import('./pages/DriverDashboardPage'))
const SimulationPage = lazy(() => import('./pages/SimulationPage'))
const ProviderComparisonPage = lazy(() => import('./pages/ProviderComparisonPage'))
const InspectionsPage = lazy(() => import('./pages/InspectionsPage'))
const ReportsPage = lazy(() => import('./pages/ReportsPage'))
const SuperAdminPage = lazy(() => import('./pages/SuperAdminPage'))
const RegistrationsAdminPage = lazy(() => import('./pages/RegistrationsAdminPage'))
const OperationsPage = lazy(() => import('./pages/OperationsPage'))
const InvoicesPage = lazy(() => import('./pages/InvoicesPage'))
const ProfilePage = lazy(() => import('./pages/ProfilePage'))

function PageFallback() {
  return (
    <div className="min-h-[40vh] flex items-center justify-center text-sm font-semibold text-[var(--rm-text-muted)]">
      Loading view...
    </div>
  )
}

function ProtectedRoute({ children, roles, requireCompany = false }) {
  const { user, company, loading } = useAuth()
  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[var(--rm-bg)] text-[var(--rm-text-muted)] font-semibold">
        Loading RouteMind...
      </div>
    )
  }
  if (!user) return <Navigate to="/login" replace />
  if (roles && !roles.includes(user.role)) {
    return <Navigate to={user.role === 'driver' ? '/driver' : user.role === 'admin' ? '/admin' : '/dashboard'} replace />
  }
  if (requireCompany && user.role === 'admin' && !company) {
    return <Navigate to="/admin" replace />
  }
  return children
}

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <BrowserRouter>
            <Suspense fallback={<PageFallback />}>
              <Routes>
                <Route path="/" element={<LandingPage />} />
                <Route path="/login" element={<LoginPage />} />
                <Route path="/register" element={<RegisterPage />} />
                <Route path="/registration-status" element={<RegistrationStatusPage />} />

                <Route element={<ProtectedRoute><AppLayout /></ProtectedRoute>}>
                  {/* Central Admin Platform & Approvals */}
                  <Route path="/admin" element={<ProtectedRoute roles={['admin']}><SuperAdminPage /></ProtectedRoute>} />
                  <Route path="/registrations" element={<ProtectedRoute roles={['admin']}><RegistrationsAdminPage /></ProtectedRoute>} />

                  {/* Operational Pages (Admin requires selected company; WM scoped to assigned warehouses) */}
                  <Route path="/dashboard" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><DashboardPage /></ProtectedRoute>} />
                  <Route path="/overview" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><OverviewPage /></ProtectedRoute>} />
                  <Route path="/warehouses" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><WarehousesPage /></ProtectedRoute>} />
                  <Route path="/warehouses/:warehouseId" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><WarehouseDetailsPage /></ProtectedRoute>} />
                  <Route path="/fleet" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><FleetPage /></ProtectedRoute>} />
                  <Route path="/drivers" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><DriversPage /></ProtectedRoute>} />
                  <Route path="/drivers/:driverId" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><DriverDetailsPage /></ProtectedRoute>} />
                  <Route path="/users" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><UsersPage /></ProtectedRoute>} />
                  <Route path="/orders" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><OrdersPage /></ProtectedRoute>} />
                  <Route path="/orders/import" element={<ProtectedRoute roles={['warehouse_manager']} requireCompany><ImportOrdersPage /></ProtectedRoute>} />
                  <Route path="/routes" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><PlanRoutesPage /></ProtectedRoute>} />
                  <Route path="/dispatch" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><DispatchBoardPage /></ProtectedRoute>} />
                  <Route path="/breakdown" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><BreakdownRecoveryPage /></ProtectedRoute>} />
                  <Route path="/operations" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><OperationsPage /></ProtectedRoute>} />
                  <Route path="/simulation" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><SimulationPage /></ProtectedRoute>} />
                  <Route path="/comparison" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><ProviderComparisonPage /></ProtectedRoute>} />
                  <Route path="/reports" element={<ProtectedRoute roles={['admin', 'warehouse_manager']} requireCompany><ReportsPage /></ProtectedRoute>} />

                  {/* Driver & Shared Views */}
                  <Route path="/driver" element={<ProtectedRoute roles={['driver', 'admin']} requireCompany><DriverDashboardPage /></ProtectedRoute>} />
                  <Route path="/inspections" element={<ProtectedRoute roles={['driver', 'admin', 'warehouse_manager']} requireCompany><InspectionsPage /></ProtectedRoute>} />
                  <Route path="/invoices" element={<ProtectedRoute roles={['driver', 'warehouse_manager']} requireCompany><InvoicesPage /></ProtectedRoute>} />
                  <Route path="/profile" element={<ProtectedRoute roles={['driver', 'admin', 'warehouse_manager']}><ProfilePage /></ProtectedRoute>} />
                </Route>

                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Suspense>
          </BrowserRouter>
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  )
}
