import React, { useState } from 'react'
import { Link, useSearchParams, useNavigate } from 'react-router-dom'
import { Building2, Truck, ArrowLeft, Upload, CheckCircle2, MapPin } from 'lucide-react'
import { RouteMindLogo } from '../components/RouteMindLogo'
import { RouteMap } from '../components/RouteMap'
import { PasswordInput } from '../components/PasswordInput'
import { FileDropzone } from '../components/FileDropzone'
import { CurrentLocationButton } from '../components/CurrentLocationButton'
import { useToast } from '../context/ToastContext'
import api from '../services/api'

export default function RegisterPage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const { addToast } = useToast()
  const initialRole = params.get('role') === 'driver' ? 'driver' : 'warehouse_manager'
  const [role, setRole] = useState(initialRole)
  const [submitting, setSubmitting] = useState(false)
  const [submitted, setSubmitted] = useState(null)

  const [wm, setWm] = useState({
    full_name: '', email: '', mobile: '', address: '', password: '', confirm_password: '',
    request_mode: 'new_company', existing_company_code: '',
    company_name: '', company_address: '', company_contact: '', company_email: '', company_registration_no: '',
    warehouse_mode: 'new_warehouse', warehouse_name: '', warehouse_address: '', warehouse_city: '', warehouse_state: '',
    warehouse_pincode: '', warehouse_lat: '17.7300', warehouse_lng: '83.3000', warehouse_capacity_kg: '10000', warehouse_contact: '',
  })
  const [wmFiles, setWmFiles] = useState({ id_document: null, company_document: null, warehouse_document: null })

  const [drv, setDrv] = useState({
    full_name: '', email: '', mobile: '', address: '', password: '', confirm_password: '',
    licence_number: '', licence_category: 'LMV / HMV', licence_expiry_date: '', experience_years: '2', preferred_company_code: '',
  })
  const [drvFiles, setDrvFiles] = useState({ licence_front: null, licence_back: null, profile_photo: null, verification_doc: null })

  const submitWm = async (e) => {
    e.preventDefault()
    if (wm.password !== wm.confirm_password) return addToast('Passwords do not match.', 'error')
    setSubmitting(true)
    try {
      const fd = new FormData()
      Object.entries(wm).forEach(([k, v]) => fd.append(k, v))
      Object.entries(wmFiles).forEach(([k, f]) => { if (f) fd.append(k, f) })
      const { data } = await api.post('/registrations/warehouse-manager', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      setSubmitted(data)
      addToast('Application submitted as Pending Verification.', 'success')
    } catch (err) {
      addToast(err.response?.data?.error || 'Registration failed.', 'error')
    } finally {
      setSubmitting(false)
    }
  }

  const submitDrv = async (e) => {
    e.preventDefault()
    if (drv.password !== drv.confirm_password) return addToast('Passwords do not match.', 'error')
    setSubmitting(true)
    try {
      const fd = new FormData()
      Object.entries(drv).forEach(([k, v]) => fd.append(k, v))
      Object.entries(drvFiles).forEach(([k, f]) => { if (f) fd.append(k, f) })
      const { data } = await api.post('/registrations/driver', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      setSubmitted(data)
      addToast('Driver application submitted as Pending Verification.', 'success')
    } catch (err) {
      addToast(err.response?.data?.error || 'Driver registration failed.', 'error')
    } finally {
      setSubmitting(false)
    }
  }

  if (submitted) {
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
            <Link to="/login" className="text-[var(--rm-text-muted)] hover:text-[var(--rm-text)]">Sign In</Link>
            <Link to="/register" aria-current="page" className="text-[var(--rm-primary)] font-bold">Register</Link>
          </nav>
        </header>
        <div className="max-w-xl w-full mx-auto px-4 py-14">
          <div className="rm-card p-8 text-center space-y-4">
            <div className="w-12 h-12 rounded-full bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] flex items-center justify-center mx-auto">
              <CheckCircle2 className="w-6 h-6" />
            </div>
            <h1 className="text-2xl font-extrabold">Application Submitted</h1>
            <p className="text-sm text-[var(--rm-text-muted)]">{submitted.message}</p>
            <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)] border border-[var(--rm-border)] text-xs font-semibold">
              Status: <span className="uppercase">{String(submitted.registration?.status || 'pending_verification').replace(/_/g, ' ')}</span>
            </div>
            <div className="flex flex-wrap justify-center gap-3 pt-2">
              <button onClick={() => navigate('/registration-status')} className="rm-btn-primary">Check Application Status</button>
              <Link to="/login" className="rm-btn-secondary">Back to Sign In</Link>
            </div>
          </div>
        </div>
      </div>
    )
  }

  const pickedLat = Number(wm.warehouse_lat)
  const pickedLng = Number(wm.warehouse_lng)
  const pickedMarker = Number.isFinite(pickedLat) && Number.isFinite(pickedLng)
    ? [{ id: 'picked', warehouse_code: 'WH', name: wm.warehouse_name || 'Selected Location', lat: pickedLat, lng: pickedLng, status: 'active' }]
    : []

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
          <Link to="/login" className="text-[var(--rm-text-muted)] hover:text-[var(--rm-text)]">Sign In</Link>
          <Link to="/register" aria-current="page" className="text-[var(--rm-primary)] font-bold">Register</Link>
        </nav>
      </header>

      <main className="max-w-4xl w-full mx-auto px-4 sm:px-6 py-8 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <Link to="/" className="inline-flex items-center gap-1 text-xs font-semibold text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] mb-1">
              <ArrowLeft className="w-3.5 h-3.5" /> Back to home
            </Link>
            <h1 className="text-2xl sm:text-3xl font-extrabold">Create an account</h1>
            <p className="text-sm text-[var(--rm-text-muted)]">Choose your operational role. Applications require Admin verification before access is granted.</p>
          </div>
        </div>

        {/* EXACTLY TWO public registration options (NO Admin registration) */}
        <div className="grid sm:grid-cols-2 gap-3" role="tablist" aria-label="Registration role">
          <button
            type="button"
            role="tab"
            aria-selected={role === 'warehouse_manager'}
            onClick={() => setRole('warehouse_manager')}
            className={`p-4 rounded-xl border text-left transition flex items-start gap-3 ${role === 'warehouse_manager' ? 'bg-[var(--rm-surface)] border-[var(--rm-primary)] ring-2 ring-[var(--rm-primary)]/20' : 'bg-[var(--rm-surface)] border-[var(--rm-border)] hover:border-[var(--rm-accent)]'}`}
          >
            <Building2 className="w-5 h-5 text-[var(--rm-primary)] mt-0.5 shrink-0" />
            <div>
              <div className="font-bold text-sm">Register as Warehouse Manager</div>
              <div className="text-xs text-[var(--rm-text-muted)] mt-0.5">Submit personal, company, and warehouse details with map location.</div>
            </div>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={role === 'driver'}
            onClick={() => setRole('driver')}
            className={`p-4 rounded-xl border text-left transition flex items-start gap-3 ${role === 'driver' ? 'bg-[var(--rm-surface)] border-[var(--rm-primary)] ring-2 ring-[var(--rm-primary)]/20' : 'bg-[var(--rm-surface)] border-[var(--rm-border)] hover:border-[var(--rm-accent)]'}`}
          >
            <Truck className="w-5 h-5 text-[var(--rm-primary)] mt-0.5 shrink-0" />
            <div>
              <div className="font-bold text-sm">Register as Driver</div>
              <div className="text-xs text-[var(--rm-text-muted)] mt-0.5">Submit driving licence details, experience, and verification documents.</div>
            </div>
          </button>
        </div>

        {role === 'warehouse_manager' ? (
          <form onSubmit={submitWm} className="rm-card p-6 sm:p-8 space-y-6">
            <div>
              <h2 className="text-base font-extrabold mb-3">1. Personal Information</h2>
              <div className="grid sm:grid-cols-2 gap-4">
                <div><label className="rm-label">Full name *</label><input required className="rm-input" value={wm.full_name} onChange={(e) => setWm({ ...wm, full_name: e.target.value })} /></div>
                <div><label className="rm-label">Email address *</label><input required type="email" className="rm-input" value={wm.email} onChange={(e) => setWm({ ...wm, email: e.target.value })} /></div>
                <div><label className="rm-label">Mobile number *</label><input required className="rm-input" value={wm.mobile} onChange={(e) => setWm({ ...wm, mobile: e.target.value })} /></div>
                <div><label className="rm-label">Address</label><input className="rm-input" value={wm.address} onChange={(e) => setWm({ ...wm, address: e.target.value })} /></div>
                <div><label className="rm-label">Password (min 8 chars) *</label><PasswordInput required minLength={8} autoComplete="new-password" value={wm.password} onChange={(e) => setWm({ ...wm, password: e.target.value })} /></div>
                <div><label className="rm-label">Confirm password *</label><PasswordInput required minLength={8} autoComplete="new-password" value={wm.confirm_password} onChange={(e) => setWm({ ...wm, confirm_password: e.target.value })} /></div>
              </div>
            </div>

            <div className="pt-4 border-t border-[var(--rm-border)]">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                <h2 className="text-base font-extrabold">2. Company Information</h2>
                <select className="rm-input w-auto text-xs" value={wm.request_mode} onChange={(e) => setWm({ ...wm, request_mode: e.target.value })}>
                  <option value="new_company">Request new company</option>
                  <option value="existing_company">Associate with existing company code</option>
                </select>
              </div>
              {wm.request_mode === 'existing_company' ? (
                <div><label className="rm-label">Existing company code *</label><input required className="rm-input" placeholder="e.g. RM-COASTAL" value={wm.existing_company_code} onChange={(e) => setWm({ ...wm, existing_company_code: e.target.value })} /></div>
              ) : (
                <div className="grid sm:grid-cols-2 gap-4">
                  <div><label className="rm-label">Company name *</label><input required className="rm-input" value={wm.company_name} onChange={(e) => setWm({ ...wm, company_name: e.target.value })} /></div>
                  <div><label className="rm-label">Company contact</label><input className="rm-input" value={wm.company_contact} onChange={(e) => setWm({ ...wm, company_contact: e.target.value })} /></div>
                  <div><label className="rm-label">Company address</label><input className="rm-input" value={wm.company_address} onChange={(e) => setWm({ ...wm, company_address: e.target.value })} /></div>
                  <div><label className="rm-label">Registration / CIN (optional)</label><input className="rm-input" value={wm.company_registration_no} onChange={(e) => setWm({ ...wm, company_registration_no: e.target.value })} /></div>
                </div>
              )}
            </div>

            <div className="pt-4 border-t border-[var(--rm-border)] space-y-4">
              <h2 className="text-base font-extrabold">3. Warehouse Information &amp; Map Location</h2>
              <div className="grid sm:grid-cols-2 gap-4">
                <div><label className="rm-label">Warehouse name *</label><input required className="rm-input" value={wm.warehouse_name} onChange={(e) => setWm({ ...wm, warehouse_name: e.target.value })} /></div>
                <div><label className="rm-label">Storage capacity (kg) *</label><input required type="number" min="1" className="rm-input" value={wm.warehouse_capacity_kg} onChange={(e) => setWm({ ...wm, warehouse_capacity_kg: e.target.value })} /></div>
                <div className="sm:col-span-2"><label className="rm-label">Warehouse address *</label><input required className="rm-input" value={wm.warehouse_address} onChange={(e) => setWm({ ...wm, warehouse_address: e.target.value })} /></div>
                <div><label className="rm-label">City *</label><input required className="rm-input" value={wm.warehouse_city} onChange={(e) => setWm({ ...wm, warehouse_city: e.target.value })} /></div>
                <div><label className="rm-label">State *</label><input required className="rm-input" value={wm.warehouse_state} onChange={(e) => setWm({ ...wm, warehouse_state: e.target.value })} /></div>
                <div><label className="rm-label">PIN code *</label><input required className="rm-input" value={wm.warehouse_pincode} onChange={(e) => setWm({ ...wm, warehouse_pincode: e.target.value })} /></div>
                <div><label className="rm-label">Warehouse contact</label><input className="rm-input" value={wm.warehouse_contact} onChange={(e) => setWm({ ...wm, warehouse_contact: e.target.value })} /></div>
                <div><label className="rm-label">Latitude *</label><input required type="number" step="any" className="rm-input" value={wm.warehouse_lat} onChange={(e) => setWm({ ...wm, warehouse_lat: e.target.value })} /></div>
                <div><label className="rm-label">Longitude *</label><input required type="number" step="any" className="rm-input" value={wm.warehouse_lng} onChange={(e) => setWm({ ...wm, warehouse_lng: e.target.value })} /></div>
              </div>
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs font-semibold text-[var(--rm-text-muted)] flex items-center gap-1.5">
                    <MapPin className="w-3.5 h-3.5 text-[var(--rm-primary)]" /> Click on the map or detect GPS to set warehouse coordinates
                  </p>
                  <CurrentLocationButton
                    compact
                    onLocation={(loc) => {
                      setWm((prev) => ({
                        ...prev,
                        warehouse_lat: String(loc.lat),
                        warehouse_lng: String(loc.lng),
                        ...(loc.address ? { warehouse_address: loc.address } : {}),
                        ...(loc.city ? { warehouse_city: loc.city } : {}),
                        ...(loc.state ? { warehouse_state: loc.state } : {}),
                        ...(loc.pincode ? { warehouse_pincode: loc.pincode } : {}),
                      }))
                      addToast(loc.geocodeError ? 'Coordinates detected. Address lookup unavailable — enter manually.' : 'Warehouse location detected from GPS.', loc.geocodeError ? 'warning' : 'success')
                    }}
                  />
                </div>
                <div className="rounded-xl overflow-hidden border border-[var(--rm-border)]">
                  <RouteMap
                    warehouses={pickedMarker}
                    height="260px"
                    onMapClick={({ lat, lng }) => setWm((prev) => ({ ...prev, warehouse_lat: String(lat), warehouse_lng: String(lng) }))}
                  />
                </div>
              </div>
            </div>

            <div className="pt-4 border-t border-[var(--rm-border)] space-y-3">
              <h2 className="text-base font-extrabold flex items-center gap-2"><Upload className="w-4 h-4" /> 4. Supporting Documents (private, Admin-only)</h2>
              <div className="grid sm:grid-cols-3 gap-4">
                <FileDropzone
                  label="ID document"
                  value={wmFiles.id_document}
                  onChange={(file) => setWmFiles({ ...wmFiles, id_document: file })}
                  capture="environment"
                />
                <FileDropzone
                  label="Company document"
                  value={wmFiles.company_document}
                  onChange={(file) => setWmFiles({ ...wmFiles, company_document: file })}
                />
                <FileDropzone
                  label="Warehouse document"
                  value={wmFiles.warehouse_document}
                  onChange={(file) => setWmFiles({ ...wmFiles, warehouse_document: file })}
                />
              </div>
            </div>

            <button type="submit" disabled={submitting} className="rm-btn-primary w-full py-3">
              {submitting ? 'Submitting application...' : 'Submit Warehouse Manager Application'}
            </button>
          </form>
        ) : (
          <form onSubmit={submitDrv} className="rm-card p-6 sm:p-8 space-y-6">
            <div>
              <h2 className="text-base font-extrabold mb-3">1. Personal Information</h2>
              <div className="grid sm:grid-cols-2 gap-4">
                <div><label className="rm-label">Full name *</label><input required className="rm-input" value={drv.full_name} onChange={(e) => setDrv({ ...drv, full_name: e.target.value })} /></div>
                <div><label className="rm-label">Email address *</label><input required type="email" className="rm-input" value={drv.email} onChange={(e) => setDrv({ ...drv, email: e.target.value })} /></div>
                <div><label className="rm-label">Mobile number *</label><input required className="rm-input" value={drv.mobile} onChange={(e) => setDrv({ ...drv, mobile: e.target.value })} /></div>
                <div><label className="rm-label">Address</label><input className="rm-input" value={drv.address} onChange={(e) => setDrv({ ...drv, address: e.target.value })} /></div>
                <div><label className="rm-label">Password (min 8 chars) *</label><PasswordInput required minLength={8} autoComplete="new-password" value={drv.password} onChange={(e) => setDrv({ ...drv, password: e.target.value })} /></div>
                <div><label className="rm-label">Confirm password *</label><PasswordInput required minLength={8} autoComplete="new-password" value={drv.confirm_password} onChange={(e) => setDrv({ ...drv, confirm_password: e.target.value })} /></div>
              </div>
            </div>

            <div className="pt-4 border-t border-[var(--rm-border)]">
              <h2 className="text-base font-extrabold mb-3">2. Driving Licence &amp; Experience</h2>
              <div className="grid sm:grid-cols-2 gap-4">
                <div><label className="rm-label">Driving licence number *</label><input required className="rm-input" value={drv.licence_number} onChange={(e) => setDrv({ ...drv, licence_number: e.target.value })} /></div>
                <div><label className="rm-label">Licence category *</label><input required className="rm-input" value={drv.licence_category} onChange={(e) => setDrv({ ...drv, licence_category: e.target.value })} /></div>
                <div><label className="rm-label">Licence expiry date *</label><input required type="date" className="rm-input" value={drv.licence_expiry_date} onChange={(e) => setDrv({ ...drv, licence_expiry_date: e.target.value })} /></div>
                <div><label className="rm-label">Driving experience (years)</label><input type="number" min="0" className="rm-input" value={drv.experience_years} onChange={(e) => setDrv({ ...drv, experience_years: e.target.value })} /></div>
                <div className="sm:col-span-2"><label className="rm-label">Preferred company code (optional)</label><input className="rm-input" placeholder="Leave blank if Admin will assign" value={drv.preferred_company_code} onChange={(e) => setDrv({ ...drv, preferred_company_code: e.target.value })} /></div>
              </div>
              <p className="text-xs text-[var(--rm-text-muted)] mt-2">Note: Licences are manually reviewed by the Admin (no external government licence API integration is claimed).</p>
            </div>

            <div className="pt-4 border-t border-[var(--rm-border)] space-y-3">
              <h2 className="text-base font-extrabold flex items-center gap-2"><Upload className="w-4 h-4" /> 3. Verification Documents &amp; Photos (private)</h2>
              <div className="grid sm:grid-cols-2 gap-4">
                <FileDropzone
                  label="Driving licence (front)"
                  value={drvFiles.licence_front}
                  onChange={(file) => setDrvFiles({ ...drvFiles, licence_front: file })}
                  capture="environment"
                />
                <FileDropzone
                  label="Driving licence (back)"
                  value={drvFiles.licence_back}
                  onChange={(file) => setDrvFiles({ ...drvFiles, licence_back: file })}
                  capture="environment"
                />
                <FileDropzone
                  label="Profile photograph"
                  accept=".png,.jpg,.jpeg,.webp"
                  allowedExtensions={['png', 'jpg', 'jpeg', 'webp']}
                  value={drvFiles.profile_photo}
                  onChange={(file) => setDrvFiles({ ...drvFiles, profile_photo: file })}
                  capture="user"
                />
                <FileDropzone
                  label="Additional verification doc"
                  value={drvFiles.verification_doc}
                  onChange={(file) => setDrvFiles({ ...drvFiles, verification_doc: file })}
                />
              </div>
            </div>

            <button type="submit" disabled={submitting} className="rm-btn-primary w-full py-3">
              {submitting ? 'Submitting application...' : 'Submit Driver Application'}
            </button>
          </form>
        )}
      </main>
    </div>
  )
}
