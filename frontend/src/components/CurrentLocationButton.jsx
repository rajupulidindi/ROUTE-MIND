import React, { useState } from 'react'
import { LocateFixed, Loader2, RefreshCw, AlertCircle } from 'lucide-react'
import { getCurrentPositionOnce, reverseGeocode } from '../utils/geolocation'

/**
 * One-click current location detector (one-shot only; NEVER starts continuous GPS tracking).
 * Calls onLocation({ lat, lng, accuracy_m, address, locality, city, state, pincode, geocodeError }).
 */
export function CurrentLocationButton({
  onLocation,
  label = 'Use My Current Location',
  confirmReplace = false,
  confirmMessage = 'Replace the existing location with your current detected GPS location?',
  className = '',
  compact = false,
  suppressGeocodeError = false,
}) {
  const [detecting, setDetecting] = useState(false)
  const [error, setError] = useState('')

  const detect = async () => {
    if (confirmReplace && !window.confirm(confirmMessage)) return
    setDetecting(true)
    setError('')
    try {
      const coords = await getCurrentPositionOnce({ timeoutMs: 12000 })
      let geo = {}
      let geocodeError = ''
      try {
        geo = await reverseGeocode(coords.lat, coords.lng)
        if (!geo.address_available && geo.message) {
          geocodeError = geo.message
        }
      } catch {
        geocodeError = 'Coordinates detected, but address lookup is temporarily unavailable. You can enter or adjust the address manually.'
      }
      onLocation({
        lat: coords.lat,
        lng: coords.lng,
        accuracy_m: coords.accuracy_m,
        address: geo.display_name || '',
        road: geo.road || '',
        locality: geo.locality || '',
        city: geo.city || '',
        state: geo.state || '',
        pincode: geo.pincode || '',
        geocodeError,
      })
      if (geocodeError && !suppressGeocodeError) {
        setError(geocodeError)
      }
    } catch (err) {
      setError(err.message || 'Location detection failed. Please enter the address manually.')
    } finally {
      setDetecting(false)
    }
  }

  return (
    <div className={`space-y-1.5 ${className}`.trim()}>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={detect}
          disabled={detecting}
          className={`rm-btn-secondary ${compact ? 'py-1.5 px-2.5 text-xs' : 'py-2 px-3 text-xs'} disabled:opacity-60`}
        >
          {detecting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <LocateFixed className="w-3.5 h-3.5 text-[var(--rm-primary)]" />}
          {detecting ? 'Detecting location...' : label}
        </button>
        {error && !detecting && (
          <button
            type="button"
            onClick={detect}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-[var(--rm-primary)] hover:underline"
          >
            <RefreshCw className="w-3 h-3" /> Retry
          </button>
        )}
      </div>
      {error && (
        <div role="alert" className="flex items-start gap-1.5 text-[11px] font-medium text-[var(--rm-warning-text)] bg-[var(--rm-warning-bg)]/80 border border-amber-400/40 rounded-lg px-2.5 py-1.5">
          <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}
    </div>
  )
}
