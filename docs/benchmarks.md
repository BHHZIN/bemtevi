# Historical evaluation results

These records cover different releases and methods. The [comparison protocol](comparison-protocol.md) defines future official comparisons.

## Interpreting the Hermes computer-use drawing benchmark

The [Hermes Agent program execution comparison](https://github.com/NousResearch/hermes-agent/pull/173479) reports a reference cat task in Excalidraw on a private Linux X11 display, GPT-6.3 Astra low, with 15 editable vector objects checked after reopening. The reported time moved from 337.3 s to 132.1 s with grouped execution and 18 model calls in both builds. This is a single trial per build, with different application, model and input backend from Bemtevi's Windows raster illustration trials. The report does not include a pixel-similarity score for the cat. A later prototype and follow-up timing used different revisions.

Hermes' [computer-use program worker](https://github.com/NousResearch/hermes-agent/blob/main/tools/computer_use/program_worker.py) runs a bounded QuickJS notebook to calculate geometry, retain local variables and enqueue UI primitives. Its [program execution and documentation](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/computer-use.md) describe bounded grouped actions, refreshes and local conditions. The public benchmark reports drawing through the application UI, with no direct document import. The primary transferable hypothesis is local grouping and computation of model-proposed geometry through the same guarded input surface, measured on an identical application, reference, model, effort and time budget. A model-independent speed comparison or a raster fidelity claim would require a separate paired evaluation.

- [Daily Windows tasks](daily-windows.md), [autonomous Terra tasks](terra-windows.md) and [background input/drawing](paint-comparison.md).
- Native WGC experiment on December 23, 2026 (25 measurements each, 1920×1080 to 1280×720 JPEG): GDI p50/p95 19.19/20.39 ms, WGC 8.37/9.04 ms. Round-trip median 23.98 vs 13.25 ms. WGC depends on compositor and D3D11 support. Raw data in benchmarks/2026-12-23-native-wgc-gdi.json.
- [Hermes CU task mirror](hermes-bench.md) recorded one Paint completion, eight rubric criteria, 118.52 seconds and 20 model calls.
- [Reflex Bench](reflex-bench.md) recorded all 18 successes across three short-task profiles. Median times were 23.5, 15.1 and 15.4 seconds.
- See the [detailed original chronology](https://github.com/BHHZIN/bemtevi/blob/98ed33d/docs/benchmarks.md) and machine-readable records in benchmarks/.

## Earlier native core measurements (v0.9.0, December 21, 2026)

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

These are local native-capture measurements. The MCP host receives fresh observations in ordinary tool responses.

### Real Dive task (planner loop, `opencode-go:deepseek-v4.1-flash`, mode auto, native core)

Goal: Open Notepad, type a fixed test sentence in Portuguese about the Rust core and live stream, then stop.

- Result: **done** in 4 turns / 4 commands (`open notepad` → `focus "Untitled - Notepad"` → `type #2 "…"` → `done`), 2 reactive replans.
- `open`/`focus`/`type` all passed the policy gate in `auto`; the typed text was verified on screen by the planner.
- Observation clocks inside the run: capture **33–44 ms**, UIA **133–741 ms**, 120 → 33 elements as the window simplified.
- Planner TTFT: **1.87–2.30 s** per turn; first action = first line (single-line plans).

## UI / input feel (v0.12.0)

Reference: Skydive's "fast mode" in the xQc stream (`docs/research/skydive-xqc-stream-analysis.md`): model speed and mouse
speed maxed out, "Okay, you're very fast. I like it." (11:29), plus the on-screen typewriter response bubble. Measured locally
on Windows 11 with Python timing loops (mouse sends stubbed only for the glide/type measurement; sleep/1 ms timers real):

| Metric | v0.11.1 | v0.12.0 (measured) | Notes |
|---|---|---|---|
| Pointer glide 120 px | 190 ms fixed | **85 ms** (computed 90 ms) | `glide_duration_ms`: 68 + 0.18 × distance, clamp 70–190 ms |
| Pointer glide 400 px | 190 ms fixed | **132 ms** (computed 140 ms) | short hops snap, long jumps stay readable |
| Pointer glide 1000 px | 190 ms fixed | **182 ms** | cap `safety.smooth_mouse_ms` 190 |
| Click hold | 0 ms (same SendInput batch) | **12 ms** separated down/up | more reliable for apps that ignore zero-hold clicks; same total as before |
| Drag (short path) | ~590 ms (190 + 50 + 320 + 40) | **~300–360 ms** | pre-glide 90 ms + 20 ms + 200–360 ms + 20 ms |
| Type 100 chars | 1500 ms (15 ms/char) | **1220 ms** (12 ms/char, ~82 cps) | abortable mid-string on takeover; config `safety.type_interval_ms` |
| `press ctrl+s` | ~43 ms | **~26 ms** | hold 18 ms, 4 ms modifier sleeps, no duplicated keyup |
| Scroll 3 notches | ~110 ms | **~60 ms** | 12 ms settle + 16 ms/notch |
| Overlay cursor glide default | 260 ms | **160 ms** | `overlay.cursor_ms` |
| Popup event pump while busy | 40 ms ticks | **16 ms ticks** + delta coalescing | text/status/cursor latency |
| OpenCode engine prepare (warm) | copies plugin dir each turn (cold ~17 ms+) | **2.7 ms** (stamp cache) | `prepare_opencode_engine` |
| RemoteHud per HUD message | 2 connections + 1 status probe | 1 connection after first (4 s fast path) | status probe skipped while popup alive |

Live verification (popup with `BEMTEVI_CAPTURE_DEBUG=1` for screenshots, engine OpenCode in bemtevi mode): presence orb window
`150×80` at top-center while busy; caption window grows from `185×42` to full width with typewriter caret; `bemtevi_act` produced
a dark callout with amber badge + amber cursor pill, and the engine used `bemtevi_observe`/`bemtevi_act` (not open-computer-use).
The response bubble and orb are independent topmost Tk Toplevels, excluded from captures in normal mode and click-through.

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
