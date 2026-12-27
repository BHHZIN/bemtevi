# bemtevi

> **The bird that sees and speaks.** Open-source, voice-first computer use for **OpenCode**, **Hermes Agent** and **Claude Code** on Windows.

bemtevi (Brazilian great kiskadee — *bem-te-vi* literally means "I saw you well") is a computer-use companion
inspired by OpenAI's Skydive and by Freefall. It gives agents **eyes** (screen capture + Windows UI Automation),
**hands** (clicks, typing, scrolling, shortcuts), **voice** (global push-to-talk with local faster-whisper STT)
and a **safety gate** with a physical confirmation pill — packaged as a **skill + MCP server** so OpenCode,
Hermes Agent and Claude Code can drive your desktop with **any model you pick** (OpenCode Go, local Ollama/Qwen 4,
any OpenAI-compatible endpoint).

> Independent MIT project. **Not affiliated** with OpenAI, OpenCode, Nous Research or Freefall.

> 🐣 **New here? Start with the tutorial explained like you are five:** [`docs/tutorial-eli5.en.md`](docs/tutorial-eli5.en.md) · [Português](docs/tutorial-eli5.md)

## Windows preview · 0.24.0rc5

[Download the x64 installer and verify its SHA-256](https://github.com/BHHZIN/bemtevi/releases/tag/v0.24.0rc5).
The installer is unsigned and prepares the local MCP cache. Existing Hermes users should
refresh the native plugin under **Integrations**, then restart Hermes.

On Windows, a **Bemtevi** label identifies the MCP pointer even when the bar is closed.
When switching documents, the agent checks the window and the selection reported by Calc.
If a formula is still being edited in another spreadsheet, finish editing and observe again.
[Paired GPT Terra benchmark](docs/terra-windows.md).

In a bound workspace, Bemtevi blocks known dialog triggers, rechecks controls before clicking
and stops input if the app takes focus. Windows may refuse a focus restoration request.
[Writer, Calc and Edge measurements](docs/daily-windows.md).

**To work across two monitors**, move the target window to the secondary display.
In the Bemtevi bar, open **⋯ → Second screen** or press **Alt+2** and pick the window.
A navy pointer with a yellow edge follows the gestures. The agent pauses if you move onto
that display or another window covers its target. App support varies. Run `bemtevi workspaces`
to see window identifiers and `bemtevi mcp --workspace hwnd:123` to bind an MCP server to one.
Use the identifier printed for your own window. A program can still activate itself, which
interrupts a bound action. This mode shares the Windows session and requires no virtual machine.

Open **Settings → Model** to use **ChatGPT · Codex MCP** with GPT-6.1 Terra, or **Claude Code · MCP**
with your CLI login. Direct API connections are available through **OpenAI API** and
**Claude API · Anthropic**. [Set up a provider](docs/first-run.md).

If you have the **Windows x64 installer**, open it, choose **Configurar o bemtevi** and try the
offline demo. It includes Python, Tk and the native Windows core. The installer leaves PATH and agent
profiles untouched. Voice is an optional extra in the Python installation.

From this checkout, run `uv sync --locked --extra dev`, then `uv run --no-sync bemtevi onboard`.
For **Hermes**, select the native plugin during onboarding. It starts its own MCP server over stdio.
Restart Hermes Desktop after setup. Use direct MCP registration only as a separate installation mode.

- [Interface tour](docs/interface.md) · [First run and task recovery](docs/first-run.md) · [Windows installation and checks](docs/windows-release.md)
- [Try computer use in a second monitor](docs/background.md) · [Reproduce the benchmarks](evals/README.md)

**The agent cursor is the default.** Clicks, drags, scrolling, text and keys target the app window.
If the app refuses an action, the batch stops and leaves your physical devices alone.
A local `--foreground` flag opts into shared input for that run. Run `bemtevi doctor --offline` to check your setup.
[Cursor test and Terra drawing results](docs/paint-comparison.md).

![The bemtevi bar with editable suggestions and an example Hermes profile](docs/media/popup.png)

<details>
<summary>Earlier versions through 0.23.1</summary>

## v0.23.1 — yellow cursor glow, drawing with its own cursor in Paint and click-conflict protection

- **Yellow cursor glow**: the navy arrow now has a gold rim and a warm yellow halo (`rgba(255,196,70)`), staying discreet on light/dark backgrounds — no labels or waves.
- **bemtevi clicks no longer fight yours**: physical clicks/drags/wheel on the agent's monitor pause/abort the agent even in own-cursor mode; before acting there is a quiet window (`safety.human_quiet_ms=250`) and, if you keep using mouse/keyboard, the action is deferred (`safety.human_guard_max_wait_ms=800`) and the `bemtevi_act` batch cancels the rest. On the physical fallback, any mouse movement aborts and returns cursor/focus; on the other monitor (co-work) you stay free.
- **Paint in this older version.** The cat drawing used the physical mouse while hiding the Windows pointer. The current default stops the batch if Paint refuses the drag.
- **Hermes CU Bench v2 — cat in real MS Paint**: `evals/paint_cat_task.py` opens a 1000×700 PNG in `mspaint.exe` with the reference beside it (static Tk window, no browser), the agent draws with `drag` and saves with Ctrl+S; raster rubric `paint-cat-raster-v1` (8 criteria) and PNG/screenshot artifacts. Clean run: **1/1 · 8/8 · 118.5 s · 20 calls · $0.0784** (artifact `docs/benchmarks/artifacts/draw_cat_f175a832db98.png`, JSON `2026-12-23-hermes-cu-draw-cat-v2.json`). Against the published Hermes numbers on Excalidraw (132.1 s / 18 calls / Astra Low / Linux X11), the time is close, but it is not apples-to-apples; the v2 office tasks (10 rows, 12 invoices, 8 rows/6 cells) are left for a separate clean run. Details in [`docs/hermes-bench.md`](docs/hermes-bench.md).
- **Tests/version**: **484 tests passing**, `ruff` clean; wheel `bemtevi-0.23.1-py3-none-any.whl`.

## v0.23.0 — navy cursor with no labels/waves (~146 fps), multi-monitor freedom and Hermes CU Bench

- **Redesigned cursor**: a rounded **dark-navy pointer** with a cyan glow and soft shadow (only the pointer, no cloud/bubble). Rendered with per-pixel alpha (`UpdateLayeredWindow`) on the same persistent Tk window, click-through and excluded from capture. **No messages beside the cursor** (“click”, “typing”, “bemtevi”…) and **no waves/ring/ripple/halo** or automatic HUDs — only the glide and explicit annotations (`point`/`callout`/`circle`/`highlight`) + confirmation remain. Minimum-jerk + Fitts motion with 5 ms ticks, gentle velocity lean, click squash (0.90→1.0) and subtle glow breathing. Measured: **146/150 fps** (145 fps under Tk load), **one single window across 7 moves**.
- **Multi-monitor freedom**: bemtevi stays **pinned to its monitor/window** (`core/affinity.py`): if you click or type on the other monitor, it keeps working where it was. Monitor-scoped input means your keyboard/mouse on the other monitor no longer pauses or aborts the agent (Esc×2, PTT and Enter/Esc confirmation remain global). In the own-cursor lane, `type` tries **background typing first without stealing focus** and restores your window when focus is unavoidable; if a background click fails while you are on the other monitor, the physical fallback is **deferred** instead of grabbing your mouse (`desktop.own_cursor_fallback=auto|always|never`). New keys: `desktop.monitor_isolation=true`, `desktop.monitor_isolation_ttl_s=120`, `desktop.background_typing=true`, `desktop.focus_restore=true`, `safety.input_scope="monitor"`; over MCP, `bemtevi_observe/act(..., rebind=true)` moves the pin to your current window; `bemtevi doctor` shows monitors and isolation. Verified live with Notepad + another foreground window on the other monitor (`WM_CHAR` typing with no focus steal, and focus restored on the fallback path).
- **Hermes CU Bench**: `evals/hermes_cu_bench.py` mirrors the Hermes Agent PR #173479 task shapes (`returns`, `browser_editor`, `spreadsheet`, `draw_cat`) in a deterministic local app using the real OpenCode engine + bemtevi plugin (`fast` profile). One trial/task: **4/4**; three office tasks in **45.0 s / 17 calls / $0.022** vs Hermes' published **159.4 s / 37 calls / $0.989** (Astra Low, private Linux X11); cat **23.1 s / 8 calls** (local canvas, rubric 8/8) vs **132.1 s / 18 calls** (Excalidraw). **Not apples-to-apples** (different model, OS, fixtures and difficulty; 1 trial); our driver micro: 1,571 ms (3 clicks + UIA re-read, not end-to-end). Method and caveats in [`docs/hermes-bench.md`](docs/hermes-bench.md); future Hermes PR plan (not started) in [`docs/hermes-pr-plan.md`](docs/hermes-pr-plan.md).
- **Tests/version**: **409 tests passing**, ruff clean; wheel `bemtevi-0.23.0-py3-none-any.whl`.

## v0.22.0 — prompt-time pre-observation, fast model (~1.2 s response), human-fast cursor (Fitts + minimum-jerk)

- **Prompt-time pre-observation** (`engines.py`, `popup.py`): the popup captures the screen + `#N` elements before launching OpenCode and attaches the JPEG (`-f`) and observation to the prompt (`[TELA INICIAL JÁ ANEXADA]`); the model starts directly with `bemtevi_act`, dropping the first `bemtevi_observe` round trip (~82–87 ms capture; `popup.opencode_preobserve`). `find_exe` now unwraps npm `.cmd` shims to the real `.exe` — cmd.exe no longer breaks on quotes/`&` from the observation.
- **`deepseek-v4.1-flash-fast` model**: TTFT matrix (`evals/ttft_bench.py`) measured ~608 ms text / ~690 ms with an image vs ~1130 / ~1743 ms for flash low. The new `fast` profile (fast model + pre-observation) scores **action-response p50 2911 → 1196 ms** (2.43×; mean 2.58×), TTFT 2112 → 1117 ms, task time p50 23.5 → 15.4 s (mean −34%), 6/6 success (18/18 valid runs). Versus Skydive's published 17×/26× and ~5.5× on OSWorld 2.1 we are still behind on the multiple, but far ahead of v0.21.1 and not apples-to-apples.
- **Human-fast cursor** (`AgentCursor`): **minimum-jerk** trajectory + **Fitts's law** duration (by target size) + gentle arc, click press feedback (0.88× arrow + ring) and native `SetWindowPos` movement with Tk fallback. Measured **125 fps** alone and **under Tk load**, one single window across 7 moves, continuity from the previous target.
- **Dive & Live**: `dive` profile (`bemtevi run --json --max-turns 24`, journal metrics) piloted: 3/3 in both pilots (Dive+flash p50 11.4 s / response 2516 ms; Dive+flash-fast p50 25.5 s / response 1550 ms; 1 trial, tiny sample, no clear winner vs OpenCode `fast`), in `docs/benchmarks/2026-12-22-dive-pilot-v0.22.0.json` and `2026-12-22-dive-fast-pilot-v0.22.0.json`; warm server dropped (CLI 1.19.6 streaming bug); real Live/realtime not measured (no Gemini/OpenAI/Qwen key — offline fake only).
- **Tests/version**: **370 tests passing**, ruff clean; wheel `bemtevi-0.22.0-py3-none-any.whl`.

## v0.21.1 — one smooth persistent cursor (~136 fps) + hardened Reflex Bench rerun (12/12)

- **Persistent, smoother agent cursor** (`core/annotations.py`, `AgentCursor`): previously every move created a **new Tk window**, animated it with `after(8)` (~65 fps ceiling measured) and the TTL destroyed the cursor — so it "respawned" at the user's pointer for every click. Now a **single persistent Toplevel** is reused: time-analytic animation (cubic ease + gentle arc) with mid-flight retarget without jumping, 7 ms ticks (~140 Hz) with a balanced 1 ms timer, label redrawn in place and arrival pulse. Measured: **136/131 fps** and **1 window after 6 moves** (before: 6 windows; ~65 fps ceiling).
- **Executor remembers its cursor** (`core/executor.py`): the first action still starts at the human pointer, then every move starts from the **agent cursor's last position** (`from_x/from_y`) with duration from the real distance; drag continues to its release point.
- **Hardened Reflex Bench rerun** (`evals/reflex_bench.py`): page `ready` handshake, exact title + foreground check before the engine starts, a watcher that kills the engine if the window vanishes, and tree-scoped cleanup → **12/12 valid runs**, 6/6 success per profile. Results (v0.20.2 → v0.21.1): action response p50 **2981 → 2636 ms** (−11.6%; mean −15.2%, 1.18×), steps 4.33 → 3.83, reasoning tokens **6856 → 3416** (−50%), end context −17.8%, task time p50 16.3 → 15.1 s (mean −13.3%), TTFT flat; caption 3.1% → 100%; **micro_cursor** 136 fps / 1 window. Versus Skydive (OSWorld 2.1: 17×/26× response, ~5.5× time): real but modest local gain, not an apples-to-apples comparison — see [`docs/reflex-bench.md`](docs/reflex-bench.md).
- **Tests/version**: **330 tests passing**, ruff clean; wheel `bemtevi-0.21.1-py3-none-any.whl`.

## v0.21.0 — faster reflexes + big answers that fit the screen in plain language (ELI5)

- **Faster reflexes in the OpenCode engine**: the plugin now **compacts old history before every model call** (`context.js`, `experimental.chat.messages.transform` hook): the 2 newest tool results keep their screenshot, older ones lose images/stale observations. `opencode run` also gets **`--variant low`** by default (`popup.opencode_variant`), cutting long thinking before each click. Measured: 5 observations + reply in 11.7 s, steps of 1.2–1.8 s and context flat at ~8k tokens (it used to grow ~2.8k/step and steps reached 8–10 s).
- **Reflex prompt**: the agent is told to **chain 2–6 predictable commands in one `bemtevi_act`** (e.g. `click A → wait 250 → click B → press esc`) with short waits instead of one click per call. The source checkout's own skill is now copied to the engine.
- **Simple output (ELI5 style)**: `say`, `callout`, `done` and the final reply follow plain explanation — answer in one sentence, everyday words, 3–6 short bullets, next step at the end.
- **Big caption fits the screen**: with `popup.caption_autofit=true`, long answers **spread wider up to the monitor work area, grow taller and only then shrink the font** (down to 11 px) instead of showing just the last 4 lines. Big captions sit top-center and never swallow the agent's clicks (`set_popup_clickthrough` covers overlays).
- **Local benchmark + research**: `evals/reflex_bench.py` (Reflex Bench) measures `before` (v0.20.2) × `after` (v0.21.0) with the same model on 3 deterministic local tasks — action response time, task time/success, steps, tokens and context — plus a caption microbench; the survey of Skydive/competitor benchmarks (OSWorld 2.1, WindowsAgentArena, Skydive-Arena…) and results are in [`docs/reflex-bench.md`](docs/reflex-bench.md). The prompt example now uses a literal `\n` between commands (the old `split()` turned it into spaces and the model sent invalid merged commands). **Result (valid runs):** action-response p50 2203→2030 ms (-7.9%), steps 6.17→5.2, reasoning 360→206 tokens/run, end context 12.9k→8.5k tokens, task time p50 25.8→20.3 s (mean tied); caption 3.1%→100% of the text visible.
- **Tests/version**: **314 tests passing**, ruff clean; wheel `bemtevi-0.21.0-py3-none-any.whl`.

## v0.20.2 — OpenCode and Hermes Agent no longer show as “partial”

- **Cause**: the “installed” state in Settings → Integrations only checked skill + **legacy MCP** entry; native setup installs a plugin and removes the old MCP entry, so OpenCode and Hermes stayed “partial” even when working.
- **Fix**: `integration_status()` now has `hermes_enabled` and `*_ready` (skill + legacy MCP **or** native plugin; Hermes requires the plugin in `plugins.enabled`); `integration_state()` uses it and the checkbox is pre-checked; `bemtevi doctor` shows `habilitado=sim/não`.
- **Hermes without `HERMES_HOME`**: status/setup now use the **active Hermes Desktop profile** (`operator` via `active-profile.json`) instead of `~/.hermes`.
- **Tests/version**: new `tests/test_integration_status.py`; **303 tests passing**, wheel `bemtevi-0.20.2-py3-none-any.whl`.

## v0.20.1 — saving Settings no longer freezes the app

- **Fix**: clicking **Save** in Settings froze the window because integration setup ran on the Tk thread and synchronously called `hermes plugins enable bemtevi` (~10 s).
- **Now asynchronous**: the button shows **“Saving…”** (disabled, wait cursor) and the app stays responsive; when done, the summary appears and the screen applies the language/reopens if needed. If the Hermes plugin was already enabled, the CLI is skipped (0.018 s vs ~10 s).
- **Tests/version**: new `tests/test_save_async.py` + responsive-UI assertions in the Tk tests; **300 tests passing**, wheel `bemtevi-0.20.1-py3-none-any.whl`.

## v0.20.0 — bemtevi in 3 languages (PT/EN/ES) with a language switcher in Settings

- **Real multilingual support (PT/EN/ES)**: popup (status, chips, confirmations, buttons, menus, mini pill, voice, live, errors), Settings/onboarding (models, hints, safety, integrations, Hermes profile, summaries) and executor/policy/runtime messages now speak the language selected in `ui.language`.
- **Change language in Settings**: **Settings → Safety & look → Language** → `Português (BR)` · `English` · `Español` → **Save**. The Settings screen reloads in the new language right away and the popup refreshes its labels/menus immediately; close and reopen bemtevi to apply theme/language across the whole app (the summary tells you).
- **Tests/version**: new `tests/test_i18n.py` (tr3/catalog + full Tk flow switching to Español inside Settings); **299 tests passing**, wheel `bemtevi-0.20.0-py3-none-any.whl`.

## v0.19.0 — the agent gets its own cursor (your mouse stays free) + Parar really stops it

- **Agent cursor.** The on-screen arrow indicates where the agent is pointing. See the [current input policy](docs/background.md) for physical device access.
- **Your mouse stays yours**: with the own cursor, moving the mouse **no longer pauses** the agent (mouse takeover is off by default; override with `safety.takeover_on_mouse`). Physical **keyboard** input still pauses it.
- **Parar really works**: the **Parar** button (and `Esc`, tray, quit) now kills the engine’s **whole process tree** (`.CMD` shim → `opencode.exe` → MCP bridge), not just the wrapper; the popup shows “parando…”, has a 1.5 s watchdog and never gets stuck “busy”. The popup PID is protected even when it was spawned as a child of the MCP bridge.
- **Tests/version**: **297 tests passing**, `ruff` clean (new `tests/test_stop_tree.py` and own-cursor/fallback/takeover cases in `tests/test_agent_cursor.py`); wheel `bemtevi-0.19.0-py3-none-any.whl`.

## v0.18.1 — gear ⚙ in the mini pill too

- **Mini pill with a gear**: the tiny chat now has **⚙** on the right of its icons — text field · 🎤 mic · ↑ send · 💬 chat · **⚙ settings**. Clicking the gear opens Settings inside the app (the pill expands into the embedded screen; `Close`/`Esc` returns to the chat).
- **Vector icon**: `bar_ui.gear_icon(26)` draws the gear in the same circular style as the other icons, no font dependency. Pill widths adjusted for 4 icons (`MINI_CHROME_W` 148; base ~228 px; cap `popup.mini_width` = 420).
- **Tests/version**: gear icon, new pill widths and the mini-pill Settings flow in the Tk test; **289 tests passing**, wheel `bemtevi-0.18.1-py3-none-any.whl`.

## v0.18.0 — Settings inside the app: a gear ⚙ in the chat bar

- **Gear ⚙ in the chat bar**: new button next to `⋯` (after speed, engine and Chat/Collapse). One click opens **Settings inside bemtevi itself** — same window, no separate window.
- **Embedded Settings screen (`onboard.py::SetupApp` with `embedded=True` + `popup.py`)**: the window grows to up to 960×660 and shows **Model**, **Safety & look**, **Integrations** (with the Hermes profile chooser) and **Done**; **Save** applies on the next turn (model, safety mode, Hermes profile, integrations, speed), **Close**/`Esc` returns to the chat. Theme and language apply after reopening the app (the screen says so).
- **Everywhere**: the `⋯ → Settings…` menu, orb right-click, tray and `bemtevi settings` open the same in-app screen while the popup is running (the CLI only falls back to the standalone window when the popup is not running).
- **Tests/version**: real gear glyph (Segoe UI Symbol), `bemtevi settings` routing and the full gear → save → close flow (Tk); **288 tests passing**, wheel `bemtevi-0.18.0-py3-none-any.whl`.

## v0.17.1 — the app shortcut opens the expanded Conversation even when the popup is already running

- **The bemtevi icon always opens the Conversation (`cli.py`, `popup.py`)**: `bemtevi popup --show --expanded` with an existing mini/orb popup now sends the new `expand` control verb and expands the Conversation in the same process (previously it only revealed the mini and ignored `--expanded`). With no popup running it still spawns one with `--expanded`. Verified live via the Desktop shortcut (`mini=1` → click the icon → same PID `expanded=1 mini=0`).
- **Tests/version**: new `test_cmd_popup_show_expanded_reuses_running_popup`; **285 tests passing**, wheel `bemtevi-0.17.1-py3-none-any.whl`.

## v0.17.0 — the agent ignores its own popup (fixes failed clicks) + Hermes profile choice in Settings

- **Failed clicks when the chat covered the screen (`core/windows.py`, `core/desktop.py`, `popup.py`)**: the topmost popup was the culprit. With the chat open (half the screen), the “foreground window” for observation could be bemtevi’s own popup and the agent’s physical click was swallowed by it (`click #51 · FAILED (interrupted…)` / `DENIED (element #51 is not in the current observation)`). Now:
  - `WindowsDesktop.observe()` uses `app_foreground_window()` — it skips bemtevi’s own windows (popup PID read from `popup.json` + current PID) and reports the real app in focus — and `list_windows()` excludes those PIDs.
  - Every mouse/keyboard action (`click`, `move`, `drag`, `scroll`, `type_text`, `press`) runs with `set_popup_clickthrough(True)` (`WS_EX_TRANSPARENT` on the popup’s main HWND) and restores it in `finally`: the click passes through the chat and reaches the app behind it, and the popup never steals the event.
  - After sending from the popup, `_yield_focus_to_app()` hands focus (`bring_to_front`) back to the app window underneath.
- **`focus`/`open` inside a batch (`mcp_server.py`)**: if later lines use `#N`, the server refreshes the UIA observation once after `focus`/`open` so refs resolve against the new window; without `#N` it still skips the extra scan.
- **Hermes profile choice in Settings (`onboard.py`, `core/hermes_profile.py`, `popup.py`, `config.py`)**: **Settings → Integrations** now has a **Hermes profile (Hermes engine)** selector with **Automatic** (follows Hermes Desktop’s active profile) or any user profile (e.g. `operator`, `entrack-coder`, …; the currently active one is marked). It saves `popup.hermes_profile` to `config.toml`; the popup syncs it from disk every turn and prioritises explicit `--hermes-home` → Settings choice `(escolhido)` → automatic detection `(auto)`. Switching profile resets the internal Hermes session and applies on the next turn.
- **Tests/version**: new `tests/test_popup_guard.py` plus new cases in `tests/test_hermes_profile.py` and `tests/test_misc.py`; **284 tests passing**, ruff clean; wheel `bemtevi-0.17.0-py3-none-any.whl`.

## v0.16.0 — automatic Hermes profile detection + bemtevi’s own app icon shortcut (Desktop/Start Menu)

- **Hermes active profile detected automatically (`core/hermes_profile.py`)**: when using the Hermes engine in the popup (or `--engine hermes` without `--hermes-home`), bemtevi resolves the profile in order: explicit `--hermes-home` (Hermes Desktop button) → `HERMES_HOME` when it names a concrete profile → `%APPDATA%\Hermes\active-profile.json` (the Desktop app’s active profile, e.g. `operator`) → sticky `active_profile` file → default profile → most recently modified profile. The profile shows in the status (`hermes_profile=operator`), context (`Hermes · <project> · operator`) and engine-switch note (`— motor: Hermes · perfil operator (auto) —`); if the active profile changes between turns, the internal Hermes session is reset and uses the new `HERMES_HOME`. The Hermes Desktop button handoff keeps its explicit profile and wins over detection. Verified live: `HERMES_HOME` at the root + `active-profile.json` = `operator` started the popup with `hermes_home=...\profiles\operator` and `hermes_profile=operator`.
- **Its own app-style icon (`bemtevi shortcut --desktop`)**: the shortcut now launches `bemteviw popup --show --expanded` (opens the expanded Conversation panel, `Recolher` returns to the orb), with a `bemtevi.ico` generated from the app orb icon and a normal window style. Both shortcuts are already installed on this machine: **Desktop** (`bemtevi.lnk`) and **Start Menu → Programs**; it can also be pinned to the taskbar. No need to open it from OpenCode or Hermes Desktop.
- **Tests/version**: new `tests/test_hermes_profile.py` (detection priority with Desktop active, concrete vs root `HERMES_HOME`, sticky file, default, newest; popup auto-detection + session reset on profile switch + explicit `--hermes-home` respected); **275 tests passing**; wheel `bemtevi-0.16.0-py3-none-any.whl`.

## v0.15.0 — speed control: Fast / Normal / Slow (mouse, keyboard, scroll and caption pacing)

- **Three speed profiles (`speed.profile = fast | normal | slow`)** in `core/speed.py`, applied live to every desktop action and to the caption:
  - **Fast (default)**: keeps the current tuned timings — 70–190 ms adaptive glide, 12 ms click hold, 12 ms/char typing, 200–360 ms drag, 16 ms/notch scroll, 18 ms key hold, caption 100 cps (catch-up 1400 cps).
  - **Normal**: glide ×1.45 (~100–276 ms), 22 ms/char typing, 18 ms click hold, drag ×1.45, scroll 26 ms/notch, 26 ms key hold, caption 82/910 cps — fluid and more human-paced.
  - **Slow**: glide ×2.0 (~140–380 ms), 36 ms/char typing, 30 ms click hold, drag ×2.0, scroll 42 ms/notch, 38 ms key hold, caption 62/630 cps and +15% dwell — deliberate pace for watching/teaching.
- **User controls**:
  - **Speed pill in the expanded chat header** (`Fast` / `Normal` / `Slow`): left click cycles Fast → Normal → Slow.
  - **`Speed` submenu** in the `⋯` menu, the orb right-click menu and the tray menu (radio check on the current profile).
  - **Control verb** `speed` (e.g. `popup_control("speed normal")`; `popup_control("speed")` returns `ok fast`) and popup status includes `speed=fast`.
  - **Config/CLI**: `bemtevi config set speed.profile slow` (aliases `rapido`/`medio`/`lento`/`medium`); the popup saves the choice to `config.toml` and the MCP bridge syncs the profile from disk on each `bemtevi_act`/`bemtevi_run_task`, so a change applies from the agent's very next action even with an open MCP process.
- **Where it applies**: `Executor` (pointer glide, cursor overlay, typing interval, drag), `core/act.py` (click hold, double-click gap, drag pauses, scroll steps, key hold/gaps, direct typing), `CaptionOverlay` (cps, catch-up and dwell, with live `reload_speed()`) and Dive/instant commands (same Executor). Explicit model `wait` commands are unchanged.
- **Tests/version**: **273 tests passing** (new `tests/test_speed_profiles.py`: aliases, profile ordering, Executor/cursor/typing timings, caption reload, disk sync and popup `_set_speed_profile`/cycle); wheel `bemtevi-0.15.0-py3-none-any.whl`.

## v0.14.1 — full Skydive style: searching means opening a tab and typing like a person

- **Human-like recipes in the contract and tools**: the `[MODO BEMTEVI ATIVADO]` prompt, tool descriptions (OpenCode plugin, Hermes plugin and MCP/Claude Code server) and the `bemtevi` skill now spell out how a person uses the PC: **search = `press ctrl+t` → `press ctrl+l` → `type "query"` → `press enter` → `wait 900`**, then observe, click/scroll/read the results and only then answer — never answer searches from memory or `webfetch`. Also: open a site (`ctrl+l` + URL), open an app (`open`/Start), switch tab/window, fill forms, find text (`ctrl+f`) and verify each step on screen.
- **Continuity**: the isolated OpenCode engine still denies `webfetch`, `websearch`, `skill`, `bash`, `read`, `edit`, etc. (only `bemtevi_*` tools enabled) and the configured model (DeepSeek with reasoning in `roles.planner`/`popup.opencode_model`) is unchanged — same brain, better hands.
- **Updated skill**: `skills/bemtevi/SKILL.md` gained the **“Estilo Skydive: use o PC como uma pessoa (receitas)”** section and the 2–6 command batches with `wait 300–900` rule; the wheel embeds it as `bemtevi/resources/SKILL.md`. **267 tests passing**; wheel `bemtevi-0.14.1-py3-none-any.whl`.

## v0.14.0 — real computer use: clicks work again, only bemtevi_* tools, and less lag

- **Clicks work again (critical bug fix)**: the physical-input hook stored `last_activity_ts` with `time.time()` (epoch) while `Executor._abort_check` compared it against `time.perf_counter()` (monotonic). After any earlier physical input, **every** `click`/`move`/`drag`/`type` aborted immediately with “interrupted action” — pushing the agent to keyboard/`webfetch`. Both now use `perf_counter()`. `safety.takeover_move_px` (default **6 px**) is now applied: mouse jitter under 6 px no longer aborts actions; buttons/keys/scroll still count immediately.
- **Skydive-style computer use only in the OpenCode engine**: the isolated `bemtevi-engine/opencode/opencode.json` now denies built-in code/web/skill tools (`webfetch`, `websearch`, `skill`, `read`, `edit`, `glob`, `grep`, `list`, `bash`, `task`, `todowrite`, `question`, `lsp`), leaving only the `bemtevi_*` tools enabled (verified with `opencode debug agent build`). The `[MODO BEMTEVI ATIVADO]` prompt is stricter: look at the screen and **act on the PC** (clicks, typing, shortcuts), always `observe → act`, 2–6 command batches with short waits (200–600 ms), prefer `#N`, never replace action with `webfetch`/skills/terminal, and show short `say`/`callout` feedback.
- **Less first-tool-call lag**: the OpenCode plugin now **pre-warms** the persistent `bemtevi mcp` child at load (`mcp.ensure()` in V2 `setup` and V1 `server`) in parallel with model thinking, hiding the ~1.3–2 s Python/Runtime cold start that every fresh `opencode run` process used to pay.
- **`bemtevi_act` without repeated UIA scans**: intermediate re-observations after each command were removed; the initial observation only enumerates UI Automation (~0.24 s on the tested window) when the batch references `#N` — coordinate/annotation-only batches start from a ~1 ms lightweight observation. Each call performs at most 2 observations (light initial + fresh final with screenshot/elements). Measured: `say` + `wait 50` 0.42 s → **0.25 s**; `wait 100` 0.51 s → **0.37 s**; ~0.25 s saved per intermediate action.
- **Non-blocking HUD**: `RemoteHud.status/annotate/log/say` are now fire-and-forget pushes queued to a sender thread (no waiting on the popup's Tk pump or loopback jitter; ordering flushed before `ask_confirm`), direct `AF_INET` connect (no `getaddrinfo`, ~10–25 ms on Windows), popup control backlog 8 → 32.
- **Snappier caption**: `popup.caption_cps` 85 → **100**, `popup.caption_catchup_cps` 620 → **1400**, catch-up thresholds 160/48 chars (mid rate 360 cps) — long one-shot answers finish typing much sooner while keeping the Skydive typewriter feel. Schema 16 migration only touches users still on the old defaults.
- **Tests/version**: **266 tests passing** (new: `test_input_monitor_uses_perf_counter_clock_and_move_threshold`, `test_mcp_act_uses_minimal_observations`; updated OpenCode prompt/permission and schema 16 migration tests); wheel `bemtevi-0.14.0-py3-none-any.whl`.

## v0.13.2 — slimmer, slightly longer mini pill with breathing room under the orb

- **Slimmer and a bit longer pill**: height 46 → **40 px** (radius 20), circular buttons 28 → 26 px, 28 px text field; base width ~184 → **~200 px** (`MINI_MIN_INPUT_PX = 80`) and it still grows with your typing in 4 px steps up to `popup.mini_width = 420`.
- **Air between the orb and the pill**: the gap went from 4 to **8 px** (`MINI_ORB_GAP = 8`) so they no longer look like two stacked/overlapping PNGs; total unit height 88 px (orb 40 + gap 8 + pill 40; `popup.mini_height` default 88, schema 15 migration turns 90 → 88 while keeping explicit choices). The orb still matches the taskbar icon.
- **264 tests passing**; wheel `bemtevi-0.13.2-py3-none-any.whl`.

## v0.13.1 — floating orb now identical to the taskbar icon

- **No more dark rings on the mini orb**: the floating badge now reuses the exact taskbar icon design (`bar_ui.app_icon`): dark disc + **amber rim ring** + glossy bright amber orb with highlight (the old gray/extra badge rings are gone). The outer silhouette is binary on the transparent color (no fringe), with a subtle ±2.5% breathing and state colors (amber idle/working, orange listening, white confirming, green ok, red error, grey paused). **264 tests passing**; wheel `bemtevi-0.13.1-py3-none-any.whl`.

## v0.13.0 — Skydive-style mini chat: orb on top, tiny pill that hugs your typing and appears on hover/click; resizable caption and no pinned annotations

- **Only two modes: mini or expanded chat (the 780×124 compact bar is gone)**: the old "compact bar" state and the header `mini` button were removed. The popup now lives in **mini** (orb; hover or click reveals the tiny pill) or in the **expanded chat** (history drawer + composer). The speech-bubble icon in the pill opens the expanded chat; `Collapse` in its header returns straight to the orb (no intermediate bar), restoring the orb to its exact previous spot unless you dragged the big window. `--expanded` (or `popup.mini = false`) starts in the expanded chat. Inside mini, `Esc` closes the revealed pill before hiding the orb.
- **Mini chat is the default (`popup.mini = true`) and behaves as one movable unit**: the amber orb (40 px circular badge, clean edges on bright backgrounds) floats **above** a **tiny** chat pill (~184 px wide, 46 px tall) — `Digite…` + circular mic, send and conversation buttons (the speech-bubble button opens the big bar with the history). The pill **only appears when you hover the orb or click it**; clicking pins it and focuses the input; dragging moves the whole unit; leaving it (empty and unfocused) or clicking elsewhere collapses back to just the orb.
- **The pill follows your typing**: it starts tiny (~184 px) and grows in 4 px steps as the text gets longer, up to `popup.mini_width = 420` (configurable), shrinking again when you delete; the orb stays anchored at the top-center while the window expands downwards/sideways. While listening/transcribing, the field becomes a 6-bar **animated waveform**.
- **Output bubble attached to the orb/chat**: the typewriter caption now hangs right below the mini unit — under the orb when collapsed, under the pill when revealed — following drags in real time, centered. In the big bar it stays top-center; the expanded drawer hides it because the transcript already shows the answer.
- **Resizable caption**: drag the bottom-right grip (horizontal = width, vertical = font size) or use the mouse wheel over the bubble (font 11–28 px). Saved in `popup.caption_width` / `popup.caption_font_px`; hovering pauses the fade. Limits: width 240–1100 px, font 11–28 px.
- **No pinned observation annotations**: `overlay.annotations = off` by default — `callout`/`point`/`rect` no longer stay stuck on screen (callout text goes to the caption; transient action feedback like ripple, halo, typing/key/scroll HUDs and the cursor label remain). Set `overlay.annotations = on` for the old behavior.
- **Top-center presence orb is optional now (`overlay.presence = off` by default)**: the breathing orb lives inside the mini unit (`auto | always | off`); cursor overlay fades sooner (`overlay.cursor_ttl_s = 1.2`).
- **Automatic migration + tests**: old v0.12 configs migrate once (schema 14): `popup.mini`→true, `mini_height` 64→90, `overlay.presence` auto→off, `cursor_ttl_s` 4.0→1.2, keeping explicit custom choices. Fixed startup sizing of the mini window. **264 tests passing**; wheel `bemtevi-0.13.0-py3-none-any.whl`.

## v0.12.0 — Skydive-style visual and behavior polish: typewriter caption, presence orb, faster input

- **Skydive-style response caption (`CaptionOverlay`, `core/skydive_ui.py`)**: a single dark rounded bubble pinned top-center of the active monitor, revealing text in **typewriter** rhythm (~85 cps, faster when backlog grows), a **blinking white caret** at the end of the line, line-by-line growth up to 4 lines (oldest lines scroll out), fade in/out and a reading-time dwell proportional to length. It is independent of the floating bar (stays visible even when hidden), click-through and capture-excluded — never duplicated. Fed by OpenCode/Hermes/Claude Code streaming, Dive `say` and native `hud_say`; also fixed the turn buffer reset on tool chips (text before tool calls is no longer lost).
- **`bemtevi` presence orb (`PresenceOrb`)**: amber glowing, breathing orb (28 antialiased frames at ~12 Hz) + `bemtevi` label + state dot at top-center of the monitor while the agent is working/listening/confirming/paused. Amber working, orange listening, white confirming, grey paused, green/red for ok/error. Config: `overlay.presence = auto | always | off`.
- **Polished bar**: header/drawer buttons are antialiased **rounded pills** (Pillow, normal/hover/danger states), the card/input use 3–4× supersampling with a **surface cache** (expand/collapse and composer growth no longer re-render full images), subtle inner highlight, and a proper three-dot menu pill.
- **`mini` button (420×64 pill)**: the header now has a **mini** button that shrinks the bar to a tiny pill (orb + status + `Barra` and `Conversa` buttons) anchored at the same bottom edge; caption and presence orb keep working, and `Conversa` opens the big bar with the **conversation history**. The choice persists (`popup.mini`); clicking the pill body restores the normal bar, dragging moves it, and `popup.mini_width`/`mini_height` are configurable.
- **Restyled overlay**: `callout` is now a **dark rounded bubble with a numbered amber badge**, arrow and target ring; halo pulses smoothly (25 Hz sine, no two-state blink); ripple is click-through/capture-excluded; the yellow cursor label is a dark pill with amber border that narrates the action (`clique em Salvar`, `digitando`, `arrastando`, `tecla ctrl+s`); typing/key/scroll/drag HUDs appear **before/during** the action (live typing reveal); callout numbering resets once all expire.
- **Faster, comparable to Skydive's "fast mode"**: distance-adaptive pointer glide (70–190 ms; 120 px ≈ 85–90 ms, 400 px ≈ 132–140 ms vs fixed 190 ms), real 12 ms click hold, drag 200–360 ms (was ~590 ms), typing 12 ms/char (100 chars ≈ 1.22 s vs 1.50 s) and abortable on takeover, `ctrl+s` ~26 ms (was ~43 ms), scroll 16 ms/notch (was 30 ms), cursor overlay 160 ms (was 260 ms). Popup pump runs at 16 ms while busy (was 40 ms) and coalesces text deltas; `prepare_opencode_engine` reinstalls the plugin only when sources change (2.7 ms warm); `RemoteHud` skips redundant status probes and caches `popup.json`.
- **New options**: `overlay.presence`, `popup.caption_width`, `popup.caption_max_lines`, `popup.caption_cps`, `popup.caption_catchup_cps`, `popup.caption_top`, `popup.caption_dwell_s`, `safety.type_interval_ms`.
- **Research**: [`docs/research/skydive-xqc-stream-analysis.md`](docs/research/skydive-xqc-stream-analysis.md) + frame findings; benchmarks in [`docs/benchmarks.md`](docs/benchmarks.md#ui--input-feel-v0120). **253 tests passing**; wheel `bemtevi-0.12.0-py3-none-any.whl`; release v0.12.0.

## v0.11.1 — real bemtevi mode from the buttons: on-screen text, native tools, visible context

- **OpenCode internal session in isolated bemtevi mode**: the popup's OpenCode engine no longer runs `opencode run --pure` (which skipped our plugin and let OpenCode pick `open-computer-use`/external MCPs). It now prepares an isolated config under `~/.config/opencode/bemtevi-engine/` containing only the native bemtevi plugin, the skill and the chosen model (`popup.opencode_model` or derived from `roles.planner`) — no other plugins or MCP servers — and prefixes every request with the single-line `[MODO BEMTEVI ATIVADO]` contract (single line because OpenCode's CLI on Windows truncates multi-line positional arguments). The internal session receives the 9 native `bemtevi_*` tools and uses `bemtevi_observe`/`bemtevi_act` instead of external computer use. `popup.opencode_mode_bemtevi = true` (default); if preparing the isolated config fails it falls back to `--pure`.
- **Hermes internal session in bemtevi mode**: the Hermes engine now runs `hermes chat -Q --format stream-json -s bemtevi -t bemtevi ...` — `-t bemtevi` restricts the session to the native bemtevi toolset (no competing `computer_use`/cua-driver) — with the same `[MODO BEMTEVI ATIVADO]` prompt asking it to show answers/analysis on screen with `say`/`callout`.
- **Text on screen, not just in the internal chat**: with `popup.harness_compact = true` (default), harness engines **do not auto-expand the Conversation drawer** on send; the answer streams into a floating **on-screen caption** (Skydive-style subtitle) and `say`/`callout` commands render as on-screen bubbles/captions through `RemoteHud` (new `hud_say` verb; `bemtevi_act` `say` now shows the caption in the popup). The **Conversation** button still opens the full transcript on demand.
- **Visible context (where it opened and in which project)**: the bar's idle status shows `OpenCode · <project> · sessão nova/ses_…` or `Hermes · <project> · <profile> · …`; the drawer header shows context, each turn logs `projeto <full path>` (+ profile for Hermes) in the transcript, and when the session is created it logs `sessão ses_… · <path>`. Context handoff keeps the bar compact and flashes `bemtevi · <context>` as a caption.
- **Notes**: on Hermes, the plugin bridge needs a fresh gateway/Desktop process (the old gateway kept the old module in memory and failed with `bemtevi mcp encerrou`); close and reopen Hermes Desktop after setup. On OpenCode, click **Enable** in the “Enable plugin bemtevi?” dialog (process capability) once to load the GUI pill.

## v0.11.0 — buttons in OpenCode/Hermes Desktop, internal harness sessions and a yellow Skydive cursor

- **OpenCode Desktop button (no `/` command)**: the native plugin now ships a GUI half (`plugin.toml` + `gui/init.js`, contract `1.22`, `process` capability). A **bemtevi** pill sits above the session composer (plus a palette command); clicking it spawns `bemtevi popup --engine opencode --cwd <session project>` via `Process.Spawn` (no terminal), bound to the current project. The floating app then drives an **internal OpenCode session** (`opencode run --pure --format json --dir <project>`) while you only see the bemtevi bar. `bemtevi setup opencode --write` no longer installs `/bemtevi*` commands and removes the old ones; legacy MCP mode (`--mcp`) keeps them.
- **Hermes Desktop button (no `/` command)**: `desktop/plugin.js` (status-bar chip + palette command) calls the Python backend `dashboard/plugin_api.py` (`POST /api/plugins/bemtevi/open`), which spawns `bemtevi popup --engine hermes --hermes-home <profile> --cwd <session folder>` detached and console-less. The popup runs an **internal Hermes session** in that profile (`hermes chat -Q --format stream-json`, then `--resume`). `bemtevi setup hermes --write` removes the legacy `bemtevi-popup` plugin folder **and** its stale `plugins.enabled` entry, alongside `mcp_servers.bemtevi`.
- **Context handoff in the popup**: `bemtevi popup --show --engine opencode --cwd <dir>` and `bemtevi popup --show --engine hermes --hermes-home <profile> --cwd <dir>` reuse an already-running popup through the control channel (`open`), switching engine/context and resetting the internal session for the new project/profile.
- **Yellow, Skydive-like agent cursor**: the agent pointer is now a bright yellow `#FFD60A` arrow with glow, dark outline and a landing ring (click-through overlay, excluded from capture) gliding along an eased curved 120 Hz path. The real pointer also glides with cubic ease-in-out + a gentle arc and a 1 ms timer (`overlay.cursor_ms = 260`, `safety.smooth_mouse_ms = 190`); the capture cursor marker in the Rust core and Python fallback is yellow too.
- **Kept from v0.10.0**: native plugins for Hermes (`$HERMES_HOME/plugins/bemtevi/`) and OpenCode (`~/.config/opencode/plugins/bemtevi/`, V1 + V2 loaders), 9 `bemtevi_*` tools in each native registry, one sanitized `bemtevi mcp` bridge, automatic MCP migration with backup, and **Claude Code** as skill + MCP. See [`docs/hermes-setup.md`](docs/hermes-setup.md), [`docs/opencode-setup.md`](docs/opencode-setup.md), [`CHANGELOG.md`](CHANGELOG.md).

## v0.9.0 — “Skydive mode”: Rust speed core, live stream, hands-on takeover

- **Native Rust core (`bemtevi-core`, 0.9 MB, bundled in the wheel)**: screen capture + downscale + JPEG, 96×54 frame diff, UI Automation tree, window/monitor info, focus and a change-gated stream — all in Rust, with automatic fallback to the Python path (`BEMTEVI_NATIVE=0` disables it). `bemtevi bench --compare` measures both sides on your machine: on our Windows 11 test box capture+JPEG at 1280×720 dropped from ~51 ms (Python) to **34 ms**, and the native stream sustains **30 fps at 768–960 px** ([numbers + method](docs/benchmarks.md)).
- **Live perception instead of screenshot polling**: `core/stream.py` keeps a RAM-only frame ring (never written to disk), tracks motion with hysteresis and feeds two consumers: the **Live engine** (idle keyframes + motion bursts, capped per provider — Gemini 2 fps, Qwen 2 fps, OpenAI 0) and the **Dive planner**, which now receives a **MOTION STRIP** image after a screen-changing action — before/after frames side by side, so the model can see a progress bar fill instead of guessing from one stale screenshot.
- **Your input always wins**: physical mouse/keyboard during a task now really **pauses** the agent (Dive and Live), cancels the rest of the plan, drops stale `#N` refs, tells the provider to cancel (OpenAI/Qwen `response.cancel`) and shows “pausado — você está no controle”. Say/type “continuar” (or send a new instruction) to resume; the runner re-observes and receives a `USER UPDATE` explaining what the human did. `Esc`×2 still stops everything.
- **Visible agent cursor**: an optional click-through cursor sprite (classic arrow + amber dot + “bemtevi” tag, excluded from captures) glides to targets in `guide` mode, on `point`/`callout` annotations and for background actions (`overlay.cursor = auto | always | off`).
- **Guardrails that actually guard**: Enter/Ctrl+Enter/Alt+S right after composing a text now asks for confirmation with an excerpt; `shift+delete`, `Delete` in Explorer and drags onto the trash/risky targets ask too; `open` blocks shells/system tools/shell metacharacters; typing API keys/tokens/private keys or destructive shell commands is hard-denied (the secret is never echoed); `safety.max_actions` and `safety.max_runtime_s` are enforced. Real elevation state is read from Windows (the old hard-coded `self_elevated=False` bug is fixed).
- **Research**: [`docs/research/competitors-deep-dive.md`](docs/research/competitors-deep-dive.md) (how Freefall, DeskDive, iCode Dive and Opensky are built — ideas only, no code copied) and [`docs/research/skydive-video-breakdown.md`](docs/research/skydive-video-breakdown.md) (claim-by-claim teardown of the “OpenAI Skydive Explained in 10 Mins” video and what we shipped from it). See [`CHANGELOG.md`](CHANGELOG.md).

</details>

## Features

- **One core, three agents**: `bemtevi mcp` + `skills/bemtevi/SKILL.md`. **Hermes Agent/Desktop** and **OpenCode** load bemtevi as a **native plugin** (tools in their own registry, no MCP config entry); **Claude Code** uses skill + MCP.
- **Model per role** (`provider:model`): `planner` (default `opencode-go:deepseek-v4.1-flash`), `decider` (`local` or a fast Go model) and `stt` (`local:faster-whisper:small`). Run `ollama:qwen4` fully offline or any other provider. See [`docs/models.md`](docs/models.md).
- **Freefall-inspired loop**: planner + decider, streaming line commands executed as the model writes, instant model-free commands ("scroll down", "next tab", "zoom in", "open notepad", "again"), modes `dry-run` / `review` / `auto` / `guide`, consent before the first frame, private mode (focused window only), offline demo (`fake:demo`), per-stage clocks in JSONL, `replay`, `bench`, `doctor --ping`.
- **Voice**: hold `Ctrl+Alt+Espaço`, speak (local faster-whisper, PT-BR/EN), release → routed to the Dive loop, OpenCode (`opencode run --continue`), Hermes CLI, Claude Code CLI (`claude -p --continue`) or clipboard. Barge-in while a task runs, optional spoken replies (Windows SAPI). Hermes' own native voice mode (`Ctrl+B`) works alongside.
- **Safety**: confirmation pill answered by physical Enter/Esc through global hooks (works without window focus), double-Esc kill switch, physical mouse/keyboard takeover **pauses** the agent until you say “continuar”, password fields and password managers blocked, elevated windows (UIPI) blocked using the real process elevation, risky-target/Enter-after-composing/drag-to-trash review, secret and destructive-shell text blocked, action-count/runtime budgets enforced, repeated-click guard, no frames saved to disk by default, prompt-injection resistant prompt.
- **Windows-first**: multi-monitor aware (captures the monitor of the focused window), per-monitor DPI aware, Unicode typing via `SendInput` (accents/emoji). **macOS: experimental backend** (`core/macos.py` + the `macos` extra, CI on `macos-latest`, not verified on real hardware); **Linux: experimental X11 backend** (`core/linux.py`, verified end-to-end under WSLg). See [`docs/macos.md`](docs/macos.md) and [`docs/linux.md`](docs/linux.md).

## Install with Python

Requires Windows 10 2004+ / 11 and Python 3.12 (via [uv](https://docs.astral.sh/uv/)). The wheel bundles the native
`bemtevi-core.exe` (Rust); to rebuild it from source use `scripts/build-native.ps1` (needs Rust + MSVC build tools).
Without the binary, bemtevi automatically falls back to pure Python.

```powershell
uv tool install "bemtevi[voice] @ git+https://github.com/BHHZIN/bemtevi"
```

## Quick start

```powershell
bemtevi doctor --ping              # environment, capture+UIA, native core, provider access
bemtevi bench --compare            # local latency: pure Python vs Rust core + native stream fps
bemtevi consent --yes              # accept sending screen/text to the planner provider
bemtevi demo                       # offline demo on the fake desktop (no key, no network)
bemtevi run "Open Notepad and write a short paragraph about the sea"
bemtevi run --model ollama:qwen4 "Scroll down and take a look"   # pick a model per task
bemtevi voice                      # hold Ctrl+Alt+Space and speak (default target: dive)
bemtevi voice --target opencode    # spoken text becomes an OpenCode prompt

bemtevi setup hermes --write       # native Hermes plugin + Desktop button + skill
bemtevi setup opencode --write     # native OpenCode plugin + Desktop button + skill
```

## Popup chat (Dive Bar), hands-free voice and buttons inside OpenCode / Hermes / Claude Code

`bemtevi popup` (or just `bemtevi`) opens the **Skydive-style floating bar** at the bottom of the screen. It expands into the full chat on demand.

- **Hands-free wake word**: say “Oi bemtevi, …” (also `bemtevi`, `bem-te-vi`, `hey bemtevi`). After a reply you get ~8 s to keep talking without the wake word; while a task runs, speaking again steers it and “parar”/“pare” stops it. `Ctrl+Alt+Espaço` (hold) is still push-to-talk; `Ctrl+Alt+B` shows/hides. The 🎤 button or `--no-listen` pauses hands-free mode.
- **Real-time feel**: live partial dictation caption above the bar; instant commands / “stop” run while you are still speaking; larger requests launch a provisional planner task from the partial transcript and receive the finished sentence as a priority update; talking over the agent's TTS interrupts it immediately (barge-in); the Dive loop re-observes and cancels the rest of the plan after every action that visibly changes the screen, and keeps the last turns as chat context.
- **The agent writes on screen (Skydive-style)**: a **response caption** at the top-center of the monitor — dark rounded bubble, typewriter-revealed text with a blinking caret, growing line by line and fading out — streams what the agent is answering (even when the bar is hidden), alongside the breathing **`bemtevi` presence orb** (amber working, orange listening, white confirming, grey paused). For pointing, `callout #N "short text"` draws **dark rounded bubbles with a numbered amber badge, arrow and target ring** (stay ~14 s); `say` feeds the caption; `circle`/`highlight`/`point` highlight targets. In `guide` mode it only explains/points, never acts. Responses are spoken through offline Windows TTS (`--mute` or 🔊 toggles it). A transient ring marks every click/typed element. Through the native tools (OpenCode/Hermes) the callouts, caption and orb are drawn by bemtevi's own overlay, on the monitor of the active window.
- **Screen-only is fine**: the Desktop buttons/popup and the native tools need no microphone or TTS. To make the popup silent too: `bemtevi config set popup.speak false` and `bemtevi config set voice.always_listen false` (or `bemtevi popup --mute --no-listen`).
- **On-demand observation (no screenshot spam)**: no continuous capture or video recording. MCP takes one screenshot when the agent calls `bemtevi_observe` and one at the end of each `bemtevi_act` (`include_image=false` disables; intermediate re-observations inside a batch don't capture). The Dive loop captures one screenshot per planner turn and, after screen-changing actions only, one cheap 480p diff frame. The journal stores metadata only, never images.
- **Speed tip**: measured first token on OpenCode Go with a screenshot — `deepseek-v4.1-flash` ~1.6–1.8 s (3 s+ when it reasons more), `deepseek-v4.1-flash-fast` ~1.0–1.9 s (Go monthly allowance US$20), `glm-5.3-flash` ~1.5 s with zero reasoning tokens (allowance US$60, same correct plan), `qwen3.8-flash` ~2.3 s, `hy4-flash` ~4.0 s. For turbo mode: `bemtevi config set roles.planner "opencode-go:glm-5.3-flash"` or `"opencode-go:deepseek-v4.1-flash-fast"`.
- **Agent cursor (Skydive-style)**: dark-navy arrow with a yellow/gold glow (`rgba(255,196,70)`, click-through overlay, excluded from capture) gliding on a smooth path; the real pointer uses a gentle arc with a 1 ms timer (`overlay.cursor_ms=260`, `safety.smooth_mouse_ms=190`).
- **Confirmation capsule**: risky actions show a floating confirm capsule (Sim/Enter · Não/Esc) even while the bar is collapsed.
- **Engines**: `Dive` (own planner), `OpenCode` (`opencode run --format json`, continued via `--session`), `Hermes` (`hermes chat -Q --format stream-json -s bemtevi`, then `--resume`) and **`Live`** (realtime: Gemini Live / OpenAI Realtime / Qwen-Omni-Realtime / `fake:`, continuous mic audio + ~1 fps screen frames + `observe_screen`/`act` function calling; `bemtevi popup --engine live`). The popup and callouts are excluded from screen capture.
- **Rich overlay + anchored confirm**: halo before a click, ripple after it, animated drag trail, scroll badge, keycap HUD, typing HUD; the risk confirmation pill appears next to the target (below or above, clamped to the target's monitor, works on negative-coordinate monitors) with a countdown, Enter/Esc, buttons and voice “sim/não”.
- **Voice in the overlay/MCP**: with the `[voice]` extra and `voice.always_listen=true`, `bemtevi mcp` (used by OpenCode/Hermes) listens for the same wake word “oi bemtevi”: answers a pending confirmation, steers a running Dive task, stops on “parar”, and starts a background task from “oi bemtevi, <request>”. If the popup is open, voice stays with the popup.
- **Background mode**: `--background` (or `desktop.background=true`, `bemtevi_act(..., background=true)`, `bemtevi_run_task(..., background_mode=true)`) acts through UI Automation patterns (Invoke/Toggle/SelectionItem/ExpandCollapse/Legacy/ValuePattern) and window messages (WM_CHAR, WM_LBUTTON*, WM_MOUSEWHEEL, WM_KEY*) without moving the physical cursor. Best-effort per app; `desktop.background_fallback=true` retries in foreground mode. See [`docs/background.md`](docs/background.md).
- **Console + replay**: `bemtevi console` opens a searchable history with readable steps, a schematic per-step preview (monitor card + target rect/ring/line + callout bubble; no images stored) and read-only playback controls. Headless: `--list`, `--print [run]`, `--json [run]`.
- **Live engine**: `bemtevi popup --engine live --model fake:demo --fake` works offline; real providers need a key (`GEMINI_API_KEY` / `OPENAI_API_KEY` / `DASHSCOPE_API_KEY`) and `bemtevi consent --yes --spec "<provider:model>"`. Protocol adapters are unit-tested and validated against a local WebSocket server, not yet against live provider keys. See [`docs/realtime.md`](docs/realtime.md).
- OpenCode: `setup opencode` installs the native plugin (V1 + V2 server half + GUI button) and the skill, and removes old `/bemtevi*` commands. In OpenCode Desktop, the **bemtevi** pill above the composer (and a palette command) opens the floating app bound to the session project (`--engine opencode --cwd <dir>`); the app runs an internal OpenCode session in **isolated bemtevi mode** (only our native plugin, no external MCPs/computer-use; prompt drives `bemtevi_observe`/`bemtevi_act` + `say`/`callout`), keeps the bar compact and streams text to an on-screen caption/bubbles while showing `OpenCode · <project> · <session>` context. Legacy `--mcp` mode still installs `/bemtevi`, `/bemtevi-guia` and `/bemtevi-app`.
- Claude Code: `bemtevi setup claude-code --write` installs the skill, `/bemtevi` + `/bemtevi-guia` and the MCP entry in `~/.claude` + `~/.claude.json` (with backup). Voice also routes to it: `bemtevi voice --target claude-code` calls `claude -p --continue`, retrying as a fresh session.
- Hermes: `setup hermes` installs the native plugin (9 tools), the **bemtevi** status-bar chip/palette command (`desktop/plugin.js` + `dashboard/plugin_api.py`), and the skill; it no longer registers `/bemtevi-popup` and cleans the legacy plugin entry. The button opens the popup bound to the Hermes profile and session folder (`--engine hermes --hermes-home <profile> --cwd <dir>`) with an internal Hermes session restricted to the `bemtevi` toolset (`-t bemtevi -s bemtevi`), compact bar and on-screen captions/callouts; reopen Hermes Desktop after setup to reload the gateway/plugin.
- Control: `bemtevi popup` (floating bar), `--orb`, `--show`, `--hide`, `--toggle`, `--ask "text"`, `--transcript`, `--quit`, `--expanded`, `--no-listen`, `--mute`, `--engine live|claude-code`, `--background`.

## v0.8.0: no terminal, real app shortcut and a button inside OpenCode Desktop

- **No more terminals**: the floating app now spawns through `pythonw`/`bemteviw` (Windows GUI subsystem), so the popup process **never opens a console/Windows Terminal window** or a terminal icon in the taskbar. The amber bemtevi icon in the taskbar/tray is the app; `--pure` for the OpenCode engine still bypasses the broken goal plugin.
- **A real app shortcut**: `bemteviw` is the GUI launcher and `bemtevi shortcut [--desktop]` creates a **bemtevi** shortcut in the Start Menu (and optionally on the Desktop) with the orb icon, launching the floating bar without a console.
- **A button inside OpenCode Desktop (MCP Apps)**: the MCP server now exposes an official **MCP App** (`ui://bemtevi/app.html`, `text/html;profile=mcp-app`): the `bemtevi_app` tool renders a bemtevi card inside OpenCode Desktop replies (with `experimental.mcp_apps: true`) with **Open bemtevi bar** and **New chat** buttons that call `bemtevi_popup` through the Desktop host. The `/bemtevi-app` command (installed by `setup opencode`) asks the agent to show that button; `bemtevi_app` also opens the bar.

```powershell
bemtevi shortcut                 # Start Menu shortcut "bemtevi" (orb icon, no terminal)
bemtevi shortcut --desktop       # also create it on the Desktop
bemteviw popup --show            # GUI launcher (no console)
# in OpenCode Desktop:
/bemtevi-app                     # show the bemtevi card/button in the chat (MCP App)
```

## v0.7.0: the Skydive-style floating bar

- **Floating message bar (not a terminal!)**: `bemtevi popup` now opens a **Skydive-style bar** docked bottom-center — rounded card, bemtevi orb, live status, auto-growing message field (up to 4 lines; `Enter` sends, `Shift+Enter` adds a line), round mic and send/stop buttons, an engine picker (`Dive`, `OpenCode`, `Hermes`, `Claude Code`, `Live`) and a **Chat** toggle. Sending opens the conversation **above the bar** with bubbles, streaming text and action chips; `Collapse` returns to just the bar. Drag the bar to move it; the app has its **own taskbar and tray icon**.
- **No terminal and no `/bemtevi` required**: the app **starts with your MCP server** (`popup.autostart=true`, without stealing focus; opt out with `BEMTEVI_NO_AUTOSTART=1` or `popup.autostart=false`). OpenCode's `/bemtevi` no longer runs a `!` shell block — it only enables bemtevi mode in the current chat, with no terminal window. A new MCP tool `bemtevi_popup(action, message?)` shows/hides/toggles the bar, resets the chat, sends a message to the app or reports status.
- **Plugin-proof OpenCode engine**: the bar's `OpenCode` engine runs `opencode run --pure --format json` (default `popup.opencode_pure=true`), skipping external OpenCode plugins — a broken goal plugin was causing `Unexpected server error`. MCP servers from `opencode.jsonc` still load.
- **Claude Code engine in the app**: besides `Dive`, `OpenCode`, `Hermes` and `Live`, the bar drives **Claude Code** (`claude -p --output-format json`, continuing with `--continue` and falling back to a fresh session). The engine picked in the bar is saved to `popup.engine`.
- **Look and feel**: `popup.compact_style = bar` (default floating bar) or `orb` (`bemtevi popup --orb`, compact corner orb). Themes `midnight`/`aurora`/`daylight` and languages `pt`/`en`/`es` apply to the bar, conversation drawer, tray, wizard and Console.

```powershell
bemtevi popup                    # floating bar at the bottom (Dive engine, configured model)
bemtevi popup --expanded         # start with the conversation open above the bar
bemtevi popup --engine claude-code   # type in the bar and Claude Code acts
bemtevi popup --engine opencode      # same with the OpenCode CLI
bemtevi popup --orb              # compact corner orb (optional)
```

## P2 (v0.6.0): the bemtevi app and polish

- **One floating app for OpenCode, Hermes and Claude Code**: `bemtevi popup` is the bemtevi app — the **bottom-center floating bar** (or **corner orb** with `bemtevi popup --orb` / `popup.compact_style = orb`), with its own **taskbar button and tray icon**. When OpenCode, Hermes or Claude Code call the MCP tools, status, callouts, confirmations and action chips are mirrored into this app (`RemoteHud` over the authenticated local control channel). The app **opens automatically with the MCP server** (`popup.autostart=true`) and, if needed, on first use (`hud.remote_popup = true`; disable with `BEMTEVI_NO_AUTOSTART=1` / `BEMTEVI_REMOTE_HUD=0`). The brain and chosen model stay in your harness; `bemtevi popup --engine dive|live` also runs its own loop inside the app.
- **First-run wizard & Settings**: `bemtevi onboard` (Welcome → Model → Safety & look → Integrations → Done) and `bemtevi settings`: pick provider/model (OpenCode Go, local Ollama, OpenAI-compatible, offline demo), paste an API key (**stored with Windows DPAPI** in `%APPDATA%\bemtevi\secrets.dat` and loaded into the env), grant consent, choose safety mode, theme, language, floating bar/orb, background mode, hands-free and which agents to configure (OpenCode, Hermes, Claude Code). Includes an offline demo test.
- **Themes, languages, polish**: `ui.theme = midnight | aurora | daylight`, `ui.language = pt | en | es` (wizard, tray, orb, Console chrome), Windows 11 rounded corners/dark title bar; engine chips moved out of the header into the body.
- **Global shortcuts + tray**: `Ctrl+Shift+Space` toggles listening (or starts/stops the Live engine when selected; `voice.listen_hotkey`), `Ctrl+Alt+B` shows/hides, `Ctrl+Alt+Space` push-to-talk. Tray (`popup.tray=true`): Show/hide, Listen, Console, Settings, First run, Stop everything, Quit.
- **Confirm Pill v2**: countdown **ring**, **hover-to-pause** on both TkHUD and the popup capsule, readable action summary, Enter/Esc/buttons/voice.
- **Console real-frame replay (opt-in)**: `bemtevi config set console.store_frames true` saves local JPEG thumbnails under `runs/<id>/frames/` (`console.max_frames` 120, `console.frame_width` 640) and the Console preview draws the real frame with targets/callouts over it; off by default. Added **Copy log / Copy JSONL / Open folder**.

## MCP tools

Use `since="start"` in `bemtevi_observe`, then pass the returned `snapshot` token to the next
observe or act call. Within 30 seconds, identical JPEGs and unchanged references may be omitted.
Omit `since` when context is missing. Private calls always return a full observation.
`rebind=true` moves the target to the current foreground window.

`bemtevi_observe`, `bemtevi_act` (optional `background=true` requests background input),
`bemtevi_run_task` (optional `background_mode=true`), `bemtevi_task_status`, `bemtevi_stop`,
`bemtevi_set_mode`, `bemtevi_models`, `bemtevi_confirm`, `bemtevi_popup` (show/hide/toggle/new/ask/status for the floating bar), `bemtevi_app` (MCP App card/button rendered inside OpenCode Desktop; it also opens the bar).

Command lines (one per line):

```
click 640 360 [left|right|middle] [x2] | click #12 [x2]
double #12 | right #12 | move 640 360 | drag 100 100 400 300
scroll 640 360 0 3                 (DX>0 right, DY>0 down; 1 = one wheel notch)
type "olá" | type #12 "texto" | press ctrl+s | focus "Calculator"
open "notepad" | open "https://example.com" | wait 600
point #12 "here" | circle #12 | highlight #12 | clear
say "short phrase" | done "summary" | fail "reason"
```

## Safety modes

`dry-run` (plan only, posts nothing) · `review` (default: risky actions show a confirmation pill anchored to the target,
with countdown; Enter = yes, Esc = no, buttons, or voice “sim”/“não” when listening; timeout = no) · `auto` (no soft
confirmations; hard blocks remain) · `guide` (only points/explains).

Hard blocks: password fields (typing), password-manager apps, elevated windows when bemtevi is not elevated, `ctrl+alt+delete`.
`Esc` twice within 1 s stops everything. Physical clicks/drag/wheel on the agent's monitor (or typing) during an action interrupt it; in own-cursor mode, merely moving the mouse does not pause it.

## Docs

- [`docs/benchmarks.md`](docs/benchmarks.md) — local latency numbers, method, raw JSON and caveats
- [`docs/research/competitors-deep-dive.md`](docs/research/competitors-deep-dive.md) — how the OSS competitors work + adoption matrix
- [`docs/research/skydive-video-breakdown.md`](docs/research/skydive-video-breakdown.md) — Skydive video teardown → features shipped
- [`CHANGELOG.md`](CHANGELOG.md) — release notes (v0.9.0)
- [`docs/architecture.md`](docs/architecture.md) — components, native core and the Dive loop
- [`docs/models.md`](docs/models.md) — OpenCode Go catalog, local Qwen 4 via Ollama, roles, troubleshooting
- [`docs/safety.md`](docs/safety.md) — policy, confirmation flow, privacy, what leaves your computer
- [`docs/realtime.md`](docs/realtime.md) — Live engine (Gemini Live / OpenAI Realtime / Qwen-Omni / fake)
- [`docs/background.md`](docs/background.md) — background mode (UIA + window messages, no cursor movement)
- [`docs/hermes-setup.md`](docs/hermes-setup.md) · [`docs/opencode-setup.md`](docs/opencode-setup.md)
- [`docs/competitors.md`](docs/competitors.md) — how it compares to Freefall, Opensky, DeskDive, iCode Dive and OpenAI Skydive

## License

MIT. See [`LICENSE`](LICENSE). Portuguese README: [`README.md`](README.md).
