# bemtevi on Linux (experimental, X11)

The Linux desktop backend (`src/bemtevi/core/linux.py`, `LinuxDesktop`) is experimental but was
verified end-to-end inside **WSL2 + WSLg** on 2026-12-23.

## What works

- Capture via `mss`/Pillow, monitor enumeration.
- Input via XTEST (`libXtst`/`libX11` loaded with ctypes): mouse move/click/scroll, keyboard with
  shift detection, keysym→keycode mapping and a spare-keycode remap for unmapped keysyms.
- Foreground window via `_NET_ACTIVE_WINDOW` (fallback `XGetInputFocus`), window listing via
  `_NET_CLIENT_LIST`/`XQueryTree`, `focus_hwnd` via `XRaiseWindow` + `XSetInputFocus`, `open` via
  `xdg-open`.
- `create_desktop()` selects `LinuxDesktop` on `linux`/`linux2`.

## Verified run (WSL2, Ubuntu 24.04, WSLg, Firefox)

The executor, in `auto` mode, focused the browser, clicked the task input, typed
`BEMTEVI-42` and clicked ENVIAR; the local task server recorded:

```json
{"t": 1798042974806, "code": "BEMTEVI-42", "ok": true}
```

## Limitations

- **X11 only** (or XWayland). Wayland-only compositors are not supported yet; there is no
  portal/PipeWire capture path.
- No AT-SPI element tree yet: `observe` returns the foreground window with an empty element list,
  so use coordinates or window focus instead of `#N`.
- Under WSLg's XWayland, `mss` root-window capture can come back black; window-targeted capture
  and coordinate actions still worked. Prefer a normal X11 session for screenshots.
- Global hotkeys/input hooks are Windows-only; on Linux the confirmation uses the popup/pill.
- Voice is optional (`--extra voice`, needs PortAudio).

## Install

From a clone:

```bash
uv sync --extra dev
uv run bemtevi --help
```

No Linux-specific extra is needed; X11 client libraries come from the distribution
(`libx11-6`, `libxtst6`). On a Wayland-only desktop, run the app under XWayland.
