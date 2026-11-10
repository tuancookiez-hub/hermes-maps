// The desktop half's single source of truth. It keeps the scene in step with the backend, drives every
// mounted map, reports back what actually happened, and hands the user's selections to Hermes.
const OFF_ERROR =
  'The Hermes Maps backend is not running. Add hermes-maps to plugins.enabled in config.yaml, then restart the gateway.'
const MAX_RING_POINTS = 256
const OPEN_SESSION_WAIT_MS = 800

/** Keep the ring small enough to store: every nth point, always keeping the last. */
export function thinRing(ring, limit = MAX_RING_POINTS) {
  if (ring.length <= limit) return ring
  const step = (ring.length - 1) / (limit - 1)
  return Array.from({ length: limit }, (_, i) => ring[Math.round(i * step)])
}

/** The text a selection puts in the chat: the user's words, then where they pointed. */
export function chatText(selection, question) {
  const words = question?.trim()
  return words ? `${words}\n\n${selection.summary}` : selection.summary
}

/** Google Maps at the selected spot. Coordinates, because a pin label can match a different place. */
export function googleMapsUrl(selection) {
  if (selection.kind === 'point') {
    return `https://www.google.com/maps/search/?api=1&query=${selection.lat}%2C${selection.lon}`
  }
  const [west, south, east, north] = selection.bbox
  const span = Math.max(east - west, north - south, 0.001)
  const zoom = Math.min(18, Math.max(3, Math.round(Math.log2(360 / span))))
  return `https://www.google.com/maps/@?api=1&map_action=map&center=${(south + north) / 2}%2C${(west + east) / 2}&zoom=${zoom}`
}

export function createController({ ctx, host, panePaneId, path }) {
  const views = new Set()
  const listeners = new Set()
  let after = 0
  let firstSync = true
  let syncing = false
  let syncAgain = false
  let snapshot = { scene: null, offline: false, error: null, armed: null, sentSelectionId: null }

  const publish = patch => {
    snapshot = { ...snapshot, ...patch }
    for (const listener of listeners) listener()
  }

  const paneVisible = () => {
    try {
      return typeof host.paneVisibility === 'function' && !!host.paneVisibility(panePaneId).get()
    } catch {
      return false
    }
  }

  const onScreen = () => document.visibilityState === 'visible' && [...views].some(view => view.isShowing())

  async function ack() {
    const view = [...views].find(item => item.isShowing()) ?? [...views][0]
    if (!view?.surface) return
    await ctx.rest('/ack', {
      method: 'POST',
      body: {
        acked_seq: after,
        on_screen: onScreen(),
        surface: view.name,
        camera: view.surface.camera(),
        bounds: view.surface.bounds()
      }
    })
  }

  function applyCommands(commands, scene) {
    const animate = !firstSync
    const pins = commands.filter(command => command.kind === 'pins').at(-1)
    const fly = commands.filter(command => command.kind === 'fly').at(-1)
    for (const view of views) {
      view.show(scene, { animate, staggerMs: pins?.stagger_ms ?? 0, fly: animate ? fly?.camera : null })
    }
    if (scene.pending && snapshot.armed?.requestId !== scene.pending.id) {
      publish({ armed: { kind: scene.pending.kind, prompt: scene.pending.prompt, requestId: scene.pending.id } })
    } else if (!scene.pending && snapshot.armed?.requestId) {
      publish({ armed: null })
    }
  }

  async function sync() {
    if (syncing) {
      syncAgain = true
      return
    }
    syncing = true
    try {
      const result = await ctx.rest(`/sync?after=${after}`)
      if (!result?.ok) throw new Error(result?.error)
      after = result.seq
      publish({ scene: result.scene, error: null })
      if (views.size) {
        applyCommands(result.commands, result.scene)
        firstSync = false
        await ack()
      }
    } catch {
      publish({ error: OFF_ERROR })
    } finally {
      syncing = false
      if (syncAgain) {
        syncAgain = false
        void sync()
      }
    }
  }

  function openMap() {
    if (!paneVisible()) host.navigate(path)
  }

  /** Put text in the chat. A plain map click counts as the user's own send. Returns true if it went. */
  async function sendToHermes(text, requestedSession) {
    const sessions = [requestedSession, host.state.focusedSessionId.get(), null]
    const trySend = () => sessions.some(id => id !== undefined && host.composer.submit(id, text))
    if (trySend()) return true
    // The full-page map replaces the chat, so its composer isn't mounted. Go back to the chat.
    const stored = host.state.focusedStoredSessionId?.get()
    if (!stored) return false
    host.openSession(stored)
    await new Promise(resolve => ctx.setTimeout(resolve, OPEN_SESSION_WAIT_MS))
    return !!host.composer.submit(null, text)
  }

  return {
    subscribe(listener) {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    getSnapshot: () => snapshot,

    attach(view) {
      views.add(view)
      firstSync = true
      after = 0
      void sync()
      return () => {
        views.delete(view)
        if (!views.size) publish({ armed: null })
        void ctx.rest('/ack', { method: 'POST', body: { on_screen: onScreen() } }).catch(() => {})
      }
    },

    onCommand(payload) {
      if (payload?.kind === 'open') openMap()
      void sync()
    },

    tick() {
      if (views.size) void sync()
    },

    reportMove() {
      void ack().catch(() => {})
    },

    setOffline(offline) {
      publish({ offline })
    },

    arm(kind) {
      publish({ armed: kind ? { kind, prompt: null, requestId: null } : null })
    },

    async cancelArmed() {
      const requestId = snapshot.armed?.requestId
      publish({ armed: null })
      if (requestId) {
        await ctx.rest('/selection/cancel', { method: 'POST' })
        void sync()
      }
    },

    async setMode(mode) {
      await ctx.rest('/mode', { method: 'POST', body: { mode } })
      void sync()
    },

    async clearSelection() {
      await ctx.rest('/selection/clear', { method: 'POST' })
      publish({ sentSelectionId: null })
      void sync()
    },

    /** Open a pin's source page. Only web links: the address came from the model. */
    async openSource(url) {
      const safe = typeof url === 'string' && /^https?:\/\//i.test(url)
      const opened = safe && (await ctx.os.openExternal(url).catch(() => false))
      if (!opened) host.notify({ kind: 'warning', message: 'Could not open that link in your browser.' })
    },

    async openInGoogleMaps(selection) {
      const opened = await ctx.os.openExternal(googleMapsUrl(selection)).catch(() => false)
      if (!opened) host.notify({ kind: 'warning', message: 'Could not open Google Maps in your browser.' })
    },

    /** Store what the user picked. A selection Hermes asked for goes to the chat straight away. */
    async select(shape) {
      const requested = snapshot.armed?.requestId
      publish({ armed: null })
      const body = shape.ring ? { ...shape, ring: thinRing(shape.ring) } : shape
      const result = await ctx.rest('/selection', { method: 'POST', body })
      if (!result?.ok) {
        host.notify({ kind: 'warning', message: result?.error ?? OFF_ERROR })
        return
      }
      await sync()
      if (requested) await this.send(result.selection)
    },

    async send(selection, question) {
      const sent = await sendToHermes(chatText(selection, question), selection.session_id)
      if (sent) publish({ sentSelectionId: selection.id })
      else host.notify({ kind: 'warning', message: 'Open a chat to send this. Hermes can still read the selection with map_get_state.' })
    }
  }
}
