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

### Hermes Agent with DeepSeek

`hermes-live-edge` and `hermes-live-office` compare the Bemtevi SDK tools against Hermes's own `computer_use` tool with the same DeepSeek V4.1 Flash model via OpenCode Go. They consume the configured OpenCode Go quota. The common Hermes Agent runtime is executed inside the temporary Win32 desktop and job. Set `BENCH_HERMES_RUNTIME` to a disposable runtime directory containing `hermes-agent/` and `site-packages/`, `BENCH_HERMES_PYTHON` to its compatible Python interpreter, and `OPENCODE_API_KEY` to an existing authorized key. The runtime must include the SDK native multimodal result support in [Hermes PR #177618](https://github.com/NousResearch/hermes-agent/pull/177618). Install `cua-driver` and the required test applications.

```powershell
uv run --no-sync python evals/daily_windows.py hermes-live-edge --trials 1 --out dist/hermes-edge-01
uv run --no-sync python evals/daily_windows.py hermes-live-office --trials 1 --out dist/hermes-office-01
```

Use `--case sheet` with the office group or the appropriate case name with either group to repeat an interrupted pair, and `--reverse` to reverse the starting order.

The fixture admits only background input on the disposable target. The native route may use explicit actions and grouped steps. General notebook programs, other windows, shell tools and foreground input are outside the experiment. The temporary profile preauthorizes the native background action scopes. The independent application verifier determines success, including when the agent reaches its iteration cap after applying the requested change. Report the configuration and all attempted trials, including calibration failures, alongside elapsed time, recorded tool completions, model API calls and token counts. These small matched samples are exploratory.

## MCP transport and native integrations

```powershell
uv run --no-sync python evals/mcp_transport_bench.py --trials 10 --out out/stdio.json
uv run --no-sync python evals/verify_hosts.py hermes
uv run --no-sync python evals/verify_hosts.py opencode
uv run --no-sync python evals/verify_hosts.py claude
```

The transport test uses a real MCP server, bridge and fixed synthetic JPEG. It measures serialized response bytes and local latency. Host checks use disposable profiles, a loopback planner and fake desktop. Installed CLIs are required. No paid inference or competitive pilot is needed.

## Model drawing

```powershell
uv run --no-sync python evals/draw_mcp.py --draw "a great kiskadee on a branch" --out out/terra-01
uv run --no-sync python evals/draw_mcp.py --replay --out out/terra-01
```

Draw uses the signed-in Terra model on a synthetic canvas. Replay uses recorded strokes, checks final pixels and generates an accelerated local video. Use a fresh output path for each drawing. For historical real-app and assisted drawing checks see [paint comparison](../docs/paint-comparison.md).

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
