// Controls use Hermes theme variables. The pin and selection colours sit on the map, not on the app
// theme, so they stay fixed to remain readable on both light and dark maps.
export const css = `
.hm-root { position: relative; width: 100%; height: 100%; min-height: 240px; overflow: hidden; }
.hm-map { position: absolute; inset: 0; --hm-pin: #ff7a18; }
.hm-map[data-mode="cinematic"] { --hm-pin: #38e0d0; }
/* The dark tiles are close to black on most screens. Lift the map only; pins and controls sit outside the canvas. */
.hm-map[data-mode="cinematic"] canvas { filter: brightness(1.75) saturate(1.25); }

.hm-toolbar, .hm-banner, .hm-note, .hm-card {
  position: absolute; z-index: 3; font-size: 12px; color: var(--ui-text-secondary, CanvasText);
  background: var(--ui-bg-elevated, Canvas); border: 1px solid var(--ui-stroke-secondary, GrayText);
  border-radius: 8px;
}
.hm-toolbar { top: 10px; left: 10px; display: flex; align-items: center; gap: 2px; padding: 3px; }
.hm-toolbar button { all: unset; cursor: pointer; padding: 4px 9px; border-radius: 5px; }
.hm-toolbar button[aria-pressed="true"] { background: var(--ui-accent, Highlight); color: Canvas; }
.hm-toolbar button:focus-visible, .hm-link:focus-visible, .hm-primary:focus-visible, .hm-pin:focus-visible {
  outline: 2px solid var(--ui-accent, Highlight); outline-offset: 1px;
}
.hm-divider { width: 1px; height: 16px; margin: 0 3px; background: var(--ui-stroke-secondary, GrayText); }
.hm-banner { top: 50px; left: 10px; right: 10px; max-width: 420px; display: flex; gap: 10px; align-items: center; justify-content: space-between; padding: 7px 10px; color: var(--ui-text-primary, CanvasText); }
.hm-note { bottom: 34px; left: 10px; padding: 4px 8px; max-width: calc(100% - 20px); }
.hm-error { color: var(--ui-text-primary, CanvasText); border-color: var(--ui-accent, Highlight); }
.hm-card { bottom: 34px; left: 10px; width: min(320px, calc(100% - 20px)); padding: 10px; display: grid; gap: 7px; }
.hm-summary, .hm-sent { margin: 0; }
.hm-summary { color: var(--ui-text-primary, CanvasText); }
.hm-title, .hm-pin-note, .hm-where { margin: 0; overflow-wrap: anywhere; }
.hm-title { font-size: 13px; font-weight: 600; color: var(--ui-text-primary, CanvasText); }
.hm-pin-note { color: var(--ui-text-primary, CanvasText); }
.hm-row { display: flex; gap: 6px; }
.hm-row input { flex: 1; min-width: 0; padding: 5px 7px; font: inherit; color: inherit; background: transparent; border: 1px solid var(--ui-stroke-secondary, GrayText); border-radius: 5px; }
.hm-primary { padding: 5px 10px; font: inherit; cursor: pointer; border: 0; border-radius: 5px; color: Canvas; background: var(--ui-accent, Highlight); }
.hm-links { display: flex; flex-wrap: wrap; gap: 12px; }
.hm-link { all: unset; cursor: pointer; justify-self: start; text-decoration: underline; color: var(--ui-text-tertiary, GrayText); }

.hm-lasso { position: absolute; inset: 0; z-index: 2; touch-action: none; }
.hm-lasso-point { cursor: pointer; }
.hm-lasso-area { cursor: crosshair; }
.hm-lasso svg { display: block; pointer-events: none; }
.hm-lasso polygon { fill: rgba(255, 122, 24, 0.18); stroke: #ff7a18; stroke-width: 2; }

.hm-pin { all: unset; position: absolute; top: 0; left: 0; cursor: pointer; width: 18px; height: 18px; }
.hm-pin-body { position: relative; display: block; width: 18px; height: 18px; }
.hm-dot { position: absolute; inset: 3px; border-radius: 50%; background: var(--hm-pin); border: 2px solid #fff; box-sizing: border-box; box-shadow: 0 1px 3px rgba(0, 0, 0, 0.45); }
.hm-pulse { display: none; position: absolute; inset: 0; border-radius: 50%; background: var(--hm-pin); }
.hm-map[data-mode="cinematic"] .hm-pulse { display: block; animation: hm-pulse 2s ease-out infinite; }
.hm-label { position: absolute; left: 21px; top: 50%; transform: translateY(-50%); max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding: 1px 5px; font-size: 11px; color: #14202a; background: rgba(255, 255, 255, 0.9); border-radius: 4px; pointer-events: none; }
.hm-map[data-mode="cinematic"] .hm-label { color: #d8fbf7; background: rgba(4, 18, 26, 0.85); }
.hm-map[data-many-pins="true"] .hm-label { display: none; }
.hm-map[data-many-pins="true"] .hm-pin:hover .hm-label, .hm-map[data-many-pins="true"] .hm-pin:focus-visible .hm-label { display: block; }
.hm-drop { animation: hm-drop 520ms cubic-bezier(0.2, 1.4, 0.4, 1) both; }

@keyframes hm-drop { from { opacity: 0; transform: translateY(-34px) scale(0.6); } to { opacity: 1; transform: none; } }
@keyframes hm-pulse { from { opacity: 0.55; transform: scale(0.7); } to { opacity: 0; transform: scale(2.6); } }
@media (prefers-reduced-motion: reduce) {
  .hm-drop { animation: none; }
  .hm-map[data-mode="cinematic"] .hm-pulse { animation: none; opacity: 0.25; }
}
`
