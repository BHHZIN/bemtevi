/** Floating bar launcher for Hermes Desktop. No separate React runtime or build step. */
import { haptic, host, PALETTE_AREA } from '@hermes/plugin-sdk'
import { useState, useSyncExternalStore } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

// Same 100-unit drawing as bar_ui.app_icon and the embedded MCP card.
function Bird() {
  return jsxs('svg', {
    viewBox: '0 0 100 100',
    width: 18,
    height: 18,
    fill: '#101A29',
    'aria-hidden': true,
    focusable: false,
    style: {
      flex: 'none',
      borderRadius: '50%',
      background: 'radial-gradient(circle at 38% 29%, #FFF1BC, #FFBF36 46%, #ED921C 94%)',
    },
    children: [
      jsx('circle', { cx: 50, cy: 50, r: 48, fill: 'none', stroke: '#101A29', strokeWidth: 5 }),
      jsx('path', { d: 'M13 71 34 57 26 52 42 51 53 41 65 36 76 44 89 48 75 51 66 60 57 66 48 69 36 69 21 79 27 68Z' }),
      jsx('circle', { cx: 64, cy: 45, r: 12 }),
      jsx('path', { d: 'M36 60 18 27 34 32 47 39 56 48 59 53 53 60 45 62Z' }),
      jsx('path', { fill: '#FFFDF3', d: 'M46 51 57 41 64 38 71 39 74 42 65 42 57 45Z' }),
      jsx('circle', { fill: '#FFFDF3', cx: 67, cy: 46, r: 1.9 }),
      jsx('path', { fill: '#FFF4D7', d: 'M39 63 54 60 62 55 66 52 74 51 67 58 58 63 48 65Z' }),
    ],
  })
}

function BemteviChip({ launcher }) {
  const pending = useSyncExternalStore(launcher.subscribe, launcher.snapshot)
  const [hovered, hover] = useState(false)
  const [focused, focus] = useState(false)
  const label = pending ? 'Solicitando abertura do bemtevi' : 'Abrir a barra flutuante do bemtevi'
  return jsxs('button', {
    type: 'button',
    title: label,
    'aria-label': label,
    'aria-busy': pending,
    'aria-disabled': pending,
    onClick: launcher.open,
    onMouseEnter: () => hover(true),
    onMouseLeave: () => hover(false),
    onFocus: () => focus(true),
    onBlur: () => focus(false),
    style: {
      display: 'inline-flex', alignItems: 'center', height: '100%', gap: 5, padding: '0 7px',
      fontSize: '0.75rem', fontWeight: 600, whiteSpace: 'nowrap', borderRadius: 6,
      color: 'inherit', cursor: pending ? 'progress' : 'pointer',
      background: hovered || focused ? 'var(--chrome-action-hover, #FFBF3624)' : 'transparent',
      outline: focused ? '2px solid currentColor' : undefined, outlineOffset: -2,
    },
    children: [jsx(Bird, {}), pending ? 'Abrindo…' : 'bemtevi'],
  })
}

// Synchronize the status bar and palette even if the user activates both before React renders.
function createLauncher(ctx) {
  let pending = false
  const listeners = new Set()
  function setPending(value) {
    pending = value
    listeners.forEach(update => update())
  }
  return {
    snapshot: () => pending,
    subscribe(update) {
      listeners.add(update)
      return () => listeners.delete(update)
    },
    async open() {
      if (pending) return
      setPending(true)
      const started = performance.now()
      let accepted = false
      try {
        haptic('tap')
        // The gateway selects the profile. Only the working directory is needed by /open.
        const cwd = host.state?.cwd?.get?.()
        const response = await ctx.rest('/open', {
          method: 'POST', timeoutMs: 12000, body: typeof cwd === 'string' && cwd ? { cwd } : {},
        })
        accepted = response?.ok === true
      } catch {
        // Never render transport errors, paths or a raw gateway response.
      } finally {
        // The gateway can acknowledge process creation between the two clicks of a double click.
        const remaining = 600 - (performance.now() - started)
        if (accepted && remaining > 0) setTimeout(() => setPending(false), remaining)
        else setPending(false)
      }
      host.notify(accepted
        ? { kind: 'success', message: 'Abertura do bemtevi solicitada. Confira a barra flutuante.' }
        : { kind: 'error', message: 'Não consegui confirmar a abertura do bemtevi. Confira a barra e tente novamente.' })
    },
  }
}

export default {
  id: 'bemtevi',
  name: 'bemtevi',
  register(ctx) {
    const launcher = createLauncher(ctx)
    ctx.register({
      id: 'chip',
      area: 'statusBar.right',
      order: 160,
      render: () => jsx(BemteviChip, { launcher }),
    })
    ctx.register({
      id: 'open',
      area: PALETTE_AREA,
      data: {
        id: 'bemtevi.open',
        label: 'bemtevi: abrir o agente flutuante',
        keywords: ['bemtevi', 'desktop', 'computer use', 'agente'],
        run: launcher.open,
      },
    })
  },
}
