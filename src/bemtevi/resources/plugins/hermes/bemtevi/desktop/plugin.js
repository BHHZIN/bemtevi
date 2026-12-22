/**
 * bemtevi — Hermes Desktop half: status-bar button + palette command that open the floating bemtevi
 * app connected to this Hermes profile. bemtevi then drives an internal Hermes session in that
 * profile; the user only interacts with the bemtevi bar/overlay.
 */
import { cn, haptic, host, PALETTE_AREA, STATUSBAR_AREAS } from '@hermes/plugin-sdk'
import { jsx } from 'react/jsx-runtime'

const ID = 'bemtevi'

async function openBemtevi(ctx) {
  try {
    const cwdAtom = host && host.state && host.state.cwd
    const profileAtom = host && host.state && host.state.profile
    const cwd = cwdAtom && typeof cwdAtom.get === 'function' ? cwdAtom.get() : ''
    const profile = profileAtom && typeof profileAtom.get === 'function' ? profileAtom.get() : ''
    const res = await ctx.rest('/open', { method: 'POST', body: { cwd: cwd || '', profile: profile || '' } })
    if (res && res.ok === false) {
      host.notify({ kind: 'error', message: 'bemtevi: ' + (res.error || 'não consegui abrir') })
    } else {
      host.notify({ kind: 'success', message: 'bemtevi aberto — interaja pela barra flutuante' })
    }
  } catch (err) {
    host.notify({ kind: 'error', message: 'bemtevi: ' + (err && err.message ? err.message : String(err)) })
  }
}

function BemteviChip(props) {
  return jsx('button', {
    type: 'button',
    title: 'Abrir o bemtevi conectado a este perfil do Hermes',
    className: cn(
      'inline-flex h-full items-center gap-1 px-1.5 text-[0.6875rem] transition-colors',
      'text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground'
    ),
    onClick: () => {
      haptic('tap')
      openBemtevi(props.ctx)
    },
    children: 'bemtevi',
  })
}

export default {
  id: ID,
  name: 'bemtevi',
  register(ctx) {
    ctx.register({
      id: 'chip',
      area: STATUSBAR_AREAS.right,
      order: 160,
      render: () => jsx(BemteviChip, { ctx }),
    })
    ctx.register({
      id: 'open',
      area: PALETTE_AREA,
      data: {
        id: 'bemtevi.open',
        label: 'bemtevi: abrir o agente flutuante',
        keywords: ['bemtevi', 'desktop', 'computer use', 'agente'],
        run: () => {
          haptic('tap')
          openBemtevi(ctx)
        },
      },
    })
  },
}
