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
 * Reverse geocode coordinates via the RouteMind backend Nominatim proxy.
 * Never throws fake addresses; returns { display_name, road, locality, city, state, pincode, address_available }.
 */
export async function reverseGeocode(lat, lng, signal) {
  const { data } = await api.get('/geocode/reverse', { params: { lat, lng }, signal, timeout: 9000 })
  return data
}

/**
 * Forward address search via the RouteMind backend Nominatim proxy.
 */
export async function searchAddresses(query, signal) {
  const { data } = await api.get('/geocode/search', { params: { q: query }, signal, timeout: 9000 })
  return data.results || []
}
