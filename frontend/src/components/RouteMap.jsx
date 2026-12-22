import React, { useEffect, useRef, useState } from 'react'
import { MapContainer, TileLayer, Marker, Popup, Polyline, Circle, useMap, useMapEvents } from 'react-leaflet'
import L from 'leaflet'
import { Maximize2, Minimize2, Crosshair, WifiOff } from 'lucide-react'

const VIZAG_CENTER = [17.742, 83.285]

function createWarehouseIcon(label = 'W', color = '#0F766E') {
  return L.divIcon({
    className: 'custom-div-icon',
    html: `<div style="display:inline-flex;align-items:center;gap:5px;width:max-content;overflow:visible;transform:translate(-16px,-16px);">
      <div style="width:32px;height:32px;flex-shrink:0;border-radius:10px;background:${color};border:2.5px solid #fff;box-shadow:0 3px 10px rgba(15,23,42,.28);display:flex;align-items:center;justify-content:center;color:#fff;font-weight:800;font-size:11px;">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="white" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"><path d="M22 8.35V20a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8.35A2 2 0 0 1 3.26 6.5l8-3.2a2 2 0 0 1 1.48 0l8 3.2A2 2 0 0 1 22 8.35Z"/><path d="M6 18h12"/><path d="M6 14h12"/></svg>
      </div>
      <span style="flex-shrink:0;background:#fff;color:#0F172A;padding:2px 8px;border-radius:999px;font-size:10px;font-weight:700;white-space:nowrap;box-shadow:0 2px 5px rgba(15,23,42,.15);border:1px solid #E2E8F0;">${label}</span>
    </div>`,
    iconSize: [32, 32],
    iconAnchor: [16, 16],
  })
}

function createOrderPin(number = null, color = '#0F766E', delivered = false, failed = false, isNext = false) {
  const borderCol = delivered ? '#16A34A' : failed ? '#DC2626' : isNext ? '#0F766E' : color
  const bgCol = delivered ? '#16A34A' : failed ? '#DC2626' : isNext ? '#0F766E' : '#fff'
  const textCol = delivered || failed || isNext ? '#fff' : '#0F172A'
  if (number !== null) {
    const size = isNext ? 30 : 24
    const ring = isNext ? 'box-shadow:0 0 0 5px rgba(15,118,110,.26),0 3px 10px rgba(15,23,42,.3);' : 'box-shadow:0 2px 6px rgba(15,23,42,.22);'
    return L.divIcon({
      className: 'custom-div-icon',
      html: `<div style="width:${size}px;height:${size}px;border-radius:999px;background:${bgCol};color:${textCol};border:2.5px solid ${isNext ? '#fff' : borderCol};font-weight:800;font-size:${isNext ? 12 : 11}px;display:flex;align-items:center;justify-content:center;${ring}">${number}</div>`,
      iconSize: [size, size],
      iconAnchor: [size / 2, size / 2],
    })
  }
  return L.divIcon({
    className: 'custom-div-icon',
    html: `<div style="width:12px;height:12px;border-radius:999px;background:${borderCol};border:2px solid #fff;box-shadow:0 1px 4px rgba(15,23,42,.3);"></div>`,
    iconSize: [12, 12],
    iconAnchor: [6, 6],
  })
}

function createDriverLocationIcon() {
  return L.divIcon({
    className: 'custom-div-icon',
    html: `<div style="width:20px;height:20px;border-radius:999px;background:#2563EB;border:3px solid #fff;box-shadow:0 0 0 6px rgba(37,99,235,.25),0 2px 8px rgba(15,23,42,.35);"></div>`,
    iconSize: [20, 20],
    iconAnchor: [10, 10],
  })
}

function createTruckMarker(code = 'T1', color = '#0F766E') {
  return L.divIcon({
    className: 'custom-div-icon',
    html: `<div style="display:flex;align-items:center;gap:4px;background:${color};color:#fff;padding:3px 7px;border-radius:8px;border:2px solid #fff;box-shadow:0 4px 12px rgba(15,23,42,.35);font-size:11px;font-weight:800;white-space:nowrap;">
      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="white" stroke-width="2.4"><rect x="1" y="3" width="15" height="13" rx="1"/><polygon points="16 8 20 8 23 11 23 16 16 16 16 8"/><circle cx="5.5" cy="18.5" r="2.5"/><circle cx="18.5" cy="18.5" r="2.5"/></svg>
      ${code}
    </div>`,
    iconSize: [52, 26],
    iconAnchor: [26, 13],
  })
}

function InvalidateSizeHelper({ wrapperRef, deps }) {
  const map = useMap()
  useEffect(() => {
    const refresh = () => {
      try {
        map.invalidateSize({ animate: false })
      } catch {
        // ignore unmounted map
      }
    }
    refresh()
    const t1 = setTimeout(refresh, 120)
    const t2 = setTimeout(refresh, 380)
    let ro = null
    if (wrapperRef?.current && typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(() => refresh())
      ro.observe(wrapperRef.current)
    }
    return () => {
      clearTimeout(t1)
      clearTimeout(t2)
      if (ro) ro.disconnect()
    }
  }, deps)
  return null
}

function FitBoundsHelper({ points, trigger }) {
  const map = useMap()
  useEffect(() => {
    if (!points || points.length === 0) return
    try {
      const bounds = L.latLngBounds(points)
      if (bounds.isValid()) {
        map.invalidateSize({ animate: false })
        map.fitBounds(bounds, { padding: [36, 36], maxZoom: 14 })
      }
    } catch {
      // ignore invalid bounds
    }
  }, [trigger])
  return null
}

function RecenterHelper({ location, trigger }) {
  const map = useMap()
  useEffect(() => {
    if (!trigger || !location || !Number.isFinite(Number(location.lat)) || !Number.isFinite(Number(location.lng))) return
    try {
      map.invalidateSize({ animate: false })
      map.setView([Number(location.lat), Number(location.lng)], Math.max(map.getZoom(), 14), { animate: true })
    } catch {
      // ignore
    }
  }, [trigger])
  return null
}

function ClickPicker({ onPick }) {
  useMapEvents({
    click(e) {
      if (onPick) onPick({ lat: Number(e.latlng.lat.toFixed(5)), lng: Number(e.latlng.lng.toFixed(5)) })
    },
  })
  return null
}

export function RouteMap({
  warehouses = [],
  orders = [],
  routes = [],
  dashedRoutes = [],
  simulatedTrucks = [],
  selectedVehicleCode = null,
  onSelectVehicle = null,
  onMapClick = null,
  liveLocation = null,
  nextStopOrderId = null,
  externalFitTrigger = 0,
  recenterTrigger = 0,
  height = '440px',
  className = '',
  approximateNotice = false,
}) {
  const wrapperRef = useRef(null)
  const [fullscreen, setFullscreen] = useState(false)
  const [fitTrigger, setFitTrigger] = useState(0)
  const [tilesOffline, setTilesOffline] = useState(false)

  const allPoints = []
  warehouses.forEach((w) => {
    if (Number.isFinite(Number(w?.lat)) && Number.isFinite(Number(w?.lng)) && Number(w.lat) !== 0 && Number(w.lng) !== 0) {
      allPoints.push([Number(w.lat), Number(w.lng)])
    }
  })
  orders.forEach((o) => {
    if (Number.isFinite(Number(o?.lat)) && Number.isFinite(Number(o?.lng)) && Number(o.lat) !== 0 && Number(o.lng) !== 0) {
      allPoints.push([Number(o.lat), Number(o.lng)])
    }
  })
  routes.forEach((r) => {
    if (r?.geometry?.length) {
      r.geometry.forEach((pt) => {
        if (Array.isArray(pt) && pt.length >= 2 && Number.isFinite(Number(pt[0])) && Number.isFinite(Number(pt[1]))) {
          allPoints.push([Number(pt[0]), Number(pt[1])])
        }
      })
    } else if (r?.stops?.length) {
      r.stops.forEach((s) => {
        if (Number.isFinite(Number(s?.lat)) && Number.isFinite(Number(s?.lng))) {
          allPoints.push([Number(s.lat), Number(s.lng)])
        }
      })
    }
  })

  const routeGeomSig = routes.map((r) => `${r?.id || r?.vehicle_code || ''}:${r?.geometry?.length || 0}:${r?.stops?.length || 0}`).join('|')
  useEffect(() => {
    if (allPoints.length > 0) {
      setFitTrigger((t) => t + 1)
    }
  }, [warehouses.length, routes.length, orders.length, routeGeomSig])

  useEffect(() => {
    if (externalFitTrigger > 0) {
      setFitTrigger((t) => t + 1)
    }
  }, [externalFitTrigger])

  const containerCls = fullscreen
    ? 'fixed inset-3 z-[950] rounded-2xl overflow-hidden shadow-2xl border border-slate-300 bg-white'
    : `relative w-full min-w-0 rounded-2xl overflow-hidden border border-[#E2E8F0] dark:border-slate-800 ${className}`

  const hasLiveLoc = Boolean(liveLocation && Number.isFinite(Number(liveLocation.lat)) && Number.isFinite(Number(liveLocation.lng)))

  return (
    <div ref={wrapperRef} className={containerCls} style={{ height: fullscreen ? 'calc(100vh - 1.5rem)' : height }}>
      <div className="absolute top-3 right-3 z-[500] flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => setFitTrigger((t) => t + 1)}
          title="Fit map to routes"
          aria-label="Fit map to routes"
          className="bg-white/95 hover:bg-white text-slate-700 p-2 rounded-xl shadow border border-slate-200 transition"
        >
          <Crosshair className="w-4 h-4" />
        </button>
        <button
          type="button"
          onClick={() => setFullscreen((f) => !f)}
          title={fullscreen ? 'Exit fullscreen' : 'Fullscreen map'}
          aria-label={fullscreen ? 'Exit fullscreen' : 'Fullscreen map'}
          className="bg-white/95 hover:bg-white text-slate-700 p-2 rounded-xl shadow border border-slate-200 transition"
        >
          {fullscreen ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
        </button>
      </div>

      {/* Notices (kept visually distinct from each other!) */}
      <div className="absolute bottom-3 left-3 z-[500] flex flex-col gap-1.5 max-w-[85%]">
        {tilesOffline && (
          <div className="inline-flex items-center gap-1.5 bg-slate-900/90 text-white px-3 py-1 rounded-full text-[11px] font-semibold shadow-sm">
            <WifiOff className="w-3.5 h-3.5 shrink-0" />
            Map tiles unavailable — routes & stops remain usable
          </div>
        )}
        {approximateNotice && (
          <div className="bg-amber-50/95 text-amber-900 border border-amber-300 px-3 py-1 rounded-full text-[11px] font-semibold shadow-sm">
            Estimated straight-line fallback distances (not live road routing)
          </div>
        )}
      </div>

      <MapContainer center={VIZAG_CENTER} zoom={11} style={{ width: '100%', height: '100%' }} scrollWheelZoom>
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          eventHandlers={{
            tileerror: () => setTilesOffline(true),
            tileload: () => setTilesOffline(false),
          }}
        />

        <InvalidateSizeHelper wrapperRef={wrapperRef} deps={[fullscreen, height, routeGeomSig]} />
        <FitBoundsHelper points={allPoints} trigger={fitTrigger} />
        <RecenterHelper location={liveLocation} trigger={recenterTrigger} />
        {onMapClick && <ClickPicker onPick={onMapClick} />}

        {dashedRoutes.map((r, i) => {
          const pts = r.geometry?.length
            ? r.geometry
            : r.stops?.length
            ? [[r.warehouse_lat, r.warehouse_lng], ...r.stops.map((s) => [s.lat, s.lng]), [r.warehouse_lat, r.warehouse_lng]]
            : []
          if (pts.length < 2) return null
          return (
            <Polyline
              key={`dash-${r.vehicle_code}-${i}`}
              positions={pts}
              pathOptions={{ color: '#64748B', weight: 3, dashArray: '7 7', opacity: 0.7 }}
            />
          )
        })}

        {routes.map((r, i) => {
          const pts = r.geometry?.length
            ? r.geometry
            : r.stops?.length && r.warehouse_lat && r.warehouse_lng
            ? [[Number(r.warehouse_lat), Number(r.warehouse_lng)], ...r.stops.map((s) => [Number(s.lat), Number(s.lng)]), [Number(r.warehouse_lat), Number(r.warehouse_lng)]]
            : []
          if (pts.length < 2) return null
          const isSelected = selectedVehicleCode === r.vehicle_code
          const dimmed = selectedVehicleCode && !isSelected
          return (
            <Polyline
              key={`route-${r.vehicle_code}-${i}`}
              positions={pts}
              pathOptions={{
                color: r.color || '#0F766E',
                weight: isSelected ? 6 : 5,
                opacity: dimmed ? 0.22 : 0.92,
                dashArray: r.is_approximate_geometry ? '6 6' : undefined,
              }}
              eventHandlers={onSelectVehicle ? { click: () => onSelectVehicle(r.vehicle_code) } : undefined}
            />
          )
        })}

        {routes.length === 0 &&
          orders
            .filter((o) => Number.isFinite(Number(o?.lat)) && Number.isFinite(Number(o?.lng)) && Number(o.lat) !== 0 && Number(o.lng) !== 0)
            .map((o) => (
              <Marker
                key={o.order_id || o.id}
                position={[Number(o.lat), Number(o.lng)]}
                icon={createOrderPin(null, o.status === 'delivered' ? '#16A34A' : '#0F766E', o.status === 'delivered', o.status === 'failed')}
              >
                <Popup>
                  <div className="text-xs space-y-1">
                    <div className="font-bold text-[var(--rm-text)]">{o.order_id} — {o.locality || o.delivery_address}</div>
                    <div>{o.customer_name}</div>
                    <div className="font-semibold">{o.weight_kg} kg · {o.category}</div>
                    <div className="capitalize text-[var(--rm-text-muted)]">Status: {o.status}</div>
                  </div>
                </Popup>
              </Marker>
            ))}

        {routes.map((r) => {
          const dimmed = selectedVehicleCode && selectedVehicleCode !== r.vehicle_code
          if (dimmed) return null
          return (r.stops || [])
            .filter((s) => Number.isFinite(Number(s?.lat)) && Number.isFinite(Number(s?.lng)))
            .map((s) => {
              const isNext = Boolean(nextStopOrderId && s.order_id === nextStopOrderId && s.status !== 'delivered' && s.status !== 'failed')
              return (
                <Marker
                  key={`${r.vehicle_code}-${s.order_id}`}
                  position={[Number(s.lat), Number(s.lng)]}
                  icon={createOrderPin(s.sequence, r.color || '#0F766E', s.status === 'delivered', s.status === 'failed', isNext)}
                >
                  <Popup>
                    <div className="text-xs space-y-1">
                      <div className="font-bold text-[var(--rm-text)]">
                        Stop #{s.sequence} · {s.order_id} {isNext ? '(NEXT)' : ''}
                      </div>
                      <div className="font-semibold" style={{ color: r.color || '#0F766E' }}>
                        {r.vehicle_code} ({r.driver_name || 'Driver'})
                      </div>
                      <div>{s.locality || s.delivery_address}</div>
                      {s.estimated_arrival_ist && <div className="text-[11px] font-semibold">ETA: {s.estimated_arrival_ist}</div>}
                      <div>{s.customer_name} · <b>{s.weight_kg} kg</b></div>
                      <div className="text-[var(--rm-text-muted)] capitalize">Status: {s.status}</div>
                    </div>
                  </Popup>
                </Marker>
              )
            })
        })}

        {warehouses
          .filter((w) => Number.isFinite(Number(w?.lat)) && Number.isFinite(Number(w?.lng)))
          .map((w) => (
            <Marker
              key={w.id || w.warehouse_code}
              position={[Number(w.lat), Number(w.lng)]}
              icon={createWarehouseIcon(w.locality || w.name, w.status === 'inactive' ? '#94A3B8' : w.color || '#0F766E')}
            >
              <Popup>
                <div className="text-xs space-y-1">
                  <div className="font-bold text-slate-900">{w.warehouse_code} — {w.name}</div>
                  <div>{w.address}</div>
                  <div>Capacity: <b>{Number(w.storage_capacity_kg || 0).toLocaleString()} kg</b></div>
                  <div>Vehicles: {w.vehicle_count ?? '-'} · Status: {w.status}</div>
                </div>
              </Popup>
            </Marker>
          ))}

        {hasLiveLoc && (
          <>
            {Number(liveLocation.accuracy_m) > 0 && (
              <Circle
                center={[Number(liveLocation.lat), Number(liveLocation.lng)]}
                radius={Math.min(Number(liveLocation.accuracy_m), 500)}
                pathOptions={{ color: '#2563EB', fillColor: '#2563EB', fillOpacity: 0.12, weight: 1 }}
              />
            )}
            <Marker position={[Number(liveLocation.lat), Number(liveLocation.lng)]} icon={createDriverLocationIcon()}>
              <Popup>
                <div className="text-xs space-y-0.5">
                  <div className="font-bold text-slate-900">{liveLocation.label || 'Current driver location'}</div>
                  <div>{Number(liveLocation.lat).toFixed(5)}, {Number(liveLocation.lng).toFixed(5)}</div>
                  {liveLocation.accuracy_m ? <div>Accuracy: ±{Math.round(liveLocation.accuracy_m)} m</div> : null}
                </div>
              </Popup>
            </Marker>
          </>
        )}

        {simulatedTrucks.map((t) => (
          <Marker key={`sim-${t.vehicle_code}`} position={t.position} icon={createTruckMarker(t.vehicle_code, t.color)}>
            <Popup>
              <div className="text-xs">
                <div className="font-bold">{t.vehicle_code} (SIMULATION)</div>
                <div>Progress: {Math.round((t.progress || 0) * 100)}% {t.isBroken ? '· STOPPED (Breakdown)' : ''}</div>
              </div>
            </Popup>
          </Marker>
        ))}
      </MapContainer>
    </div>
  )
}
