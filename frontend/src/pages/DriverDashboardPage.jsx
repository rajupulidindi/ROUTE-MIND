import React, { useEffect, useState, useCallback, useMemo, useRef } from 'react'
import { useSearchParams, Link } from 'react-router-dom'
import {
  Truck, Play, XCircle, AlertTriangle, Coffee, Flag, Navigation,
  ClipboardCheck, MapPin, ShieldCheck, CheckCircle2, RefreshCw, Route as RouteIcon,
  LocateFixed, ExternalLink, Clock, ArrowRight, RotateCcw, Lock, Home,
} from 'lucide-react'
import api from '../services/api'
import { useToast } from '../context/ToastContext'
import { RouteMap } from '../components/RouteMap'
import { StatusBadge, EmptyState } from '../components/UIComponents'
import { CurrentLocationButton } from '../components/CurrentLocationButton'

const FAILURE_REASONS = [
  'Customer unavailable',
  'Incorrect address',
  'Customer refused delivery',
  'Unable to contact customer',
  'Damaged goods',
  'Other reason',
]

const TRIP_STORAGE_KEY = 'rm_driver_selected_trip'

function formatDuration(min) {
  const m = Number(min || 0)
  if (!m || m <= 0) return '—'
  if (m < 60) return `${Math.round(m)} min`
  const h = Math.floor(m / 60)
  const rem = Math.round(m % 60)
  return rem ? `${h}h ${rem}m` : `${h}h`
}

export default function DriverDashboardPage() {
  const [params, setSearchParams] = useSearchParams()
  const tab = params.get('tab') || 'dashboard'
  const urlTripId = params.get('trip_id') || ''
  const { addToast } = useToast()

  const [trips, setTrips] = useState([])
  const [selectedTripId, setSelectedTripId] = useState(() => {
    if (urlTripId) return urlTripId
    try {
      return sessionStorage.getItem(TRIP_STORAGE_KEY) || ''
    } catch {
      return ''
    }
  })
  const [detail, setDetail] = useState(null)
  const [rests, setRests] = useState([])
  const [loadingTrips, setLoadingTrips] = useState(true)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [tripsError, setTripsError] = useState('')
  const [detailError, setDetailError] = useState('')

  const [gpsActive, setGpsActive] = useState(false)
  const [gpsError, setGpsError] = useState('')
  const [liveLocation, setLiveLocation] = useState(null)
  const [fitTrigger, setFitTrigger] = useState(0)
  const [recenterTrigger, setRecenterTrigger] = useState(0)

  // Confirmation modal states (all operational OTP verification removed)
  const [confirmStartOpen, setConfirmStartOpen] = useState(false)
  const [confirmCompleteAllOpen, setConfirmCompleteAllOpen] = useState(false)
  const [completeStopTarget, setCompleteStopTarget] = useState(null)
  const [completingOrder, setCompletingOrder] = useState(false)

  // Action progress flags for direct Start Trip / Complete Deliveries
  const [startingTrip, setStartingTrip] = useState(false)
  const [completingDeliveries, setCompletingDeliveries] = useState(false)

  // Track previous inspection status to show live toast when Admin approves!
  const prevInspStatusRef = useRef({})

  // Failure modal state
  const [failOrder, setFailOrder] = useState(null)
  const [failReason, setFailReason] = useState(FAILURE_REASONS[0])
  const [failNotes, setFailNotes] = useState('')

  // Rest & breakdown forms
  const [restMin, setRestMin] = useState('20')
  const [restReason, setRestReason] = useState('')
  const [bdNotes, setBdNotes] = useState('')
  const [returnOdo, setReturnOdo] = useState('')
  const [returnRemarks, setReturnRemarks] = useState('')

  const selectTrip = useCallback((tripId, nextTab = null) => {
    setSelectedTripId(tripId)
    try {
      if (tripId) sessionStorage.setItem(TRIP_STORAGE_KEY, tripId)
    } catch {
      // ignore storage restrictions
    }
    const next = new URLSearchParams(params)
    if (tripId) next.set('trip_id', tripId)
    else next.delete('trip_id')
    if (nextTab) next.set('tab', nextTab)
    setSearchParams(next, { replace: !nextTab })
  }, [params, setSearchParams])

  // Sync URL trip_id into state when navigating via deep link / refresh
  useEffect(() => {
    if (urlTripId && urlTripId !== selectedTripId) {
      setSelectedTripId(urlTripId)
      try {
        sessionStorage.setItem(TRIP_STORAGE_KEY, urlTripId)
      } catch {
        // ignore
      }
    }
  }, [urlTripId])

  const loadTrips = useCallback(async (silent = false) => {
    if (!silent) {
      setLoadingTrips(true)
      setTripsError('')
    }
    try {
      const [tRes, rRes] = await Promise.all([api.get('/trips'), api.get('/rest-requests')])
      const list = tRes.data.trips || []
      setTrips(list)
      setRests(rRes.data.rest_requests || [])
      if (list.length > 0) {
        const stored = urlTripId || selectedTripId || (() => {
          try { return sessionStorage.getItem(TRIP_STORAGE_KEY) || '' } catch { return '' }
        })()
        const validMatch = list.find((t) => t.id === stored || t.trip_code === stored)
        const targetId = validMatch ? validMatch.id : list[0].id
        if (targetId !== selectedTripId) {
          setSelectedTripId(targetId)
          try { sessionStorage.setItem(TRIP_STORAGE_KEY, targetId) } catch { /* ignore */ }
        }
      } else {
        setSelectedTripId('')
        setDetail(null)
      }
    } catch (err) {
      if (!silent) {
        setTripsError(err.response?.data?.error || 'Unable to retrieve your assigned trips. Please retry.')
      }
    } finally {
      if (!silent) setLoadingTrips(false)
    }
  }, [selectedTripId, urlTripId])

  const loadDetail = useCallback(async (tripIdOverride = null, silent = false) => {
    const tid = tripIdOverride || selectedTripId
    if (!tid) { setDetail(null); setDetailError(''); return }
    if (!silent) {
      setLoadingDetail(true)
      setDetailError('')
    }
    try {
      const { data } = await api.get(`/trips/${tid}`)
      const nextTrip = data.trip
      // Detect live Admin inspection approval transition without requiring logout/login!
      const prevStatus = prevInspStatusRef.current[nextTrip.id]
      const nextInspStatus = nextTrip.start_eligibility?.inspection_status
      if (prevStatus && prevStatus !== 'approved' && nextInspStatus === 'approved') {
        addToast(
          nextTrip.start_eligibility?.eligible
            ? `Inspection approved for ${nextTrip.trip_code}! Start Trip is now enabled.`
            : `Inspection approved for ${nextTrip.trip_code}.`,
          'success',
        )
      }
      if (nextInspStatus) prevInspStatusRef.current[nextTrip.id] = nextInspStatus
      setDetail(nextTrip)
    } catch (err) {
      if (!silent) {
        setDetail(null)
        setDetailError(err.response?.data?.error || 'Unable to retrieve the assigned trip details and route.')
      }
    } finally {
      if (!silent) setLoadingDetail(false)
    }
  }, [selectedTripId, addToast])

  useEffect(() => { loadTrips(false) }, [])
  useEffect(() => { loadDetail(selectedTripId, false) }, [selectedTripId])

  // Real-time synchronization polling (every 10s + on window focus) so Admin approvals
  // and status updates immediately reflect in Driver Workspace without logout/login.
  useEffect(() => {
    const timer = setInterval(() => {
      loadTrips(true)
      if (selectedTripId) loadDetail(selectedTripId, true)
    }, 10000)
    const onFocus = () => {
      loadTrips(true)
      if (selectedTripId) loadDetail(selectedTripId, true)
    }
    window.addEventListener('focus', onFocus)
    return () => {
      clearInterval(timer)
      window.removeEventListener('focus', onFocus)
    }
  }, [selectedTripId, loadTrips, loadDetail])

  // Browser Geolocation live sharing with explicit consent (never required to preview an assigned route!)
  useEffect(() => {
    if (!gpsActive || !detail?.id) return
    if (!navigator.geolocation) {
      setGpsError('Browser geolocation is not supported on this device.')
      setGpsActive(false)
      return
    }
    const watchId = navigator.geolocation.watchPosition(
      async (pos) => {
        setGpsError('')
        const nextLoc = {
          lat: pos.coords.latitude,
          lng: pos.coords.longitude,
          accuracy_m: pos.coords.accuracy,
          label: 'Live GPS location',
        }
        setLiveLocation(nextLoc)
        try {
          await api.post('/tracking/location', {
            trip_id: detail.id,
            route_id: detail.effective_route_id || detail.route_id,
            lat: pos.coords.latitude,
            lng: pos.coords.longitude,
            accuracy_m: pos.coords.accuracy,
            consent_granted: true,
          })
        } catch {
          // silent retry on next GPS tick
        }
      },
      (err) => {
        setGpsError(err.code === 1 ? 'Location permission denied. Your assigned route remains fully visible.' : (err.message || 'Location unavailable.'))
        setGpsActive(false)
      },
      { enableHighAccuracy: true, maximumAge: 10000, timeout: 15000 }
    )
    return () => navigator.geolocation.clearWatch(watchId)
  }, [gpsActive, detail?.id, detail?.route_id, detail?.effective_route_id])

  const toggleGps = async () => {
    if (gpsActive) {
      setGpsActive(false)
      await api.post('/tracking/stop-sharing').catch(() => {})
      addToast('Live location sharing stopped.', 'info')
    } else {
      setGpsError('')
      setGpsActive(true)
      addToast('Requesting browser GPS permission...', 'info')
    }
  }

  const refreshAll = async () => {
    await loadTrips(false)
    if (selectedTripId) await loadDetail(selectedTripId, false)
  }

  const updateChecklist = async (items) => {
    try {
      const { data } = await api.post(`/trips/${detail.id}/verify-goods`, { items })
      addToast(data.message, data.goods_verified ? 'success' : 'warning')
      loadDetail(detail.id, false)
      loadTrips(true)
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not submit checklist.', 'error')
    }
  }

  // ---------- DIRECT START TRIP, ORDER COMPLETION & COMPLETE DELIVERIES (NO OTP) ----------
  const startTripDirect = async () => {
    if (!detail?.id || startingTrip) return
    setStartingTrip(true)
    try {
      const { data } = await api.post(`/trips/${detail.id}/start`)
      addToast(data.message || 'Trip started. Optimized navigation is ready.', 'success')
      setConfirmStartOpen(false)
      if (data.trip) setDetail(data.trip)
      await loadTrips(true)
      selectTrip(detail.id, 'navigation')
      if (navigator.geolocation) {
        setGpsError('')
        setGpsActive(true)
      }
    } catch (err) {
      const reasons = err.response?.data?.reasons
      addToast(reasons?.join(' ') || err.response?.data?.error || 'Cannot start trip yet.', 'error')
      loadDetail(detail.id, true)
    } finally {
      setStartingTrip(false)
    }
  }

  const completeDeliveriesDirect = async () => {
    if (!detail?.id || completingDeliveries) return
    setCompletingDeliveries(true)
    try {
      const { data } = await api.post(`/trips/${detail.id}/complete-deliveries`)
      addToast(data.message || 'Delivery phase completed — return to warehouse.', 'success')
      setConfirmCompleteAllOpen(false)
      if (data.trip) setDetail(data.trip)
      await loadTrips(true)
    } catch (err) {
      addToast(err.response?.data?.error || 'Cannot complete deliveries yet.', 'error')
      loadDetail(detail.id, true)
    } finally {
      setCompletingDeliveries(false)
    }
  }

  const confirmCompleteOrder = async () => {
    if (!detail?.id || !completeStopTarget || completingOrder) return
    setCompletingOrder(true)
    try {
      const payload = liveLocation
        ? {
            delivery_location: {
              lat: Number(liveLocation.lat),
              lng: Number(liveLocation.lng),
              ...(liveLocation.accuracy_m != null ? { accuracy_m: Number(liveLocation.accuracy_m) } : {}),
            },
          }
        : {}
      const { data } = await api.post(`/trips/${detail.id}/orders/${completeStopTarget.order_id}/complete`, payload)
      addToast(data.message || `Order ${completeStopTarget.order_id} marked as Completed.`, 'success')
      setCompleteStopTarget(null)
      if (data.trip) setDetail(data.trip)
      await loadDetail(detail.id, false)
      await loadTrips(true)
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not complete order.', 'error')
    } finally {
      setCompletingOrder(false)
    }
  }

  const submitFail = async (e) => {
    e.preventDefault()
    try {
      const { data } = await api.post(`/trips/${detail.id}/orders/${failOrder}/fail`, { reason: failReason, notes: failNotes })
      addToast(data.message, 'warning')
      setFailOrder(null); setFailNotes(''); loadDetail(detail.id, false); loadTrips(true)
    } catch (err) {
      addToast(err.response?.data?.error || 'Could not mark failed.', 'error')
    }
  }

  const endRoute = async () => {
    try {
      const { data } = await api.post(`/trips/${detail.id}/end-route`)
      addToast(data.message, 'success')
      loadDetail(detail.id, false); loadTrips(true)
    } catch (err) {
      addToast(err.response?.data?.error || 'Cannot end route yet.', 'error')
    }
  }

  const submitVehicle = async (e) => {
    e.preventDefault()
    const returned = (detail.orders || []).filter((o) => o.status === 'failed').map((o) => o.order_id)
    try {
      const { data } = await api.post(`/trips/${detail.id}/submit-vehicle`, {
        returned_order_ids: returned,
        odometer_km: returnOdo ? Number(returnOdo) : null,
        remarks: returnRemarks,
      })
      addToast(data.message, 'success')
      loadDetail(detail.id, false); loadTrips(true)
    } catch (err) {
      addToast(err.response?.data?.error || 'Submit vehicle failed.', 'error')
    }
  }

  const submitRest = async (safety = false) => {
    try {
      await api.post('/rest-requests', {
        trip_id: detail?.id, route_id: detail?.effective_route_id || detail?.route_id, duration_minutes: Number(restMin || 20), reason: restReason, safety_critical: safety,
      })
      addToast(safety ? 'Immediate safety stop recorded.' : 'Rest request sent for approval.', 'success')
      setRestReason(''); loadTrips(true); loadDetail(detail.id, true)
    } catch (err) {
      addToast(err.response?.data?.error || 'Rest request failed.', 'error')
    }
  }

  const reportBreakdown = async () => {
    if (!detail?.vehicle_id) return
    try {
      const { data } = await api.post('/breakdowns/simulate', {
        vehicle_id: detail.vehicle_id, stage: 'after_dispatch', apply_changes: true, notes: bdNotes || 'Driver reported breakdown',
      })
      addToast(data.message || 'Breakdown reported to Warehouse Manager & Admin.', 'warning')
      setBdNotes(''); loadDetail(detail.id, false); loadTrips(true)
    } catch (err) {
      addToast(err.response?.data?.error || 'Breakdown report failed.', 'error')
    }
  }

  const orderedStops = useMemo(() => {
    const stops = detail?.route?.stops || []
    if (stops.length > 0) return [...stops].sort((a, b) => Number(a.sequence || 0) - Number(b.sequence || 0))
    return (detail?.orders || []).map((o, idx) => ({ ...o, sequence: idx + 1 }))
  }, [detail?.route?.stops, detail?.orders])

  const metrics = detail?.route_metrics || null
  const diag = detail?.navigation_diagnostics || null
  const startElig = detail?.start_eligibility || null
  const delProg = detail?.delivery_progress || null
  const compElig = detail?.completion_eligibility || null

  const nextStop = metrics?.next_stop || orderedStops.find((s) => !['delivered', 'failed'].includes(String(s.status || '').toLowerCase())) || null
  const nextStopMapsUrl = nextStop && Number.isFinite(Number(nextStop.lat)) && Number.isFinite(Number(nextStop.lng))
    ? `https://www.google.com/maps/dir/?api=1&destination=${Number(nextStop.lat)},${Number(nextStop.lng)}&travelmode=driving`
    : ''

  const returnWarehouseMapsUrl = detail?.warehouse && Number.isFinite(Number(detail.warehouse.lat)) && Number.isFinite(Number(detail.warehouse.lng))
    ? `https://www.google.com/maps/dir/?api=1${liveLocation ? `&origin=${Number(liveLocation.lat)},${Number(liveLocation.lng)}` : ''}&destination=${Number(detail.warehouse.lat)},${Number(detail.warehouse.lng)}&travelmode=driving`
    : ''

  if (loadingTrips && trips.length === 0) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-extrabold">Driver Workspace</h1>
        <div className="rm-card p-8 text-center text-sm text-[var(--rm-text-muted)]">Loading assigned trips and route data...</div>
      </div>
    )
  }

  if (tripsError && trips.length === 0) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-extrabold">Driver Workspace</h1>
        <div className="rm-card p-6 space-y-3 border border-red-300/60 bg-[var(--rm-danger-bg)]/40">
          <div className="text-sm font-bold text-[var(--rm-danger-text)]">{tripsError}</div>
          <button type="button" onClick={refreshAll} className="rm-btn-secondary py-2 px-4 text-xs">
            <RefreshCw className="w-3.5 h-3.5" /> Retry
          </button>
        </div>
      </div>
    )
  }

  if (trips.length === 0) {
    return (
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-2xl font-extrabold">Driver Workspace</h1>
          <button type="button" onClick={refreshAll} className="rm-btn-secondary py-2 px-3 text-xs">
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
        </div>
        <EmptyState icon={Truck} title="No trip has been assigned" description="Once Admin approves your account and assigns a warehouse trip, your deliveries, checklist, route navigation, delivery confirmations, and return controls will appear here." />
      </div>
    )
  }

  const orders = detail?.orders || []
  const checklist = detail?.goods_checklist || []
  const inspectionLink = detail
    ? `/inspections?vehicle_id=${encodeURIComponent(detail.vehicle?.vehicle_code || '')}&trip_id=${encodeURIComponent(detail.id)}&stage=${detail.status === 'returning_to_warehouse' ? 'post_delivery' : 'pre_delivery'}`
    : '/inspections'

  return (
    <div className="space-y-5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-extrabold">
            {tab === 'trips' ? 'My Trips' : tab === 'navigation' ? 'Route Navigation' : tab === 'vehicle' ? 'My Vehicle' : 'Driver Workspace'}
          </h1>
          <p className="text-xs text-[var(--rm-text-muted)]">
            {tab === 'trips'
              ? 'View all trips assigned to you and open the approved optimized route.'
              : tab === 'navigation'
              ? 'Approved road-following route, delivery sequence, ETAs, and turn-by-turn stop links.'
              : 'Select your assigned trip to preview routes, verify goods, start trip, deliver, and return.'}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Select assigned trip"
            className="rm-input w-auto text-xs"
            value={selectedTripId}
            onChange={(e) => selectTrip(e.target.value)}
          >
            {trips.map((t) => (
              <option key={t.id} value={t.id}>
                {t.trip_code} ({String(t.status).replace(/_/g, ' ')})
              </option>
            ))}
          </select>
          <button type="button" onClick={refreshAll} className="rm-btn-secondary py-2 px-3 text-xs" title="Refresh trips and route">
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
        </div>
      </div>

      {/* MY TRIPS LIST */}
      {tab === 'trips' && (
        <div className="grid md:grid-cols-2 gap-4">
          {trips.map((t) => {
            const isSel = t.id === selectedTripId
            return (
              <div
                key={t.id}
                className={`rm-card p-4 space-y-3 border transition ${isSel ? 'border-[var(--rm-primary)] ring-1 ring-[var(--rm-primary)]/30' : 'border-[var(--rm-border)]'}`}
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="font-extrabold text-base text-[var(--rm-text)]">{t.trip_code}</div>
                    <div className="text-xs text-[var(--rm-text-muted)]">{t.warehouse_name || 'Warehouse'} · {t.vehicle_registration || t.vehicle_code || 'Vehicle pending'}</div>
                  </div>
                  <StatusBadge status={t.status} />
                </div>

                <div className="grid grid-cols-3 gap-2 text-center">
                  <div className="p-2 rounded-lg bg-[var(--rm-surface-alt)]">
                    <div className="text-[11px] text-[var(--rm-text-muted)]">Distance</div>
                    <div className="text-xs font-extrabold">{t.distance_km ? `${Number(t.distance_km).toFixed(1)} km` : 'Pending'}</div>
                  </div>
                  <div className="p-2 rounded-lg bg-[var(--rm-surface-alt)]">
                    <div className="text-[11px] text-[var(--rm-text-muted)]">Est. Time</div>
                    <div className="text-xs font-extrabold">{formatDuration(t.duration_min)}</div>
                  </div>
                  <div className="p-2 rounded-lg bg-[var(--rm-surface-alt)]">
                    <div className="text-[11px] text-[var(--rm-text-muted)]">Deliveries</div>
                    <div className="text-xs font-extrabold">{t.delivery_progress?.label || `${t.completed_count || 0}/${t.stop_count || (t.order_ids || []).length}`}</div>
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--rm-text-muted)]">
                  <span>Load: <b>{t.total_weight_kg || 0} kg</b>{t.vehicle_capacity_kg ? ` / ${t.vehicle_capacity_kg} kg` : ''}</span>
                  <span className={t.can_start_trip ? 'text-[var(--rm-success-text)] font-bold' : t.has_route ? 'text-[var(--rm-primary)] font-semibold' : 'text-[var(--rm-warning-text)] font-semibold'}>
                    {t.can_start_trip ? 'Ready to Start' : t.has_route ? `Route ready${t.geometry_points_count > 2 ? ` (${t.geometry_points_count} road pts)` : ''}` : 'Route optimization pending'}
                  </span>
                </div>

                <div className="flex flex-wrap gap-2 pt-2 border-t border-[var(--rm-border)]">
                  <button type="button" onClick={() => selectTrip(t.id, 'navigation')} className="rm-btn-secondary flex-1 py-2 px-3 text-xs">
                    <RouteIcon className="w-3.5 h-3.5" /> View Route
                  </button>
                  <button type="button" onClick={() => selectTrip(t.id, 'navigation')} className="rm-btn-primary flex-1 py-2 px-3 text-xs">
                    <Navigation className="w-3.5 h-3.5" /> Navigation
                  </button>
                  <Link
                    to={`/inspections?vehicle_id=${encodeURIComponent(t.vehicle_code || '')}&trip_id=${encodeURIComponent(t.id)}&stage=pre_delivery`}
                    className="rm-btn-secondary py-2 px-3 text-xs"
                  >
                    <ClipboardCheck className="w-3.5 h-3.5" /> Inspect
                  </Link>
                </div>
              </div>
            )
          })}
        </div>
      )}

      {detailError && (
        <div className="rm-card p-5 space-y-2 border border-red-300/60 bg-[var(--rm-danger-bg)]/40">
          <div className="text-sm font-bold text-[var(--rm-danger-text)]">{detailError}</div>
          <button type="button" onClick={() => loadDetail(selectedTripId, false)} className="rm-btn-secondary py-1.5 px-3 text-xs">
            <RefreshCw className="w-3.5 h-3.5" /> Retry
          </button>
        </div>
      )}

      {loadingDetail && !detail && (
        <div className="rm-card p-8 text-center text-sm text-[var(--rm-text-muted)]">Loading route geometry and delivery stops...</div>
      )}

      {detail && (
        <>
          {/* TRIP HEADER CARD + ALWAYS-EXPLAINED START TRIP / COMPLETE DELIVERIES */}
          <div className="rm-card p-4 space-y-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="text-xs space-y-1 min-w-0">
                <div className="font-extrabold text-base flex flex-wrap items-center gap-2">
                  {detail.trip_code} <StatusBadge status={detail.status} />
                  {startElig?.inspection_status && (
                    <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border ${
                      startElig.inspection_status === 'approved'
                        ? 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-400/40'
                        : startElig.inspection_status === 'rejected' || startElig.inspection_status === 'safety_hold'
                        ? 'bg-[var(--rm-danger-bg)] text-[var(--rm-danger-text)] border-red-400/40'
                        : 'bg-[var(--rm-surface-alt)] text-[var(--rm-text)] border-[var(--rm-border)]'
                    }`}>
                      Inspection: {startElig.inspection_status.replace(/_/g, ' ')}
                    </span>
                  )}
                </div>
                <div className="text-[var(--rm-text-muted)]">
                  Warehouse: <b>{detail.warehouse?.name || '—'}</b> · Truck: <b>{detail.vehicle?.registration_number || detail.vehicle?.vehicle_code || '—'}</b> · Load: {detail.total_weight_kg} / {detail.vehicle?.max_weight_kg || 0} kg
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {!startElig?.already_started && (
                  <button
                    type="button"
                    disabled={!startElig?.eligible || startingTrip}
                    onClick={() => setConfirmStartOpen(true)}
                    className={`py-2 px-4 text-xs inline-flex items-center gap-1.5 rounded-xl font-bold transition ${
                      startElig?.eligible
                        ? 'rm-btn-primary'
                        : 'bg-[var(--rm-surface-alt)] text-[var(--rm-text-muted)] border border-[var(--rm-border)] cursor-not-allowed opacity-75'
                    }`}
                  >
                    {startElig?.eligible ? <Play className="w-4 h-4" /> : <Lock className="w-3.5 h-3.5" />}
                    {startingTrip ? 'Starting...' : 'Start Trip'}
                  </button>
                )}
                <Link to={inspectionLink} className="rm-btn-secondary py-2 px-3 text-xs">
                  <ClipboardCheck className="w-3.5 h-3.5" /> Vehicle Inspection
                </Link>
                {tab !== 'navigation' && (
                  <button type="button" onClick={() => selectTrip(detail.id, 'navigation')} className="rm-btn-secondary py-2 px-3 text-xs">
                    <Navigation className="w-3.5 h-3.5" /> Open Navigation
                  </button>
                )}
                <CurrentLocationButton
                  compact
                  label="Use My Current Location"
                  onLocation={(loc) => {
                    setLiveLocation({ ...loc, label: 'Current location (one-shot)' })
                    setRecenterTrigger((n) => n + 1)
                    addToast(`Current position detected: ${loc.lat.toFixed(5)}, ${loc.lng.toFixed(5)}`, 'info')
                  }}
                />
                {['in_transit', 'returning_to_warehouse'].includes(detail.status) && (
                  <button type="button" onClick={toggleGps} className="rm-btn-secondary py-2 px-3 text-xs">
                    <Navigation className="w-3.5 h-3.5" /> {gpsActive ? 'Stop GPS' : 'Share Live GPS'}
                  </button>
                )}
              </div>
            </div>

            {/* EXPLAINED START TRIP PREREQUISITES (never an unexplained disabled button!) */}
            {!startElig?.already_started && startElig && (
              <div className={`p-3 rounded-xl border text-xs flex flex-wrap items-center justify-between gap-2 ${
                startElig.eligible
                  ? 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-400/40'
                  : 'bg-[var(--rm-surface-alt)] text-[var(--rm-text)] border-[var(--rm-border)]'
              }`}>
                <div className="space-y-1">
                  <div className="font-bold">
                    {startElig.eligible
                      ? 'All pre-trip requirements satisfied — click Start Trip to begin your journey and open navigation.'
                      : `Start Trip unavailable: ${startElig.primary_reason}`}
                  </div>
                  <div className="flex flex-wrap gap-1.5 text-[11px]">
                    {[
                      ['Driver', startElig.checks?.driver_ok],
                      ['Vehicle', startElig.checks?.vehicle_ok],
                      ['Orders', startElig.checks?.orders_ok],
                      ['Route', startElig.checks?.route_ok],
                      ['Dispatch', startElig.checks?.dispatch_ok],
                      ['Goods', startElig.checks?.goods_ok],
                      ['Inspection', startElig.checks?.inspection_ok],
                    ].map(([lbl, ok]) => (
                      <span
                        key={lbl}
                        className={`px-2 py-0.5 rounded-full font-semibold border ${
                          ok
                            ? 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-400/40'
                            : 'bg-[var(--rm-surface)] text-[var(--rm-text-muted)] border-[var(--rm-border)]'
                        }`}
                      >
                        {ok ? '✓' : '○'} {lbl}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            )}

            {/* DELIVERY PROGRESS BAR & COMPLETE DELIVERIES */}
            {delProg && detail.status === 'in_transit' && (
              <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)] border border-[var(--rm-border)] space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-bold text-[var(--rm-text)]">
                    Delivery Progress: {delProg.label} ({delProg.progress_pct}%)
                    {delProg.failed_count > 0 && <span className="ml-2 text-[var(--rm-danger-text)]">· {delProg.failed_count} failed</span>}
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={!compElig?.can_complete_deliveries || completingDeliveries}
                      onClick={() => setConfirmCompleteAllOpen(true)}
                      className={`py-1.5 px-3 text-xs inline-flex items-center gap-1.5 rounded-lg font-bold transition ${
                        compElig?.can_complete_deliveries
                          ? 'rm-btn-primary'
                          : 'bg-[var(--rm-surface)] text-[var(--rm-text-muted)] border border-[var(--rm-border)] cursor-not-allowed opacity-75'
                      }`}
                    >
                      {compElig?.can_complete_deliveries ? <CheckCircle2 className="w-3.5 h-3.5" /> : <Lock className="w-3.5 h-3.5" />}
                      {completingDeliveries ? 'Completing...' : 'Complete Deliveries'}
                    </button>
                    {compElig?.can_end_route_with_failures && (
                      <button type="button" onClick={endRoute} className="rm-btn-secondary py-1.5 px-3 text-xs">
                        <Flag className="w-3.5 h-3.5" /> End Delivery Route (with Returns)
                      </button>
                    )}
                  </div>
                </div>
                <div className="h-2 rounded-full bg-[var(--rm-surface)] overflow-hidden border border-[var(--rm-border)]">
                  <div className="h-full bg-[var(--rm-primary)] transition-all" style={{ width: `${delProg.progress_pct}%` }} />
                </div>
                {!compElig?.can_complete_deliveries && compElig?.reason && (
                  <div className="text-[11px] text-[var(--rm-text-muted)]">{compElig.reason}</div>
                )}
              </div>
            )}
          </div>

          {tab === 'vehicle' && detail.vehicle && (
            <div className="rm-card p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-extrabold flex items-center gap-2"><Truck className="w-5 h-5 text-[var(--rm-primary)]" /> Assigned Vehicle</h2>
                <StatusBadge status={detail.vehicle.status} />
              </div>
              <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Vehicle Code</div><div className="font-bold mt-0.5">{detail.vehicle.vehicle_code}</div></div>
                <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Registration</div><div className="font-bold mt-0.5">{detail.vehicle.registration_number}</div></div>
                <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Model / Type</div><div className="font-bold mt-0.5 capitalize">{detail.vehicle.vehicle_name} · {detail.vehicle.vehicle_type}</div></div>
                <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)]"><div className="text-[var(--rm-text-muted)]">Capacity</div><div className="font-bold mt-0.5">{detail.vehicle.max_weight_kg} kg</div></div>
              </div>
              <Link to={inspectionLink} className="rm-btn-primary inline-flex py-2 px-4 text-xs">
                <ClipboardCheck className="w-4 h-4" /> Submit Pre/Post-Trip Inspection
              </Link>
            </div>
          )}

          {liveLocation && (
            <div className="p-3 rounded-xl bg-[var(--rm-info-bg)] border border-[var(--rm-border)] text-xs text-[var(--rm-info-text)] flex flex-wrap items-center justify-between gap-2">
              <span>
                <b>{liveLocation.label}:</b> {Number(liveLocation.lat).toFixed(5)}, {Number(liveLocation.lng).toFixed(5)}
                {liveLocation.address ? ` — ${liveLocation.address}` : ''}
              </span>
              <div className="flex items-center gap-3">
                <button type="button" onClick={() => setRecenterTrigger((n) => n + 1)} className="underline font-semibold">Recenter</button>
                <button type="button" onClick={() => setLiveLocation(null)} className="underline font-semibold">Dismiss</button>
              </div>
            </div>
          )}
          {gpsError && <div className="p-3 rounded-xl bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] text-xs font-semibold">GPS status: {gpsError}</div>}

          {/* Pre-trip Verify Goods Checklist */}
          {!startElig?.already_started && !detail.goods_verified && checklist.length > 0 && (
            <div className="rm-card p-4 space-y-3">
              <h2 className="text-sm font-extrabold flex items-center gap-1.5"><ClipboardCheck className="w-4 h-4 text-[var(--rm-primary)]" /> Verify Goods Before Trip</h2>
              <div className="space-y-2">
                {checklist.map((it, idx) => (
                  <div key={it.order_id} className="p-3 rounded-xl bg-[var(--rm-surface-alt)] flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div>
                      <b>{it.order_id}</b> · {it.product_name} ({it.quantity}×, {it.weight_kg} kg)
                      <div className="text-[var(--rm-text-muted)]">{it.handling_instructions}</div>
                    </div>
                    <select
                      className="rm-input w-auto text-xs py-1"
                      value={it.status === 'pending' ? 'confirmed' : it.status}
                      onChange={(e) => {
                        const copy = [...checklist]
                        copy[idx] = { ...copy[idx], status: e.target.value }
                        setDetail({ ...detail, goods_checklist: copy })
                      }}
                    >
                      <option value="confirmed">Confirmed received</option>
                      <option value="missing">Missing goods</option>
                      <option value="damaged">Damaged goods</option>
                      <option value="incorrect_quantity">Incorrect quantity</option>
                    </select>
                  </div>
                ))}
              </div>
              <button onClick={() => updateChecklist(checklist.map((c) => ({ ...c, status: c.status === 'pending' ? 'confirmed' : c.status })))} className="rm-btn-primary py-2 px-4 text-xs">
                Submit Goods Checklist
              </button>
            </div>
          )}

          {/* RETURNING TO WAREHOUSE -> SUMMARY + RETURN NAVIGATION + SUBMIT VEHICLE */}
          {detail.status === 'returning_to_warehouse' && (
            <div className="rm-card p-5 space-y-4 border border-emerald-400/40">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-1">
                  <h2 className="text-base font-extrabold flex items-center gap-2 text-[var(--rm-success-text)]">
                    <CheckCircle2 className="w-5 h-5" /> Delivery Phase Completed — Return to Warehouse
                  </h2>
                  <p className="text-xs text-[var(--rm-text-muted)]">
                    Completed: <b>{delProg?.label || `${orders.length}/${orders.length}`}</b> · Vehicle remains assigned until post-trip inspection, handover, and final Admin approval.
                  </p>
                </div>
                {returnWarehouseMapsUrl && (
                  <a href={returnWarehouseMapsUrl} target="_blank" rel="noopener noreferrer" className="rm-btn-primary py-2 px-4 text-xs">
                    <Home className="w-4 h-4" /> Return to Warehouse
                  </a>
                )}
              </div>

              <form onSubmit={submitVehicle} className="space-y-3 pt-3 border-t border-[var(--rm-border)]">
                <h3 className="text-sm font-extrabold flex items-center gap-2"><ShieldCheck className="w-4 h-4 text-[var(--rm-primary)]" /> Submit Vehicle After Return</h3>
                <p className="text-xs text-[var(--rm-text-muted)]">
                  Upload your post-trip inspection photos under{' '}
                  <Link to={`/inspections?vehicle_id=${encodeURIComponent(detail.vehicle?.vehicle_code || '')}&trip_id=${encodeURIComponent(detail.id)}&stage=post_delivery`} className="underline font-semibold text-[var(--rm-primary)]">
                    Inspections
                  </Link>{' '}
                  first, then submit the vehicle for Warehouse Manager receipt and final Admin approval.
                </p>
                <div className="grid sm:grid-cols-2 gap-3">
                  <input type="number" step="0.1" className="rm-input" placeholder="Odometer reading (km)" value={returnOdo} onChange={(e) => setReturnOdo(e.target.value)} />
                  <input className="rm-input" placeholder="Remarks / returned cargo notes" value={returnRemarks} onChange={(e) => setReturnRemarks(e.target.value)} />
                </div>
                <button className="rm-btn-primary py-2.5 px-4 text-xs">Submit Vehicle</button>
              </form>
            </div>
          )}

          {/* ROUTE NAVIGATION PANEL */}
          {(tab === 'dashboard' || tab === 'navigation') && (
            <div className="space-y-4">
              {metrics && (
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
                  <div className="rm-card p-3">
                    <div className="text-[11px] text-[var(--rm-text-muted)]">Total Distance</div>
                    <div className="text-sm font-extrabold">{metrics.total_distance_km > 0 ? `${metrics.total_distance_km.toFixed(2)} km` : '—'}</div>
                  </div>
                  <div className="rm-card p-3">
                    <div className="text-[11px] text-[var(--rm-text-muted)]">Remaining Dist.</div>
                    <div className="text-sm font-extrabold">{metrics.total_distance_km > 0 ? `${metrics.remaining_distance_km.toFixed(2)} km` : '—'}</div>
                  </div>
                  <div className="rm-card p-3">
                    <div className="text-[11px] text-[var(--rm-text-muted)]">Est. Duration</div>
                    <div className="text-sm font-extrabold">{formatDuration(metrics.estimated_duration_min)}</div>
                  </div>
                  <div className="rm-card p-3">
                    <div className="text-[11px] text-[var(--rm-text-muted)]">Completed</div>
                    <div className="text-sm font-extrabold text-[var(--rm-success-text)]">{metrics.completed_count}</div>
                  </div>
                  <div className="rm-card p-3">
                    <div className="text-[11px] text-[var(--rm-text-muted)]">Remaining</div>
                    <div className="text-sm font-extrabold text-[var(--rm-primary)]">{metrics.remaining_count}</div>
                  </div>
                  <div className="rm-card p-3">
                    <div className="text-[11px] text-[var(--rm-text-muted)]">Failed</div>
                    <div className="text-sm font-extrabold text-[var(--rm-danger-text)]">{metrics.failed_count}</div>
                  </div>
                </div>
              )}

              {diag && diag.code !== 'ready' && (
                <div className={`p-3 rounded-xl border text-xs font-semibold flex flex-wrap items-center justify-between gap-2 ${
                  diag.code === 'missing_route_optimization' || diag.code === 'missing_order_coords' || diag.code === 'missing_warehouse_coords'
                    ? 'bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] border-amber-400/50'
                    : 'bg-[var(--rm-info-bg)] text-[var(--rm-info-text)] border-[var(--rm-border)]'
                }`}>
                  <span>{diag.message}</span>
                  <button type="button" onClick={() => loadDetail(detail.id, false)} className="underline">Refresh status</button>
                </div>
              )}

              <div className="rm-card p-3 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2 px-1">
                  <div className="text-xs font-bold text-[var(--rm-text)] flex flex-wrap items-center gap-2">
                    <RouteIcon className="w-4 h-4 text-[var(--rm-primary)]" />
                    {detail.route ? (
                      <>
                        Approved Optimized Route ({orderedStops.length} stops · return to {detail.warehouse?.name || 'warehouse'})
                        {detail.route.distance_source_label && (
                          <span className="font-normal text-[var(--rm-text-muted)]">· {detail.route.distance_source_label}</span>
                        )}
                      </>
                    ) : (
                      <span>No confirmed route yet — showing warehouse and order pins</span>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button type="button" onClick={() => setFitTrigger((n) => n + 1)} className="rm-btn-secondary py-1.5 px-2.5 text-[11px]">
                      <RotateCcw className="w-3 h-3" /> Complete Route
                    </button>
                    {liveLocation && (
                      <button type="button" onClick={() => setRecenterTrigger((n) => n + 1)} className="rm-btn-secondary py-1.5 px-2.5 text-[11px]">
                        <LocateFixed className="w-3 h-3" /> Recenter
                      </button>
                    )}
                    {detail.status === 'returning_to_warehouse' && returnWarehouseMapsUrl ? (
                      <a href={returnWarehouseMapsUrl} target="_blank" rel="noopener noreferrer" className="rm-btn-primary py-1.5 px-2.5 text-[11px]">
                        <Home className="w-3 h-3" /> Return to Warehouse
                      </a>
                    ) : nextStopMapsUrl ? (
                      <a href={nextStopMapsUrl} target="_blank" rel="noopener noreferrer" className="rm-btn-primary py-1.5 px-2.5 text-[11px]">
                        <ExternalLink className="w-3 h-3" /> Navigate to Next Delivery
                      </a>
                    ) : null}
                  </div>
                </div>

                <RouteMap
                  warehouses={detail.warehouse ? [detail.warehouse] : []}
                  orders={orders}
                  routes={detail.route ? [detail.route] : []}
                  liveLocation={liveLocation}
                  nextStopOrderId={nextStop?.order_id || null}
                  externalFitTrigger={fitTrigger}
                  recenterTrigger={recenterTrigger}
                  approximateNotice={Boolean(detail.route?.is_approximate_geometry)}
                  height={tab === 'navigation' ? '420px' : '320px'}
                />

                {detail.warehouse && (
                  <div className="px-1 flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--rm-text-muted)]">
                    <span className="inline-flex items-center gap-1">
                      <MapPin className="w-3.5 h-3.5 text-[var(--rm-primary)]" />
                      Start &amp; Return Warehouse: <b>{detail.warehouse.name}</b> ({Number(detail.warehouse.lat || 0).toFixed(4)}, {Number(detail.warehouse.lng || 0).toFixed(4)})
                    </span>
                    {nextStop && (
                      <span className="inline-flex items-center gap-1 text-[var(--rm-text)] font-semibold">
                        <ArrowRight className="w-3.5 h-3.5 text-[var(--rm-primary)]" />
                        Next Stop: #{nextStop.sequence} · {nextStop.order_id} ({nextStop.customer_name})
                      </span>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* NUMBERED DELIVERY SEQUENCE & DIRECT COMPLETION */}
          {(tab === 'dashboard' || tab === 'deliveries' || tab === 'navigation' || tab === 'history') && (
            <div className="space-y-3">
              {tab === 'navigation' && (
                <h2 className="text-sm font-extrabold text-[var(--rm-text)]">Approved Delivery Sequence</h2>
              )}
              {tab === 'history' && (
                <h2 className="text-sm font-extrabold text-[var(--rm-text)]">Delivery History</h2>
              )}
              {orderedStops
                .filter((s) => tab !== 'history' || ['delivered', 'failed'].includes(s.status))
                .map((s) => {
                const isNext = nextStop && s.order_id === nextStop.order_id && !['delivered', 'failed'].includes(s.status)
                const stopMapsUrl = Number.isFinite(Number(s.lat)) && Number.isFinite(Number(s.lng))
                  ? `https://www.google.com/maps/dir/?api=1&destination=${Number(s.lat)},${Number(s.lng)}&travelmode=driving`
                  : ''
                return (
                  <div
                    key={s.order_id}
                    className={`rm-card p-4 flex flex-wrap items-center justify-between gap-3 ${isNext ? 'border-[var(--rm-primary)] ring-1 ring-[var(--rm-primary)]/20' : ''}`}
                  >
                    <div className="flex items-start gap-3 min-w-0">
                      <div className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-extrabold shrink-0 ${
                        s.status === 'delivered' ? 'bg-emerald-600 text-white'
                        : s.status === 'failed' ? 'bg-red-600 text-white'
                        : isNext ? 'bg-[var(--rm-primary)] text-white'
                        : 'bg-[var(--rm-surface-alt)] text-[var(--rm-text)] border border-[var(--rm-border)]'
                      }`}>
                        {s.sequence}
                      </div>
                      <div className="text-xs space-y-1 min-w-0">
                        <div className="font-extrabold text-sm flex flex-wrap items-center gap-1.5">
                          {s.order_id} — {s.customer_name} <StatusBadge status={s.status} />
                          {isNext && <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-[var(--rm-primary)] text-white">NEXT</span>}
                        </div>
                        <div className="text-[var(--rm-text-muted)] flex items-start gap-1">
                          <MapPin className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                          <span>
                            {[s.house_number, s.delivery_address, s.landmark].filter(Boolean).join(', ')} · {s.weight_kg} kg{s.category ? ` (${s.category})` : ''}
                          </span>
                        </div>
                        {s.delivery_instructions && <div className="text-[11px] text-[var(--rm-text-muted)]">Note: {s.delivery_instructions}</div>}
                        <div className="flex flex-wrap gap-3 text-[11px] text-[var(--rm-text-muted)]">
                          {s.estimated_arrival_ist && (
                            <span className="inline-flex items-center gap-1"><Clock className="w-3 h-3" /> ETA: <b>{s.estimated_arrival_ist}</b></span>
                          )}
                          {s.leg_distance_km > 0 && <span>Leg: <b>{Number(s.leg_distance_km).toFixed(2)} km</b></span>}
                        </div>
                        {s.failure_reason && <div className="text-[var(--rm-danger-text)] font-semibold">Failed: {s.failure_reason}</div>}
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {stopMapsUrl && !['delivered', 'failed'].includes(s.status) && (
                        <a href={stopMapsUrl} target="_blank" rel="noopener noreferrer" className="rm-btn-secondary py-2 px-3 text-xs">
                          <ExternalLink className="w-3.5 h-3.5" /> Maps
                        </a>
                      )}
                      {detail.status === 'in_transit' && !['delivered', 'failed'].includes(s.status) && (
                        <>
                          <button type="button" onClick={() => setCompleteStopTarget(s)} className="rm-btn-primary py-2 px-3 text-xs"><CheckCircle2 className="w-3.5 h-3.5" /> Mark as Completed</button>
                          <button type="button" onClick={() => setFailOrder(s.order_id)} className="rm-btn-secondary py-2 px-3 text-xs text-[var(--rm-danger-text)]"><XCircle className="w-3.5 h-3.5" /> Mark Failed</button>
                        </>
                      )}
                      {s.status === 'delivered' && (
                        <span className="inline-flex items-center gap-1 text-xs font-bold text-[var(--rm-success-text)]">
                          <CheckCircle2 className="w-4 h-4" />
                          {s.confirmation_method === 'driver_confirmed' ? 'Delivered (Driver Confirmed)' : 'Delivered'}
                        </span>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          )}

          {/* Rest Requests & Breakdown */}
          {(tab === 'rest' || tab === 'dashboard') && (
            <div className="rm-card p-4 space-y-3">
              <h3 className="text-sm font-extrabold flex items-center gap-1.5"><Coffee className="w-4 h-4" /> Rest Requests</h3>
              <div className="flex flex-wrap gap-2">
                <input type="number" min="5" max="240" className="rm-input w-28 text-xs" value={restMin} onChange={(e) => setRestMin(e.target.value)} />
                <input className="rm-input flex-1 min-w-[160px] text-xs" placeholder="Reason (optional)" value={restReason} onChange={(e) => setRestReason(e.target.value)} />
                <button onClick={() => submitRest(false)} className="rm-btn-secondary py-2 px-3 text-xs">Request Rest</button>
                <button onClick={() => submitRest(true)} className="rm-btn-secondary py-2 px-3 text-xs text-[var(--rm-warning-text)]">Safety Stop Now</button>
              </div>
              {rests.slice(0, 3).map((r) => (
                <div key={r.id} className="text-xs flex justify-between items-center py-1 border-t border-[var(--rm-border)]">
                  <span>{r.duration_minutes} min · {r.reason}</span>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={r.status} />
                    {r.status === 'approved' && <button onClick={() => api.post(`/rest-requests/${r.id}/complete`).then(() => { addToast('Rest ended.', 'success'); loadTrips(true); loadDetail(detail.id, true) })} className="underline text-[var(--rm-primary)] font-semibold">End Rest</button>}
                  </div>
                </div>
              ))}
            </div>
          )}

          {(tab === 'breakdown' || tab === 'dashboard') && (
            <div className="rm-card p-4 space-y-3">
              <h3 className="text-sm font-extrabold flex items-center gap-1.5 text-[var(--rm-danger-text)]"><AlertTriangle className="w-4 h-4" /> Report Vehicle Breakdown</h3>
              <div className="flex flex-wrap gap-2">
                <input className="rm-input flex-1 min-w-[200px] text-xs" placeholder="Describe the breakdown issue..." value={bdNotes} onChange={(e) => setBdNotes(e.target.value)} />
                <button onClick={reportBreakdown} className="rm-btn-secondary py-2 px-3 text-xs text-[var(--rm-danger-text)]">Report Breakdown</button>
              </div>
            </div>
          )}
        </>
      )}

      {/* START TRIP CONFIRMATION MODAL (no OTP) */}
      {confirmStartOpen && detail && (
        <div className="fixed inset-0 z-[1000] bg-black/50 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-labelledby="confirm-start-title">
          <div className="rm-card p-6 max-w-sm w-full space-y-4">
            <h3 id="confirm-start-title" className="text-lg font-extrabold">Start Trip</h3>
            <p className="text-sm text-[var(--rm-text-muted)]">Are you sure you want to start this trip?</p>
            <div className="p-3 rounded-xl bg-[var(--rm-surface-alt)] border border-[var(--rm-border)] text-xs space-y-1">
              <div>Trip: <b>{detail.trip_code}</b></div>
              <div>Vehicle: <b>{detail.vehicle?.registration_number || detail.vehicle?.vehicle_code || '—'}</b></div>
              <div>Warehouse: <b>{detail.warehouse?.name || '—'}</b></div>
            </div>
            <div className="flex gap-2">
              <button type="button" disabled={startingTrip} onClick={startTripDirect} className="rm-btn-primary flex-1 py-2.5">
                {startingTrip ? 'Starting...' : 'Confirm Start'}
              </button>
              <button type="button" disabled={startingTrip} onClick={() => setConfirmStartOpen(false)} className="rm-btn-secondary py-2.5 px-4">
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MARK ORDER AS COMPLETED CONFIRMATION MODAL (no OTP) */}
      {completeStopTarget && (
        <div className="fixed inset-0 z-[1000] bg-black/50 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-labelledby="confirm-order-title">
          <div className="rm-card p-6 max-w-md w-full space-y-4">
            <h3 id="confirm-order-title" className="text-lg font-extrabold">Mark Order as Completed</h3>
            <p className="text-sm text-[var(--rm-text-muted)]">Are you sure this order has been delivered successfully?</p>
            <div className="p-3.5 rounded-xl bg-[var(--rm-surface-alt)] border border-[var(--rm-border)] text-xs space-y-1.5">
              <div><span className="text-[var(--rm-text-muted)]">Order ID:</span> <b>{completeStopTarget.order_id}</b></div>
              <div><span className="text-[var(--rm-text-muted)]">Customer:</span> <b>{completeStopTarget.customer_name || '—'}</b></div>
              <div><span className="text-[var(--rm-text-muted)]">Delivery address:</span> <b>{[completeStopTarget.house_number, completeStopTarget.delivery_address, completeStopTarget.landmark].filter(Boolean).join(', ') || '—'}</b></div>
              <div><span className="text-[var(--rm-text-muted)]">Goods:</span> <b>{completeStopTarget.product_name || completeStopTarget.category || '—'}</b></div>
              <div><span className="text-[var(--rm-text-muted)]">Quantity:</span> <b>{completeStopTarget.quantity ?? 1} ({completeStopTarget.weight_kg ?? 0} kg)</b></div>
            </div>
            <div className="flex gap-2">
              <button type="button" disabled={completingOrder} onClick={confirmCompleteOrder} className="rm-btn-primary flex-1 py-2.5">
                {completingOrder ? 'Saving...' : 'Confirm'}
              </button>
              <button type="button" disabled={completingOrder} onClick={() => setCompleteStopTarget(null)} className="rm-btn-secondary py-2.5 px-4">
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {/* COMPLETE DELIVERIES CONFIRMATION MODAL (no OTP) */}
      {confirmCompleteAllOpen && detail && (
        <div className="fixed inset-0 z-[1000] bg-black/50 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-labelledby="confirm-complete-all-title">
          <div className="rm-card p-6 max-w-sm w-full space-y-4">
            <h3 id="confirm-complete-all-title" className="text-lg font-extrabold">Complete Deliveries</h3>
            <p className="text-sm text-[var(--rm-text-muted)]">
              All eligible deliveries have been completed. Do you want to finish the delivery journey?
            </p>
            <div className="flex gap-2">
              <button type="button" disabled={completingDeliveries} onClick={completeDeliveriesDirect} className="rm-btn-primary flex-1 py-2.5">
                {completingDeliveries ? 'Completing...' : 'Confirm Completion'}
              </button>
              <button type="button" disabled={completingDeliveries} onClick={() => setConfirmCompleteAllOpen(false)} className="rm-btn-secondary py-2.5 px-4">
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Fail Reason Modal */}
      {failOrder && (
        <div className="fixed inset-0 z-[1000] bg-black/50 flex items-center justify-center p-4">
          <form onSubmit={submitFail} className="rm-card p-6 max-w-sm w-full space-y-4">
            <h3 className="text-lg font-extrabold">Mark Delivery Failed</h3>
            <p className="text-xs text-[var(--rm-text-muted)]">Order: <b>{failOrder}</b></p>
            <select className="rm-input" value={failReason} onChange={(e) => setFailReason(e.target.value)}>
              {FAILURE_REASONS.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
            <textarea rows={2} className="rm-input" placeholder="Additional notes (optional)" value={failNotes} onChange={(e) => setFailNotes(e.target.value)} />
            <div className="flex gap-2">
              <button type="submit" className="rm-btn-primary flex-1 py-2.5">Confirm Failed</button>
              <button type="button" onClick={() => setFailOrder(null)} className="rm-btn-secondary py-2.5 px-4">Cancel</button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
