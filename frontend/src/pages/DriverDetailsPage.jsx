import React, { useEffect, useState } from 'react'
import { useParams, Link } from 'react-router-dom'
import { ArrowLeft, User, ShieldCheck } from 'lucide-react'
import api from '../services/api'
import { StatusBadge } from '../components/UIComponents'

export default function DriverDetailsPage() {
  const { driverId } = useParams()
  const [driver, setDriver] = useState(null)
  const [trips, setTrips] = useState([])
  const [rests, setRests] = useState([])
  const [inspections, setInspections] = useState([])

  useEffect(() => {
    api.get('/drivers').then((r) => setDriver((r.data.drivers || []).find((d) => d.id === driverId) || null)).catch(() => {})
    api.get(`/trips?driver_id=${driverId}`).then((r) => setTrips(r.data.trips || [])).catch(() => {})
    api.get('/rest-requests').then((r) => setRests((r.data.rest_requests || []).filter((x) => String(x.driver_id) === driverId))).catch(() => {})
    api.get('/inspections').then((r) => setInspections((r.data.inspections || []).filter((x) => String(x.driver_id) === driverId))).catch(() => {})
  }, [driverId])

  if (!driver) return <div className="rm-card p-6 text-sm text-[var(--rm-text-muted)]">Loading driver profile...</div>

  return (
    <div className="space-y-5 min-w-0">
      <div>
        <Link to="/drivers" className="inline-flex items-center gap-1 text-xs font-semibold text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] mb-1">
          <ArrowLeft className="w-3.5 h-3.5" /> Back to Drivers
        </Link>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl sm:text-3xl font-extrabold flex items-center gap-2"><User className="w-7 h-7 text-[var(--rm-primary)]" /> {driver.name}</h1>
            <p className="text-sm text-[var(--rm-text-muted)]">{driver.driver_code} · {driver.email} · {driver.phone}</p>
          </div>
          <div className="flex gap-2">
            <StatusBadge status={driver.verification_status} />
            <StatusBadge status={driver.availability} />
          </div>
        </div>
      </div>

      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
        <div className="rm-card p-4"><div className="text-[var(--rm-text-muted)]">Warehouse / Truck</div><div className="font-extrabold text-sm mt-1">{driver.warehouse_name || '—'} · {driver.vehicle_code || 'Unassigned'}</div></div>
        <div className="rm-card p-4"><div className="text-[var(--rm-text-muted)]">Driving Licence</div><div className="font-extrabold text-sm mt-1">{driver.licence_number || '—'}</div><div className="text-[var(--rm-text-muted)]">Exp: {driver.licence_expiry_date || '—'}</div></div>
        <div className="rm-card p-4"><div className="text-[var(--rm-text-muted)]">Completed / Failed</div><div className="font-extrabold text-sm mt-1">{driver.completed_deliveries || 0} / {driver.failed_deliveries || 0}</div></div>
        <div className="rm-card p-4"><div className="text-[var(--rm-text-muted)]">Experience</div><div className="font-extrabold text-sm mt-1">{driver.experience_years || 0} year(s)</div><div className="text-[var(--rm-text-muted)] flex items-center gap-1 mt-0.5"><ShieldCheck className="w-3 h-3" /> Manual review only</div></div>
      </div>

      <div className="rm-card p-5 space-y-3">
        <h2 className="text-base font-extrabold">Trip History ({trips.length})</h2>
        {trips.length === 0 ? <p className="text-xs text-[var(--rm-text-muted)]">No trips assigned yet.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-[var(--rm-surface-alt)] uppercase text-[var(--rm-text-muted)]"><tr><th className="px-3 py-2 text-left">Trip</th><th className="px-3 py-2 text-left">Date</th><th className="px-3 py-2 text-left">Orders</th><th className="px-3 py-2 text-left">Status</th></tr></thead>
              <tbody className="divide-y divide-[var(--rm-border)]">
                {trips.map((t) => <tr key={t.id}><td className="px-3 py-2 font-bold">{t.trip_code}</td><td className="px-3 py-2">{t.scheduled_date}</td><td className="px-3 py-2">{t.order_ids?.length || 0}</td><td className="px-3 py-2"><StatusBadge status={t.status} /></td></tr>)}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="grid md:grid-cols-2 gap-5">
        <div className="rm-card p-5 space-y-2 text-xs">
          <h3 className="text-sm font-extrabold">Rest History ({rests.length})</h3>
          {rests.length === 0 ? <p className="text-[var(--rm-text-muted)]">No rest requests recorded.</p> : rests.map((x) => (
            <div key={x.id} className="flex justify-between py-1.5 border-b border-[var(--rm-border)]/50"><span>{x.duration_minutes} min · {x.reason}</span><StatusBadge status={x.status} /></div>
          ))}
        </div>
        <div className="rm-card p-5 space-y-2 text-xs">
          <h3 className="text-sm font-extrabold">Inspection History ({inspections.length})</h3>
          {inspections.length === 0 ? <p className="text-[var(--rm-text-muted)]">No inspections submitted.</p> : inspections.map((x) => (
            <div key={x.id} className="flex justify-between py-1.5 border-b border-[var(--rm-border)]/50"><span>{x.vehicle_code} · {x.stage}</span><StatusBadge status={x.verification_status} /></div>
          ))}
        </div>
      </div>
    </div>
  )
}
