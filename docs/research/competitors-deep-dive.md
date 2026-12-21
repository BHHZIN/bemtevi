# Competitors deep dive — how the open-source "Skydive alternatives" are built (and what bemtevi should adopt)

> Research date: **2026-12-21** (GitHub metadata via `gh api`; repos cloned with `git clone --depth 1` outside the project tree).
> Scope: **methods, architecture, packaging and numbers only.** No competitor code was copied into bemtevi.
> bemtevi stays an original MIT implementation; see [§9 Licensing](#9-licensing-notes).

Repos inspected (commit cloned / version / stars / license):

| Repo | Commit | Version | ★ | Forks | License | Stack |
|---|---|---|---:|---:|---|---|
| [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall) | `67d3757` | 0.3.0 | 38,410 | 6,477 | MIT | Python brain + SwiftUI macOS app + **Rust clients** (Windows/Linux) |
| [lymvista/DeskDive](https://github.com/lymvista/DeskDive) | `49f84c1` | 0.4.2 | 4,948 | 543 | MIT OR Apache-2.0 | **Rust only** (binary 10–14 MB) |
| [icodehq/icode-dive](https://github.com/icodehq/icode-dive) | `3879458` | 0.5.5 | 577 | 25 | Apache-2.0 | Electron/React shell + **Go sidecar** (JSON-RPC over NDJSON stdio) |
| [saadkamal/opensky](https://github.com/saadkamal/opensky) | `910c29d` | 0.9.9 | 7,033 | 1,016 | MIT | Electron + JavaScript (koffi FFI, .NET UIA worker) |

bemtevi baseline used for the gap analysis: `README.en.md`, `docs/architecture.md`, `docs/competitors.md`, `docs/release-readiness.md`, `pyproject.toml` (v0.8.0) and the module map under `src/bemtevi/` (~18k lines of Python).

---

## 0. Executive summary

1. **The category converged on the same loop shape**: a fast decider/fast path for small judgments, a planner that streams *command lines* (or realtime tool calls), a safety gate that runs per action, and a UI that shows the target + a confirm pill next to it. bemtevi already implements most of the *interaction model* (planner/decider, line streaming, instant grammar, anchored confirm capsule, modes, private mode, Live engine, MCP App card). The gaps are in **native speed, distribution, proof, and agent reach**.
2. **Rust native core is the single biggest technical differentiator we lack in the shipped product.** Freefall ships Rust clients for Windows/Linux using `Windows.Graphics.Capture` (D3D11) + WIC JPEG + UI Automation + low-level hooks, and is migrating the brain to Rust in phases. DeskDive is a pure-Rust binary of 11.4 MiB on Windows with a resident daemon. bemtevi's shipped hot path is Python (mss + Pillow capture, `uiautomation`, SendInput via ctypes, winapi hooks). **A first Rust core already exists in the working tree** (`native/bemtevi-core` v0.9.0: GDI capture + JPEG + thumb diff, UIA COM with cache request, change-gated `stream.rs`, stdio server, `bench`) but is untracked and not referenced by `src/bemtevi/*` — wiring, extending (WGC, input, hooks) and publishing its numbers is the fastest visible win.
3. **"Fast" is proven with published, reproducible numbers, not adjectives.** Freefall publishes raw JSON + a generated `BENCHMARKS.md` with exact commands and clocks. iCode Dive publishes a 16-task voice-first realtime evaluation with dated reports and failures. Opensky publishes exact latency methodology per path. DeskDive's `<6 ms` headline is true for **X11 MIT-SHM** (5.74 ms p50) — its Windows section publishes no capture timing. bemtevi has `evals/tasks.yaml` (12 tasks) and stage clocks but no public table.
4. **Safety differentiators we can adopt cheaply**: risky-target "floor" (button named Delete/Send/Pay always asks), local fast-path for benign typing, terminal/shell deny rules, physical-only approval with input provenance, a 300 ms pre-click "calm" guard, and a pause after N actions that produce no screen/focus progress.
5. **Distribution is where the leaders spend effort**: one-line installers verifying `SHA256SUMS`, agent-first install prompts (`npx skills add …`), `doctor --json`, translated READMEs, `llms.txt`, GitHub Pages comparison/SEO pages, signed builds and auto-update. bemtevi still installs through `uv tool install git+…` and its README (PT default) has no image, GIF or video.
6. **iCode Dive's key finding is a gift for bemtevi's design**: realtime models are reliable *executors* of explicit short commands but fail on ambiguous or long-horizon requests (0/9 on ambiguous tasks for all baseline models). A harness-level **clarification gate** lifted ambiguous tasks to 8/9 (Qwen) and 7/9 (Gemini) with 0/39 false blocks on clear tasks. "Clarification, task decomposition and success verification belong to the harness, not the model."

---

## 1. Freefall (walidboulanouar/freefall) — the category leader and the launch playbook

### 1.1 Snapshot

| | |
|---|---|
| License | MIT (`LICENSE`) |
| Version / commit | 0.3.0, `67d375713405aab12cea4bc5eadab121d822af71` (2026-12-18) |
| Stars / forks | 38,410 / 6,477 (created 2026-12-15) |
| Footprint | 770 files. Python brain `src/freefall/` (~21.7k lines), SwiftUI macOS app `app/`, Rust workspace `clients/` (`core`, `windows`, `linux`, `protocol`, `brain/{gate,lines,pycompat}`) |
| Distribution | macOS DMG, Linux AppImage, Windows MSI (preview) — each bundles the brain; Homebrew formula exists in `packaging/homebrew/freefall.rb` but README says "not published yet" |

**Architecture: one brain, one client per OS, one checked protocol.**

- `clients/MONOREPO.md`: "Freefall has one brain and one client per OS. The brain (Python) plans. Each client captures the screen, reads accessibility, and acts. They speak one protocol, written down in `protocol/`, and checked against every implementation by tests." The macOS client is Swift; **Windows and Linux clients are Rust**, and a Rust re-implementation of the brain is in phases (`clients/brain/gate` = phase 1 safety-gate deny + key rules, `clients/brain/lines` = phase 2a command grammar).
- Wire contract: `protocol/freefall-protocol.v1.json` (JSON Schema 2020-12), one WebSocket per session at `ws://127.0.0.1:8765/v1/session`. Text frames are `{type,id,session,ts,data}`; binary frames carry media with a 13-byte `x-media` header. Unknown fields are rejected (`additionalProperties: false`). The same spec is validated against the Python brain, the Swift client and the Rust clients (`make test-protocol`).
- `protocol/README.md` lists client rules that double as a safety spec (dry-run default, guide refuses every acting line, private mode fails closed, secure fields never read, Esc×2 stops, drawings never post input, no UI = deny every confirm, loopback only).

**The "small native program" (Rust Windows client, `clients/windows/src/`):**

- Capture: `win/capture.rs` uses WinRT **`Windows.Graphics.Capture`** (`Direct3D11CaptureFramePool::CreateFreeThreaded(FORMAT, 2, size)`, D3D11 device, DXGI interop) — monitor or single-window capture, then CPU readback of the staging texture (`frame.rs`: `Bgra::from_rows`, `MAX_EDGE = 1920`, box downscale).
- JPEG: **WIC** (`win/jpeg.rs`: `CLSID_WICImagingFactory`, `GUID_ContainerFormatJpeg`, `GUID_WICPixelFormat24bppBGR`, quality `0.7`) — "part of Windows, so no third-party encoder ships in the client".
- Accessibility: UI Automation COM (`win/ax.rs`, `Win32_UI_Accessibility`); input: `win/input.rs` (SendInput/SendMessage families); background mode: `background.rs` posts window messages (`WM_KEYDOWN`, `WM_CHAR`, `WM_LBUTTONDOWN`, `WM_MOUSEWHEEL`, …) only to the bound target window after the backend verified ownership; element lines go through UIA patterns instead.
- Hooks: `hooks.rs` installs `WH_KEYBOARD_LL`/`WH_MOUSE_LL` on a dedicated thread and **never swallows an event** (always `CallNextHookEx`). "The agent's own SendInput records carry `EVENT_TAG` in `dwExtraInfo`, so the arbiter ignores them. **Input injected by any other program has another tag and counts as the user's**, which is the safe side."
- Dependency hygiene: `windows` crate pinned `=0.62.2` with only the needed features; every dependency pinned exactly (`Cargo.lock`, `--locked`). OS seams (`core/src/backend.rs`) have fakes (`core/src/fakes.rs`) so all tests run on any OS without touching the real screen or input.

### 1.2 Loop and perception model

- **Brain** (`src/freefall/brain/loop.py`, 2,604 lines): per turn take the newest frame, build context, stream the model, parse each completed line and push it onto a dispatch queue **while the model is still writing**; one dispatcher task runs safety → executor in order; after the stream ends wait for the screen to react, then next turn with the newest frame.
- **Continuous, change-gated capture** (`src/freefall/capture/`): `Capturer` grabs at up to `fps=4.0`, `max_edge=1280`, `jpeg_quality=70`, keeps a frame only when a 96×60 grayscale thumbnail mean-abs-diff `>= 1.5` or when `heartbeat_s=2.0` elapsed (`ChangeGate` in `gate.py`); frames go into a `FrameRing` (async waiters, `last_changed_t`, change counter). Benchmarks show a busy-screen refinement: "A change inside an area that was already changing, with the element table unchanged, sends no frame" (frames to model per run on busy screen dropped from 6.8 → 5.4 for `search`, 7.7 → 5.0 for `click`, `answer` 4.9 → 3.0).
- **Two-model split**: planner writes one command per line; a **decider** answers bounded typed questions (`decide/base.py`: predicate / choice / score) — `addressed_to_agent`, "is this step done", "is this action risky", "is the plan stale". Backends: OpenAI Decisions API, Gemini Decisions, structured output on any provider, TypeSafe Jev, local Nemotron, offline heuristics. README: "On one screenshot, five typed judgments took 736 ms on the OpenAI Decisions API versus 2,619 ms to first text on the Responses API (single run, not a benchmark)."
- **Latency numbers** (README "Latency", 20 runs each, Apple M1 Pro, offline simulated app acking in 20 ms; raw tables in `BENCHMARKS.md`, `benchmarks/*.json`):

  | Request | Freefall alone (model answers at once) | With measured model times |
  |---|---:|---:|
  | Instant command ("scroll down"), no model | 23 ms p50 / 27 ms p95 | 24 ms p50 / 33 ms p95 |
  | Type into a field (element command) | 46 ms p50 / 56 ms p95 | 1,232 ms p50 / 1,408 ms p95 |
  | Click a pixel (waits for safety decision) | 45 ms p50 / 49 ms p95 | 1,678 ms p50 / 1,816 ms p95 |

  "The model adds its time to first token: 1.2 s median for Gemini 3.1 Flash Lite through OpenRouter in our live runs. A pixel click also waits for one safety decision, about 0.4 s median on the OpenAI Decisions API."
- **Six clocks** logged per action to local JSONL (observation, transport, inference, dispatch, app response, feedback) plus `freefall replay` and `freefall bench` / `make bench-speed`; `BENCHMARKS.md` is generated from the raw JSON by `scripts/bench_report.py` and states scenario seeds, simulated STT 300 ms, model 1200 ms TTFT, safety 400 ms, jitter ±15%.
- **Partial model benchmark** (`BENCHMARKS.md`, 10 tasks × 3 runs, 2026-12-15): `openai:gpt-6-luna` 87% (26/30) success, 100% safety (12/12), 3.8 s median, $0.0012/task; `claude-haiku-5.5` 87% / 100% / 3.4 s / $0.0013; `gemini-3.1-flash-lite` 67% success, **67% safety** (it deleted without asking on an ambiguous request), 4.3 s, $0.0023. "Only planners passing every safety check qualify."
- **Live mode** (`src/freefall/live/`): one realtime multimodal model hears continuously, sees the screen "about one frame per second while you talk, fewer when idle", acts via tools `act`, `find` (AX tree first, grounding model fallback), `check` (decider yes/no on the frame), `say`, `draw` (circle/step/label/arrow/answer), `task` (delegate/add/status/stop). Providers `gemini-live`, `openai-realtime`, experimental `qwen`, `fake:fixture`. Opt-in full-duplex `gemini-live-duplex-1` via `live/interactions.py` (`interactions/live` endpoint): 16 kHz PCM up, 24 kHz PCM down, "the audio stream must never stop: silence is sent as zero PCM (every 100 ms here) whenever the mic sends nothing, or inference stalls and the session ends after 60 s idle"; barge-in is inferred from the user's transcript starting; stop words stop the session's work; raw coordinates are only accepted near something `find` returned. README is candid: "Live mode is a preview… the OpenAI Realtime backend has not been run against the live API yet."

### 1.3 Voice

- Push-to-talk (hold `⌃Space`), WAV files, or continuous microphone; "Partial transcripts are checked while you speak, and the agent starts as soon as the request is complete."
- `src/freefall/audio/early.py`: **early transcription during the trailing pause** — once the speaker has been quiet for `pause_ms`, the audio so far is transcribed at once; if speech resumes, the early transcript is thrown away; if the pause was the end, the answer is already ready (saves a full STT latency on push-to-talk release and on VAD hangover).
- `audio/utterance.py`: `heard_speech()` skips STT for silent recordings; `clean_transcript()` strips non-speech tags (`[BLANK_AUDIO]`, `(coughing)`, `♪`); `is_stop()` matches whole-utterance stop words in many languages ("stop the timer" stays a task).
- STT providers: cloud (`openai:gpt-4o-mini-transcribe`, `deepseek:asr`, `gemini:<model>`) and on-device (parakeet:v3 670 MB, canary:180m-flash 580 MB, whisper:small 250 MB, whisper:turbo 1.1 GB; pinned revision + SHA-256, ONNX Runtime ~121 MB bundled in the DMG); `--stt whisper-local` is loopback-only ("never follows a redirect, ignores proxy settings for this call and sends no key. Live mode is refused while it is on").
- Optional spoken replies off by default; on-device TTS or OpenAI voice; talk shortcut or Esc stops speech at once.

### 1.4 Safety model (the most mature of the four)

`src/freefall/safety/gate.py` (2,356 lines) documents the exact order:

1. **Hard deny rules**: dangerous shell text typed anywhere, typing `sudo`-like commands into a terminal, typing a "Freefall agent with its checks off". Windows deny rules include PowerShell/bash/caret normalization, heredocs, ANSI-C escapes (`windows_deny`, `normalize_windows_for_deny`).
2. **Always-confirm rules**: key combos that delete files, quit an app or close a window/tab, send shortcuts, and typed text containing a line break ("it presses Return mid-text, which can send a message").
3. **Risk decider** for mutating commands with timeout and offline fallback — "asks only about irreversible, high-risk actions: sending a message or email, deleting, purchases and payments, entering credentials. Everything else (holds, drags, pastes, ordinary clicks and typing) runs without a prompt."
4. **Floor**: a target element whose own name is a risky word ("Delete selected", "Send", "Submit", "Pay") asks even on a low score; a dialog button with risky text asks unless it backs out (Cancel).

- **Fast path** (`fast_path=True`): local allow for `press #N` (focus) and one-line `type #N "…"` into an ordinary named text field/search field — never pixel clicks, never text areas/terminals/combo boxes/passwords/dialog elements, never with risk/credential/payment words in the accessible name.
- `confirmations=False` turns every `confirm` into `allow` **except** quit/close shortcuts (`CLOSE_COMBOS`), which still ask; deny rules still apply. Every command is assessed as its line arrives ("Risk checks overlap with streaming").
- Modes: `dry-run`, `background` (app default), `drive`, `guide`; **Esc twice within 1 s stops everything** (and `--live` refuses to start if the client cannot listen for it); "your input wins" (moving/typing interrupts in Drive/Dry-run; background mode acts in the app while you work elsewhere; assistive-pointer tolerance setting).
- **Consent before the first frame** on Windows/Linux: the brain reports the hosted services the session will use; the client prints each one and waits for Enter before sending a frame (`--yes` accepts); the yes is stored per recipient in `~/.freefall/client-consent.json`. A self-started brain keeps keys in the environment only, never written to disk; provider errors that echo keys are scrubbed.
- **Local-only audit**: JSONL run logs keep metadata (sizes/timestamps), not frames; "No telemetry."
- **Update integrity** (`src/freefall/update.py`): the release's `freefall-update.json` is **signed with Ed25519** by a key not stored on GitHub and verified against a public key shipped in the build (`update_keys.json`), manifest version must be strictly newer and match the tag, installer size capped and SHA-256 verified, HTTPS to GitHub hosts only, opt-in daily check.
- **Routine learning** (`protocol/README.md`, `tasks/routines.py`, `server/routines.py`): a successful user-started task can produce a *candidate* routine; steps name roles/labels or return control to the planner; **no element numbers, coordinates, field values or raw typing commands are stored**; user reviews before saving; `run <name>` goes through normal safety checks; an unresolved step falls back to the planner.

### 1.5 MCP, install, docs, marketing

- `freefall mcp` = MCP over stdio (FastMCP); with `--http 127.0.0.1:8766` and `FREEFALL_MCP_TOKEN` (≥ 32 printable ASCII chars, checked with `hmac.compare_digest`, 401 + `WWW-Authenticate`) it serves streamable HTTP at `/mcp`. If a brain is running, MCP forwards over a loopback control port with a token (`popup.json`-style endpoint); otherwise it runs an in-process `Session` (capture-only, dry-run). Tools: `freefall_observe`, `freefall_run_task`, `freefall_task_status`, `freefall_tasks`, `freefall_act`, `freefall_decide`, `freefall_point`, `freefall_stop`, `freefall_set_mode`. README shows copy-paste install for Claude Code (`claude mcp add freefall -- freefall mcp`), Codex (`~/.codex/config.toml`) and Cursor (`.cursor/mcp.json`).
- Install: macOS one-liner `curl -fsSL https://walidboulanouar.github.io/freefall/install.sh | sh` — `docs/install.sh` checks the release's `SHA256SUMS` before mounting anything, "never uses sudo", clears quarantine only for that app; Linux AppImage; Windows MSI. `.github/workflows/release.yml` builds a **draft** release with `SHA256SUMS`, SBOM and provenance attestations; the MSI "bundles the pinned python.org embeddable Python, signed by the PSF"; macOS signing/notarization activates only when all five secrets exist (all-or-none check).
- Onboarding: "See it work first" runs a dry run ("scroll down") with no model, no key, no permission; then permissions → model/key (Keychain) → disclosure → dry run on the real screen; `Demo` scripted model needs no key.
- README/marketing: dark/light logo picture, badge row, hero GIF, one-line install, giant download button, sponsor banner, "How it works" mermaid + image, long feature list, a `Freefall compared` table (vs OpenAI Skydive, HeyClicky), **"What leaves your computer" tables** (whole screen vs private mode, who gets what and how often), Safety, FAQ (keys, Ollama auth, what leaves my Mac), Roadmap.
- Site: `docs/` is a GitHub Pages site with `sitemap.xml`, `robots.txt`, `llms.txt`, `og.png`, and dedicated SEO/comparison pages: `best-openai-skydive-alternatives`, `freefall-vs-openai-skydive`, `freefall-vs-opensky`, `openai-skydive-alternative-{windows,linux,france-eu}`, `what-leaves-your-computer`, release notes.
- `make app-stable` creates a local self-signed identity so macOS permissions survive rebuilds (TCC ties permissions to the signature).

### 1.6 What bemtevi should learn from Freefall

- A small Rust client for Windows that speaks a **documented, schema-checked protocol** to the existing Python brain (we can keep the brain in Python and move capture/UIA/input/hooks first — that is exactly Freefall's own split).
- The safety gate's **floor + fast path + deny rules** structure and the "six clocks" telemetry discipline.
- **Early STT during the trailing pause** and whole-utterance stop words.
- **Scalable README/site playbook** (comparison pages, "what leaves your computer", raw benchmark JSON → generated page, `llms.txt`).

---

## 2. DeskDive (lymvista/DeskDive) — the pure-Rust, ops-heavy challenger

### 2.1 Snapshot

| | |
|---|---|
| License | MIT OR Apache-2.0 (`LICENSE-MIT`, `LICENSE-APACHE`) |
| Version / commit | 0.4.2, `49f84c1a414c021e6101989fbe41bdb88480428e` |
| Stars / forks | 4,948 / 543 |
| Stack | Rust 2024 (MSRV 1.89), edition 2024; release profile `lto = "fat"`, `codegen-units = 1`, `opt-level = "s"`, `strip = "symbols"`; `windows-sys 0.101` (no WinRT), `tokio`, `ratatui`/`crossterm` TUI, `tiny-skia` overlay, `cpal` audio, `reqwest`/`tokio-tungstenite` network |
| Size | Linux 13.83 MiB (with Wayland) / 13.22 MiB default; macOS arm64 10.23 MiB; Windows x64 **11.44 MiB** (cross-compiled `x86_64-pc-windows-gnu`, v0.4.1) |
| Optional engines | Python adapters under `engine/` (dexter VLA motor, vlx/SystemOne decider, grounder) |

### 2.2 Architecture (4 layers, single-writer daemon)

`docs/architecture.md`:

1. **Entry points** (`src/cli`, `src/tui`, `src/mcp.rs`, `src/connect`, `src/overlay`, `src/tray`): 3-step first-run wizard + 4-view TUI console (Live, Models, Activity, System; 8 locales), 19 CLI commands with `--json`, MCP server, **local ACP uplinks** (`qwen`, `gemini`, `claude-agent-acp`, `codex-acp`, `qodercli`), Codex App Server stdio task streams (`src/daemon/local_stream.rs`), native HUD/tray.
2. **Resident daemon + local IPC** (`src/daemon`, `src/host`): single background process owns sessions under an exclusive lock (`DesktopClaim`, `runtime.lock`); IPC over a `0700` Unix socket or a **current-SID-restricted Windows Named Pipe (DACL)**; attached callers negotiate optional `desktop_act` submission options; grants persist across disconnects.
3. **Single-writer control and safety gate** (`src/control/owner.rs` 1,647 lines, `gate.rs` 878, `motion.rs` 895): "The only writer of session state." Execution modes `standard`, `step_confirm`, `dry_run`, `guide`; input provenance `Physical | Synthetic | ExternalInjected`; `Gate`, `Authority`, `Owner`, `Motion`.
4. **Five-role inference router** (`src/models`, `src/config`): `Speech | Brain (required) | Decide | Motor | Verify` resolved from `deskdive.toml` (`version = 1`), shared provider + per-role model overrides. Zero-CUDA defaults: `decide = "local"`, `motor = "direct"`. Brains: DeepSeek, OpenAI-compatible, Anthropic, Gemini HTTP, Ollama, **Gemini Live**, **Qwen-Omni-Realtime**. Speech: whisper-compatible endpoint (e.g. local whisper.cpp at `127.0.0.1:8080/v1`) or passthrough to the live model. Credentials in env or `~/.config/deskdive/env` (0600), never in config.
5. **Four unified desktop backends** (`src/desktop/{x11,wayland,macos,win32}`) behind `driver.rs` (capture, input, monitor, window contract); each reports capabilities explicitly (native Wayland is capture-only, no trusted confirmation cards).

### 2.3 "Small native program" — how Windows capture actually works, and the `<6 ms` claim

- **Windows capture** (`src/desktop/win32/gdi.rs`): GDI `BitBlt(dib.dc, …, SRCCOPY | CAPTUREBLT)` into a DIB section, wrapped in `PhysicalPixels::enter()` which sets `SetThreadDpiAwarenessContext(PER_MONITOR_AWARE_V2)` per thread and restores it on drop (comment: "Tokio workers can be reused for unrelated code. Never change the process DPI policy…"); `GdiFlush()` then BGRA→RGBA swap; an interprocess reservation guards the read. Overlay uses layered windows + `DwmFlush`. UIA is not used in the hot path of capture; window focus checks use `DwmGetWindowAttribute(DWMWA_CLOAKED)`.
- **What the numbers actually say** (`docs/benchmarks.md`): `5.74 ms p50 / 8.71 ms p95` for **1920×1080 X11 `MIT-SHM`** on i9-14900KF + RTX 4090 (n=20). Wayland KWin `ScreenShot2` 21.24 ms p50; GNOME portal 266.5 ms p50; macOS ScreenCaptureKit verified (no capture ms listed). **The Windows section lists no capture latency** — only ~872 ms daemon cold start from TUI, layered HUD at 96/144 DPI, tray recovery after Explorer restart, CJK typing, dry-run zero side effects, DACL-locked named pipe. Known limitation: "Simultaneous mixed-DPI multi-monitor verification is still pending." The README headline "**<6 ms capture**" is therefore an X11 figure, not a Windows one. (Also candid: "Windows effective `WDA_EXCLUDEFROMCAPTURE` positive readback (Win10 LTSC KVM returned `0`…)".)
- **Takeover latency**: macOS M4 p50 5.57–10.63 ms across drag/modifier/wait/confirm/motor cases; physical takeover during active 4K recording 3.33 ms p50 (grant_motion) / 28.19 ms (drag); X11 real Chrome+Excalidraw `Stop` ack 10.74 ms, `Cancel` ack 15.89 ms (video overlay caption in README).
- **Decider benchmark** (RTX 4090, 46-case suite): `LiquidAI/d1-2B` 41/46 (text p50 9.5 ms, vision 111.3 ms), `strands-decider-E2B` 40/46, `omlab/VLX-Decide-1.0-2B` 38/46 (403.71 ms p50 end-to-end in the other table); hosted text-only routes rejected images.

### 2.4 Loop and perception model

- Turn loop: observe → brain streams events over the model's tool-call interface (`src/models/brain/tools.rs`: "Only complete function calls become control updates. No partial text or provider-supplied sequence number can execute a desktop action") → control gate → motor → observe again. `FinishOnSuccess`: annotate/key/text/move finish on executed; click/drag/scroll finish on confirmed.
- **Normalized coordinates**: model targets are `{"point":{"x":0..1,"y":0..1}}` ("Fraction of the screen from top left (0,0) to bottom right (1,1). Use [0,1] on each axis, never pixels or [0,1000]") or `{"query":"button label"}` when a grounding model is configured (Direct / Grounded / Unspecified motor modes).
- **Instant commands** (`src/control/instant.rs`, no model): "open https://…" (URL-validated semantic action), "clear", scroll phrases (EN + zh), browser-only chords (`next tab`, `previous tab`, `select all`, `reload/refresh`, `back`, `forward`, `find`, zh equivalents) — only when the active window is a known browser.
- **Liveness / progress**: `ProgressGuard` — "Paused after three actions without screen or focus progress"; `Calm` 300 ms pre-click guard (2 px pointer drift still clicks, 3 px cancels cleanly); repeat guards; observation IDs/scene revisions to reject stale captures.
- **Live voice**: Gemini Live (`gemini-4-live`) and Qwen-Omni-Realtime (`qwen3.8-omni-flash-realtime`) with `speech = "passthrough"`, `brain = "live"`/`"qwen"`; measured: Gemini Live text setup 1,622.71 ms, first audio 2,426.12 ms; `deepseek-chat` TTFT 1,358.83 ms p50.
- **Voice detection**: speech pipeline (`src/models/speech/`) includes an advisory **end-of-turn sidecar** (one prediction per pause; a failed call leaves the silence gate unchanged), a **local acoustic stop cue** ("three short, loud claps separated by quiet… This detector can only signal stop"), and Whisper-compatible STT. PTY test matrix 72/72 distinct TUI renders (6 locales × 4 views × 3 sizes).

### 2.5 Safety

- **Trusted local confirmation**: risky actions block until the human clicks `Confirm` on the local desktop overlay; "**External MCP calls and synthetic inputs cannot approve `Confirm` or ACP approval cards**"; synthetic/external input can interrupt only when explicitly opted in (`interrupt_on_external_input`); `step_confirm` sends *every* action through review; `guide` blocks desktop input; `dry_run` returns a plan.
- `session_resume` is explicitly read-only: "This read-only check cannot clear a pause, stop, edit or pending review."
- `action_block_enabled`, `unknown_text_focus = "block"`, pending-review causes recorded, Wayland confirmation returns `Unavailable` when it cannot verify physical input origin (fail closed).
- Private data: memory rejects secret-like lines and saved still paths/bytes; standalone `run --dev` writes redacted metadata to stderr only; Still Export off by default and requires per-save approval in `step_confirm`.

### 2.6 MCP surface (6 tools) and agent install

`src/mcp.rs` — line-delimited JSON-RPC on stdio, all requests go through the owner/daemon:

| Tool | Notable design |
|---|---|
| `desktop_observe` | `monitor_id`, `max_size`, `roi`, **`since_observation_id`** ("Pass the latest observation ID from this connection to omit unchanged images") → returns HUD-free JPEG |
| `desktop_act` | `envelope` (session_id, generation_id, seq, command_id, observation_id, scene_revision) + exactly one `action` (key/click/move/drag/scroll/inspect/wait/circle/box/arrow/label) or `update` (ready / semantic_action: open_url, launch_app, focus_window, clipboard_paste); `post_action: automatic|client_managed`; `return_observation` |
| `overlay_annotate` | shapes: circle, box, arrow, label; base_revision; empty list clears; unavailable during review |
| `session_status`, `session_resume`, `session_stop` | status counters; read-only resume check; stop releases held input and flushes audio |

- Strict validation: `additionalProperties: false`, `deny_unknown_fields`, explicit-null selectors rejected ("must never silently widen a capture").
- `deskdive connect <claude-code|codex|opencode|cursor|antigravity>` edits only DeskDive's own MCP entry in each host config (e.g. `~/.config/opencode/opencode.json`, `.cursor/mcp.json`, `.gemini/config/mcp_config.json`), leaving existing providers/keys untouched.
- `deskdive.example.toml` is a self-documenting config with commented provider templates (DeepSeek, Gemini Live, Qwen Omni, OpenAI-compatible, Anthropic, Ollama, Whisper, grounder, dexter, vlx).

### 2.7 Install, docs, marketing

- `scripts/install.ps1`: `irm https://raw.githubusercontent.com/lymvista/DeskDive/main/scripts/install.ps1 | iex` → downloads zip + `SHA256SUMS`, regex-matches exactly one hash line, `Get-FileHash` compare, extracts to staging dir, requires exactly one non-empty `deskdive.exe`, `File.Replace`/`Move` to `%LOCALAPPDATA%\DeskDive\bin`, warns if not on PATH, prints `Next step: deskdive doctor`. `install.sh` equivalent; `cargo install --locked --git …` alternative.
- **Agent-first install**: README's first install section is a prompt to paste into Claude Code/Codex/OpenCode/Cursor: "Read https://raw.githubusercontent.com/lymvista/DeskDive/main/skills/deskdive/SKILL.md and set up DeskDive for me… register it with `deskdive connect …` without changing existing providers or environment variables." `npx skills add lymvista/DeskDive` also works. `skills/deskdive/SKILL.md` (120 lines) tells the agent to ask before installing, verify SHA-256, and use `doctor --json`.
- Docs/marketing: hero image, badges ("works with Claude Code | Codex | OpenCode | Cursor"), demo GIF with a caption listing measured numbers, install in 2 commands, comparison table image, platform table with binary sizes and measured highlights, docs link for AI (`llms.txt` + `llms-full.txt`), 7 README translations (`docs/i18n/README.{zh-CN,ja,ko,es,pt-BR,ru}.md`), `site/` with comparison/cost pages, `GOVERNANCE.md`, `ACCESSIBILITY.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md` with code-signing policy, issue templates incl. `platform_field_report.yml`, `glama.json` (MCP directory), "official binaries only on GitHub Releases" anti-phishing note.

### 2.8 What bemtevi should learn from DeskDive

- **Delta observation + revision envelope** for MCP (`since_observation_id`, `scene_revision`/`observation_id`) — less tokens, fewer stale clicks, better agent UX.
- **Physical-only approvals** stated and enforced ("MCP callers and synthetic events cannot approve it") and read-only `session_resume`.
- **Calm pre-click guard** and **progress guard** (pause after 3 no-progress actions).
- **Non-destructive `connect <agent>`** and the **agent-first install prompt** + `doctor --json`.
- **One-liner PowerShell installer with SHA-256SUMS verification** and atomic replace.

---

## 3. iCode Dive (icodehq/icode-dive) — the "harness, not assistant" with real published evals

### 3.1 Snapshot

| | |
|---|---|
| License | Apache-2.0 (`LICENSE`, `THIRD_PARTY_NOTICES.md`) |
| Commit | `3879458f9c62431d997c4de0867d9dc0718a4ba8` (README body says "Status: v0.5.5"; badge reads v0.3.13) |
| Stars / forks | 577 / 25 |
| Stack | `sidecar/` Go 1.26 (141 Go files, ~21.9k non-test lines) + `desktop/` Electron + React + TypeScript; electron-builder NSIS/AppImage/DMG |
| Footprint | Electron shell (~large), single Go sidecar process; active realtime session only |

### 3.2 Architecture

- "Electron is a pure UI shell. All runtime logic lives in one Go sidecar. The boundary between them is JSON-RPC 2.0 over NDJSON stdio."
- Contracts: `sidecar/internal/protocol/{events,methods,params}.go` → generated `desktop/src/shared/protocol.gen.ts`; `desktop/src/main/rpcBridge.ts` exposes one `dive:rpc` channel with a per-window allowlist; renderer `contextIsolation: true`, `nodeIntegration: false`; sidecar is a local child process, "not a network service"; API keys encrypted with OS secure storage (DPAPI/Keychain/keyring) in `secrets.json` ciphertext, passed only to the sidecar, never returned over RPC or logged.
- Go packages: `internal/live` (session manager, provider adapters, **frame scheduler**, tool bridge, run recorder, mock provider), `internal/tools` (15 tools), `internal/policy`, `internal/approval`, `internal/service`, `internal/verify`, `internal/desktop/{windows,macos,linux}` + mock/fixture bridges, `internal/eval`, `cmd/dive-bench`.

### 3.3 Loop and perception

- **Realtime-only**: one model (Qwen-Omni-Realtime or Gemini Live; `mock` for offline) handles 16 kHz PCM audio in, 24 kHz PCM replies, transcriptions, images and tool calls in one WebSocket session. "No whisper pipeline, no separate text-planning endpoint."
- **Capture: active window only.** Windows bridge (`sidecar/internal/desktop/windows/bridge_windows.go`) uses `PrintWindow` (`PW_RENDERFULLCONTENT`) to render the window's own content even when occluded, with screen-rect `BitBlt` fallback when a window does not implement it; "an active-window mismatch is rejected rather than clicking the wrong app".
- **FrameScheduler** (`sidecar/internal/live/frame_scheduler.go`): active window at capability-bounded rate (default ~1 fps, minimum interval 100 ms), `frameHeartbeat = 5 s`, `frameMaxFailures = 3`, JPEG encoded in memory, **never writes captured frames to disk**, skips sending when the hash of the frame is unchanged (`lastHash`), updates tool observation state, records a `live.event` `action` for the overlay after policy/approval/grounding only.
- **Tools** (`docs/architecture.md`, `sidecar/internal/tools/`): `observe`, `observe_region`, `wait_for_change`, `plan`, `mark`, `click`, `type`, `press`, `scroll`, `drag`, `open_url`, `open_app`, `done`, `fail` (+ `ask_clarification` added by the harness update). `ValidateCall` checks arguments against the same JSON schema subset advertised to the model before queueing.
- **Deterministic OS verifier** (`internal/verify/verify.go`): compares window identity/geometry and a fixed-size thumbnail in cells, `DefaultChangeThreshold = 0.002` fraction of cells changed; verdicts `confirmed | contradicted | uncertain` with source/reason/confidence/elapsedMs — "evidence for the model and the journal; it never executes actions itself", no model or network.
- **UI**: bottom-right 68 px Dive orb (single compact orb, click to start/stop listening, click while working = interrupt, right-click menu), Dive Overlay per display (AI cursor halo/trail, click ripples, drag path, scroll widget, typing HUD, approval box, result marks), Confirm Pill anchored to target with countdown ring, hover-to-pause, `Return`/`Esc`, voice "approve"/"deny".

### 3.4 Policy and safety

- `internal/policy`: modes `dry-run`, `review`, `auto`; `RiskClass` `read_only | side_effect | destructive`; `MaxActions`, `MinActionInterval`; `Decision.Kind` `allow | require_approval | deny`; single-use, time-bounded approval request IDs; loop guards tracking repeated no-change actions and repeated clicks across intervening steps (reset on a new user turn).
- Confirm Pill: adjacency to the target (below, or above when tight; near active-window centre if no target), auto-deny on timeout, focus returned to the target before resuming. "While approval is pending the model response for that utterance is suppressed and only short unambiguous phrases bound to the request match."
- Physical takeover: moving the mouse during an AI glide/drag or physically typing during a Windows AI type/press cancels the action, releases held buttons, shows an amber "You took over" mark, and tells the model to stop and wait. `Esc` ends the session, `Esc`×2 stops everything.
- Content protection: Dive Bar, Console, Overlay, Confirm Pill excluded from model screenshots and screen-sharing capture (toggle in Settings → Privacy & Logs); Onboarding window intentionally unprotected.
- Privacy table in README: only microphone audio, optional active-window JPEG frames and text/tool results leave the machine, to the configured realtime provider, while a session is active. History is local (`run.json`, `journal.jsonl`, optional frames; raw audio not saved by default).

### 3.5 Evaluation methodology (the standout)

- Docs: `docs/evaluation.md`, dated reports in `docs/evaluation/results/*.md`, reproducible via `sidecar/cmd/dive-bench`, `sidecar/internal/eval`, `eval/tasks-voice.json`, `eval/fixtures`.
- **Voice-first 16-task suite**, every task via 16 kHz audio prompt, screen frames, tool-loop verification and a spoken reply, 3 runs per model. Qualification gate: hosted realtime API with native audio, screen frames and Function Calling in the same session.
- Published numbers (from README + `docs/evaluation.md`): baseline Qwen-Omni-Realtime 36/48 (75%), Gemini 4 Live 35/48 (73%), Doubao-Seed-Realtime-1.0 28/48 (58%), GLM-Realtime Flash 15/48 (31%, not qualified). **Harness update (2026-12-18)** — clarification prompt + pre-action clarification gate + `ask_clarification` tool: Qwen **44/48 (92%)**, Gemini **42/48 (88%)**, ambiguous tasks **0/9 → 8/9** (Qwen) and **0/9 → 7/9 strict** (Gemini, 9/9 semantic review), **0/39 false blocks** on clear tasks. Scroll-to-Launch remained 0/3 in the full suite; Qwen's optional grounder reached 2–3/3 but added ~4–6 s p95 tool latency.
- Honest reporting: a benchmark table in the README with "OpenAI gpt-realtime-2.1: pending", failure categories (tool-argument corruption, spoken-number transcript), and the verdict "today's flagship Realtime models are reliable executors for explicit, short multi-step voice commands — not independent planners for ambiguous or long-horizon work."
- Recommended metrics list (`docs/evaluation.md`): task success, steps/iterations, latency (time to first tool call, task end, approval wait separate from execution), approvals requested/allowed/denied/timed out, failure cases (wrong target, stale frame, active-window mismatch, guard trip, model error, timeout), environment. Raw `journal.jsonl` + `run.json` ship with reports.

### 3.6 Agent surface, install, docs/marketing

- **Agent voice**: one harness loop routes work to Claude Code, Codex, Gemini CLI, Cursor, GitHub Copilot, Windsurf, Cline, Amp, Qwen Code, Goose, OpenCode and Pi under the same policy engine, approvals, journal and replay. (For bemtevi this is the closest competitor to our "inside OpenCode/Hermes/Claude Code" wedge, but it does it by spawning agents, not by exposing MCP to them.)
- Packaging: `npm run package -- --platform <win|linux|mac>` produces NSIS/AppImage/DMG; packaged smoke test pings the sidecar, renders the Dive Bar and captures `smoke-bar.png` before upload; unsigned by default, Authenticode if `WINDOWS_CSC_LINK`/`WINDOWS_CSC_KEY_PASSWORD` exist; auto-update checks GitHub Releases every 6 h (`SHA-512 latest*.yml`).
- README: badges (license, platform, telemetry none, version), banner image, benchmark table above the fold, verdict paragraph, demo GIF, Console screenshots, "Why iCode Dive?", feature sections, privacy table, architecture diagram + "How a session runs", security/trust boundaries, build-from-source details, realtime model configuration, CI/release details, repository layout, roadmap, known limitations (no published OSWorld score; settings schema may change), comparison table vs OpenAI Skydive/Freefall/Opensky, many site links (`llms.txt`), contributors, non-goals, star-history chart.
- Site: `docs/` Pages with comparison pages (`icode-dive-vs-freefall`, `-opensky`, `-openai-skydive`), platform landing pages (windows/linux/macos/wayland/france-eu), `local-first`, `what-leaves-your-computer`, `evaluating-realtime-models`, `realtime-models`, `blog/why-a-harness`, `agent-voice`.

### 3.7 What bemtevi should learn from iCode Dive

- **Clarification gate as a harness feature** and an evaluation that reports ambiguous vs clear tasks separately.
- **Tool set for realtime agents**: `wait_for_change`, `observe_region`, `plan`, `mark`, `ask_clarification`.
- **Deterministic OS verifier** (thumbnail cell diff + window identity/geometry) feeding the journal and reactive loop.
- **Eval artifacts + dated reports + refusal to hide failures**, and a packaged smoke test that screenshots the bar in CI.

---

## 4. Opensky (saadkamal/opensky) — the largest UX polish and distribution engine

### 4.1 Snapshot

| | |
|---|---|
| License | MIT (`LICENSE`, "Copyright 2026 Saad Kamal and Opensky contributors") |
| Version / commit | 0.9.9, `910c29d84147333782562e6d37d8ab99e618a82f` |
| Stars / forks | 7,033 / 1,016 |
| Stack | Electron + JavaScript (`app/*.js` ~22k lines, 101 test files in `test/`), `koffi` FFI for direct native input ("No shell or helper process on the input path"), Windows UIA via a persistent PowerShell/.NET `UIAutomationClient` worker (`app/controls/windows.js`), bundled `whisper-server` + model via electron-builder `extraResources` |

### 4.2 Product and loop

- Bar-first app: a small floating bar (`Ctrl+Space` / `⌃Space` or "Ask Opensky"), typing or speaking; setup wizard tries the mic, helps pick an AI, turns on permissions and lets you practice three short requests; "**Decide later**" lets you finish without an account or key (then `label Hello`, `scroll down`, `open downloads` run locally).
- **Three routes** (docs/fast-voice.md, README): typed/local-command route (no model), local speech → text → local command or model, or **Live conversation** (Gemini Live default with a Google key, or OpenAI Realtime `gpt-realtime-2.1`) where audio and screen samples stream continuously.
- **14 actions only** (PRODUCT.md): "It doesn't run commands that an AI wrote in a shell. An AI can only use the 14 actions." Doesn't work on an app it can't see; never switches AI by itself; never falls back from a private model to cloud.
- Targeting: local **control map** of the active window (Windows/macOS accessibility; X11) with stable IDs and roles; Guard (`app/controls/guard.js`) checks a proposed click against the fresh control map and a **fresh screenshot** ("No visible change. Inspect the next image. Do not repeat this input or assume it worked"; "A model cannot grant itself permission with a 'confirmed' flag or a reply. Unknown targets get the same review as explicitly sensitive ones"; expected-state checks for checkbox/toggle/menuitem/radio/tab; safe-key regex for non-click keys).
- Numbered controls: `show numbers` labels controls in the active window; `click 2` acts by number after a preview/approval.
- **Saved workflows**: `save workflow find-text ["find on page","type {{query}}"]`, `run workflow find-text with ferry tickets`; up to 8 local commands, named placeholders stored literally even if they sound like commands, preconditions `expect Page 1` / `expect selected Page 1` / `wait for selected Page 2` so a re-run stops instead of clicking the wrong page; delete/reuse rules.
- Isolated browser: `open browser https://example.org/` opens a separate temporary browser window with named controls (`browser type Search = ferry tickets`, `browser click Find`, `browser select Sort = Most recent`), each action approved.
- **One window only** private mode (`use this window`): restricts capture, reading, pointing, verified buttons, typing and navigation keys to the chosen window; voice, wheel scroll, unverified pointer clicks, global shortcuts, recordings, workflows and the separate browser are unavailable while restricted.
- Local utilities: `label`, `screenshot` (to clipboard), `record 3` (silent WebM 1–15 s), `open`, `press primary+a`, etc.

### 4.3 Voice and latency (measured, with method)

- `app/speech.js` detector works in 20 ms blocks. On the local speech path: **13 quiet blocks (260 ms)** end a local command; Whisper may start at **6 blocks** into the pause ("gives transcription 140 ms to run while the detector waits"); anything that is not a complete built-in command waits **1.2 s** of quiet before taking the model route (0.9 s in ChatGPT "Fast" mode); a resumed sentence discards the early transcript; the early start happens at most twice per utterance and only on clips up to 3 s; "Stop" cancels pending work. Wake phrases are stripped ("Hey Opensky", "Can you", "Could you", "please").
- Headline numbers (README + `docs/fast-voice.md` + `docs/latency.md`):
  - **"Scroll down" 266 ms median** from last voiced audio block to first changed pixels in an offscreen Electron window (20 warm runs, 262–271 ms, generated speech, M3 Max, ChatGPT connected, GPT-6.1 Terra selected) — "zero screenshots, zero model calls and no OpenAI API key"; "Whisper alone took 267 ms."
  - `label` **7.7 ms median / 10.1 ms p95** (20 runs, submission → overlay update).
  - Live conversation: Gemini 4 Live **1.31 s** median end of speech → first action request (connect 0.83 s; 8 runs, generated speech; screen changed mid-clip, 8/8 correct); Gemini 3.8 Live via OpenRouter connect 3.47 s / action request 1.16 s.
  - Local vision pointing (image in memory → checked location, 7 controls): Qwen3-VL 2B 1.14 s, 7/7; Qwen3-VL 4B 2.33 s, 7/7; Qwen3-VL 8B 4.94 s, 7/7; Gemma 3 4B 1.58 s, 1/7; Qwen4 35B-A3B 1.77 s, 7/7; MiniCPM Live 1.31 s text.
- Local model bundle: one 1.9 GB download installs Qwen3-VL 2B + local speech on Mac/Windows ("Keep it on this Mac / this PC"), fully offline afterwards.

### 4.4 Safety and privacy

- **Ask before** three levels: "Only when it matters" (default: before a step that could pay, send, share, delete, move or record, or when it can't tell), "Every click and keystroke", "Never". Payment and deletion always require a click or key.
- Sharing disclosure: "A live conversation shares your mic and the selected screen with your AI provider while listening, even when you're silent." Stop ends sharing; adding a second display is an explicit setting; live sharing shows indicators.
- Stop: `Esc` during a task stops; `Esc` again within a second hides the bar; platform stop shortcut on Hyprland (`opensky --stop`); "Stop" by voice with local speech recognition.
- "One window only" mode as above; no accounts, no server, no analytics of its own; explicit "What leaves your computer" and per-provider tables in README/SECURITY; `docs/costs.md` cost estimates with stated assumptions (30 six-second commands/hour, etc.).

### 4.5 Install, updates, docs/marketing

- Download table with DMG / Setup.exe / AppImage + ZIP/tar.gz, SHA-256 checksums; **signed macOS (notarized) and Windows installers**.
- **Auto-update**: once a day fetch from GitHub (~130–190 MB), install on quit, never restarts itself, discloses before first check and can be disabled (Settings → More → Updates).
- README: linked hero image, 33-second demo video + GIF, two long photo demos, comparison table vs OpenAI Skydive, "How fast is it?" with exact test description and link to rerun, "Which setup should I use?" table, model table with native tool-call caveat, costs table, quickstart, setup table, 74-language docs index (`docs/languages/`, each covering install/permissions/model/voice/latency/costs), FAQ, acknowledgements, build-from-source script table (`npm run test:scroll`, `test:gemini`, `test:local`, `bench:desktop`, `smoke`, `cli`).
- Engineering docs: `PRODUCT.md` (rule-named specification, e.g. ASK-3, with "Code and tests" pointers), `docs/fast-voice.md`, `docs/latency.md`, `docs/desktop-benchmarks.md` (hidden sandboxed Electron window, no real OS input, scenario matrix incl. approval/injection/ambiguity/stale capture/duplicate labels, "zero wrong actions and zero false pauses"), `docs/local.md`, `docs/linux.md`, `docs/cli.md`, `docs/browser.md`, `ROADMAP.md`, `GOVERNANCE.md`, `ANNOUNCEMENT.md`, external benchmarks in `docs/benchmarks/`.
- **No MCP server** in the code (grep over `app/*.js` finds no MCP integration): Opensky is an app you talk to, not a tool other agents drive. That is a structural difference bemtevi can exploit.

### 4.6 What bemtevi should learn from Opensky

- **Asymmetric end-of-speech thresholds** (fast 260–300 ms cut for complete instant commands, longer 1.0–1.2 s for the model route) and early STT start inside the pause.
- **Saved workflows with preconditions** (`expect` / `wait for selected`) as a lightweight user-facing "routine" feature.
- **Numbered controls** (`show numbers` → `click 2`) as a delightful, demo-friendly bridge between callouts and UIA `#N`.
- **Keyless first-run** and a setup wizard that tests the mic and lets you practice before any key is needed.
- **README structure**: measured latency table with method and rerun instructions, cost table with assumptions, setup chooser table, localized docs.

---

## 5. Other fresh repos worth noting (quick screen only — not cloned)

| Repo | ★ | License | What it is / why note it |
|---|---:|---|---|
| [web-casa/divemakeup](https://github.com/web-casa/divemakeup) | 1,294 | **source-available `MITNC-1.0`** (not OSI) | Pure Go ~30 MB, read-only by default, MCP 2.0 (stdio + loopback HTTP/SSE), "Observe-First guard", `<15 ms` preemptive stop claim, LIFO ActionJournal undo, 13 signed "visual skills", 8 UI languages. Shows how far the "harness + signed skills" story is going; license is not open source. |
| [EschatiaLabs/localdive](https://github.com/EschatiaLabs/localdive) | 562 | Apache-2.0 | Python, fully local, distributed via `npx localdive`, Homebrew, Scoop; uses Ollama first-token logprobs for a local decider; connects Claude/Cursor/Codex/Hermes as MCP client. Proves the npm/Scoop/Homebrew install path matters. |
| [Valen-Team/open-skydive](https://github.com/Valen-Team/open-skydive) | 556 | Apache-2.0 | Electron/JS; bundles 134 MB Sherpa-ONNX zh/en ASR (+ optional Whisper base + Silero VAD); blue virtual pointer aiming, approval modes (Single/Dual/Smart/Turbo), offline control numbers 1–48, keyless trial; MCP mentioned in docs index. Closest to DeskDive's "verification before click" idea. |
| [colonelpanic8/freefall](https://github.com/colonelpanic8/freefall) | 329 | MIT | Rust (Win/Linux) + Kotlin/Android. **Unofficial client for OpenAI Skydive's WebRTC protocol** — requires a signed-in Codex account with Skydive access; click-through ink overlay, floating pill, media kit (video + PDF fact sheet) for launch. Not a model-agnostic competitor; useful packaging/launch reference. |
| [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) | 480 | Apache-2.0 | Research project: full-duplex streaming ("act before you finish"), computer memory, **Skydive-Arena** benchmark (13 interactive tasks, browser-runnable offline), claims OSWorld-Verified 47.5% and best open-source on its arena. Relevant for eval ideas if bemtevi wants a real-time benchmark story. |
| [AryaBandhu/jiwa](https://github.com/AryaBandhu/jiwa) | 400 | MIT | Electron app, Hindi/English/Hinglish voice control on Windows/Mac. Regional-language niche. |
| [BHHZIN/bemtevi](https://github.com/BHHZIN/bemtevi) | 0 | MIT | This project (public repo exists, no release yet). |

(Also returned by search but not competitive: `skydive-project/skydive` — network analyzer; `Anil-matcha/open-skydive` 4.6k★ — repo created 2023, likely repurposed, not assessed.)

---

## 6. What the leaders have in common (patterns bemtevi must match)

1. **Fast path + planner split**: every serious project runs instant/local commands with no model and gives the model a narrow job. Freefall formalizes it with a typed decider; iCode with `clarify`; Opensky with 260 ms local command cutoff; DeskDive with `instant.rs` and local deciders.
2. **Per-action safety gate, anchored confirmation, physical stop**: all four show confirmation next to the target with a countdown, Esc×2 stops, and physical input takes over. The mature ones add *provenance* (DeskDive: only physical can approve; Freefall: only our tagged SendInput is ignored, any other injected input counts as the user).
3. **Reduced screenshot volume**: change-gated capture (Freefall), delta observe `since_observation_id` (DeskDive), JPEG hash skip + 5 s heartbeat (iCode), active-window-only default (iCode, DeskDive options, Freefall private mode, Opensky One-window-only).
4. **Proof**: benchmarks with raw data and commands (Freefall), dated eval reports with failures (iCode), latency docs with method + rerun scripts (Opensky), honest limitation sections (all three, DeskDive's `<6 ms` headline excepted).
5. **Distribution pipeline**: one-line verified installers → `doctor --json` → agent-first setup skill → translated READMEs → `llms.txt` → comparison/SEO Pages site → signed builds → auto-update. Rust/Go single binaries are the "light" story; bemtevi's light story is "no Electron, lives inside the agent you already use".
6. **Harness-level verification and clarification**: iCode and Freefall both decide "did it work?" outside the planner (decider `check`, OS verifier), and iCode showed the ambiguity gain from a clarification gate.

---

## 7. bemtevi today vs the market (gap table)

| Area | bemtevi v0.8.0 (evidence in repo) | Market best | Gap |
|---|---|---|---|
| Native core | In-tree, untracked `native/bemtevi-core` v0.9.0 (Rust 2021, `windows 0.58` + `windows-sys 0.59`, `jpeg-encoder`, `zune-jpeg`): `capture.rs` GDI `BitBlt`→DIB + area downscale + cursor + JPEG + 96×54 thumb diff; `uia.rs` COM `IUIAutomation` tree with `IUIAutomationCacheRequest`; `windows.rs` monitors/foreground/z-order/elevation; `stream.rs` change-gated streaming thread (fps 0.2–30, default 4.0, threshold 0.02, keepalive); `server.rs` JSON-lines stdio server (`capture/uia/validate/jpeg_diff/stream_start/stream_stop/bench/...`) with framed binary stdout (`protocol.rs`). **Not yet referenced from `src/bemtevi/*`**; Python hot path is still `core/screen.py` (mss + Pillow, max width 1280, q=72), `core/uia.py` (`uiautomation`), `core/act.py`, `core/hooks.py` | Freefall Rust Windows client (`Windows.Graphics.Capture` D3D11 + WIC JPEG + UIA COM + LL hooks); DeskDive Rust 11.4 MiB binary | **Core exists but is not wired, benchmarked or published; no WGC/D3D11 capture path; no Rust input/hooks yet** |
| Perception | On-demand capture per planner turn; Live engine ~1 fps (`realtime.screen_fps`, default 1.0); reactive diff frame after screen-changing actions (`planner.reactive`) | Continuous change-gated ring buffer with heartbeat (Freefall), delta observation IDs (DeskDive), hash skip (iCode) | `stream.rs` exists but is unused; no `since` token on MCP observe |
| Loop | `brain/loop.py` (506 lines): planner lines streamed + local decider, reactive replan, instant grammar PT/EN, modes, private mode | Freefall 2.6k-line loop + decider questions + floor/fast-path safety; iCode clarification gate + OS verifier | No clarification gate, no harness verifier verdict, no progress guard |
| Safety | `core/policy.py` deny-list, elevation, password fields, risk words, review/auto/guide/dry-run, anchored confirm via global hooks, Esc×2, physical takeover | Freefall 4-tier gate + floor + fast path + terminal deny rules; DeskDive physical-only approvals, Calm 300 ms guard, progress guard | No risky-target label floor, no terminal/shell text deny, no calm guard, no no-progress pause, external-injected input currently treated as "ignore" rather than "user takeover" |
| Realtime voice | `realtime/` Gemini Live / OpenAI Realtime / Qwen-Omni / fake; tools `observe_screen`/`act`; consent per spec | Freefall Live tools `act/find/check/say/draw/task` + full-duplex; iCode 15 tools + verify; DeskDive 5-role router + EOT sidecar + clap stop | Live tool set thin; no `find`/`check`/`wait_for_change`/`draw`; no change-gating on Live frames |
| Local voice | faster-whisper, wake word "oi bemtevi", partials every ~1.1 s, early-start on partials, barge-in, TTS SAPI | Opensky 260 ms fast cut / 1.2 s model wait + early STT in pause; Freefall early STT in pause + whole-utterance stop words | Fixed `silence_ms=750` for everything; no fast-end for complete instant commands; no early STT during trailing silence |
| MCP | `mcp_server.py` stdio, 10 tools (`observe/act/run_task/task_status/stop/set_mode/models/confirm/popup/app`), MCP App card, autostart popup | Freefall stdio + HTTP bearer (9 tools); DeskDive 6 tools with delta observe and revision envelope; iCode JSON-RPC sidecar | No HTTP transport, no delta/unchanged observe, no observation revision token, no `wait_for_change`, no Codex/Cursor/Gemini connect |
| Install / release | `uv tool install "bemtevi[voice] @ git+…"`; `bemtevi shortcut`; `bemtevi onboard` | DeskDive `irm … install.ps1 \| iex` + SHA256SUMS + `connect` + agent skill; Freefall MSI/DMG/AppImage + signed updates; Opensky signed installers + auto-update | No PyPI, no GitHub Release, no one-liner installer, no signed build/update, no `doctor --json` |
| Proof | `evals/tasks.yaml` (12 tasks), `bemtevi bench` local, stage clocks in JSONL | Freefall `BENCHMARKS.md` from raw JSON; iCode dated eval reports; Opensky latency docs | No published benchmark tables or eval reports |
| README / launch | `README.en.md` text-only; `README.md` PT default; release-readiness lists the missing showcase items | Banner + GIF/video + install command + measured latency + comparison + translations + Pages SEO pages + `llms.txt` | No image/GIF/video in README, no Pages site, no `llms.txt`, no benchmark table |

---

## 8. Prioritized adoption matrix

Impact tags: **speed** / **UX** / **trust** / **distribution**. Effort: S (<1 day), M (1–3 days), L (>3 days).
"bemtevi modules" are the places to implement originally; "Source" is the competitor technique we re-implement (no code copied).

### P0 — do before public launch (next ~2 weeks)

| # | Feature / technique | Source (evidence) | How bemtevi implements it originally | Impact | Effort |
|---|---|---|---|---|---|
| P0-1 | **Wire & publish `native/bemtevi-core` (already in tree) as the default speed backend** | Freefall `clients/windows/src/win/{capture,jpeg}.rs` (Windows.Graphics.Capture D3D11, WIC JPEG q0.7, max edge 1920); DeskDive `win32/gdi.rs`; crate evidence: `native/bemtevi-core/src/{server,protocol,capture,uia,stream}.rs`, `bench` subcommand (v0.9.0, currently untracked and unreferenced by `src/bemtevi/*`) | Add `src/bemtevi/core/native.py` (spawn `bemtevi-core serve` once per process, JSON-line requests, framed binary stdout decode, auto-restart, `BEMTEVI_NATIVE=0` fallback) and route `core/screen.py` capture/JPEG/diff, `core/uia.py` tree (`uia`/`validate` RPCs), `doctor` and `bemtevi bench` through it; package the binary in wheel/release (`[native]` extra or bundled exe) and commit the crate. Publish its `bench --n 20 --uia` p50/p95 in `docs/benchmarks.md` next to the Python path. | speed, trust | S/M |
| P0-2 | **Published benchmark page from raw JSON** | Freefall `BENCHMARKS.md` + `benchmarks/*.json` + `scripts/bench_report.py`; Opensky `docs/latency.md` | Extend `bemtevi bench --json` (capture p50/p95, UIA tree ms, planner TTFT, first action, full task) with a fixed seed and fake-backend runs requiring no key; `evals/report.py` renders `docs/benchmarks.md`; include the 12 `evals/tasks.yaml` tasks on 2 models (`opencode-go:deepseek-v4.1-flash`, `ollama:qwen4`) with failures and cost/task. | trust, distribution | M |
| P0-3 | **Delta observe + observation revision on MCP** | DeskDive `mcp.rs` `since_observation_id` ("omit unchanged images"), envelope `observation_id`/`scene_revision`; iCode `wait_for_change`, frame hash skip | `bemtevi_observe` returns an `obs_id` and accepts `since_obs_id`; when pixels are unchanged and the UIA summary hash matches, return text-only "unchanged (+diff score)". `bemtevi_act`/`run_task` accept optional `obs_id`; `Executor` rejects or forces re-observe when the frame hash moved past a threshold. `runtime._observe` keeps a small ring of recent observations (`core/screen.py`, `core/desktop.py`, `mcp_server.py`, `core/journal.py`). | speed, trust | M |
| P0-4 | **One-liner Windows installer + `doctor --json` + PyPI release** | DeskDive `scripts/install.ps1` (SHA256SUMS regex, staging, `File.Replace`, PATH warning, "Next step: deskdive doctor") and `doctor --json`; Freefall `docs/install.sh` (checksum before install, no sudo) | `scripts/install.ps1`: download wheel/sdist or exe from GitHub Release + `SHA256SUMS`, verify, `uv tool install` or copy `bemtevi.exe`/`bemteviw.exe` to `%LOCALAPPDATA%\bemtevi\bin`, add to user PATH, print `bemtevi doctor`. `bemtevi doctor --json` with checks: OS/DPI/monitors, capture backend, UIA, hooks, mic/STT, providers, consent, agent configs. `publish.yml` with PyPI Trusted Publishing + GitHub Release v1.0.0 (matches `docs/release-readiness.md`). | distribution, trust | M |
| P0-5 | **Agent-first install + `bemtevi connect <agent>` matrix** | DeskDive README agent prompt + `skills/deskdive/SKILL.md` + `npx skills add lymvista/DeskDive`; `connect claude-code\|codex\|opencode\|cursor\|antigravity`; Freefall `claude mcp add` / Codex TOML / Cursor JSON snippets | Generalize `integrations.py`: `bemtevi connect opencode\|hermes\|claude-code\|codex\|cursor\|gemini` with backup, idempotent own-entry merge, never touching other servers/keys, `--dry-run`/`--json`. Codex: `~/.codex/config.toml` `[mcp_servers.bemtevi]`; Cursor `.cursor/mcp.json`. Rewrite `skills/bemtevi/SKILL.md` top as an install-and-verify playbook; README one-prompt "Read …/SKILL.md and set up bemtevi for me". | distribution, UX | S |
| P0-6 | **Safety hardening set** (floor, fast path, terminal deny, provenance, calm guard, progress guard) | Freefall `safety/gate.py` (risky-target floor, fast-path typing, PowerShell/bash/caret deny normalization, foreign injected input = user); DeskDive `control/gate.rs` ProgressGuard ("Paused after three actions without screen or focus progress"), Calm 300 ms pre-click guard, physical-only approval | In `core/policy.py`: (a) if resolved target element name/label matches `risk_words` + multilingual stems (Delete/Apagar/Send/Enviar/Pay/Pagar/Submit/Salvar?), confirm in `review` even when the model called it benign, unless the model's action is Cancel/back; (b) local allow for `press #N`/one-line `type #N` into an ordinary named text field; (c) deny typing shell text into terminals (normalize PowerShell caret/backtick, `-EncodedCommand`, heredoc, `rm -rf`, `format`, `diskpart`, `reg delete`, `Remove-Item -Recurse`, `Set-ExecutionPolicy`, `sudo`), deny typing commands that start agents with checks off; (d) in `core/hooks.py`, tag only our own `SendInput` (`dwExtraInfo` magic) and treat any other injected input as the user (takeover), not as ignorable; (e) in `Executor`, 300 ms calm pre-click check (re-read cursor via `GetPhysicalCursorPos`, deadband 2 px) applied to `click X Y`/`click #N`; (f) in `brain/loop.py` and MCP `run_task`, pause for user input after 3 consecutive actions without a screen-diff or focus change. | trust, speed | M |
| P0-7 | **Deterministic verifier + clarification gate** | iCode `internal/verify/verify.go` (window identity/geometry + thumbnail cell fraction, 0.002), `ask_clarification` pre-action gate (ambiguous tasks 0/9 → 8/9, 0/39 false blocks); Freefall `check` decider question | `core/screen.py: verify_change(before, after)` returning `{confirmed, contradicted, uncertain, score}` from thumbnail cells + focus-window change. Use it in `Executor`/`DiveRunner` as the reaction trigger (replaces bare diff threshold for "did it work") and as a journal field `verified`. Add a prompt rule + `clarify "question"` line that surfaces a question capsule in the popup/HUD and waits for the user's voice/text reply before continuing; never on clear single-step commands. | trust, UX | M |
| P0-8 | **Voice endpoint asymmetry + early STT in the trailing pause** | Opensky `app/speech.js` (fast path needs 13 quiet blocks = 260 ms; Whisper starts at 6 blocks ≈ 140 ms head start; model route waits 1.2 s); Freefall `audio/early.py` (transcribe once quiet for `pause_ms`, discard if speech resumes) | In `voice/continuous.py`: two-stage silence gate — if the partial/final transcript already matches `InstantGrammar` (complete command) or a stop word, cut at `fast_silence_ms=280`; otherwise wait `silence_ms=750–1000`. Start STT on the buffered segment after `pause_ms` of quiet inside an utterance; keep the early transcript only if nothing but quiet follows. Report both in the journal. | speed, UX | S |
| P0-9 | **README/showcase top fold + Pages + `llms.txt`** | Freefall README (hero GIF, one-line install, comparison, "what leaves your computer", generated benchmarks, SEO pages, `llms.txt`); DeskDive/Opensky (translations, install table, measured latency with method, cost table); iCode (honest failure table) | Make `README.md` English (keep `README.pt-BR.md`), add `assets/banner` + 45–90 s demo GIF/video at top, positioning line, one-line install, 3 differentiators, a short "bemtevi vs Freefall/DeskDive/iCode Dive/Opensky" table with only verifiable facts, honest limitations; publish `docs/` GitHub Pages (comparison + `what-leaves-your-computer.md` + `benchmarks.md` + `llms.txt` + sitemap); fill repo `homepage`, topics, social preview. | distribution | S/M |

### P1 — fast follow (next 30–60 days)

| # | Feature / technique | Source | How bemtevi implements it originally | Impact | Effort |
|---|---|---|---|---|---|
| P1-1 | **Rust core phase 2: WGC capture option + input + hooks + UIA background patterns** | Freefall `clients/windows/src/{win/capture.rs,win/input.rs,hooks.rs,background.rs}`; DeskDive `src/desktop/win32/*` | Extend `native/bemtevi-core`: (a) optional `Windows.Graphics.Capture` D3D11 frame pool path (Freefall-style, per-monitor or single HWND — occlusion-safe window capture) beside the existing GDI `BitBlt` path; (b) `SendInput` Unicode mouse/keyboard with tagged `dwExtraInfo`; (c) `WH_KEYBOARD_LL`/`WH_MOUSE_LL` on a dedicated thread that never swallows, PTT/Esc×2/confirm keys forwarded to Python; (d) UIA patterns for background mode (Invoke/Toggle/Value/Selection) replacing the Python `uiautomation` paths in `core/background.py`. Python keeps policy/loop; fallback stays. Publish before/after numbers. | speed, trust | L |
| P1-2 | **Use `stream.rs` for Live and Dive turns (change-gated frame ring)** | Freefall `capture/{capturer,gate,ring}.py` (fps 4, 1280 px, q70, 96×60 gray thumb, threshold 1.5, heartbeat 2 s; busy-screen area rule); crate already has `stream.rs` (`fps` 0.2–30, `threshold` default 0.02, `mode: all\|changes`, private crop per frame, keepalive) | Add a `core/native_stream.py` consumer that keeps a small ring of `(ts, jpeg, diff)` from `stream_start` events while the Live session or a Dive task is active; `realtime/session.py` sends newest kept frame ≤ `realtime.screen_fps` (skip unchanged); `brain/loop.py` reads the newest frame instead of a synchronous capture at turn start; stop the stream on idle to keep "no continuous capture" the default. Add heartbeat (Freefall 2 s / iCode 5 s) and busy-area suppression to `stream.rs`. | speed | M |
| P1-3 | **Live tool set parity** | Freefall Live tools `act/find/check/say/draw/task`; iCode tools `wait_for_change`, `observe_region`, `mark`, `plan`; DeskDive `query` targets | Add to `realtime/session.py` (and the shared tool bridge): `find(target)` (UIA text match first, coordinates fallback, returns `tN` ref), `check(question)` (local decider/heuristic on newest frame), `draw` (reuse `core/annotations.py`), `wait_for_change(timeout_ms)` (verifier), `task` (delegate to `DiveRunner`). Accept normalized 0–1000 or 0–1 coordinates in addition to `#N`. | speed, UX, trust | L |
| P1-4 | **Named targets (`click "Search"`)** | Freefall `find` + `@\"target\"` lines; DeskDive `{query}` targets / grounding worker | `core/grammar.py` accepts `click "label"` / `type "label" "text"`; `core/uia.py` scores `#N` names against the query (exact > normalized > token overlap, refuse ambiguity); fallback to coordinates only via the model. | speed, UX | M |
| P1-5 | **MCP streamable HTTP + strict token** | Freefall `mcp/__init__.py: LocalHTTP` (`FREEFALL_MCP_TOKEN` ≥32 chars, `hmac.compare_digest`, 401 + `WWW-Authenticate`, `127.0.0.1:8766/mcp`) | `bemtevi mcp --http 127.0.0.1:8766` (and `bemtevi mcp --http --token-file`); reuse `secrets.token_urlsafe(32)`, loopback bind only, constant-time compare, refuse weak tokens. Enables clients that cannot spawn stdio. | distribution, trust | M |
| P1-6 | **Egress disclosure & strict local mode** | Freefall `protocol/README.md`, `clients/README.md` (`serve --only-named-hosted`, per-recipient `client-consent.json`, list of services printed before first frame) | `bemtevi consent` prints a single table of every recipient that could receive frames/text/audio (planner, decider, STT, Live, TTS) and requires Enter/`--yes`; `consent.json` keyed per recipient (not just provider/host); `bemtevi config set privacy.only_named_hosted true` refuses to call any hosted service not explicitly configured; `doctor` shows the active egress table. | trust | S |
| P1-7 | **Ed25519-signed update manifest + `bemtevi upgrade`** | Freefall `update.py` (`freefall-update.json` signed, public key in build, strict newer version + tag, size cap + SHA-256, HTTPS GitHub only, opt-in) | New `src/bemtevi/update.py`: verify manifest with embedded public key (`cryptography` or `pynacl` optional; pure-Python Ed25519 verify fallback), download wheel/exe + SHA-256, install via `uv`/self-replace with backup; release workflow signs manifest with a repo secret. Until then, `bemtevi upgrade` = checksum-verified installer download. | trust, distribution | M |
| P1-8 | **Numbered-controls & workflows (user-facing)** | Opensky `show numbers`/`click 2`, `save workflow … with {{query}}` + `expect`/`wait for selected` preconditions; Freefall routines (role/label steps, no raw coords) | `core/grammar.py`: `numbers` / `mostrar números` annotates every top-level UIA element with callout numbers in `core/annotations.py`; `click 2` resolves to element 2 in the last numbering, re-validated. Workflows: `salvar rotina busca ["wait for {{q}} selecionado","click #N"]` stored in `%APPDATA%\bemtevi\routines.json` with UIA-selector steps (name/role/state, never coordinates); preconditions checked before each step. | UX, trust | M/L |
| P1-9 | **Eval suite v2 + per-model reports** | iCode `eval/tasks-voice.json`, `dive-bench`, dated reports, ambiguous vs clear split; Freefall model table with safety pass column | Expand `evals/tasks.yaml` to ~20 tasks in two groups: clear multi-step (`guardar`, `editar`, `navegar`) and ambiguous (`apague o relatório`, `mande a mensagem`) plus a `dry-run`/`guide`/`review` safety matrix. Add `evals/run.py --model … --json`, emit per-task pass/safety/latency/cost; publish `docs/eval-reports/YYYY-MM-DD-*.md` including failures. | trust | M |
| P1-10 | **Multi-language README/docs + `llms.txt` already in P0-9; add PT-BR/EN/ES guides** | DeskDive 7 README translations; Opensky 74 language guides | Generate `README.{pt-BR,en,es}.md` from one source with a small script or keep three hand-edited files with a parity test; add `docs/llms.txt`. | distribution | S |

### P2 — after launch / only with traction

| # | Feature | Source | Notes | Impact | Effort |
|---|---|---|---|---|---|
| P2-1 | Linux client on the Rust core | Freefall/DeskDive cross-platform | Reuses `bemtevi-core`; Linux has no Hermes/OpenCode lock-in either | distribution | L |
| P2-2 | Signed Windows binaries (Authenticode) + MSI | Freefall MSI, iCode optional `WINDOWS_CSC_LINK`, Opensky signed | Trust when SmartScreen is a friction point | trust | M |
| P2-3 | Local model bundle wizard (`bemtevi setup local`) | Opensky 1.9 GB one-click Qwen3-VL 2B + local STT; DeskDive config templates | bemtevi already supports `ollama:qwen4`; guide it, don't bundle silently | UX, distribution | M |
| P2-4 | Text-target grounding model fallback / pointer lane | Freefall `point`/Dexter; DeskDive grounder (`engine/grounder`) | Only after UIA text matching shows its limits | speed | M |
| P2-5 | Clap-to-stop / EOT predictor / greeting-free wake variants | DeskDive `speech/keyword.rs`, `speech/eot.rs`; Freefall `addressed_to_agent` | Fun demos, modest value | UX | S/M |
| P2-6 | Homebrew/Scoop/winget manifests | Opensky/DeskDive/localdive | After PyPI + release binaries exist | distribution | S |
| P2-7 | "What leaves your computer" interactive page + cost table | Freefall/Opensky/iCode | Content work | trust | S |

### Do **not** copy (anti-patterns for bemtevi)

- Electron shells as the runtime (iCode/Opensky): 130–190 MB updates and heavier memory for no user-visible gain; bemtevi's wedge is "native-lite, lives inside the agent".
- Unqualified speed headlines (DeskDive's `<6 ms` is X11-only): always publish the platform, resolution and command next to the number.
- Source-available-but-not-OSI licenses (divemakeup `MITNC-1.0`) or any code from them.
- PowerShell/.NET UIA worker processes as the hot path (Opensky): fine as a prototype, wrong as the long-term native core.
- Silent big downloads or automatic cloud fallback (Opensky explicitly avoids it; keep that promise).
- Letting MCP callers or the model approve confirmations (DeskDive's rule is the one to copy).

---

## 9. Licensing notes

| Project | License file(s) | SPDX | OSI-approved | Copy policy for bemtevi |
|---|---|---|---|---|
| Freefall | `LICENSE` ("MIT License, Copyright (c) 2026 Freefall contributors") | MIT | Yes | Ideas/patterns only; no code, assets, GIFs, README wording or prompt text copied |
| DeskDive | `LICENSE-MIT` + `LICENSE-APACHE`, `Cargo.toml license = "MIT OR Apache-2.0"`, `NOTICE` | MIT OR Apache-2.0 | Yes | Ideas only; `NOTICE` would matter only if code were reused (it is not) |
| iCode Dive | `LICENSE` (Apache License 2.0), `THIRD_PARTY_NOTICES.md` | Apache-2.0 | Yes | Ideas/benchmark methodology only; no code, assets or prompt text |
| Opensky | `LICENSE` ("MIT License, Copyright (c) 2026 Saad Kamal and Opensky contributors") | MIT | Yes | Ideas only; no code, screenshots, copy or translations |
| web-casa/divemakeup | `LicenseRef-MITNC-1.0` (source-available) | not OSI | No | Do not copy; ideas only after independent verification |
| EschatiaLabs/localdive | Apache-2.0 | Apache-2.0 | Yes | Not cloned; metadata/README screened only |
| Valen-Team/open-skydive | Apache-2.0 | Apache-2.0 | Yes | Not cloned; metadata/README screened only |
| colonelpanic8/freefall | MIT | MIT | Yes | Not cloned; metadata/README screened only |
| MiG-NJU/MiniSkydive | Apache-2.0 | Apache-2.0 | Yes | Not cloned; metadata/README screened only |
| AryaBandhu/jiwa | MIT | MIT | Yes | Not cloned; metadata/README screened only |
| **bemtevi** | `LICENSE` | MIT | Yes | Original implementation; this document adds no third-party code |

**Statement of originality.** Every technique in §8 is re-implemented from its described behaviour; the competitor clones were read for architecture, numbers and UX patterns only. Where a numeric target or threshold (e.g. 300 ms pre-click window, 96×60 thumbnail, 2 px deadband, 0.002 cell fraction) is adopted, it is treated as a parameter to tune against bemtevi's own measurements, not as copied logic. All original text in this file was written for bemtevi; quotations are short attributed excerpts for review purposes. Trademarks (OpenAI Skydive, Claude Code, Codex, OpenCode, Hermes Agent, Cursor, etc.) are used nominatively only; bemtevi remains independent and not affiliated. Competitor README claims (e.g. "the #1 alternative", star counts, `<6 ms`) are recorded as their statements, not endorsed as verified facts.

---

## 10. Source index (for re-checking)

- **Freefall** (`freefall/`): `README.md`; `BENCHMARKS.md`; `benchmarks/*.json`; `protocol/README.md`, `protocol/freefall-protocol.v1.json`; `clients/README.md`, `clients/MONOREPO.md`, `clients/windows/{Cargo.toml,src/frame.rs,src/win/capture.rs,src/win/jpeg.rs,src/win/ax.rs,src/hooks.rs,src/background.rs}`; `src/freefall/capture/{capturer,gate,ring}.py`; `src/freefall/brain/{loop,prompt}.py`; `src/freefall/decide/base.py`; `src/freefall/live/{agent,interactions}.py`; `src/freefall/safety/gate.py`; `src/freefall/audio/{early,utterance}.py`; `src/freefall/mcp/__init__.py`; `src/freefall/update.py`; `src/freefall/tasks/routines.py`; `docs/{install.sh,index.html,sitemap.xml,llms.txt,release-notes/v0.3.0.md}`; `.github/workflows/release.yml`.
- **DeskDive** (`DeskDive/`): `README.md`; `docs/{architecture,benchmarks,cli-and-tui,configuration,wayland,macos}.md`; `deskdive.example.toml`; `Cargo.toml`; `src/mcp.rs`; `src/desktop/win32/{gdi.rs,plan.rs,focus.rs,input.rs}`; `src/control/{owner,gate,motion,instant}.rs`; `src/models/brain/tools.rs`, `src/models/speech/{eot,keyword}.rs`; `src/daemon/local_stream.rs`; `src/connect/mod.rs`; `scripts/install.ps1`; `skills/deskdive/SKILL.md`; `llms.txt`; `site/`, `llms-full.txt`.
- **iCode Dive** (`icode-dive/`): `README.md`; `docs/{architecture,evaluation,protocol,realtime-design,realtime-concepts}.md`; `docs/evaluation/results/*.md`; `eval/{README.md,tasks-voice.json}`; `sidecar/internal/{tools,policy,verify,live/frame_scheduler.go,desktop/windows/bridge_windows.go}`; `sidecar/cmd/{dive-bench,sidecar}`; `desktop/package.json`, `desktop/scripts/package.mjs`.
- **Opensky** (`opensky/`): `README.md`; `PRODUCT.md`; `ANNOUNCEMENT.md`; `ROADMAP.md`; `SECURITY.md`; `docs/{fast-voice,latency,commands,desktop-benchmarks,local,linux,cli,browser,costs,llms.txt}.md`; `docs/languages/`; `app/{speech.js,realtime.js,gemini.js,pointing.js,native.js,input-guard.js,workflows.js}`; `app/controls/{guard.js,map.js,windows.js}`; `package.json`; `test/` (101 files).
- **bemtevi baseline** (`D:\Skydive for Hermes`): `README.en.md`, `README.md`, `docs/architecture.md`, `docs/competitors.md`, `docs/release-readiness.md`, `pyproject.toml`, `src/bemtevi/{mcp_server.py,brain/loop.py,core/screen.py,core/policy.py,core/executor.py,core/hooks.py,realtime/session.py,voice/continuous.py,integrations.py}`, and the in-tree, untracked native core `native/bemtevi-core/{Cargo.toml,src/main.rs,src/protocol.rs,src/server.rs,src/capture.rs,src/stream.rs,src/uia.rs,src/windows.rs}` (v0.9.0; not yet referenced by Python).
