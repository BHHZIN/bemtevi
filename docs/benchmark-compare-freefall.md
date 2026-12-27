# Comparing bemtevi and Freefall on the same tasks

> Registro histórico. As versões e condições deste documento não representam uma comparação oficial da RC12 ou da v1. [Protocolo de comparação](comparison-protocol.md).

`evals/compare_agents.py` is a small, honest comparison harness: both agents get the same
deterministic task suite (`seq`, `form`, `pick` from `evals/reflex_bench.py`), and the raw JSON
records exactly what ran, what was skipped and which model each adapter resolved to.

**Updated 2026-12-26.** On December 23 the generic execution adapter did not find Freefall on PATH.
The subsequent [guide run](freefall-windows-run.md) reached the installed version by absolute path.
The [Windows client](https://github.com/walidboulanouar/freefall/blob/v0.3.0/clients/windows/README.md)
also accepts app-bound background input. See the [separate Windows drag comparison](paint-comparison.md)
for the first measured actions in the test window.

> Update (2026-12-23, plan-only): `evals/compare_agents.py --plan-only` now drives both agents in
> guide mode and compares the plans they produce. One real 3-task run was captured; see
> [section 9](#9-plan-only-comparison-guide-mode-2026-12-23). This is still **not** an execution
> comparison: nothing is clicked or typed for grading.

## 1. Install Freefall on Windows (preview)

Freefall publishes a Windows MSI preview. The latest release checked here is **v0.3.0
(2026-12-17)**, with `Freefall-windows-x64.msi` among its assets:

- Releases page: <https://github.com/walidboulanouar/freefall/releases/latest>
- Direct asset: `Freefall-windows-x64.msi` from that release.
- Check what is published (works when the network does):
  `gh release list -R walidboulanouar/freefall` (verified here: v0.3.0 latest, v0.2.0 older).

Notes from the v0.3.0 release notes:

- The MSI is **not signed yet**: Windows SmartScreen may warn on first install. Only download from
  the official releases page, and compare
  `Get-FileHash .\Freefall-windows-x64.msi -Algorithm SHA256` with the release's `SHA256SUMS`.
- The installer puts `freefall-brain` and `freefall-windows` on `PATH`. The Python CLI, when
  present, is `freefall`. The harness detects any of these (or `FREEFALL_BIN`).
- Windows support is a **preview**: expect rough edges.

After installing, confirm what your version actually supports before writing any command:

```powershell
freefall-windows --help
freefall --help          # if the Python CLI is installed too
freefall doctor          # permissions, displays, model/key checks
```

## 2. Use the same model on both

The harness refuses to compare when the two adapters would resolve to **different** models
(`refused.reason` in the JSON, exit code 2). Model ids are normalized only for
`provider:model` vs `provider/model` and letter case: `ollama:qwen3-vl:4b` and
`ollama/qwen3-vl:4b` match, but `ollama:qwen3-vl:4b` and `openai:qwen3-vl` do not.

### bemtevi side

Pass the OpenCode model spec with `--model`, for example:

- `opencode-go:deepseek-v4.1-flash` (hosted, the default used by the reflex bench),
- `ollama:qwen3-vl:4b` (local Ollama through OpenCode),
- any other `provider:model` your OpenCode install knows.

The harness writes that model into the isolated bemtevi OpenCode profile
(`prepare_profile("after", ...)` from `reflex_bench`) and drives
`opencode run --format json` with the bemtevi plugin, exactly like the reflex bench.

### Freefall side

Freefall takes provider strings such as `ollama:<model>`, `openai-compatible:<model>`,
`openrouter:<model>` or `openai:<model>` (see Freefall's README, "Use any model"), configured in
`config.toml` and/or CLI flags. Its config lives at `~/.config/freefall/config.toml` on
macOS/Linux; **the Windows path is not confirmed here** because Freefall is not installed -- check
it after installing instead of assuming. For a local Ollama server, Freefall documents a
`[base_urls]` entry:

```toml
[base_urls]
ollama = "http://127.0.0.1:11434/v1"
```

The comparison adapter **never guesses Freefall flags**. You write the exact invocation in a
small JSON config (next section), after checking `--help` on your install.

## 3. Configure the Freefall adapter (`freefall.config.json`)

The adapter reads `--freefall-config <path>`, else `FREEFALL_CONFIG`, else
`./freefall.config.json`. Example (the command is a template -- replace it with the invocation
you verified with `--help`; keep `{model}` so the same `--model` reaches Freefall):

```json
{
  "model": "ollama:qwen3-vl:4b",
  "command": [
    "{exe}", "run", "--text", "{prompt}",
    "--provider", "{model}", "--decider", "local"
  ],
  "env": {},
  "timeout_s": 180,
  "use_bench_window": true,
  "json_fields": {
    "success": "success",
    "action_response_ms": "action_response_ms",
    "model_calls": "model_calls",
    "tool_calls": "tool_calls",
    "cost_usd": "cost_usd"
  }
}
```

Fields:

| Field | Meaning |
|---|---|
| `model` | The model the adapter will actually use, for the mismatch check. If absent, `{model}` in `command` is assumed to pass the requested model through; otherwise the model is "unknown" and the comparison is refused. |
| `command` | List of argv strings. Placeholders: `{exe}` (detected binary), `{prompt}` (task goal), `{model}` (requested model), `{url}` (local task page, when the bench window is used), `{workdir}`. |
| `env` | Extra environment variables for the Freefall process. |
| `timeout_s` | Per-run timeout (falls back to `--timeout`). |
| `use_bench_window` | Default `true`: open the same local HTML task in a browser window and grade success on the local app server. Set `false` for diagnostics only. The run then lacks external evidence. |
| `json_fields` | Dotted paths into Freefall's JSON stdout (if it prints JSON) for optional metrics. Unknown counts and costs stay `null`. |

Schema 0.2 requires a valid server snapshot to verify execution. Both `done` and `success`
must be boolean true. A zero exit code and a self-reported JSON claim alone produce
`unverified`. The optional boolean claim remains in `reported_success`. A process error
or timeout prevents success. For verified completions, `time_s` measures launch to completion.
For diagnostics without a server, it reports elapsed wall time.

## 4. Run the harness

From the repository root, with the venv:

```powershell
# Smoke test of the pipeline only: deterministic fake adapters, no GUI, no network, no model.
.venv\Scripts\python.exe evals/compare_agents.py --fake --tasks seq,form,pick --trials 1 `
    --out out/fake-compare.json --md out/fake-compare.md

# Real comparison (requires opencode + a browser for bemtevi; Freefall for the other adapter).
$env:PYTHONPATH="src"
.venv\Scripts\python.exe evals/compare_agents.py `
    --model ollama:qwen3-vl:4b `
    --tasks seq,form,pick --trials 1 --timeout 180 `
    --freefall-config .\freefall.config.json `
    --out out/compare-bemtevi-freefall.json --md out/compare-bemtevi-freefall.md
```

Useful variants:

```powershell
# bemtevi only (no Freefall needed)
.venv\Scripts\python.exe evals/compare_agents.py --adapters bemtevi `
    --model opencode-go:deepseek-v4.1-flash --tasks seq --trials 1 --out out/bemtevi.json

# Freefall only, once installed/configured
.venv\Scripts\python.exe evals/compare_agents.py --adapters freefall `
    --model ollama:qwen3-vl:4b --freefall-config .\freefall.config.json `
    --tasks seq --trials 1 --out out/freefall.json
```

Exit codes: `0` at least one successful run (or a completed `--fake` run), `1` nothing succeeded,
`2` invalid arguments or a **refused** comparison (different/unknown models).

## 5. What the JSON contains

- `environment`: OS, platform, Python, model, date, project version, Git commit, dirty flag and a digest of local source changes.
- `model`: requested model plus what each adapter resolved (`resolved`, `normalized`, `source`)
  and `match`.
- `adapters`: each adapter's availability and detail (e.g. `freefall not installed`).
- `refused`: `null` or the reason + models, in which case `results` is empty.
- `tasks`: the task ids with title/goal.
- `results`: one record per adapter/task/trial with `success`, `time_s`,
  `action_response_ms` samples, `model_calls`, `tool_calls`, `cost_usd`, `transcript`, `error`,
  and optional `skipped` / `graded_by`.
- `summary` separates verified failures, process errors, unverified attempts and skips.
  The success denominator includes all execution attempts except skips. Plan-only rows have no
  execution rate. Time distributions include p50 and p95. Cost per success includes costs from
  failed attempts and stays null if any cost is missing or nothing succeeded.
- `honesty.measured` requires a verified execution. `plan_measured` requires a captured plan.
  `comparable` requires evidence for all requested paired runs with matching models.
  Simulations cannot qualify. Historical reports retain their original schema.

For paired Windows-MCP runs see the [Windows pilot protocol](../evals/README.md#windows-pilot).
Run `uv run python evals/windows_pilot.py --simulate --out out/pilot.json` offline.
Add `--suite variants` to exercise 50 deterministic cases across the same ten workflows.
Five trials per case and two systems produce 500 synthetic rows. Real runs require
an isolated Windows desktop, two displays, Windows-MCP, OpenCode, the same model,
test provider credentials via environment variables and explicit `--execute`.
Each attempt uses disposable application and session directories. Schema 1.1 preserves
`completed` even when an engine error, timeout, nonzero exit, missing MCP call or
unexpected tool invalidates `success`.
A separate Tk controller grades ten workflows. The protected window only detects events
in that window. A scripted pause tests application interruption. Neither establishes
physical takeover safety or whole-desktop isolation.

## 6. Estado real no Windows (verificado em 2026-12-23)

- O MSI `Freefall-windows-x64.msi` v0.3.0 instala por usuário em
  `%LOCALAPPDATA%\Programs\Freefall` (o instalador avisa `Error 1924` ao tentar atualizar o
  `PATH`; chame pelos caminhos completos `freefall.cmd` / `bin\freefall-windows.exe`).
- O cliente Windows executa em segundo plano com `--mode background --private NOME`. A medição
  de 23/12 usou `guide`. Naquele dia o adaptador de execução genérico não localizou a CLI no PATH.
- A comparação das três tarefas de ponta a ponta ainda precisa de um adaptador ligado à janela
  correta e do mesmo modelo configurado nos dois lados.

## 7. Resultado medido (smoke real, bemtevi-only)

Rodada real em 2026-12-23 com `opencode-go/deepseek-v4.1-flash-fast` (Windows 11, Python 3.12.10),
1 trial nas 3 tarefas (`seq`, `form`, `pick`):

| Adapter | Runs | Skipped | Sucesso | Tempo p50 | Resposta-ação p50 | Chamadas modelo/ferramenta |
|---|---:|---:|---:|---:|---:|---:|
| bemtevi | 3 | 0 | **3/3** | 37,9 s | 2 774 ms | 22 / 22 |
| freefall | 0 | 3 | — | — | — | — (`freefall not installed` no PATH) |

JSON bruto: [`benchmarks/2026-12-23-compare-bemtevi-freefall.json`](benchmarks/2026-12-23-compare-bemtevi-freefall.json)
e resumo [`...md`](benchmarks/2026-12-23-compare-bemtevi-freefall.md). **Isto não é uma comparação**:
só o lado bemtevi foi medido. O Freefall ficou registrado como `skipped` porque a CLI não estava no PATH.

## 8. Caveats (read before quoting numbers)

- **The execution table in section 7 contains only bemtevi results.** The guide experiment in
  section 9 and the separate background drag test have different success criteria.
- Freefall's CLI surface may change between releases; flags are only what you verified with
  `--help` and wrote in the config.
- The Windows preview is unsigned and marked preview by its vendor; the MSI may warn, and the
  `config.toml` location on Windows still needs confirmation on a real install.
- Small sample: 3 short tasks and 1-2 trials per adapter. Model runs vary; `action_response_ms`
  has many samples, task time has few.
- The harnesses differ: bemtevi runs OpenCode + the bemtevi plugin; Freefall runs its own
  brain/client. `model_calls` for bemtevi is assistant steps with tool calls (one per model
  turn), not a vendor counter; `cost_usd` is `null` unless an adapter reports it.
- `action_response_ms` for bemtevi = previous tool result end -> next tool call start (from
  OpenCode's read-only session store). For Freefall it is only what its JSON reports.
- These are local tasks on one Windows desktop, not OSWorld/WindowsAgentArena: do not compare
  them with vendor-published benchmark numbers.

## 9. Plan-only comparison (guide mode, 2026-12-23)

When execution is impossible, the harness can compare the **plans** instead: each agent sees the
same bench page and the same goal, but only produces guidance. `success` is always `false` and
the JSON says `measured: false`; `plan_measured` says whether real plans were captured.

### 9.1 Why not WSL2 or WindowsAgentArena

Investigated on 2026-12-23:

- **WSL2 is available**: `wsl --status` reports Ubuntu 24.04 LTS on WSL2 (kernel
  `6.18.58.1-microsoft-standard-WSL2`), WSLg works (`DISPLAY=:0`,
  `WAYLAND_DISPLAY=wayland-0`), and the distro has 915 GB free. But a Linux browser is not
  installed, and `sudo -n true` answers `sudo: a password is required`; Ubuntu 24.04 ships
  chromium/firefox as snaps only. A real WSL run would also need the Freefall Linux AppImage
  (`Freefall-linux-x86_64.AppImage`, 77,621,752 bytes) downloaded, its model/relay config redone
  inside WSL, and the bench page served across the WSL/Windows boundary. That needs interactive
  sudo and a much heavier, unverifiable setup, so it was **not attempted**.
- **WindowsAgentArena is not feasible here**: the Hyper-V platform is present
  (`HypervisorPresent=True`, `vmms` running), but WAA needs a Windows 11 VM image (tens of GB),
  an Azure ML workspace and credentials. Not attempted.

### 9.2 What the plan-only mode does

- `bemtevi-guide`: runs `python -m bemtevi run <goal> --mode guide --max-turns N --decider local
  --no-instant --json --no-hud --no-hooks --yes --model <model>` on the bench page; plan lines and
  timings come from the run journal (`planner_turn` / `command` events).
- `freefall-guide`: runs the installed preview client
  `freefall-windows.exe --text <goal> --mode guide --seconds N --yes` against an already-running
  brain (setup in [freefall-windows-run.md](freefall-windows-run.md)); `say:` and validating
  `c_*` lines are captured with timestamps.
- Both adapters put the bench window on the **primary** display, because the Freefall client
  shares display 1, and both wait 2 s for the page to paint.
- Grading per task: expected on-screen targets (the numbers / form fields+values / fruits) and
  the final action button (`CONCLUIR` / `ENVIAR` / `CONFIRMAR`), matched as whole words after
  accent folding. Reported: `line_count`, `targets_named`/`targets_expected`, `target_ratio`,
  `action_named`, `score`, `time_to_plan_s`, `model_calls` (bemtevi only), `denied_actions`.
- On this desktop Chromium sometimes treats a freshly launched, visible window as occluded and
  never paints it (the page loads and even answers its ready handshake, but the content stays
  blank gray). `evals/compare_agents.py` adds `CalculateNativeWinOcclusion` to the bench
  browser's `--disable-features` for its own runs; `reflex_bench.py` is untouched.

### 9.3 Exact commands

Freefall adapter config (`freefall.plan.config.json`, no secret):

```json
{
  "model": "opencode-go/deepseek-v4.1-flash-fast",
  "use_bench_window": true,
  "seconds": 30,
  "timeout_s": 120
}
```

Prerequisites: `OPENCODE_API_KEY` set, and for Freefall the brain + relay running as in
[freefall-windows-run.md](freefall-windows-run.md). Then:

```powershell
$env:PYTHONPATH="src"
.venv\Scripts\python.exe evals/compare_agents.py --plan-only `
    --adapters bemtevi-guide,freefall-guide `
    --model opencode-go:deepseek-v4.1-flash-fast `
    --tasks seq,form,pick --trials 1 --timeout 180 `
    --max-turns 6 --guide-seconds 30 `
    --freefall-config .\freefall.plan.config.json `
    --out out/plan-compare.json --md out/plan-compare.md
```

`--plan-only` is required for the `*-guide` adapters (otherwise the CLI exits 2). Exit code is 0
when at least one plan was captured, 1 when none was.

### 9.4 What was measured (1 run, 1 trial per task)

Raw JSON: [`benchmarks/2026-12-23-plan-only-compare.json`](benchmarks/2026-12-23-plan-only-compare.json).

| Adapter | Plans | Avg score | Avg target ratio | Actions named | Plan lines | Time-to-plan p50 | Model calls |
|---|---:|---:|---:|---:|---:|---:|---:|
| bemtevi-guide | 3 | 0.667 | 0.667 | 2/3 | 14 | 3.0 s | 3 |
| freefall-guide | 3 | 0.333 | 0.333 | 1/3 | 5 | 1.6 s | n/a (not exposed) |

Per task:

| Task | bemtevi-guide | freefall-guide |
|---|---|---|
| seq | 0 lines (no run journal was produced) | 0 lines (brain: "the planner returned no text") |
| form | 9 lines, targets 6/6, ENVIAR named, 4.82 s to plan, 2 model calls | 5 lines, targets 6/6, ENVIAR named, 1.59 s to plan |
| pick | 5 lines, targets 7/7, CONFIRMAR named, 3.04 s to plan, 1 model call | 0 lines (brain: "the planner returned no text") |

In two extra seq-only runs (same setup) both agents named all 8 numbers and CONCLUIR: bemtevi 5
lines / 2.2 s to plan / 1 model call, Freefall 5 lines / 3.1 s to plan.

### 9.5 Caveats (read before quoting)

- **Plan-only is not task success.** Both agents only planned; nothing was executed. A perfect
  plan can still fail when executed, and `success` is intentionally always false.
- **One run per task**, 1 trial: model and client flakiness is visible in the table (3 of 6 runs
  produced no plan lines; Freefall's brain twice answered "the planner returned no text").
  Do not treat the averages as a ranking.
- **Different harnesses**: bemtevi's own Dive loop in guide mode versus Freefall's Windows
  preview client. bemtevi's journal exposes raw command lines and model turns; the Freefall
  client only echoes `say:` text and command validation codes, and exposes no model-call count.
- The same model id is configured on both sides (`opencode-go/deepseek-v4.1-flash-fast` for
  bemtevi, `openai-compatible:deepseek-v4.1-flash-fast` through the relay for Freefall), but the
  provider plumbing differs.
- The `freefall.config.json` `model` field only *declares* the brain's model for the harness's
  same-model check; the brain's real model comes from its own config.
