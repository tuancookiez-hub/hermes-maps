// The map with its controls. Pane and full page both render this; the controller keeps them in step.
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import maplibreCss from 'maplibre-gl/dist/maplibre-gl.css'
import { MapSurface } from './surface.js'
import { css } from './view.css.js'

const MIN_LASSO_POINTS = 3
const LASSO_STEP_PX = 5

function Lasso({ armed, surface, onDone, onCancel }) {
  const [points, setPoints] = useState([])
  const drawing = useRef(false)
  const local = event => {
    const box = event.currentTarget.getBoundingClientRect()
    return [event.clientX - box.left, event.clientY - box.top]
  }
  const toLngLat = ([x, y]) => surface.lngLatAt(x, y)

  useEffect(() => {
    const onKey = event => event.key === 'Escape' && onCancel()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onCancel])

  const down = event => {
    event.currentTarget.setPointerCapture(event.pointerId)
    if (armed.kind === 'area') {
      drawing.current = true
      setPoints([local(event)])
    }
  }
  const move = event => {
    if (!drawing.current) return
    const next = local(event)
    setPoints(current => {
      const last = current.at(-1)
      return Math.hypot(next[0] - last[0], next[1] - last[1]) < LASSO_STEP_PX ? current : [...current, next]
    })
  }
  const up = event => {
    if (armed.kind === 'point') {
      const position = toLngLat(local(event))
      if (position) onDone({ kind: 'point', lon: position[0], lat: position[1] })
      return
    }
    drawing.current = false
    const ring = points.map(toLngLat).filter(Boolean)
    setPoints([])
    if (ring.length >= MIN_LASSO_POINTS) onDone({ kind: 'area', ring })
  }

  return (
    <div className={`hm-lasso hm-lasso-${armed.kind}`} onPointerDown={down} onPointerMove={move} onPointerUp={up}>
      <svg width="100%" height="100%">
        <polygon points={points.map(p => p.join(',')).join(' ')} />
      </svg>
    </div>
  )
}

function SelectionCard({ controller, selection, pin, sent }) {
  const [question, setQuestion] = useState('')
  const submit = event => {
    event.preventDefault()
    void controller.send(selection, question)
    setQuestion('')
  }
  return (
    <form className="hm-card" onSubmit={submit}>
      {pin?.label ? <p className="hm-title">{pin.label}</p> : null}
      {pin?.note ? <p className="hm-pin-note">{pin.note}</p> : null}
      <p className={pin?.label ? 'hm-where' : 'hm-summary'}>{describe(selection)}</p>
      {sent ? (
        <p className="hm-sent">Sent to Hermes</p>
      ) : (
        <div className="hm-row">
          <input
            value={question}
            onChange={event => setQuestion(event.target.value)}
            placeholder="Ask Hermes about this"
            aria-label="Question for Hermes"
          />
          <button type="submit" className="hm-primary">Send</button>
        </div>
      )}
      <div className="hm-links">
        {pin?.url ? <button type="button" className="hm-link" onClick={() => void controller.openSource(pin.url)}>Open source</button> : null}
        <button type="button" className="hm-link" onClick={() => void controller.openInGoogleMaps(selection)}>Open in Google Maps</button>
        <button type="button" className="hm-link" onClick={() => void controller.clearSelection()}>Clear selection</button>
      </div>
    </form>
  )
}

function describe(selection) {
  const pins = selection.pin_ids.length
  const pinText = pins ? ` · ${pins} pin${pins === 1 ? '' : 's'}` : ''
  if (selection.kind === 'area') return `Area of about ${selection.area_km2.toLocaleString()} km²${pinText}`
  return `Point at ${selection.lat.toFixed(4)}, ${selection.lon.toFixed(4)}${pinText}`
}

export function MapView({ controller, name, isShowing }) {
  const box = useRef(null)
  const [surface, setSurface] = useState(null)
  const snapshot = useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  const { scene, armed, error, offline, sentSelectionId } = snapshot
  const mode = scene?.mode ?? 'simple'
  const selection = scene?.selection ?? null
  const selectedPin = selection?.pin_id ? (scene.pins.find(pin => pin.id === selection.pin_id) ?? null) : null

  const view = useMemo(() => ({ name, isShowing, surface: null, show() {} }), [name, isShowing])

  useEffect(() => {
    const element = box.current
    let created = null
    let detach = null
    const create = () => {
      if (created || !element.clientWidth || !element.clientHeight) return
      const startMode = controller.getSnapshot().scene?.mode ?? 'simple'
      element.dataset.mode = startMode
      created = new MapSurface(element, {
        mode: startMode,
        onMove: () => controller.reportMove(),
        onOffline: value => controller.setOffline(value),
        onPinClick: pin => void controller.select({ kind: 'point', lat: pin.lat, lon: pin.lon, pin_id: pin.id })
      })
      view.surface = created
      view.show = (next, { animate, staggerMs, fly }) => {
        created.setMode(next.mode)
        created.syncPins(next.pins, { animate, staggerMs })
        created.setRoutes(next.routes ?? [], { animate })
        created.setSelection(next.selection)
        if (fly) created.fly(fly, { animate: true })
        else if (!animate && next.camera) created.fly(next.camera, { animate: false })
      }
      setSurface(created)
      detach = controller.attach(view)
    }
    // A pane can mount at zero size, and panes resize constantly.
    const observer = new ResizeObserver(() => {
      create()
      created?.resize()
    })
    observer.observe(element)
    create()
    return () => {
      observer.disconnect()
      detach?.()
      created?.destroy()
      view.surface = null
    }
  }, [controller, view])

  return (
    <div className="hm-root">
      <style>{maplibreCss}</style>
      <style>{css}</style>
      <div ref={box} className="hm-map" />
      {armed && surface ? (
        <Lasso armed={armed} surface={surface} onDone={shape => void controller.select(shape)} onCancel={() => void controller.cancelArmed()} />
      ) : null}
      <div className="hm-toolbar" role="toolbar" aria-label="Map tools">
        <button type="button" aria-pressed={armed?.kind === 'point'} onClick={() => controller.arm(armed?.kind === 'point' ? null : 'point')}>Point</button>
        <button type="button" aria-pressed={armed?.kind === 'area'} onClick={() => controller.arm(armed?.kind === 'area' ? null : 'area')}>Area</button>
        <span className="hm-divider" />
        <button type="button" aria-pressed={mode === 'simple'} onClick={() => void controller.setMode('simple')}>Simple</button>
        <button type="button" aria-pressed={mode === 'cinematic'} onClick={() => void controller.setMode('cinematic')}>Cinematic</button>
      </div>
      {armed ? (
        <div className="hm-banner">
          <span>{armed.prompt ?? (armed.kind === 'area' ? 'Drag to circle an area' : 'Click a point')}</span>
          <button type="button" className="hm-link" onClick={() => void controller.cancelArmed()}>Cancel</button>
        </div>
      ) : null}
      {offline ? <div className="hm-note">Offline: showing the world outline only</div> : null}
      {error ? <div className="hm-note hm-error">{error}</div> : null}
      {selection && !armed ? (
        <SelectionCard key={selection.id} controller={controller} selection={selection} pin={selectedPin} sent={sentSelectionId === selection.id} />
      ) : null}
    </div>
  )
}
