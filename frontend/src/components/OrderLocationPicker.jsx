import React, { useEffect, useMemo, useRef, useState } from 'react'
import { MapContainer, TileLayer, Marker, useMap, useMapEvents } from 'react-leaflet'
import L from 'leaflet'
import {
  Search, MapPin, Maximize2, Minimize2, CheckCircle2, Trash2, Loader2, WifiOff, AlertCircle, RefreshCw,
} from 'lucide-react'
import { CurrentLocationButton } from './CurrentLocationButton'
import { reverseGeocode, searchAddresses } from '../utils/geolocation'

const DEFAULT_CENTER = [17.742, 83.285]

function createDeliveryPinIcon() {
  return L.divIcon({
    className: 'custom-div-icon',
    html: `<div style="width:28px;height:28px;border-radius:999px 999px 999px 0;transform:rotate(-45deg);background:#203B32;border:3px solid #fff;box-shadow:0 4px 12px rgba(15,23,42,.35);display:flex;align-items:center;justify-content:center;">
      <div style="width:8px;height:8px;border-radius:999px;background:#fff;transform:rotate(45deg);"></div>
    </div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 28],
  })
}

function MapController({ center, zoomTrigger, invalidateTrigger }) {
  const map = useMap()
  useEffect(() => {
    const t = setTimeout(() => {
      try {
        map.invalidateSize()
      } catch {
        // ignore
      }
    }, 120)
    return () => clearTimeout(t)
  }, [map, invalidateTrigger])

  useEffect(() => {
    if (center && Number.isFinite(center[0]) && Number.isFinite(center[1])) {
      map.setView(center, Math.max(map.getZoom(), 15), { animate: true })
    }
  }, [map, zoomTrigger])
  return null
}

function ClickHandler({ onPick }) {
  useMapEvents({
    click(e) {
      onPick(Number(e.latlng.lat.toFixed(6)), Number(e.latlng.lng.toFixed(6)))
    },
  })
  return null
}

/**
 * Interactive delivery location picker using Leaflet + OpenStreetMap + multi-provider geocoding proxy.
 * Preserves existing confirmed location on edit, preserves separate house/landmark/notes fields,
 * avoids duplicate error messages, and clears stale errors on successful lookup.
 */
export function OrderLocationPicker({
  lat,
  lng,
  address,
  locality,
  confirmed = false,
  hasExistingSavedLocation = false,
  onChange,
  onConfirm,
  onClear,
}) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState([])
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [reversing, setReversing] = useState(false)
  const [reverseNote, setReverseNote] = useState('')
  const [attribution, setAttribution] = useState(null)
  const [fullscreen, setFullscreen] = useState(false)
  const [tilesOffline, setTilesOffline] = useState(false)
  const [zoomTrigger, setZoomTrigger] = useState(0)

  const searchAbortRef = useRef(null)
  const reverseAbortRef = useRef(null)
  // Track last coordinates resolved internally or loaded initially so edit open never overwrites saved address
  const lastHandledCoordKeyRef = useRef(null)
  const mountedRef = useRef(false)
  const markerIcon = useMemo(() => createDeliveryPinIcon(), [])

  const hasValidCoords = lat !== '' && lng !== '' && lat !== null && lng !== null
    && Number.isFinite(Number(lat)) && Number.isFinite(Number(lng))
    && Number(lat) >= -90 && Number(lat) <= 90 && Number(lng) >= -180 && Number(lng) <= 180

  const coordKey = hasValidCoords ? `${Number(lat).toFixed(6)},${Number(lng).toFixed(6)}` : ''
  const mapCenter = hasValidCoords ? [Number(lat), Number(lng)] : DEFAULT_CENTER

  useEffect(() => {
    if (!mountedRef.current) {
      mountedRef.current = true
      lastHandledCoordKeyRef.current = coordKey
    }
    return () => {
      if (searchAbortRef.current) searchAbortRef.current.abort()
      if (reverseAbortRef.current) reverseAbortRef.current.abort()
    }
  }, [])

  const confirmReplaceIfNeeded = () => {
    if (hasExistingSavedLocation && confirmed) {
      return window.confirm('Replace the existing saved delivery location for this order?')
    }
    return true
  }

  const runReverseLookup = async (targetLat, targetLng) => {
    if (reverseAbortRef.current) reverseAbortRef.current.abort()
    const controller = new AbortController()
    reverseAbortRef.current = controller
    const roundedLat = Number(Number(targetLat).toFixed(6))
    const roundedLng = Number(Number(targetLng).toFixed(6))
    lastHandledCoordKeyRef.current = `${roundedLat.toFixed(6)},${roundedLng.toFixed(6)}`

    setReversing(true)
    setReverseNote('')
    try {
      const geo = await reverseGeocode(roundedLat, roundedLng, controller.signal)
      if (geo.address_available && geo.display_name) {
        setReverseNote('')
        setSearchError('')
        setAttribution(geo.attribution || null)
        onChange({
          lat: roundedLat,
          lng: roundedLng,
          delivery_address: geo.display_name,
          locality: geo.locality || geo.city || locality || '',
          location_confirmed: false,
        })
      } else {
        setReverseNote(geo.message || 'Address not found — coordinates are preserved; enter address manually or retry.')
      }
    } catch (err) {
      if (err.name === 'CanceledError' || err.code === 'ERR_CANCELED') return
      setReverseNote('Reverse geocoding is temporarily unavailable. Coordinates are preserved; enter address manually or retry.')
    } finally {
      setReversing(false)
    }
  }

  // Debounced reverse geocode when valid coordinates are typed manually
  useEffect(() => {
    if (!mountedRef.current || !hasValidCoords) return
    if (coordKey === lastHandledCoordKeyRef.current) return
    const timer = setTimeout(() => {
      setZoomTrigger((z) => z + 1)
      runReverseLookup(Number(lat), Number(lng))
    }, 700)
    return () => clearTimeout(timer)
  }, [coordKey])

  const applyCoordinates = async (newLat, newLng, knownGeo = null) => {
    if (!confirmReplaceIfNeeded()) return
    const roundedLat = Number(Number(newLat).toFixed(6))
    const roundedLng = Number(Number(newLng).toFixed(6))
    lastHandledCoordKeyRef.current = `${roundedLat.toFixed(6)},${roundedLng.toFixed(6)}`
    setReverseNote('')
    setSearchError('')
    onChange({
      lat: roundedLat,
      lng: roundedLng,
      ...(knownGeo?.display_name ? { delivery_address: knownGeo.display_name } : {}),
      ...(knownGeo?.locality ? { locality: knownGeo.locality } : {}),
      location_confirmed: false,
    })
    setZoomTrigger((z) => z + 1)

    if (knownGeo?.display_name) return
    await runReverseLookup(roundedLat, roundedLng)
  }

  const handleSearch = async (e) => {
    if (e) e.preventDefault()
    const trimmed = query.trim()
    if (trimmed.length < 2) {
      setSearchError('Enter at least 2 characters (city, locality, road, or PIN code).')
      return
    }
    if (searchAbortRef.current) searchAbortRef.current.abort()
    const controller = new AbortController()
    searchAbortRef.current = controller
    setSearching(true)
    setSearchError('')
    setResults([])
    try {
      const bias = { lat: mapCenter[0], lng: mapCenter[1] }
      const { results: list, attribution: attr } = await searchAddresses(trimmed, controller.signal, bias)
      setResults(list)
      if (attr) setAttribution(attr)
      if (list.length === 0) {
        setSearchError('No matching locations found. Try a broader search or click directly on the map.')
      }
    } catch (err) {
      if (err.name === 'CanceledError' || err.code === 'ERR_CANCELED') return
      setSearchError(err.response?.data?.message || 'Address search is temporarily unavailable. Click on the map or enter coordinates manually.')
    } finally {
      setSearching(false)
    }
  }

  const selectSearchResult = (item) => {
    if (!confirmReplaceIfNeeded()) return
    const roundedLat = Number(Number(item.lat).toFixed(6))
    const roundedLng = Number(Number(item.lng).toFixed(6))
    lastHandledCoordKeyRef.current = `${roundedLat.toFixed(6)},${roundedLng.toFixed(6)}`
    setResults([])
    setQuery(item.display_name)
    setSearchError('')
    setReverseNote('')
    onChange({
      lat: roundedLat,
      lng: roundedLng,
      delivery_address: item.display_name,
      locality: item.locality || item.city || '',
      location_confirmed: false,
    })
    setZoomTrigger((z) => z + 1)
  }

  const handleClear = () => {
    if (hasValidCoords && !window.confirm('Clear the selected delivery location and coordinates?')) return
    lastHandledCoordKeyRef.current = ''
    setQuery('')
    setResults([])
    setSearchError('')
    setReverseNote('')
    onClear()
  }

  const wrapperCls = fullscreen
    ? 'fixed inset-0 z-[1050] bg-[var(--rm-surface)] p-4 flex flex-col gap-3'
    : 'space-y-2.5 rounded-xl border border-[var(--rm-border)] bg-[var(--rm-surface-alt)]/40 p-3'

  return (
    <div className={wrapperCls}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-xs font-bold text-[var(--rm-text)] flex items-center gap-1.5">
          <MapPin className="w-3.5 h-3.5 text-[var(--rm-primary)]" />
          Delivery Location Map
          {confirmed && hasValidCoords && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] text-[10px] font-bold">
              <CheckCircle2 className="w-3 h-3" /> Confirmed
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <CurrentLocationButton
            compact
            suppressGeocodeError
            label="Use My Current Location"
            confirmReplace={hasExistingSavedLocation && confirmed}
            confirmMessage="Replace the saved order delivery location with your current GPS location?"
            onLocation={(loc) => {
              const roundedLat = Number(Number(loc.lat).toFixed(6))
              const roundedLng = Number(Number(loc.lng).toFixed(6))
              lastHandledCoordKeyRef.current = `${roundedLat.toFixed(6)},${roundedLng.toFixed(6)}`
              setSearchError('')
              setReverseNote(loc.geocodeError || '')
              onChange({
                lat: roundedLat,
                lng: roundedLng,
                ...(loc.address ? { delivery_address: loc.address } : {}),
                ...(loc.locality || loc.city ? { locality: loc.locality || loc.city } : {}),
                location_confirmed: false,
              })
              setZoomTrigger((z) => z + 1)
            }}
          />
          <button
            type="button"
            onClick={() => setFullscreen((f) => !f)}
            aria-label={fullscreen ? 'Exit fullscreen map' : 'Fullscreen map'}
            className="rm-btn-secondary py-1.5 px-2 text-xs"
          >
            {fullscreen ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
          </button>
        </div>
      </div>

      {/* Search bar */}
      <div className="relative">
        <div className="flex gap-1.5">
          <div className="relative flex-1 min-w-0">
            <Search className="w-3.5 h-3.5 text-[var(--rm-text-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value)
                if (searchError) setSearchError('')
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  handleSearch()
                }
              }}
              placeholder="Search city, locality, road, or PIN code..."
              className="rm-input pl-9 py-1.5 text-xs"
            />
          </div>
          <button type="button" onClick={handleSearch} disabled={searching} className="rm-btn-secondary py-1.5 px-3 text-xs shrink-0">
            {searching ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : 'Search'}
          </button>
        </div>
        {results.length > 0 && (
          <ul className="absolute z-[500] left-0 right-0 mt-1 max-h-48 overflow-y-auto rounded-xl border border-[var(--rm-border)] bg-[var(--rm-surface)] shadow-lg divide-y divide-[var(--rm-border)]">
            {results.map((item, idx) => (
              <li key={`${item.lat}-${item.lng}-${idx}`}>
                <button
                  type="button"
                  onClick={() => selectSearchResult(item)}
                  className="w-full text-left px-3 py-2 text-xs hover:bg-[var(--rm-surface-alt)] transition"
                >
                  <div className="font-semibold text-[var(--rm-text)] truncate">{item.display_name}</div>
                  <div className="text-[10px] text-[var(--rm-text-muted)]">{item.lat}, {item.lng}</div>
                </button>
              </li>
            ))}
          </ul>
        )}
        {searchError && (
          <div role="alert" className="flex items-start gap-1 text-[11px] font-medium text-[var(--rm-warning-text)] mt-1">
            <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
            <span className="flex-1">{searchError}</span>
            <button type="button" onClick={handleSearch} className="underline font-semibold shrink-0 ml-1">Retry</button>
          </div>
        )}
      </div>

      {/* Interactive Leaflet Map */}
      <div className={`relative rounded-xl overflow-hidden border border-[var(--rm-border)] ${fullscreen ? 'flex-1 min-h-[300px]' : 'h-[230px]'}`}>
        <MapContainer center={mapCenter} zoom={hasValidCoords ? 15 : 12} scrollWheelZoom className="w-full h-full z-0">
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            eventHandlers={{
              tileerror: () => setTilesOffline(true),
              tileload: () => setTilesOffline(false),
            }}
          />
          <MapController center={mapCenter} zoomTrigger={zoomTrigger} invalidateTrigger={`${fullscreen}-${hasValidCoords}`} />
          <ClickHandler onPick={(newLat, newLng) => applyCoordinates(newLat, newLng)} />
          {hasValidCoords && (
            <Marker
              position={[Number(lat), Number(lng)]}
              icon={markerIcon}
              draggable
              eventHandlers={{
                dragend: (e) => {
                  const pos = e.target.getLatLng()
                  applyCoordinates(pos.lat, pos.lng)
                },
              }}
            />
          )}
        </MapContainer>
        {tilesOffline && (
          <div className="pointer-events-none absolute bottom-2 left-2 right-2 z-[400] flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#182320]/90 text-white text-[10px] font-semibold">
            <WifiOff className="w-3 h-3 shrink-0" /> Map tiles unavailable — click/drag coordinates &amp; manual address remain usable
          </div>
        )}
      </div>

      {/* Selected coords & actions */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="min-w-0 flex-1 text-[var(--rm-text-muted)]">
          {reversing ? (
            <span className="inline-flex items-center gap-1"><Loader2 className="w-3 h-3 animate-spin" /> Looking up street address...</span>
          ) : hasValidCoords ? (
            <span>
              <b className="text-[var(--rm-text)]">{Number(lat).toFixed(5)}, {Number(lng).toFixed(5)}</b>
              {address ? ` — ${address}` : ' — Drag pin or type address manually'}
            </span>
          ) : (
            <span>Click the map, search above, or use GPS to select the delivery point.</span>
          )}
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <button
            type="button"
            disabled={!hasValidCoords}
            onClick={() => {
              onConfirm()
              if (fullscreen) setFullscreen(false)
            }}
            className="rm-btn-primary py-1.5 px-3 text-xs disabled:opacity-50"
          >
            <CheckCircle2 className="w-3.5 h-3.5" /> Confirm Location
          </button>
          <button type="button" onClick={handleClear} className="rm-btn-secondary py-1.5 px-2.5 text-xs text-[var(--rm-danger-text)]">
            <Trash2 className="w-3.5 h-3.5" /> Clear
          </button>
        </div>
      </div>

      {reverseNote && (
        <div role="alert" className="flex items-start gap-1.5 text-[11px] font-medium text-[var(--rm-warning-text)]">
          <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <span className="flex-1">{reverseNote}</span>
          {hasValidCoords && !reversing && (
            <button
              type="button"
              onClick={() => runReverseLookup(Number(lat), Number(lng))}
              className="inline-flex items-center gap-1 underline font-semibold shrink-0"
            >
              <RefreshCw className="w-3 h-3" /> Retry
            </button>
          )}
        </div>
      )}
      {attribution?.label && (
        <div className="text-[10px] text-[var(--rm-text-muted)] text-right">
          {attribution.url ? (
            <a href={attribution.url} target="_blank" rel="noopener noreferrer" className="hover:underline">
              {attribution.label}
            </a>
          ) : (
            attribution.label
          )}
        </div>
      )}
    </div>
  )
}
