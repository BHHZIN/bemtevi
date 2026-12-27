# bemtevi on macOS (experimental)

bemtevi is Windows-first. macOS support is in progress: the platform-neutral core runs,
while parts of the desktop backend are still Windows-only. CI on `macos-latest` is the
guarantee mechanism for the parts covered below. **This guide was written from a Windows
machine and was not verified on real Mac hardware.**

## Install

Requires Python 3.11–3.13 (3.12 is what CI uses).

From a clone of the repo:

```bash
uv sync --extra dev --extra macos
uv run bemtevi --help
```

Or, once a release is published:

```bash
uv tool install "bemtevi[macos]"
```

- `macos` pulls `pyobjc-framework-Quartz` and `pyobjc-framework-ApplicationServices` (only on macOS).
- `pywin32` and `uiautomation` are marker-excluded on macOS, so no Windows packages are installed.
- Voice is optional and cross-platform: `uv sync --extra voice` (needs PortAudio: `brew install portaudio`).

## Permissions (System Settings → Privacy & Security)

| Permission | Needed for |
| --- | --- |
| Screen Recording | capturing the screen (`mss`/Quartz) |
| Accessibility | moving the mouse, clicking and typing into other apps |
| Microphone | voice input with the `voice` extra |
| Input Monitoring | global hotkeys, once the macOS backend supports them |

CI cannot grant any of these, so permission-dependent behavior is never tested there.

## What works today

- The platform-neutral core: config, agent loop and brain providers, policy engine,
  MCP server, journal/history, and CLI commands that do not touch the desktop.
- Screen capture through `mss` (after granting Screen Recording).
- The macOS desktop backend (`src/bemtevi/core/macos.py`, `DarwinDesktop`): `mss` capture,
  Quartz mouse/keyboard input, Accessibility element enumeration (degrades gracefully when
  the permission is missing), AppKit window activation when `pyobjc-framework-Cocoa` is
  present, `open` and clipboard via `pbcopy`/`pbpaste`. `create_desktop()` selects it on
  darwin and the Windows backend on win32.
- Voice capture and speech-to-text with the `voice` extra (`sounddevice` + `faster-whisper`).
- The Tk HUD tests skip gracefully when no window server/display is available.

## What is still Windows-only

- UI Automation element tree, background control (Win32 messages), window activation and
  focus handling details (the macOS backend has AX + AppKit equivalents, but they are not
  feature-parity).
- Global hotkeys and low-level input hooks (`SetWindowsHookEx`); on macOS `InputMonitor`
  is a documented no-op.
- Popup/tray integration, capture exclusion, cursor hiding and DPI helpers built on Win32.
- Text-to-speech (Windows SAPI).
- The `bemtevi-core` native executable.

## CI coverage

`.github/workflows/ci.yml` runs a matrix of `windows-latest`, `macos-latest` and
`ubuntu-latest` with Python 3.12:

```bash
uv sync --extra dev          # + --extra macos on macOS, + --extra voice on Windows
uv run ruff check src tests
uv run pytest -q
```

The macOS job proves the package installs and the test suite runs headless. It does **not**
grant privacy permissions, capture a real screen, use a microphone, or replace manual
testing on a Mac.

## Troubleshooting

- `ValueError: _type_ 'v' not supported` on import: fixed in 0.23.1 by guarding
  `ctypes.wintypes` behind `sys.platform == "win32"` in `winapi`/`act`/`background`/`hooks`;
  update if you see it on an older checkout.
- Missing Accessibility permission: elements are not enumerated and the backend returns the
  foreground window with a clear hint instead of failing.
- Tk tests skip when there is no display; use a desktop session to run them.
