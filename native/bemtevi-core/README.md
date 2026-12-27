# bemtevi-core

Native speed core for bemtevi (Rust, Windows-first): screen capture, JPEG, UIA,
windows, live frame stream, diff and synthetic input.

## Build & test (Windows)

Use a Developer PowerShell for Visual Studio with MSVC and stable Rust on PATH.
From the repository root, run the packaging script. It tests the crate, remaps
local paths in panic locations and checks the executable before bundling it.

```powershell
.\scripts\build-native.ps1
```

## Protocol

JSON lines on stdin, framed responses on stdout (`src/protocol.rs`).

- `capture` accepts `"backend": "gdi" | "wgc"`. `wgc` is opt-in and uses
  Windows.Graphics.Capture with a cached D3D11 frame-pool session per monitor
  (`src/wgc.rs`); any WGC error is reported to the caller, which can fall back to GDI.
- Input commands (SendInput, `src/input.rs`): `input_move {x,y}`, `input_click {x,y,button,count}`,
  `input_scroll {x,y,dx,dy}`, `input_key {keys}` (e.g. `ctrl+s`), `input_type {text}`.
- UIA: `uia`, `validate` (`src/uia.rs`).

## Measured: GDI vs WGC capture (2026-12-23)

Monitor 1920x1080, output 1280x720 JPEG q72, 25 runs each, same process, warm WGC session.
Raw JSON: `docs/benchmarks/2026-12-23-native-wgc-gdi.json`.

| backend | capture p50 | capture p95 | roundtrip p50 | roundtrip p95 | encode p50 |
|---|---:|---:|---:|---:|---:|
| gdi | 19,19 ms | 20,39 ms | 23,98 ms | 27,49 ms | 4,55 ms |
| wgc | **8,37 ms** | **9,04 ms** | **13,25 ms** | **16,31 ms** | 4,48 ms |

WGC is ~2,3x faster at p50 and p95: the frame pool is polled without waiting (the
last readback is reused when no new frame is ready, at most one frame interval
stale) and the staging texture is cached.
