import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { partialLine } from '../src/line.js'
import { chatText, createController, googleMapsUrl, thinRing } from '../src/controller.js'

globalThis.document = { visibilityState: 'visible' }

function setup({ submit = () => true, rest } = {}) {
  const posts = []
  const sent = []
  const navigated = []
  const scene = { mode: 'simple', pins: [], selection: null, pending: null, camera: null }
  const ctx = {
    setTimeout: fn => fn(),
    os: { openExternal: async () => false },
    rest: async (path, options) => {
      posts.push({ path, body: options?.body })
      if (rest) return rest(path, options)
      if (path.startsWith('/sync')) return { ok: true, seq: 1, scene, commands: [] }
      if (path === '/selection') return { ok: true, selection: { id: 'sel-1', summary: 'S', session_id: 's1' } }
      return { ok: true }
    }
  }
  const host = {
    navigate: path => navigated.push(path),
    notify: note => sent.push({ note }),
    openSession() {},
    composer: {
      submit: (id, text) => {
        sent.push({ id, text })
        return submit(id, text)
      }
    },
    state: { focusedSessionId: { get: () => 'focused' }, focusedStoredSessionId: { get: () => 'stored' } },
    paneVisibility: () => ({ get: () => false })
  }
  const controller = createController({ ctx, host, panePaneId: 'x:map', path: '/hermes-maps' })
  return { controller, posts, sent, navigated, scene }
}

const fakeView = showing => ({
  name: 'pane',
  shown: [],
  isShowing: () => showing,
  surface: { camera: () => ({ lat: 1 }), bounds: () => ({ west: 0 }) },
  show(scene, options) {
    this.shown.push(options)
  }
})

const settled = () => new Promise(resolve => setTimeout(resolve, 5))

test('thinRing keeps the ends and the limit', () => {
  const ring = Array.from({ length: 1000 }, (_, i) => [i, 0])
  const thin = thinRing(ring, 10)
  assert.equal(thin.length, 10)
  assert.deepEqual(thin[0], [0, 0])
  assert.deepEqual(thin.at(-1), [999, 0])
  assert.equal(thinRing(ring.slice(0, 5), 10).length, 5)
})

test('chatText puts the question first', () => {
  assert.equal(chatText({ summary: 'S' }, ' why? '), 'why?\n\nS')
  assert.equal(chatText({ summary: 'S' }, ''), 'S')
})

test('first sync draws without animation and reports what is on screen', async () => {
  const { controller, posts } = setup()
  const view = fakeView(true)
  controller.attach(view)
  await settled()
  assert.equal(view.shown[0].animate, false)
  const ack = posts.find(post => post.path === '/ack')
  assert.equal(ack.body.acked_seq, 1)
  assert.equal(ack.body.on_screen, true)
})

test('a hidden window is reported as off screen', async () => {
  const { controller, posts } = setup()
  document.visibilityState = 'hidden'
  controller.attach(fakeView(true))
  await settled()
  document.visibilityState = 'visible'
  assert.equal(posts.find(post => post.path === '/ack').body.on_screen, false)
})

test('backend off shows the fix instead of failing silently', async () => {
  const { controller } = setup({
    rest: async () => {
      throw new Error('404')
    }
  })
  controller.attach(fakeView(true))
  await settled()
  assert.match(controller.getSnapshot().error, /plugins\.enabled/)
})

test('open navigates only when the pane is not showing', () => {
  const { controller, navigated } = setup()
  controller.onCommand({ kind: 'open' })
  assert.deepEqual(navigated, ['/hermes-maps'])
})

test('a selection Hermes asked for goes straight to its session', async () => {
  const { controller, sent } = setup()
  controller.arm('area')
  controller.getSnapshot().armed.requestId = 'req-1'
  await controller.select({ kind: 'point', lat: 1, lon: 2 })
  assert.deepEqual(sent, [{ id: 's1', text: 'S' }])
  assert.equal(controller.getSnapshot().sentSelectionId, 'sel-1')
})

test('a selection the user made waits for them to send it', async () => {
  const { controller, sent } = setup()
  await controller.select({ kind: 'point', lat: 1, lon: 2 })
  assert.deepEqual(sent, [])
})

test('falls back to the focused session, then says so when nothing took it', async () => {
  const { controller, sent } = setup({ submit: () => false })
  await controller.send({ id: 'sel-1', summary: 'S', session_id: 's1' })
  assert.deepEqual(sent.filter(item => item.id !== undefined).map(item => item.id), ['s1', 'focused', null, null])
  assert.match(sent.at(-1).note.message, /map_get_state/)
  assert.equal(controller.getSnapshot().sentSelectionId, null)
})

test('a point opens Google Maps at its exact coordinates', () => {
  assert.equal(
    googleMapsUrl({ kind: 'point', lat: 48.8541, lon: 2.3326 }),
    'https://www.google.com/maps/search/?api=1&query=48.8541%2C2.3326'
  )
})

test('an area opens Google Maps centred on it at a fitting zoom', () => {
  const url = new URL(googleMapsUrl({ kind: 'area', bbox: [2, 48, 3, 49] }))
  assert.equal(url.searchParams.get('center'), '48.5,2.5')
  assert.equal(url.searchParams.get('zoom'), '8')
})

test('says so when Google Maps could not be opened', async () => {
  const { controller, sent } = setup()
  await controller.openInGoogleMaps({ kind: 'point', lat: 1, lon: 2 })
  assert.match(sent.at(-1).note.message, /Could not open/)
})

test('pins keep the absolute position MapLibre markers depend on', async () => {
  const source = await readFile(new URL('../src/view.css.js', import.meta.url), 'utf8')
  assert.match(source.match(/^\.hm-pin \{.*$/m)[0], /position: absolute; top: 0; left: 0;/)
})

test('partialLine cuts a line by share of its length', () => {
  const line = [[0, 0], [10, 0], [10, 10]]
  assert.deepEqual(partialLine(line, 1), line)
  assert.deepEqual(partialLine(line, 0.25), [[0, 0], [5, 0]])
  assert.deepEqual(partialLine(line, 0.75), [[0, 0], [10, 0], [10, 5]])
  assert.deepEqual(partialLine(line, 0), [[0, 0], [0, 0]])
})

test('openSource refuses anything that is not a web link', async () => {
  const { controller, sent } = setup()
  await controller.openSource('javascript:alert(1)')
  assert.match(sent.at(-1).note.message, /Could not open/)
})
