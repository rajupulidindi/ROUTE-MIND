import api from '../services/api'

/**
 * One-shot browser Geolocation detection (never starts continuous watchPosition tracking).
 * Returns { lat, lng, accuracy_m } or throws an Error with a clear user-facing message.
 */
export function getCurrentPositionOnce({ timeoutMs = 12000 } = {}) {
  return new Promise((resolve, reject) => {
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      reject(new Error('Geolocation is not supported by this browser. Please enter coordinates or pick on the map manually.'))
      return
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const lat = Number(pos.coords.latitude)
        const lng = Number(pos.coords.longitude)
        if (!Number.isFinite(lat) || !Number.isFinite(lng)) {
          reject(new Error('Received invalid coordinates from device GPS. Please enter the location manually.'))
          return
        }
        resolve({
          lat: Number(lat.toFixed(6)),
          lng: Number(lng.toFixed(6)),
          accuracy_m: Number.isFinite(pos.coords.accuracy) ? Math.round(pos.coords.accuracy) : null,
        })
      },
      (err) => {
        if (err.code === 1) {
          reject(new Error('Location permission denied. Allow location access in your browser settings, or enter the address manually.'))
        } else if (err.code === 2) {
          reject(new Error('GPS / location signal unavailable. Try again outdoors or pick the location on the map manually.'))
        } else if (err.code === 3) {
          reject(new Error('Location detection timed out. Please retry or select the location manually on the map.'))
        } else {
          reject(new Error(err.message || 'Could not detect current location. Please enter it manually.'))
        }
      },
      {
        enableHighAccuracy: true,
        timeout: timeoutMs,
        maximumAge: 0,
      }
    )
  })
}

/**
 * Reverse geocode coordinates via the RouteMind backend multi-provider geocoding proxy.
 * Never throws fake addresses; returns { display_name, road, locality, city, state, pincode, address_available, provider }.
 */
export async function reverseGeocode(lat, lng, signal) {
  const { data } = await api.get('/geocode/reverse', { params: { lat, lng }, signal, timeout: 16000 })
  return data
}

/**
 * Forward address search via the RouteMind backend policy-compliant geocoding proxy.
 * Accepts optional bias ({ lat, lng }) to prioritize nearby locations.
 */
export async function searchAddresses(query, signal, bias = null) {
  const params = { q: query }
  if (bias && Number.isFinite(Number(bias.lat)) && Number.isFinite(Number(bias.lng))) {
    params.lat = Number(bias.lat)
    params.lng = Number(bias.lng)
  }
  const { data } = await api.get('/geocode/search', { params, signal, timeout: 16000 })
  return { results: data.results || [], attribution: data.attribution || null, provider: data.provider || '' }
}
