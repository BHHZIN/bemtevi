# Changelog

## v0.10.0 — native plugins: bemtevi inside Hermes Desktop and OpenCode (Claude Code stays skill + MCP)

- **Hermes Agent / Hermes Desktop → native plugin** (`plugins/bemtevi/`): registers `bemtevi_observe`, `bemtevi_act`, `bemtevi_run_task`, `bemtevi_task_status`, `bemtevi_stop`, `bemtevi_set_mode`, `bemtevi_models`, `bemtevi_confirm`, `bemtevi_popup` as **native Hermes tools** (toolset `bemtevi`) plus `/bemtevi-popup`, with screenshots returned in Hermes' multimodal envelope. **No `mcp_servers` block needed**. `bemtevi setup hermes --write` installs it, enables it with `hermes plugins enable bemtevi`, removes the legacy `bemtevi-popup` plugin and migrates the old `mcp_servers.bemtevi` entry out of `config.yaml` (backup `.yaml.bak`). The plugin bridges to one `bemtevi mcp` child with a sanitized environment (strips Hermes' Python 3.14 `PYTHON*`/`__PYVENV_LAUNCHER__` so the bemtevi 3.12 tool venv launches cleanly).
- **OpenCode (CLI + Desktop) → native plugin** (`~/.config/opencode/plugins/bemtevi/`, or `.opencode/plugins/bemtevi/` with `--project`): one package that works with both loaders OpenCode 1.19 uses — **V2** (`id` + `setup(ctx)` via `ctx.tool.transform`, loaded by the Desktop/server from the global plugins dir) and **V1** (`server()` hooks with zod tools, loaded by `opencode run` via the `plugin` entry). It registers the same 9 `bemtevi_*` tools directly in OpenCode's tool registry (one `bemtevi mcp` bridge child, screenshots as file attachments), enforces `mode="guide"` for `/bemtevi-guia` sessions, and starts the floating bar through the bridge. `bemtevi setup opencode --write` removes the old `mcp.bemtevi` / `mcp.servers.bemtevi` entry from `opencode.json(c)` (backup `.bak`, comments/other keys preserved).
- **Claude Code (closed source) → skill + MCP** unchanged (`bemtevi setup claude-code --write`).
- Legacy MCP mode remains available with `bemtevi setup hermes --mcp --write` / `bemtevi setup opencode --mcp --write`.
- Bundled plugin sources live in `src/bemtevi/resources/plugins/{hermes,opencode}/bemtevi/` (inside the wheel).
- Docs: rewrite of `docs/hermes-setup.md` + `docs/opencode-setup.md`, README “where it runs” wording updated.
- Tested live: Hermes 0.20.x plugin → native `bemtevi_observe` + `bemtevi_act` (guide callout) in a fresh Hermes home; OpenCode 1.19.6 → native `bemtevi_observe` + `bemtevi_act` with image attachment in the tool result.

## v0.9.0 — 2026-12-21 — “Skydive mode”: Rust core, live stream, hands-on takeover, guardrails

### Native Rust core (`native/bemtevi-core`, packaged in the wheel)
- New `bemtevi-core.exe` sidecar (JSON-lines stdin, framed binary stdout): GDI capture, area-average downscale,
  cursor marker, JPEG encode (`jpeg-encoder`), 96×54 luma thumb diff, UIA tree (`FindAll(Subtree)` + lazy
  property reads), monitors/foreground/z-order windows, focus, change-gated live stream and self-bench.
- Python client `bemtevi/core/native.py`: one daemon per process, auto-restart on failure, event listeners,
  `BEMTEVI_NATIVE=auto|0|1`, `BEMTEVI_CORE` override, graceful shutdown, `doctor` status.
- Wired into `core/screen.py` (capture, monitors, JPEG diff), `core/uia.py` (enumerate + validate),
  `core/windows.py` (foreground/list/focus). Pure-Python fallback stays when the binary is missing/disabled.
- `bemtevi bench --compare [--stream] [--json]` compares Python vs native and measures real stream fps.
- `scripts/build-native.ps1`, CI Rust build/test on Windows, wheel bundles `bemtevi/resources/bin/bemtevi-core.exe`.

### Live perception (“Skydive mode”)
- `core/stream.py`: RAM-only `FrameRing` (evicted by `stream.ring_s`), momentum decay (`stream.quiet_s`),
  `LiveFrameSource` (native change-gated stream when available, Python capture thread otherwise),
  `compose_strip` (before/after filmstrip) and `glide_positions` (cursor path).
- Live engine: adaptive upstream pacing — idle keyframes + motion bursts capped by the provider
  (`realtime.screen_mode`, `screen_fps`, `screen_active_fps`, `screen_keyframe_s`, `screen_quality`).
  `max_video_fps`: Gemini 2, Qwen 2, OpenAI 0. `observe_screen`/`act` return `motion` info.
  `FakeRealtimeBackend` now accepts video (`supports_video=True`, `max_video_fps=30`) and records frames/cancels.
- Dive planner: after a reactive screen change the next turn gets a **MOTION STRIP** (2 frames side by side:
  before → now) as a second image part (`planner.motion_strip`, `motion_strip_tile_w`), plus prompt guidance for
  progress bars/loading. `user_message()` accepts `extra_images`.

### Hands-on takeover (user input always wins)
- `Runtime` now wires the global hook activity callback: physical mouse/keyboard during a Dive task or Live
  session pauses the agent (`human_paused`), shows “pausado — você está no controle”, and listens for
  “continuar”/typed text/▶ to resume. Esc×2 / stop clears everything.
- `DiveRunner.pause()/resume()`: freezes between plan lines, cancels the rest of the plan, re-observes after
  resume and injects a `USER UPDATE` telling the planner the human acted. `Executor.pause_check` aborts in-flight
  actions. `RealtimeSession.pause_for_human()/resume()`: drops audio/frames, invalidates `#N` refs, sends
  `response.cancel` to OpenAI/Qwen backends, and `act` returns `paused_by_user`/`wait_for_user`.
- `voice.intents.resume_intent()` for “continuar”, “pode continuar”, “retoma”, “segue”, “resume”…
- Popup: registers takeover listener, pauses Live, shows chips, resumes on typed text/“continuar”, clears on stop.

### Safety guardrails (deterministic)
- Enter/Ctrl+Enter/Alt+S after a composed text burst (≥ `safety.send_text_min_chars`, same window, 3 min) now
  requires confirmation with an excerpt of the typed text in the capsule.
- `shift+delete`, `ctrl+enter`, `alt+s` added to risky keys; `Delete` in Explorer asks; drag onto trash/risky
  targets asks; `open` denies shells/system tools, dangerous schemes and shell metacharacters, and confirms
  mailto/tel/file/dangerous extensions.
- Typed-text guard: API keys/tokens/private keys are hard-denied (pattern name only, never the secret);
  destructive shell text is hard-denied; text containing line breaks asks for review.
- `Executor` now reports real `self_elevated` from `winapi`; `safety.max_actions` and `safety.max_runtime_s` are
  enforced by `DiveRunner` (journal `limit` event, status failed with reason).
- Expanded risky words: allow/permitir/sempre permitir/confiar/run anyway/executar assim mesmo/encaminhar/responder/
  confirmar envio.

### Overlay agent cursor
- `overlay.cursor = auto|always|off`: visible click-through cursor sprite glides to targets (classic arrow + amber
  dot + “bemtevi” tag) in `core/annotations.py`; emitted for `point`/`callout`/`circle`/`highlight` annotations
  and for background actions / `always` mode. Excluded from captures.

### Fixes
- Config round-trip: `None` values are no longer persisted as `""` (old configs with `planner.temperature = ""`
  no longer crash with `could not convert string to float`).
- Fake realtime backend records streamed video/cancels for offline tests.

### Docs / research
- `docs/research/competitors-deep-dive.md` — how Freefall, DeskDive, iCode Dive and Opensky are built (ideas only,
  no code copied) + adoption matrix.
- `docs/research/skydive-video-breakdown.md` — claim-by-claim teardown of “OpenAI Skydive Explained in 10 Mins”
  with the status of each idea in bemtevi.
- `docs/benchmarks.md` + raw JSON; `scripts/smoke_mcp.py` real MCP smoke test (OpenCode ↔ Hermes ↔ any MCP client).

### Tests
- New: `test_stream.py`, `test_takeover.py`, `test_policy_extra.py`, `test_motion_strip.py`, `test_agent_cursor.py`,
  `test_native.py` (Windows, skips when the binary is absent), Rust unit tests in `capture.rs`.
