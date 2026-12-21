# Benchmarks — bemtevi v0.9.0 (2026-12-21)

Reproducible local measurements. **No Skydive multiplier claims** — only bemtevi's own numbers, commands and
the caveats that come with them. Raw JSON: [`docs/benchmarks/2026-12-21-native-v0.9.0.json`](benchmarks/2026-12-21-native-v0.9.0.json).

## Machine / method

- Windows 11 Pro build 26300, AMD Ryzen 7 9800X3D, 47 GB RAM, 2× 1920×1080 monitors (primary at 0,0).
- 1280 px capture width unless noted, JPEG quality 72, cursor marker on, `observe` includes UIA (`max_elements=120`).
- `bemtevi bench -n 12 --compare --json` → pure-Python path (`BEMTEVI_NATIVE=0`) and the Rust core
  (`bemtevi-core 0.9.0`, GDI `BitBlt` + area-average downscale + `jpeg-encoder`) measured back to back.
- Stream measured with the native core in `mode="all"` for 2 s per setting (every frame a real capture + JPEG).
- UIA timing depends heavily on the foreground app and on how many elements it exposes.

## Results (ms, p50 / p95)

| Stage | Python path | Rust core (`bemtevi-core`) |
|---|---:|---:|
| Capture (GDI/DIB + downscale to 1280×720) | 51.0 / 70.9 (mss + Pillow, includes JPEG) | **25.9 / 27.3** |
| JPEG encode (1280×720, q72, ~152 KB) | — (inside capture) | **8.0 / 8.7** |
| Capture + JPEG total | 51.0 / 70.9 | **34.1 / 35.2** |
| UIA tree (`max_elements=120`) | 35.0 / 81.5 (light Notepad window) | 175.1 / 193.7 (Chromium window, 72 elements) |
| Full `observe()` (capture + UIA + windows) | 88.9 / 181.6 | see raw JSON (UIA dominates) |

UIA is the variable stage: on the light Notepad window the Python path measured 35 ms; on a heavy Chromium/X
window both paths take 100–300 ms (the native core skips offscreen/unnamed nodes early with `FindAll(Subtree)` +
lazy `GetCurrentPropertyValue`). The UIA pair above is **not** like-for-like: different windows were in front.

### Live stream (`bemtevi-core stream_start`, every frame captured + JPEG-encoded)

| Target | Width × height | Quality | Measured fps | Frame time p50 / p95 |
|---:|---|---:|---:|---:|
| 30 fps | 768 × 432 | 68 | **30.1 fps** (61 frames in 2.03 s) | 28.0 / 33.5 ms |
| 30 fps | 960 × 540 | 66 | **29.9 fps** (60 frames in 2.01 s) | 28.4 / 36.6 ms |
| 15 fps | 1280 × 720 | 72 | **15.0 fps** (30 frames in 2.01 s) | 35.6 / 45.4 ms |

The Live engine does **not** send 30 frames/s to the model. Local capture runs at up to 30 fps; upstream pacing is
adaptive and provider-capped (idle keyframes + motion bursts, `max_video_fps`: Gemini 2, Qwen 2, OpenAI Realtime 0
in this adapter; the offline `fake:` backend accepts up to 30 fps so tests can exercise the stream).

### Real Dive task (planner loop, `opencode-go:deepseek-v4.1-flash`, mode auto, native core)

Goal: “Abra o Bloco de Notas (notepad) e escreva exatamente: Ola! bemtevi 0.9 com nucleo Rust e stream ao vivo. Depois pare.”

- Result: **done** in 4 turns / 4 commands (`open notepad` → `focus "Untitled - Notepad"` → `type #2 "…"` → `done`), 2 reactive replans.
- `open`/`focus`/`type` all passed the policy gate in `auto`; the typed text was verified on screen by the planner.
- Observation clocks inside the run: capture **33–44 ms**, UIA **133–741 ms**, 120 → 33 elements as the window simplified.
- Planner TTFT: **1.87–2.30 s** per turn; first action = first line (single-line plans).

## Reproduce

```powershell
uv sync --extra dev
uv run bemtevi bench -n 12 --compare --json
uv run bemtevi bench --compare            # human-readable, includes native stream
cargo test --release  --manifest-path native/bemtevi-core/Cargo.toml
cargo build --release --manifest-path native/bemtevi-core/Cargo.toml
```

## Caveats / honest limits

- GDI `BitBlt` from the desktop costs ~12–20 ms on this machine (some displays/remote sessions are slower). The
  native core removes Python/Pillow overhead and gets capture+JPEG to ~34 ms at 1280×720; a
  `Windows.Graphics.Capture`/DXGI path is the next step (tracked in `docs/research/competitors-deep-dive.md`).
- UIA cost scales with the foreground app's tree; the native path is typically 1.5–2.5× faster on heavy Chromium
  windows in our measurements, and similar on tiny windows.
- `bemtevi bench` numbers are local latency, not task success. Task success/cost numbers should be published from
  `evals/` runs separately; do not present local latency as a model-quality benchmark.
