import React, { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  ClipboardCheck, CheckCircle2, XCircle, Wrench, AlertTriangle,
  Eye, Edit3, RotateCcw, RefreshCw, ShieldAlert, Truck, X,
} from 'lucide-react'
import api from '../services/api'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { Modal, EmptyState } from '../components/UIComponents'
import { FileDropzone } from '../components/FileDropzone'

const CHECKLIST_ITEMS = [
  { key: 'tyres', label: 'Tyres', safety: true },
  { key: 'brakes', label: 'Brakes', safety: true },
  { key: 'headlights', label: 'Headlights', safety: true },
  { key: 'indicators', label: 'Indicators', safety: true },
  { key: 'brake_lights', label: 'Brake lights', safety: true },
  { key: 'mirrors', label: 'Mirrors', safety: false },
  { key: 'horn', label: 'Horn', safety: false },
  { key: 'windscreen', label: 'Windscreen', safety: false },
  { key: 'wipers', label: 'Wipers', safety: false },
  { key: 'engine_warning_indicators', label: 'Engine warning indicators', safety: true },
  { key: 'fuel_level', label: 'Fuel level', safety: false },
  { key: 'oil_leakage', label: 'Oil leakage', safety: true },
  { key: 'external_body_damage', label: 'External body damage', safety: false },
  { key: 'cargo_compartment', label: 'Cargo compartment', safety: false },
  { key: 'emergency_equipment', label: 'Emergency equipment', safety: false },
]

const PHOTO_SLOTS = [
  { key: 'front_view', label: 'Front view' },
  { key: 'rear_view', label: 'Rear view' },
  { key: 'left_side', label: 'Left side' },
  { key: 'right_side', label: 'Right side' },
  { key: 'dashboard_odometer', label: 'Dashboard & Odometer' },
  { key: 'tyres', label: 'Tyres' },
  { key: 'cargo_compartment', label: 'Cargo compartment' },
  { key: 'damage', label: 'Damage photo' },
  { key: 'additional', label: 'Additional photo' },
]

const FUEL_OPTIONS = ['Full', '3/4', '1/2', '1/4', 'Low']

function emptyChecklist() {
  const obj = {}
  CHECKLIST_ITEMS.forEach((it) => { obj[it.key] = { status: 'good', comment: '' } })
  return obj
}

function slotLabel(key) {
  const found = PHOTO_SLOTS.find((s) => s.key === key)
  return found ? found.label : String(key || 'Photo').replace(/_/g, ' ')
}

function formatIst(iso) {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short' })
  } catch {
    return String(iso)
  }
}

export default function InspectionsPage() {
  const { user } = useAuth()
  const { addToast } = useToast()
  const [searchParams] = useSearchParams()

  const isAdmin = user?.role === 'admin'
  const isWM = user?.role === 'warehouse_manager'
  const isDriver = user?.role === 'driver'

  const [activeTab, setActiveTab] = useState(isDriver ? 'new' : 'pending')
  const [vehicles, setVehicles] = useState([])
  const [trips, setTrips] = useState([])
  const [inspections, setInspections] = useState([])
  const [disclaimer, setDisclaimer] = useState('')
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')

  // Form state (supports new, edit draft, resubmit rejected)
  const [editingId, setEditingId] = useState(null)
  const [vehicleId, setVehicleId] = useState(searchParams.get('vehicle_id') || '')
  const [tripId, setTripId] = useState(searchParams.get('trip_id') || '')
  const routeId = searchParams.get('route_id') || ''
  const [stage, setStage] = useState(searchParams.get('stage') || 'pre_delivery')
  const [odometerKm, setOdometerKm] = useState('')
  const [fuelLevel, setFuelLevel] = useState('Full')
  const [condition, setCondition] = useState('good')
  const [existingDamage, setExistingDamage] = useState('')
  const [newDamage, setNewDamage] = useState('')
  const [mechanicalObs, setMechanicalObs] = useState('')
  const [remarks, setRemarks] = useState('')
  const [checklist, setChecklist] = useState(emptyChecklist)
  const [slotFiles, setSlotFiles] = useState({})
  const [existingPhotos, setExistingPhotos] = useState([])
  const [removedFileIds, setRemovedFileIds] = useState([])
  const [uploadPct, setUploadPct] = useState(0)
  const [submitting, setSubmitting] = useState(false)

  // Modals
  const [viewTarget, setViewTarget] = useState(null)
  const [lightboxPhoto, setLightboxPhoto] = useState(null)
  const [reviewTarget, setReviewTarget] = useState(null) // { ins, mode: 'rejected' | 'needs_corrections' | 'approve_override' }
  const [reviewNote, setReviewNote] = useState('')
  const [checkTarget, setCheckTarget] = useState(null)
  const [wmChecklist, setWmChecklist] = useState({
    brakes_ok: true,
    tyres_ok: true,
    lights_ok: true,
    cargo_securing_ok: true,
    cleanliness_ok: true,
    observations: '',
    recommendation: 'approve',
    passed: true,
  })

  const load = async () => {
    setLoading(true)
    setLoadError('')
    try {
      const [vRes, iRes, tRes] = await Promise.all([
        api.get('/vehicles'),
        api.get('/inspections'),
        api.get('/trips').catch(() => ({ data: { trips: [] } })),
      ])
      const vs = vRes.data.vehicles || []
      const ts = tRes.data.trips || []
      setVehicles(vs)
      setTrips(ts)
      setInspections(iRes.data.inspections || [])
      setDisclaimer(iRes.data.roadworthiness_disclaimer || '')

      // Pre-select matching trip/vehicle from query string or first eligible
      const qTrip = searchParams.get('trip_id')
      const qVeh = searchParams.get('vehicle_id')
      if (!editingId) {
        if (qTrip && ts.some((t) => t.id === qTrip)) {
          setTripId(qTrip)
          const matchedT = ts.find((t) => t.id === qTrip)
          if (matchedT?.vehicle_code && vs.some((v) => v.vehicle_code === matchedT.vehicle_code)) {
            setVehicleId(matchedT.vehicle_code)
          }
        } else if (qVeh && vs.some((v) => v.vehicle_code === qVeh || v.id === qVeh)) {
          const found = vs.find((v) => v.vehicle_code === qVeh || v.id === qVeh)
          setVehicleId(found.vehicle_code)
        } else if (!vehicleId && vs.length) {
          setVehicleId(vs[0].vehicle_code)
          const firstTrips = vs[0].eligible_trips || ts.filter((t) => t.vehicle_code === vs[0].vehicle_code)
          if (!tripId && firstTrips.length > 0) setTripId(firstTrips[0].id)
        }
      }
    } catch (err) {
      setLoadError(err.response?.data?.error || 'Could not load vehicle inspections. Please retry.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [])

  const selectedVehicle = useMemo(
    () => vehicles.find((v) => v.vehicle_code === vehicleId || v.id === vehicleId) || null,
    [vehicles, vehicleId],
  )

  const eligibleTrips = useMemo(() => {
    if (!selectedVehicle) return trips
    if (selectedVehicle.eligible_trips?.length) return selectedVehicle.eligible_trips
    return trips.filter((t) => t.vehicle_id === selectedVehicle.id || t.vehicle_code === selectedVehicle.vehicle_code)
  }, [selectedVehicle, trips])

  const selectedTrip = useMemo(
    () => eligibleTrips.find((t) => t.id === tripId) || trips.find((t) => t.id === tripId) || null,
    [eligibleTrips, trips, tripId],
  )

  const safetyIssues = useMemo(
    () => CHECKLIST_ITEMS.filter((it) => it.safety && checklist[it.key]?.status === 'damaged').map((it) => it.label),
    [checklist],
  )

  const hasDamageReported = useMemo(() => {
    const anyChecklistDmg = CHECKLIST_ITEMS.some((it) => checklist[it.key]?.status === 'damaged')
    return Boolean(anyChecklistDmg || condition === 'damaged' || newDamage.trim().length > 0)
  }, [checklist, condition, newDamage])

  const hasDamagePhoto = useMemo(() => {
    if (slotFiles.damage) return true
    return existingPhotos.some((p) => String(p.label).toLowerCase() === 'damage' && !removedFileIds.includes(p.file_id))
  }, [slotFiles.damage, existingPhotos, removedFileIds])

  const resetForm = () => {
    setEditingId(null)
    setOdometerKm('')
    setFuelLevel('Full')
    setCondition('good')
    setExistingDamage('')
    setNewDamage('')
    setMechanicalObs('')
    setRemarks('')
    setChecklist(emptyChecklist())
    setSlotFiles({})
    setExistingPhotos([])
    setRemovedFileIds([])
    setUploadPct(0)
  }

  const startEditOrResubmit = (ins) => {
    setEditingId(ins.id)
    setVehicleId(ins.vehicle_code || ins.vehicle_id || '')
    setTripId(ins.trip_id || '')
    setStage(ins.stage || 'pre_delivery')
    setOdometerKm(ins.odometer_km != null ? String(ins.odometer_km) : '')
    setFuelLevel(ins.fuel_level || 'Full')
    setCondition(ins.condition || 'good')
    setExistingDamage(ins.existing_damage || '')
    setNewDamage(ins.new_damage || ins.damage_report || '')
    setMechanicalObs(ins.mechanical_observations || '')
    setRemarks(ins.remarks || ins.notes || '')
    const cl = emptyChecklist()
    ;(ins.checklist || []).forEach((it) => {
      if (it.key && cl[it.key]) cl[it.key] = { status: it.status || 'good', comment: it.comment || '' }
    })
    setChecklist(cl)
    setSlotFiles({})
    setExistingPhotos(ins.photos || [])
    setRemovedFileIds([])
    setActiveTab('new')
  }

  const submitForm = async (action = 'submit') => {
    if (!vehicleId) {
      addToast('No assigned vehicle selected.', 'error')
      return
    }
    if (odometerKm !== '' && (Number.isNaN(Number(odometerKm)) || Number(odometerKm) < 0)) {
      addToast('Odometer reading must be a non-negative number.', 'error')
      return
    }
    if (action === 'submit' && hasDamageReported && !hasDamagePhoto) {
      addToast('Please upload a Damage photo before submitting when damage is reported.', 'error')
      return
    }

    setSubmitting(true)
    setUploadPct(5)
    const fd = new FormData()
    fd.append('vehicle_id', vehicleId)
    if (tripId) fd.append('trip_id', tripId)
    if (routeId) fd.append('route_id', routeId)
    fd.append('stage', stage)
    fd.append('inspection_type', stage === 'post_delivery' ? 'post_trip' : 'pre_trip')
    if (odometerKm !== '') fd.append('odometer_km', odometerKm)
    fd.append('fuel_level', fuelLevel)
    fd.append('condition', condition)
    fd.append('existing_damage', existingDamage)
    fd.append('new_damage', newDamage)
    fd.append('damage_report', newDamage)
    fd.append('mechanical_observations', mechanicalObs)
    fd.append('remarks', remarks)
    fd.append('notes', remarks)
    fd.append('action', action)
    fd.append('checklist', JSON.stringify(checklist))
    if (removedFileIds.length > 0) {
      fd.append('remove_file_ids_json', JSON.stringify(removedFileIds))
    }
    PHOTO_SLOTS.forEach((slot) => {
      const f = slotFiles[slot.key]
      if (f) {
        fd.append('photos', f)
        fd.append('photo_labels', slot.key)
      }
    })

    const cfg = {
      headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress: (evt) => {
        if (evt.total) setUploadPct(Math.max(10, Math.round((evt.loaded / evt.total) * 100)))
      },
    }

    try {
      if (editingId) {
        await api.put(`/inspections/${editingId}`, fd, cfg)
      } else {
        await api.post('/inspections', fd, cfg)
      }
      addToast(action === 'draft' ? 'Inspection draft saved.' : 'Inspection submitted securely for review.', 'success')
      resetForm()
      await load()
      setActiveTab(action === 'draft' ? 'pending' : 'submitted')
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not save inspection.', 'error')
    } finally {
      setSubmitting(false)
      setUploadPct(0)
    }
  }

  const handleWmCheck = async (e) => {
    e.preventDefault()
    try {
      await api.patch(`/inspections/${checkTarget.id}/wm-check`, {
        ...wmChecklist,
        mechanical_notes: wmChecklist.observations,
        passed: wmChecklist.recommendation === 'approve',
      })
      addToast('Physical checklist submitted for central Admin review.', 'success')
      setCheckTarget(null)
      load()
    } catch (err) {
      addToast(err.response?.data?.error || 'Failed to submit checklist.', 'error')
    }
  }

  const handleVerify = async (id, status, reason = '', overrideSafety = false) => {
    try {
      const { data } = await api.patch(`/inspections/${id}/verify`, {
        status,
        reason,
        override_safety_hold: overrideSafety,
      })
      addToast(data.message, status === 'approved' ? 'success' : 'warning')
      setReviewTarget(null)
      setReviewNote('')
      load()
    } catch (err) {
      if (err.response?.data?.requires_safety_override) {
        const ins = inspections.find((x) => x.id === id)
        setReviewTarget({ ins, mode: 'approve_override' })
        addToast('Safety-critical defects flagged. Confirm override or reject for repair.', 'warning')
        return
      }
      addToast(err.response?.data?.error || 'Verification update failed.', 'error')
    }
  }

  // Filter lists by tab
  const lists = useMemo(() => {
    const pending = inspections.filter((i) => ['draft', 'needs_corrections'].includes(i.verification_status) || ['draft', 'awaiting_wm_check', 'awaiting_admin_approval'].includes(i.workflow_stage))
    const submitted = inspections.filter((i) => i.verification_status === 'pending')
    const approved = inspections.filter((i) => i.verification_status === 'approved')
    const rejected = inspections.filter((i) => ['rejected', 'needs_corrections'].includes(i.verification_status))
    return { pending, submitted, approved, rejected, history: inspections }
  }, [inspections])

  const shownInspections = lists[activeTab] || []

  const tabs = [
    { id: 'new', label: editingId ? 'Edit / Resubmit' : 'New Inspection' },
    { id: 'pending', label: `Pending (${lists.pending.length})` },
    { id: 'submitted', label: `Submitted (${lists.submitted.length})` },
    { id: 'approved', label: `Approved (${lists.approved.length})` },
    { id: 'rejected', label: `Rejected (${lists.rejected.length})` },
    { id: 'history', label: `History (${lists.history.length})` },
  ]

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl sm:text-3xl font-bold text-[var(--rm-text)] flex items-center gap-2">
            <ClipboardCheck className="w-7 h-7 text-[var(--rm-primary)]" /> Vehicle Inspections
          </h1>
          <p className="text-sm text-[var(--rm-text-muted)]">3-stage workflow: Driver photos &amp; checklist → Warehouse Manager physical check → Central Admin approval</p>
        </div>
        <button type="button" onClick={load} className="rm-btn-secondary py-2 px-3 text-xs">
          <RefreshCw className="w-3.5 h-3.5" /> Refresh
        </button>
      </div>

      {disclaimer && (
        <div className="p-3 rounded-xl bg-[var(--rm-warning-bg)] border border-amber-400/40 text-xs text-[var(--rm-warning-text)]">
          {disclaimer}
        </div>
      )}

      {loadError && (
        <div className="p-3 rounded-xl bg-[var(--rm-danger-bg)] border border-red-300/60 text-xs text-[var(--rm-danger-text)] flex items-center justify-between gap-2">
          <span>{loadError}</span>
          <button type="button" onClick={load} className="underline font-bold">Retry</button>
        </div>
      )}

      {/* TABS */}
      <div className="flex flex-wrap gap-1.5 border-b border-[var(--rm-border)] pb-2">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setActiveTab(t.id)}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
              activeTab === t.id
                ? 'bg-[var(--rm-primary)] text-white'
                : 'bg-[var(--rm-surface-alt)] text-[var(--rm-text-muted)] hover:text-[var(--rm-text)]'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* NEW / EDIT / RESUBMIT FORM */}
      {activeTab === 'new' && (
        loading && vehicles.length === 0 ? (
          <div className="rm-card p-8 text-center text-sm text-[var(--rm-text-muted)]">Loading assigned vehicles and trips...</div>
        ) : vehicles.length === 0 ? (
          <EmptyState
            icon={Truck}
            title="No assigned vehicle or eligible trip"
            description="A vehicle must be assigned to you or linked to one of your trips before you can submit a pre-trip or post-trip inspection. Contact your Warehouse Manager or Central Admin."
          />
        ) : (
          <form onSubmit={(e) => { e.preventDefault(); submitForm('submit') }} className="space-y-5">
            {editingId && (
              <div className="p-3 rounded-xl bg-[var(--rm-info-bg)] border border-[var(--rm-border)] text-xs text-[var(--rm-info-text)] flex flex-wrap items-center justify-between gap-2">
                <span>Editing / resubmitting existing inspection record. Changes will update this inspection cleanly.</span>
                <button type="button" onClick={resetForm} className="underline font-bold">Cancel Edit</button>
              </div>
            )}

            {/* VEHICLE, TRIP & AUTO-POPULATED METADATA */}
            <div className="rm-card p-5 space-y-4">
              <h2 className="text-base font-bold text-[var(--rm-text)]">1. Vehicle &amp; Trip Details</h2>
              <div className="grid sm:grid-cols-3 gap-3">
                <div>
                  <label className="rm-label">Inspection Type</label>
                  <select value={stage} onChange={(e) => setStage(e.target.value)} className="rm-input">
                    <option value="pre_delivery">Pre-Trip Inspection</option>
                    <option value="post_delivery">Post-Trip Inspection</option>
                  </select>
                </div>
                <div>
                  <label className="rm-label">Assigned Vehicle</label>
                  <select
                    value={vehicleId}
                    onChange={(e) => {
                      const nextV = e.target.value
                      setVehicleId(nextV)
                      const vObj = vehicles.find((x) => x.vehicle_code === nextV)
                      const nextTrips = vObj?.eligible_trips || trips.filter((t) => t.vehicle_code === nextV)
                      setTripId(nextTrips[0]?.id || '')
                    }}
                    className="rm-input"
                  >
                    {vehicles.map((v) => (
                      <option key={v.id} value={v.vehicle_code}>
                        {v.vehicle_code} — {v.registration_number}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="rm-label">Eligible Trip (if assigned)</label>
                  <select value={tripId} onChange={(e) => setTripId(e.target.value)} className="rm-input">
                    <option value="">No specific trip selected</option>
                    {eligibleTrips.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.trip_code} ({String(t.status || '').replace(/_/g, ' ')})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {selectedVehicle && (
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2.5 text-xs pt-1">
                  <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Driver Name</div><div className="font-bold">{user?.name || selectedVehicle.driver_name || '—'}</div></div>
                  <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Driver ID</div><div className="font-bold font-mono text-[11px]">{(user?.driver_id || selectedVehicle.driver_id || '—').slice(-8)}</div></div>
                  <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Warehouse</div><div className="font-bold">{selectedTrip?.warehouse_name || selectedVehicle.warehouse_name || '—'}</div></div>
                  <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Trip ID</div><div className="font-bold">{selectedTrip?.trip_code || '—'}</div></div>
                  <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Registration</div><div className="font-bold">{selectedVehicle.registration_number}</div></div>
                  <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Vehicle Type</div><div className="font-bold capitalize">{selectedVehicle.vehicle_type || '—'}</div></div>
                  <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Vehicle Model</div><div className="font-bold">{selectedVehicle.vehicle_name || '—'}</div></div>
                  <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Capacity</div><div className="font-bold">{selectedVehicle.max_weight_kg || 0} kg</div></div>
                  <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)] sm:col-span-2"><div className="text-[var(--rm-text-muted)]">Inspection Date &amp; Time</div><div className="font-bold">{formatIst(new Date().toISOString())} IST</div></div>
                </div>
              )}

              <div className="grid sm:grid-cols-3 gap-3 pt-2">
                <div>
                  <label className="rm-label">Current Odometer (km)</label>
                  <input type="number" min="0" step="0.1" value={odometerKm} onChange={(e) => setOdometerKm(e.target.value)} className="rm-input" placeholder="e.g., 45210.5" />
                </div>
                <div>
                  <label className="rm-label">Fuel Level</label>
                  <select value={fuelLevel} onChange={(e) => setFuelLevel(e.target.value)} className="rm-input">
                    {FUEL_OPTIONS.map((f) => <option key={f} value={f}>{f}</option>)}
                  </select>
                </div>
                <div>
                  <label className="rm-label">Overall Vehicle Condition</label>
                  <select value={condition} onChange={(e) => setCondition(e.target.value)} className="rm-input">
                    <option value="good">Good</option>
                    <option value="minor_wear">Minor wear</option>
                    <option value="damaged">Damaged</option>
                  </select>
                </div>
              </div>

              <div className="grid sm:grid-cols-2 gap-3">
                <div>
                  <label className="rm-label">Existing Damage Details</label>
                  <textarea rows={2} value={existingDamage} onChange={(e) => setExistingDamage(e.target.value)} className="rm-input" placeholder="Prior scratches, dents, or wear already noted..." />
                </div>
                <div>
                  <label className="rm-label">Newly Identified Damage</label>
                  <textarea rows={2} value={newDamage} onChange={(e) => setNewDamage(e.target.value)} className="rm-input" placeholder="Describe any new damage (requires Damage photo)..." />
                </div>
                <div>
                  <label className="rm-label">Mechanical Issue Observations</label>
                  <textarea rows={2} value={mechanicalObs} onChange={(e) => setMechanicalObs(e.target.value)} className="rm-input" placeholder="Unusual noises, vibrations, brake feel, warnings..." />
                </div>
                <div>
                  <label className="rm-label">Additional Remarks</label>
                  <textarea rows={2} value={remarks} onChange={(e) => setRemarks(e.target.value)} className="rm-input" placeholder="Any other driver notes for WM / Admin..." />
                </div>
              </div>
            </div>

            {/* 15-ITEM CONDITION CHECKLIST */}
            <div className="rm-card p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-bold text-[var(--rm-text)]">2. Vehicle Condition Checklist (15 items)</h2>
                <span className="text-[11px] text-[var(--rm-text-muted)]">Items marked Safety hold dispatch if damaged</span>
              </div>
              {safetyIssues.length > 0 && (
                <div className="p-3 rounded-xl bg-[var(--rm-danger-bg)] border border-red-300/60 text-xs text-[var(--rm-danger-text)] flex items-start gap-2 font-semibold">
                  <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>Safety-critical issue(s) flagged: {safetyIssues.join(', ')}. Dispatch remains held pending Warehouse Manager physical inspection &amp; Admin review.</span>
                </div>
              )}
              <div className="grid md:grid-cols-2 gap-2.5">
                {CHECKLIST_ITEMS.map((it) => {
                  const row = checklist[it.key] || { status: 'good', comment: '' }
                  return (
                    <div key={it.key} className={`p-3 rounded-xl border space-y-2 ${row.status === 'damaged' ? 'border-red-300 bg-[var(--rm-danger-bg)]/25' : row.status === 'needs_attention' ? 'border-amber-300 bg-[var(--rm-warning-bg)]/25' : 'border-[var(--rm-border)] bg-[var(--rm-surface-alt)]/40'}`}>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-bold text-[var(--rm-text)] flex items-center gap-1.5">
                          {it.label}
                          {it.safety && <span className="text-[10px] px-1.5 py-0.5 rounded bg-[var(--rm-surface)] border border-[var(--rm-border)] text-[var(--rm-text-muted)] font-semibold">Safety</span>}
                        </span>
                        <select
                          aria-label={`${it.label} condition`}
                          className="rm-input w-auto text-xs py-1"
                          value={row.status}
                          onChange={(e) => setChecklist((prev) => ({ ...prev, [it.key]: { ...row, status: e.target.value } }))}
                        >
                          <option value="good">Good</option>
                          <option value="needs_attention">Needs Attention</option>
                          <option value="damaged">Damaged</option>
                          <option value="not_applicable">Not Applicable</option>
                        </select>
                      </div>
                      <input
                        className="rm-input text-xs py-1"
                        placeholder={`Comment for ${it.label.toLowerCase()} (optional)`}
                        value={row.comment}
                        onChange={(e) => setChecklist((prev) => ({ ...prev, [it.key]: { ...row, comment: e.target.value } }))}
                      />
                    </div>
                  )
                })}
              </div>
            </div>

            {/* 9 PHOTO UPLOAD SLOTS */}
            <div className="rm-card p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-bold text-[var(--rm-text)]">3. Vehicle Inspection Photographs (9 slots)</h2>
                <span className="text-[11px] text-[var(--rm-text-muted)]">JPG, JPEG, PNG, WEBP · Max 5 MB each · Private MongoDB GridFS storage</span>
              </div>
              {hasDamageReported && !hasDamagePhoto && (
                <div className="p-2.5 rounded-xl bg-[var(--rm-warning-bg)] border border-amber-300/60 text-xs text-[var(--rm-warning-text)] font-semibold flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  Damage is reported — please upload a photograph in the <b>Damage photo</b> slot before submitting.
                </div>
              )}

              <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
                {PHOTO_SLOTS.map((slot) => {
                  const retained = existingPhotos.find((p) => p.label === slot.key && !removedFileIds.includes(p.file_id))
                  const isReq = slot.key === 'damage' && hasDamageReported && !retained
                  return (
                    <div key={slot.key} className="space-y-1.5">
                      <FileDropzone
                        label={slot.label}
                        accept=".jpg,.jpeg,.png,.webp"
                        allowedExtensions={['jpg', 'jpeg', 'png', 'webp']}
                        maxSizeBytes={5 * 1024 * 1024}
                        capture="environment"
                        required={isReq}
                        value={slotFiles[slot.key] || null}
                        onChange={(file) => setSlotFiles((prev) => ({ ...prev, [slot.key]: file }))}
                        helperText="JPG, PNG, WEBP · Max 5 MB"
                      />
                      {retained && !slotFiles[slot.key] && (
                        <div className="flex items-center justify-between gap-2 p-2 rounded-lg bg-[var(--rm-surface-alt)] border border-[var(--rm-border)] text-[11px]">
                          <button type="button" onClick={() => setLightboxPhoto(retained)} className="inline-flex items-center gap-1.5 font-semibold text-[var(--rm-primary)] truncate">
                            <img src={retained.url} alt={slot.label} className="w-8 h-8 rounded object-cover border border-[var(--rm-border)]" />
                            <span>Saved photo</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => setRemovedFileIds((prev) => [...prev, retained.file_id])}
                            className="text-[var(--rm-danger-text)] font-semibold hover:underline"
                          >
                            Remove
                          </button>
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>

              {submitting && uploadPct > 0 && (
                <div className="space-y-1 pt-2">
                  <div className="flex justify-between text-[11px] font-semibold text-[var(--rm-text-muted)]">
                    <span>Uploading inspection &amp; photographs...</span>
                    <span>{uploadPct}%</span>
                  </div>
                  <div className="h-2 rounded-full bg-[var(--rm-surface-alt)] overflow-hidden">
                    <div className="h-full bg-[var(--rm-primary)] transition-all" style={{ width: `${uploadPct}%` }} />
                  </div>
                </div>
              )}

              <div className="flex flex-wrap justify-end gap-2 pt-3 border-t border-[var(--rm-border)]">
                <button type="button" disabled={submitting} onClick={resetForm} className="rm-btn-secondary py-2.5 px-4 text-xs">
                  Cancel / Clear
                </button>
                <button type="button" disabled={submitting} onClick={() => submitForm('draft')} className="rm-btn-secondary py-2.5 px-4 text-xs">
                  Save Draft
                </button>
                <button type="submit" disabled={submitting} className="rm-btn-primary py-2.5 px-5 text-xs">
                  {submitting ? 'Submitting...' : editingId ? 'Resubmit Inspection' : 'Submit Inspection'}
                </button>
              </div>
            </div>
          </form>
        )
      )}

      {/* LIST TABS */}
      {activeTab !== 'new' && (
        <div className="space-y-3">
          {shownInspections.length === 0 ? (
            <div className="rm-card p-10 text-center text-sm text-[var(--rm-text-muted)]">
              No inspections in the {activeTab} list yet.
            </div>
          ) : (
            shownInspections.map((ins) => {
              const vStatus = ins.verification_status || (ins.verified ? 'approved' : 'pending')
              const canEdit = isDriver && ['draft', 'rejected', 'needs_corrections'].includes(vStatus)
              return (
                <div key={ins.id} className="rm-card p-4 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="min-w-0">
                      <span className="font-bold text-[var(--rm-text)]">{ins.vehicle_code || ins.vehicle_id}</span>
                      {ins.vehicle_registration && <span className="ml-1.5 text-xs text-[var(--rm-text-muted)]">({ins.vehicle_registration})</span>}
                      <span className="ml-2 text-xs text-[var(--rm-text-muted)] capitalize">{String(ins.stage || '').replace(/_/g, ' ')} · {ins.condition}</span>
                      {ins.trip_code && <span className="ml-2 text-[11px] font-semibold text-[var(--rm-primary)]">Trip {ins.trip_code}</span>}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-bold">
                      {ins.safety_hold && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--rm-danger-bg)] text-[var(--rm-danger-text)] border border-red-400/40">
                          <ShieldAlert className="w-3 h-3" /> Safety Hold
                        </span>
                      )}
                      <span className="px-2 py-0.5 rounded-full bg-[var(--rm-surface-alt)] text-[var(--rm-text)] border border-[var(--rm-border)]">
                        {String(ins.workflow_stage || 'awaiting_wm_check').replace(/_/g, ' ')}
                      </span>
                      <span className={`px-2.5 py-0.5 rounded-full border ${
                        vStatus === 'approved' ? 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-400/40'
                        : vStatus === 'rejected' ? 'bg-[var(--rm-danger-bg)] text-[var(--rm-danger-text)] border-red-400/40'
                        : vStatus === 'needs_corrections' ? 'bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] border-amber-400/40'
                        : 'bg-[var(--rm-surface-alt)] text-[var(--rm-text-muted)] border-[var(--rm-border)]'
                      }`}>
                        {vStatus.replace(/_/g, ' ')}
                      </span>
                    </div>
                  </div>

                  <div className="text-[11px] text-[var(--rm-text-muted)] flex flex-wrap gap-x-4 gap-y-1">
                    <span>By: <b>{ins.driver_name || ins.inspector_name || '—'}</b></span>
                    {ins.odometer_km != null && <span>Odometer: <b>{ins.odometer_km} km</b></span>}
                    {ins.fuel_level && <span>Fuel: <b>{ins.fuel_level}</b></span>}
                    <span>Submitted: {formatIst(ins.updated_at || ins.created_at)}</span>
                  </div>

                  {(ins.notes || ins.remarks) && <p className="text-xs text-[var(--rm-text-muted)]">{ins.remarks || ins.notes}</p>}
                  {ins.safety_critical_issues?.length > 0 && (
                    <div className="text-xs text-[var(--rm-danger-text)] font-semibold">
                      Safety defects: {ins.safety_critical_issues.join(' · ')}
                    </div>
                  )}
                  {ins.wm_checklist && (
                    <div className="p-2.5 rounded-lg bg-[var(--rm-bg)] border border-[var(--rm-border)] text-xs text-[var(--rm-text)]">
                      <b>Physical Check ({ins.wm_checklist.checked_by}):</b> Brakes {ins.wm_checklist.brakes_ok ? '✓' : '✗'} · Tyres {ins.wm_checklist.tyres_ok ? '✓' : '✗'} · Lights {ins.wm_checklist.lights_ok ? '✓' : '✗'} · Cargo Securing {ins.wm_checklist.cargo_securing_ok ? '✓' : '✗'} · Rec: <b className="uppercase">{ins.wm_checklist.recommendation || (ins.wm_checklist.passed ? 'approve' : 'reject')}</b>
                      {(ins.wm_checklist.observations || ins.wm_checklist.mechanical_notes) && <div className="text-[var(--rm-text-muted)] mt-0.5">{ins.wm_checklist.observations || ins.wm_checklist.mechanical_notes}</div>}
                    </div>
                  )}
                  {ins.verification_note && ['rejected', 'needs_corrections'].includes(vStatus) && (
                    <p className="text-xs text-[var(--rm-danger-text)] font-semibold">
                      {vStatus === 'rejected' ? 'Rejection reason' : 'Corrections requested'}: {ins.verification_note}
                    </p>
                  )}

                  {ins.photos?.length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {ins.photos.map((p) => (
                        <button key={p.file_id} type="button" onClick={() => setLightboxPhoto(p)} className="group relative rounded-lg overflow-hidden border border-[var(--rm-border)]" title={`Expand ${slotLabel(p.label)}`}>
                          <img src={p.url} alt={slotLabel(p.label)} className="w-24 h-20 object-cover group-hover:scale-105 transition" />
                          <span className="absolute bottom-0 inset-x-0 bg-black/60 text-white text-[10px] px-1 py-0.5 truncate">{slotLabel(p.label)}</span>
                        </button>
                      ))}
                    </div>
                  )}

                  <div className="flex flex-wrap gap-2 pt-2 border-t border-[var(--rm-border)]">
                    <button type="button" onClick={() => setViewTarget(ins)} className="rm-btn-secondary py-1.5 px-3 text-xs">
                      <Eye className="w-3.5 h-3.5" /> View Details
                    </button>
                    {canEdit && (
                      <button type="button" onClick={() => startEditOrResubmit(ins)} className="rm-btn-primary py-1.5 px-3 text-xs">
                        {vStatus === 'draft' ? <><Edit3 className="w-3.5 h-3.5" /> Continue Draft</> : <><RotateCcw className="w-3.5 h-3.5" /> Resubmit</>}
                      </button>
                    )}
                    {(isWM || isAdmin) && vStatus !== 'draft' && ins.workflow_stage !== 'admin_reviewed' && (
                      <button type="button" onClick={() => {
                        setCheckTarget(ins)
                        setWmChecklist({
                          brakes_ok: ins.wm_checklist?.brakes_ok ?? true,
                          tyres_ok: ins.wm_checklist?.tyres_ok ?? true,
                          lights_ok: ins.wm_checklist?.lights_ok ?? true,
                          cargo_securing_ok: ins.wm_checklist?.cargo_securing_ok ?? true,
                          cleanliness_ok: ins.wm_checklist?.cleanliness_ok ?? true,
                          observations: ins.wm_checklist?.observations || ins.wm_checklist?.mechanical_notes || '',
                          recommendation: ins.wm_checklist?.recommendation || 'approve',
                          passed: ins.wm_checklist?.passed ?? true,
                        })
                      }} className="rm-btn-secondary py-1.5 px-3 text-xs">
                        <Wrench className="w-3.5 h-3.5" /> Physical Checklist
                      </button>
                    )}
                    {isAdmin && vStatus !== 'draft' && (
                      <>
                        {vStatus !== 'approved' && (
                          <button type="button" onClick={() => handleVerify(ins.id, 'approved')} className="rm-btn-primary py-1.5 px-3 text-xs">
                            <CheckCircle2 className="w-3.5 h-3.5" /> Approve
                          </button>
                        )}
                        {vStatus !== 'needs_corrections' && (
                          <button type="button" onClick={() => { setReviewTarget({ ins, mode: 'needs_corrections' }); setReviewNote('') }} className="rm-btn-secondary py-1.5 px-3 text-xs text-[var(--rm-warning-text)]">
                            Request Corrections
                          </button>
                        )}
                        {vStatus !== 'rejected' && (
                          <button type="button" onClick={() => { setReviewTarget({ ins, mode: 'rejected' }); setReviewNote('') }} className="rm-btn-secondary py-1.5 px-3 text-xs text-[var(--rm-danger-text)]">
                            <XCircle className="w-3.5 h-3.5" /> Reject
                          </button>
                        )}
                      </>
                    )}
                  </div>
                </div>
              )
            })
          )}
        </div>
      )}

      {/* VIEW DETAILS MODAL */}
      <Modal open={!!viewTarget} onClose={() => setViewTarget(null)} title={`Inspection Details — ${viewTarget?.vehicle_code || ''}`} maxWidth="max-w-2xl">
        {viewTarget && (
          <div className="space-y-4 text-xs text-[var(--rm-text)]">
            <div className="grid sm:grid-cols-3 gap-2.5">
              <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Driver</div><b>{viewTarget.driver_name || viewTarget.inspector_name}</b></div>
              <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Trip</div><b>{viewTarget.trip_code || '—'}</b></div>
              <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Warehouse</div><b>{viewTarget.warehouse_name || '—'}</b></div>
              <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Odometer</div><b>{viewTarget.odometer_km ?? '—'} km</b></div>
              <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Fuel</div><b>{viewTarget.fuel_level || '—'}</b></div>
              <div className="p-2.5 rounded-lg bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Condition</div><b className="capitalize">{viewTarget.condition}</b></div>
            </div>
            {(viewTarget.existing_damage || viewTarget.new_damage || viewTarget.mechanical_observations) && (
              <div className="grid sm:grid-cols-2 gap-2.5">
                {viewTarget.existing_damage && <div className="p-2.5 rounded-lg border border-[var(--rm-border)]"><div className="font-bold mb-0.5">Existing Damage</div>{viewTarget.existing_damage}</div>}
                {viewTarget.new_damage && <div className="p-2.5 rounded-lg border border-red-300 bg-[var(--rm-danger-bg)]/20"><div className="font-bold mb-0.5">New Damage</div>{viewTarget.new_damage}</div>}
                {viewTarget.mechanical_observations && <div className="p-2.5 rounded-lg border border-[var(--rm-border)] sm:col-span-2"><div className="font-bold mb-0.5">Mechanical Observations</div>{viewTarget.mechanical_observations}</div>}
              </div>
            )}
            {viewTarget.checklist?.length > 0 && (
              <div>
                <div className="font-bold mb-1.5">Vehicle Condition Checklist</div>
                <div className="grid sm:grid-cols-2 gap-1.5">
                  {viewTarget.checklist.map((c) => (
                    <div key={c.key} className="flex items-center justify-between gap-2 p-2 rounded-lg bg-[var(--rm-surface-alt)]">
                      <span>{c.label}{c.comment ? <span className="text-[var(--rm-text-muted)]"> — {c.comment}</span> : null}</span>
                      <span className={`font-bold capitalize ${c.status === 'damaged' ? 'text-[var(--rm-danger-text)]' : c.status === 'needs_attention' ? 'text-[var(--rm-warning-text)]' : 'text-[var(--rm-success-text)]'}`}>
                        {String(c.status).replace(/_/g, ' ')}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {viewTarget.photos?.length > 0 && (
              <div>
                <div className="font-bold mb-1.5">Photographs (click to expand)</div>
                <div className="grid grid-cols-3 sm:grid-cols-4 gap-2">
                  {viewTarget.photos.map((p) => (
                    <button key={p.file_id} type="button" onClick={() => setLightboxPhoto(p)} className="rounded-lg overflow-hidden border border-[var(--rm-border)]">
                      <img src={p.url} alt={slotLabel(p.label)} className="w-full h-24 object-cover" />
                      <div className="text-[10px] py-0.5 px-1 truncate bg-[var(--rm-surface-alt)]">{slotLabel(p.label)}</div>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {viewTarget.previous_reviews?.length > 0 && (
              <div>
                <div className="font-bold mb-1">Previous Review History</div>
                {viewTarget.previous_reviews.map((pr, idx) => (
                  <div key={idx} className="text-[11px] text-[var(--rm-text-muted)] py-1 border-t border-[var(--rm-border)]">
                    <b className="uppercase">{pr.status}</b> by {pr.reviewed_by || 'Admin'}: {pr.note}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* WM PHYSICAL CHECK MODAL */}
      <Modal open={!!checkTarget} onClose={() => setCheckTarget(null)} title={`WM Physical Inspection — ${checkTarget?.vehicle_code || ''}`} maxWidth="max-w-lg">
        {checkTarget && (
          <form onSubmit={handleWmCheck} className="space-y-3 text-sm text-[var(--rm-text)]">
            {checkTarget.photos?.length > 0 && (
              <div className="flex flex-wrap gap-1.5 pb-2 border-b border-[var(--rm-border)]">
                {checkTarget.photos.map((p) => (
                  <button key={p.file_id} type="button" onClick={() => setLightboxPhoto(p)} className="rounded overflow-hidden border border-[var(--rm-border)]">
                    <img src={p.url} alt={slotLabel(p.label)} className="w-16 h-14 object-cover" />
                  </button>
                ))}
              </div>
            )}
            {[['brakes_ok', 'Brakes checked'], ['tyres_ok', 'Tyres & pressure OK'], ['lights_ok', 'Headlights & indicators OK'], ['cargo_securing_ok', 'Cargo securing straps OK'], ['cleanliness_ok', 'Cargo bay clean & dry']].map(([k, lbl]) => (
              <label key={k} className="flex items-center gap-2 text-xs font-semibold">
                <input type="checkbox" checked={wmChecklist[k]} onChange={(e) => setWmChecklist({ ...wmChecklist, [k]: e.target.checked })} /> {lbl}
              </label>
            ))}
            <div>
              <label className="rm-label">Recommendation to Central Admin</label>
              <select className="rm-input" value={wmChecklist.recommendation} onChange={(e) => setWmChecklist({ ...wmChecklist, recommendation: e.target.value, passed: e.target.value === 'approve' })}>
                <option value="approve">Recommend Approval</option>
                <option value="needs_corrections">Request Corrections</option>
                <option value="reject">Recommend Rejection</option>
              </select>
            </div>
            <div>
              <label className="rm-label">Warehouse Manager Observations / Mechanical Notes</label>
              <textarea rows={3} value={wmChecklist.observations} onChange={(e) => setWmChecklist({ ...wmChecklist, observations: e.target.value })} className="rm-input" placeholder="Physical verification notes for Admin..." />
            </div>
            <button type="submit" className="rm-btn-primary w-full">Submit Physical Check to Admin</button>
          </form>
        )}
      </Modal>

      {/* ADMIN REVIEW / REJECT / REQUEST CORRECTIONS / SAFETY OVERRIDE MODAL */}
      <Modal
        open={!!reviewTarget}
        onClose={() => { setReviewTarget(null); setReviewNote('') }}
        title={
          reviewTarget?.mode === 'approve_override'
            ? 'Safety-Critical Override Confirmation'
            : reviewTarget?.mode === 'needs_corrections'
            ? 'Request Inspection Corrections'
            : 'Reject Inspection'
        }
        maxWidth="max-w-md"
      >
        {reviewTarget && (
          <form
            onSubmit={(e) => {
              e.preventDefault()
              if (reviewTarget.mode === 'approve_override') {
                handleVerify(reviewTarget.ins.id, 'approved', reviewNote, true)
              } else {
                handleVerify(reviewTarget.ins.id, reviewTarget.mode, reviewNote)
              }
            }}
            className="space-y-4"
          >
            {reviewTarget.mode === 'approve_override' && (
              <div className="p-3 rounded-xl bg-[var(--rm-danger-bg)] text-xs text-[var(--rm-danger-text)] font-semibold">
                Safety defects flagged: {(reviewTarget.ins.safety_critical_issues || []).join(', ')}. Only override if verified safe for dispatch.
              </div>
            )}
            <div>
              <label className="rm-label">
                {reviewTarget.mode === 'approve_override' ? 'Override justification note *' : reviewTarget.mode === 'needs_corrections' ? 'Instructions for driver *' : 'Rejection reason *'}
              </label>
              <textarea
                required
                rows={3}
                value={reviewNote}
                onChange={(e) => setReviewNote(e.target.value)}
                placeholder={reviewTarget.mode === 'needs_corrections' ? 'e.g., Re-take clearer dashboard odometer photo...' : 'e.g., Brake defect requires repair before dispatch...'}
                className="rm-input"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setReviewTarget(null)} className="rm-btn-secondary">Cancel</button>
              <button type="submit" className="rm-btn-primary">
                {reviewTarget.mode === 'approve_override' ? 'Override & Approve' : reviewTarget.mode === 'needs_corrections' ? 'Send Correction Request' : 'Confirm Reject'}
              </button>
            </div>
          </form>
        )}
      </Modal>

      {/* PHOTO LIGHTBOX */}
      {lightboxPhoto && (
        <div className="fixed inset-0 z-[1000] bg-black/80 flex items-center justify-center p-4" onClick={() => setLightboxPhoto(null)}>
          <div className="relative max-w-4xl w-full bg-[var(--rm-surface)] rounded-2xl overflow-hidden shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between px-4 py-2.5 border-b border-[var(--rm-border)]">
              <span className="text-sm font-bold text-[var(--rm-text)]">{slotLabel(lightboxPhoto.label)}</span>
              <button type="button" onClick={() => setLightboxPhoto(null)} aria-label="Close photo preview" className="p-1 rounded hover:bg-[var(--rm-surface-alt)]">
                <X className="w-5 h-5" />
              </button>
            </div>
            <img src={lightboxPhoto.url} alt={slotLabel(lightboxPhoto.label)} className="w-full max-h-[78vh] object-contain bg-black" />
          </div>
        </div>
      )}
    </div>
  )
}
