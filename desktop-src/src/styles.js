// Map styles for each mode. The offline style needs no network and is what the map starts on; the
// online style replaces it once it loads, so the map is never blank.
import land from './data/land.json'

const ONLINE = {
  simple: 'https://tiles.openfreemap.org/styles/positron',
  cinematic: 'https://tiles.openfreemap.org/styles/dark'
}
const OFFLINE_COLORS = {
  simple: { water: '#dfe6ea', land: '#f7f6f2', coast: '#9fb0ba' },
  cinematic: { water: '#07131c', land: '#12303a', coast: '#46c7c0' }
}
const STYLE_TIMEOUT_MS = 5000
export const PROJECTION = { simple: 'mercator', cinematic: 'globe' }

export function offlineStyle(mode) {
  const colors = OFFLINE_COLORS[mode]
  return {
    version: 8,
    sources: { land: { type: 'geojson', data: land, attribution: 'Natural Earth' } },
    layers: [
      { id: 'water', type: 'background', paint: { 'background-color': colors.water } },
      { id: 'land', type: 'fill', source: 'land', paint: { 'fill-color': colors.land } },
      { id: 'coast', type: 'line', source: 'land', paint: { 'line-color': colors.coast, 'line-width': 1 } }
    ]
  }
}

/** Resolves to the online style, or null when it can't be reached in time. */
export async function fetchOnlineStyle(mode) {
  try {
    const response = await fetch(ONLINE[mode], { signal: AbortSignal.timeout(STYLE_TIMEOUT_MS) })
    return response.ok ? await response.json() : null
  } catch {
    return null
  }
}
