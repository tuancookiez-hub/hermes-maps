// Hermes Maps desktop half: a pane beside the chat, plus a full-page route for when the pane is closed.
import { host, PALETTE_AREA, PANES_AREA, ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk'
import { createController } from './controller.js'
import { MapView } from './MapView.jsx'

const ID = 'hermes-maps'
const PATH = '/hermes-maps'
const PANE = 'map'
const PANE_ID = `${ID}:${PANE}`
const POLL_MS = 3000
const alwaysShowing = () => true

export default {
  id: ID,
  name: 'Hermes Maps',
  description: 'A live map you and Hermes share.',
  register(ctx) {
    const controller = createController({ ctx, host, panePaneId: PANE_ID, path: PATH })
    const paneShowing = () => {
      try {
        return typeof host.paneVisibility !== 'function' || !!host.paneVisibility(PANE_ID).get()
      } catch {
        return true
      }
    }
    ctx.registerMany([
      {
        id: PANE,
        area: PANES_AREA,
        title: 'Map',
        data: { placement: 'right', dock: { pane: 'workspace', pos: 'right' }, width: '520px' },
        render: () => <MapView controller={controller} name="pane" isShowing={paneShowing} />
      },
      { id: 'page', area: ROUTES_AREA, title: 'Map', data: { path: PATH }, render: () => <MapView controller={controller} name="page" isShowing={alwaysShowing} /> },
      { id: 'nav', area: SIDEBAR_NAV_AREA, data: { path: PATH, label: 'Map', codicon: 'globe' } },
      {
        id: 'open',
        area: PALETTE_AREA,
        data: { id: 'hermes-maps.open', label: 'Open map', keywords: ['map', 'globe', 'hermes maps'], run: () => host.navigate(PATH) }
      }
    ])
    ctx.onEvent(`plugin.${ID}.command`, event => controller.onCommand(event?.payload))
    // The push can be missed, so a mounted map also checks in. With no map mounted this does nothing.
    ctx.setInterval(() => controller.tick(), POLL_MS)
  }
}
