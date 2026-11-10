// One MapLibre map on one DOM element. It knows nothing about Hermes: it is told what to show.
import maplibregl from 'maplibre-gl'
import land from './data/land.json'
import { partialLine } from './line.js'
import { fetchOnlineStyle, offlineStyle, PROJECTION } from './styles.js'

const SELECTION_SOURCE = 'hm-selection'
const ROUTES_SOURCE = 'hm-routes'
const ROUTE_COLOR = { simple: '#ff7a18', cinematic: '#38e0d0' }
const ROUTE_DRAW_MS = 1400
const LABELS_ALWAYS_UP_TO = 30
const MOVE = {
  simple: { duration: 900, pitch: 0, zoom: 10 },
  cinematic: { duration: 4000, pitch: 50, zoom: 11 }
}

const emptySelection = { type: 'FeatureCollection', features: [] }

function selectionData(selection) {
  if (!selection) return emptySelection
  const geometry =
    selection.kind === 'area'
      ? { type: 'Polygon', coordinates: [[...selection.ring, selection.ring[0]]] }
      : { type: 'Point', coordinates: [selection.lon, selection.lat] }
  return { type: 'FeatureCollection', features: [{ type: 'Feature', properties: {}, geometry }] }
}

function routesData(routes, shares) {
  return {
    type: 'FeatureCollection',
    features: routes.map(route => ({
      type: 'Feature',
      properties: route.color ? { color: route.color } : {},
      geometry: { type: 'LineString', coordinates: partialLine(route.points, shares.get(route.id) ?? 1) }
    }))
  }
}

function pinElement(pin, animate, delayMs, onClick) {
  const root = document.createElement('button')
  root.type = 'button'
  root.className = 'hm-pin'
  root.setAttribute('aria-label', pin.label || pin.id)
  if (pin.note) root.title = pin.note
  if (pin.color) root.style.setProperty('--hm-pin', pin.color)
  const body = document.createElement('span')
  body.className = animate ? 'hm-pin-body hm-drop' : 'hm-pin-body'
  body.style.animationDelay = `${delayMs}ms`
  const pulse = document.createElement('span')
  pulse.className = 'hm-pulse'
  const dot = document.createElement('span')
  dot.className = 'hm-dot'
  body.append(pulse, dot)
  if (pin.label) {
    const label = document.createElement('span')
    label.className = 'hm-label'
    label.textContent = pin.label // text only: labels come from the model
    body.append(label)
  }
  root.append(body)
  root.addEventListener('click', event => {
    event.stopPropagation()
    onClick(pin)
  })
  return root
}

export class MapSurface {
  constructor(element, { mode, onMove, onPinClick, onOffline }) {
    this.element = element
    this.mode = mode
    this.onPinClick = onPinClick
    this.onOffline = onOffline
    this.markers = new Map()
    this.selection = null
    this.routes = []
    this.routeShares = new Map()
    this.routeFrame = 0
    this.styleToken = 0
    this.map = new maplibregl.Map({
      container: element,
      style: offlineStyle(mode),
      center: [0, 20],
      zoom: 1.4,
      maxPitch: 80,
      fadeDuration: 0
    })
    this.map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right')
    this.map.on('style.load', () => this.prepareStyle())
    this.map.on('moveend', () => onMove?.())
    this.loadOnlineStyle()
  }

  async loadOnlineStyle() {
    const token = ++this.styleToken
    const mode = this.mode
    const style = await fetchOnlineStyle(mode)
    if (token !== this.styleToken || !this.map) return
    this.onOffline?.(!style)
    if (style) this.map.setStyle(style, { diff: false })
  }

  prepareStyle() {
    const map = this.map
    map.setProjection({ type: PROJECTION[this.mode] })
    if (this.mode === 'cinematic') {
      map.setSky({ 'atmosphere-blend': 0.8, 'sky-color': '#0b2030', 'horizon-color': '#1f5468', 'fog-color': '#07131c' })
    }
    if (this.mode === 'cinematic' && !map.getSource('land')) {
      // The dark tiles are almost black from orbit. The bundled outline keeps the globe readable there
      // and fades out as streets take over.
      const below = map.getStyle().layers.find(layer => layer.type === 'symbol')?.id
      map.addSource('hm-land', { type: 'geojson', data: land })
      map.addLayer({ id: 'hm-land-fill', type: 'fill', source: 'hm-land', paint: { 'fill-color': '#12303a', 'fill-opacity': ['interpolate', ['linear'], ['zoom'], 0, 0.6, 4, 0.4, 7, 0] } }, below)
      map.addLayer({ id: 'hm-land-coast', type: 'line', source: 'hm-land', paint: { 'line-color': '#46c7c0', 'line-width': 1, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 0, 0.9, 5, 0.6, 8, 0] } }, below)
    }
    const routeColor = ['coalesce', ['get', 'color'], ROUTE_COLOR[this.mode]]
    map.addSource(ROUTES_SOURCE, { type: 'geojson', data: routesData(this.routes, this.routeShares) })
    map.addLayer({ id: 'hm-route-glow', type: 'line', source: ROUTES_SOURCE, layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': routeColor, 'line-width': 9, 'line-opacity': 0.22, 'line-blur': 4 } })
    map.addLayer({ id: 'hm-route-line', type: 'line', source: ROUTES_SOURCE, layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': routeColor, 'line-width': 3 } })
    map.addSource(SELECTION_SOURCE, { type: 'geojson', data: selectionData(this.selection) })
    map.addLayer({ id: 'hm-area-fill', type: 'fill', source: SELECTION_SOURCE, filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': '#ff7a18', 'fill-opacity': 0.18 } })
    map.addLayer({ id: 'hm-area-line', type: 'line', source: SELECTION_SOURCE, filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'line-color': '#ff7a18', 'line-width': 2 } })
    map.addLayer({ id: 'hm-point', type: 'circle', source: SELECTION_SOURCE, filter: ['==', ['geometry-type'], 'Point'], paint: { 'circle-radius': 9, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': '#ff7a18', 'circle-stroke-width': 3 } })
  }

  setMode(mode) {
    if (mode === this.mode) return
    this.mode = mode
    this.element.dataset.mode = mode
    this.map.setStyle(offlineStyle(mode), { diff: false })
    this.loadOnlineStyle()
  }

  fly(camera, { animate }) {
    const moves = MOVE[this.mode]
    const target = {
      center: [camera.lon, camera.lat],
      zoom: camera.zoom ?? moves.zoom,
      pitch: camera.pitch ?? moves.pitch,
      bearing: camera.bearing ?? 0
    }
    // A hidden window pauses animation frames, so a moving camera would never arrive.
    if (!animate || document.visibilityState !== 'visible') return this.map.jumpTo(target)
    const duration = camera.duration_ms ?? moves.duration
    if (this.mode === 'cinematic') this.map.flyTo({ ...target, duration, essential: false })
    else this.map.easeTo({ ...target, duration, essential: false })
  }

  /** Make the markers match `pins`. New pins drop in when `animate` is on. */
  syncPins(pins, { animate, staggerMs = 0 }) {
    const wanted = new Set(pins.map(pin => pin.id))
    for (const [id, entry] of this.markers) {
      if (!wanted.has(id)) {
        entry.marker.remove()
        this.markers.delete(id)
      }
    }
    let order = 0
    for (const pin of pins) {
      const existing = this.markers.get(pin.id)
      if (existing && JSON.stringify(existing.pin) === JSON.stringify(pin)) continue
      existing?.marker.remove()
      const element = pinElement(pin, animate && !existing, order++ * staggerMs, this.onPinClick)
      const marker = new maplibregl.Marker({ element, anchor: 'center' }).setLngLat([pin.lon, pin.lat]).addTo(this.map)
      this.markers.set(pin.id, { marker, pin })
    }
    this.element.dataset.manyPins = String(pins.length > LABELS_ALWAYS_UP_TO)
  }

  /** Make the lines match `routes`. A new route draws itself from its first stop when `animate` is on. */
  setRoutes(routes, { animate }) {
    const known = new Set(this.routes.map(route => route.id))
    const moving = animate && document.visibilityState === 'visible' && !matchMedia('(prefers-reduced-motion: reduce)').matches
    const started = performance.now()
    const fresh = moving ? routes.filter(route => !known.has(route.id)).map(route => route.id) : []
    for (const id of [...this.routeShares.keys()]) if (!routes.some(route => route.id === id)) this.routeShares.delete(id)
    for (const id of fresh) this.routeShares.set(id, 0)
    this.routes = routes
    const draw = () => this.map?.getSource(ROUTES_SOURCE)?.setData(routesData(this.routes, this.routeShares))
    draw()
    if (!fresh.length) return
    cancelAnimationFrame(this.routeFrame)
    const step = () => {
      if (!this.map) return
      const share = Math.min((performance.now() - started) / ROUTE_DRAW_MS, 1)
      for (const id of fresh) share < 1 ? this.routeShares.set(id, share) : this.routeShares.delete(id)
      draw()
      if (share < 1) this.routeFrame = requestAnimationFrame(step)
    }
    this.routeFrame = requestAnimationFrame(step)
  }

  setSelection(selection) {
    this.selection = selection
    this.map.getSource(SELECTION_SOURCE)?.setData(selectionData(selection))
  }

  /** Geographic position of a pixel in this element, as [lon, lat]. */
  lngLatAt(x, y) {
    const { lng, lat } = this.map.unproject([x, y]).wrap()
    return Number.isFinite(lng) && Number.isFinite(lat) ? [lng, lat] : null
  }

  camera() {
    const center = this.map.getCenter().wrap()
    return { lat: center.lat, lon: center.lng, zoom: this.map.getZoom(), pitch: this.map.getPitch(), bearing: this.map.getBearing() }
  }

  bounds() {
    const b = this.map.getBounds()
    return { west: b.getWest(), south: b.getSouth(), east: b.getEast(), north: b.getNorth() }
  }

  resize() {
    this.map.resize()
  }

  destroy() {
    this.styleToken++
    cancelAnimationFrame(this.routeFrame)
    this.map.remove()
    this.map = null
  }
}
