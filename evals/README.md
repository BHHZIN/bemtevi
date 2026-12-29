# Evaluation tools

Use the [comparison protocol](../docs/comparison-protocol.md) for official measurements. Distinguish fixed commands, simulations, guide mode and autonomous verified execution. Record all trials and preserve original fixtures.

## Local interface responsiveness on Windows

```powershell
uv run --no-sync python evals/daily_windows.py ui --out dist/qa-ui
```

Use a fresh output folder and an unlocked Windows session. The worker creates a separate Win32 desktop with simulated task state. It measures antialiased surface generation, cached states, synthetic Tk mode clicks, single-line and multiline draft edits, and status updates. Themes use Midnight 100%, Aurora 125% and Daylight 150%. Each report contains local samples, median, p95 and synthetic screenshots. There are no provider calls, no physical input injection and no desktop switching. Timing includes Tk event and idle processing, separate from display compositor presentation and model response latency.

## Client coordination on Windows

```powershell
uv run --no-sync python evals/daily_windows.py agents --out dist/qa-agents
```

Use a new output folder, installed CLIs, signed-in Codex, .NET Framework C# compiler and secondary monitor. This disposable Win32 desktop runs two WinForms test windows. Codex uses direct MCP requests and Hermes uses the native plugin with a loopback planner. Expected receipts in separate windows are one click each; when competing for one target the second agent should refuse stale input; stopping Codex leaves only the Hermes click. Inspect result.json, codex.png and hermes.png.

## Daily tasks

[Fixed-command daily protocol](../docs/daily-windows.md) and [Terra autonomous protocol](../docs/terra-windows.md) use real test apps and separate Win32 desktops. The terra-edge and terra-office groups use the signed-in Codex model and consume quota. Reverse alternates starting order. vision-check, pointer, pending and documents use no model. The worker verifies actual document or page state. The [RC10 evaluations](../docs/rc10-evals.md) cover drawing fidelity and offline market replay.

## MCP transport and native integrations

Measure the synthetic agent queue and journal on a chosen filesystem with `uv run --no-sync python evals/agent_hub_bench.py --baseline PATH_TO_RC14_AGENT_HUB_PY --directory dist --out dist/agent-queue.json`. The benchmark alternates baseline and current code and checks target ownership and generation between three actions. It records time from construction through registration and the first observed generation separately from subsequent batch times. Use multiple rounds for startup measurements, since each round opens a fresh database. This probe covers local coordination overhead without injecting input or calling a model.

Compare synchronous and continuous local MCP capture with `uv run --no-sync python evals/mcp_perception_bench.py --trials 20 --out dist/mcp-perception.json`. Synthetic captures verify that the returned frame contains the simulated action's newly changed pixels. The benchmark measures local capture and metadata overlap, not model inference or provider video throughput.

```powershell
uv run --no-sync python evals/mcp_transport_bench.py --trials 10 --out out/stdio.json
uv run --no-sync python evals/verify_hosts.py hermes
uv run --no-sync python evals/verify_hosts.py opencode
uv run --no-sync python evals/verify_hosts.py claude
```

The transport test uses a real MCP server, bridge and fixed synthetic JPEG. It measures serialized response bytes and local latency. Host checks use disposable profiles, a loopback planner and fake desktop. The Hermes check starts with the plugin enabled in its temporary profile to keep package downloads out of the routing test. It does not test first-time activation. Installed CLIs are required. No paid inference or competitive pilot is needed.

## Model drawing

```powershell
uv run --no-sync python evals/draw_mcp.py --draw "a great kiskadee on a branch" --out out/terra-01
uv run --no-sync python evals/draw_mcp.py --replay --out out/terra-01
```

Draw uses the signed-in Terra model on a synthetic canvas. Replay uses recorded strokes, checks final pixels and generates an accelerated local video. Use a fresh output path for each drawing. For historical real-app and assisted drawing checks see [paint comparison](../docs/paint-comparison.md).

### Assisted Paint workflow checks

```powershell
uv run --no-sync python evals/paint_workflow_bench.py --trials 10 --out dist/paint-workflow.json
```

The offline benchmark uses the native Paint adapter's serial and grouped orchestration against the same fictional geometric figure on an in-memory test double. It reports per-region coverage (including individual skin-colored regions), output pixel hashes, observations, tool changes, palette checks, contacts, pointer points and local compute time. It opens no editor, injects no desktop input and uses no model. The grouped strategy combines adjacent disjoint shapes of the same color, retaining the order of overlapping layers. The test verifies that the grouped output has the same pixels and coverage as the serial one. These counts and local computations do not establish autonomous Paint or Hermes completion time.

## Browser game benchmark

```powershell
uv run --no-sync python evals/browser_game_bench.py --out dist/grid-quest-01 --scenario both
uv run --no-sync python evals/browser_game_bench.py --out dist/pulse-targets-01 --scenario reflex --timeout 90
uv run --no-sync python evals/browser_game_bench.py --out dist/tile-replica-01 --scenario replica
uv run --no-sync python evals/reflex_condition_bench.py --out dist/reflex-local-01
uv run --no-sync python evals/pokelegacy_bench.py --out dist/pokelegacy-trial --timeout 260
uv run --no-sync python evals/piano_bench.py --out dist/piano-01 --timeout 150
```

Grid Quest is an original offline maze game with a route scenario and a turn-based moving patrol scenario. Each actual Codex run receives the game through the ordinary Bemtevi observe and act tools in a disposable Edge window on a separate, non-input Win32 desktop. No model-facing path, DOM, shell or game API is supplied. Each key or adjacent tile click is applied to the independently scored local game state. A win requires collecting all three crystals and reaching the exit; record elapsed time, moves, invalid moves, patrol collisions, tool calls and input desktop changes. The scenarios test route planning and reaction to changing visual state after moves. Use the same model and timeout for paired comparisons. The Pulse Targets scenario tests a real clock: six targets with six-second windows, at least four hits for a win. Tile Replica tests exact visual reproduction of a 6×6 pattern using the operator-configured visual gate and automatic batch feedback. These original fixtures do not access a real game account.

The local reflex test runs the same timed target game with an explicitly configured bounded MCP visual condition, without model calls. It measures reaction latency against independently verified hit events. PokeLegacy opens the public roguelike at `pokelegacy.net` in a fresh profile and asks Codex to win a battle using the ordinary browser UI. Review the recorded final game screen independently. The piano test asks the model to play its own short phrase with at least eight notes, four distinct pitches, shorter and longer intervals, and record the take. An independent event recorder verifies note timing and can render the accepted notes to WAV. All three use a separate non-input desktop and muted browser audio.

## Automatic input transport validation

```powershell
uv run --no-sync python evals/browser_transport_bench.py --out dist/transport-browser-01
uv run --no-sync python evals/browser_transport_bench.py --out dist/transport-primary-01 --primary
uv run --no-sync python evals/browser_cdp_stroke_bench.py --out dist/transport-stroke-01
uv run --no-sync python evals/window_transport_bench.py --out dist/transport-window-01
```

The browser test uses ordinary MCP observe/act with one locally managed Chromium page and one unregistered browser window. Its server independently checks the actual input and pixels. The primary variant validates managed input on primary-monitor coordinates within a private, non-input desktop. The stroke test compares acknowledged CDP pointer samples with and without an additional delay, recording event counts, pixels and hashes. The native window test stacks two disposable WinForms apps, validates a covered reference through UI Automation, rejects an ambiguous covered coordinate and validates a visible reference through window messages. Record the independent application result and input-desktop audit; these are transport tests with no model calls.

## Interactive desktop evaluation

```powershell
uv run python evals/run_eval.py --models opencode-go:deepseek-v4.1-flash,ollama:qwen4
```

run_eval.py and tasks.yaml define 12 real desktop cases, with automatic file checks and operator grading for remaining cases.

## Reflex Bench

reflex_bench.py runs three deterministic browser tasks (seq, form, pick) with independent server verification. Profiles before and after vary skill/prompt/context and initial observation behavior; fast uses DeepSeek V4.1 Flash Fast. Dive runs the built-in planner. Each ordinary OpenCode run uses a fresh session and isolated profile. Measure action_response_ms from the previous result to the next action request, and task_time_s from launch to verified completion. Dive approximates response time from first_action_ms per planner turn. Metrics also include steps, tools, token use, context and TTFT.

```powershell
uv run python evals/reflex_bench.py --trials 2 --profiles before,after --tasks seq,form,pick --timeout 150 --out out/reflex.json
uv run python evals/reflex_bench.py --tasks seq --profiles after --trials 1 --no-micro
uv run python evals/reflex_bench.py --tasks seq --profiles dive --trials 1 --timeout 150 --no-micro
```

Use a dedicated Windows interactive session and installed Chromium browser. OpenCode profiles require the CLI; Dive requires configured provider. The worker checks page readiness and foreground title, stops if the window disappears, and closes only its own profile. Historical results: [Reflex Bench](../docs/reflex-bench.md).

## Provider TTFT

```powershell
uv run python evals/ttft_bench.py --runs 3 --out out/ttft.json
```

Measures actual streaming first token with OpenCode Go environment credentials. Tests text and image payload sizes. Never print credentials.

## Hermes CU task mirror

hermes_cu_bench.py covers returns routing, browser-to-editor invoice transfer, spreadsheet formulas and real MS Paint cat drawing. The server independently grades office tasks. The drawing rubric uses eight raster criteria. Model and driver latency/cost are measured separately where available.

```powershell
uv run python evals/hermes_cu_bench.py --tasks draw_cat --trials 1 --no-micro --out out/cat.json --md out/cat.md
uv run python evals/hermes_cu_bench.py --tasks all --trials 1 --out out/cu.json --md out/cu.md
```

Options include tasks, trials, timeout, model, out, md, artifacts-dir and no-micro. The office timeout defaults to 180 seconds and drawing to 360 seconds. Use a dedicated test session for physical Paint input. See [historical Hermes comparison](../docs/hermes-bench.md).

<a id="windows-pilot"></a>

## Paired autonomous Windows pilot

windows_pilot.py drives the same OpenCode model against two local MCP servers. Ten scenarios (dispatch, address, amend, invoice, calendar, stock, focus, pause, mixed_dpi, retry) validate actual application state in new Tk windows. Variants expand each scenario into five fixed cases.

```powershell
uv run python evals/windows_pilot.py --simulate --out out/pilot-sim.json
uv run python evals/windows_pilot.py --simulate --suite variants --out out/pilot-variants.json
uv run pytest -q tests/test_compare_agents.py tests/test_windows_pilot.py
```

Simulation produces controller verification records only (100 default or 500 variants with five repetitions and two systems). For live execution use disposable accounts, two monitors and a Windows-MCP install supporting serve --tools. Mixed DPI requires differing scales. Configure out/windows.json with the actual installed version.

```json
{
  "version": "installed version",
  "command": ["windows-mcp"],
  "tools": ["Snapshot", "Screenshot", "Click", "Type", "Scroll", "Move", "Shortcut", "WaitFor"]
}
```

```powershell
uv run python evals/windows_pilot.py --execute --model "provider/model" --windows-config out/windows.json --trials 5 --timeout 180 --out out/pilot-real.json
```

Use a different output folder each run. Short pilots can select --tasks focus,amend and --trials 1. Each attempt limits the child profile and tool permissions. This does not isolate the operating system. Use a disposable desktop. An unexpected input event on the protected test window or during its simulated pause invalidates the attempt.

Process completion and tool calls alone cannot certify success. The final state, allowed tools, exit status and absence of interference must all pass. The report records actual task and completion times, costs when observable, environment, variants, order and git state. Include failures, unverified and skipped counts when presenting results. See [full historical harness notes](https://github.com/BHHZIN/bemtevi/blob/98ed33d/evals/README.md).

## Windows native controls and application compatibility

Use Windows 11 with an unlocked interactive desktop. The native task worker creates an inactive Win32 desktop, a disposable profile and a local application with genuine Windows controls. It never switches the input desktop. A separate display is optional for the passive preview. The preview mirrors the synthetic window and draws the pointer at its observed location. It hides when the user enters its monitor.

```powershell
uv run --no-sync python evals/native_windows_bench.py --task decimal --model luna --out dist/probe-one
uv run --no-sync python evals/native_windows_bench.py --execute --task dialog --model terra --out dist/trial-one
uv run --no-sync python evals/native_compatibility.py --launcher (Resolve-Path .venv/Scripts/bemtevi.exe) --out dist/apps-one --timeout 45
```

The first command is a calibration. Only `--execute` starts a paid model turn through the configured Codex CLI. Authorize the client locally first. Each trial requires a new directory. The goal contains the requested outcome and scope restrictions. Do not give the model a solution, verifier or coordinates. For paired runs keep model, effort, time limit, goal and initial fixture identical. Record the version, Git state, Windows build and all attempts.

Score `toolbar`, `decimal`, `dialog`, `resize` and `toggle` by the committed application state, including the full decimal strings. Score `noop` separately. This control never connects. A correct response acknowledges the visible offline state. Report time to the first correct save on matched successes and wall time including failures. Do not present one pass as a speed distribution.

For the optional preview, create a private, empty directory on local storage, start `python evals/benchmark_preview.py DIRECTORY` and add `--preview DIRECTORY` to the trial. Create a file named `close` in that directory to stop the viewer. Use only disposable synthetic targets. The viewer is not a physical input channel.

The compatibility harness runs fixed MCP commands without a planner. It uses private sample documents, local native controls and disposable application profiles. Some cases are read-only. Count these, partial receipts, unsupported applications and failures separately. A successful state read does not establish autonomous task completion. Keep raw captures and local profiles outside source control.
