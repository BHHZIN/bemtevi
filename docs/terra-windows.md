# GPT Terra using Bemtevi and Hermes Computer Use

Historical RC4/RC5 experiment, December 27, 2026 UTC. Across two rounds of six autonomous tasks, Bemtevi completed 9/12 and Hermes 10/12. Both completed five of six in the second round.

| Task checked in the app | Bemtevi | Hermes |
|---|---:|---:|
| Writer accented text | 2/2 | 2/2 |
| Writer bold selection | 1/2 | 2/2 |
| Calc formula result 210 | 2/2 | 2/2 |
| Edge review order 72 | 2/2 | 2/2 |
| Edge fill name and city | 2/2 | 0/2 |
| Edge select January 16 | 0/2 | 2/2 |
| MCP calls | 29 | 32 |
| Median turn time, seven matched successes | 29.02 s | 31.38 s |

Hermes refused background Enter in Calc but Terra used the accept button. Hermes refused background typing in Edge. Bemtevi's date confirmation was denied without an operator. An ambiguous bold attempt was retained as a failure. The second round used a separate Writer document and checked the entire text independently.

The common client was Codex CLI 0.177.4 with gpt-6.1-terra at medium effort, 12 tool calls, five commands per call and 180-second turn budget. Windows 11 x64, two displays, 100% scaling, Edge 159.0.4402.78, LibreOffice 26.2.6.2, Python 3.12.10. Local Bemtevi review/messages and HermesBundled 2026.8563.939.0 with cua-driver 0.34.0. The images were 1060×760 and 1044×751. Temporary Win32 desktops and synthetic documents avoided operator input. Timing includes CLI, inference and execution, excluding fixture preparation and external verifier. This common-client design compares executors.

## Separate document stress test

No divergence in A1:C5 was detected in 50 checks of retired spreadsheets. Fixed scripts scored 21/25 and 16/25 respectively. Both passed ten Writer tasks and five selections. Formula Enter scores were 3/5 versus 0/5. Button commits were 3/5 versus 1/5. Unconfirmed Calc entry was stopped. Unlike the previous test, the worker cleaned pending edits after scoring.

The pending-edit test denied click, text and Enter in a different workbook. The pointer test showed visible movement and click delivery without activation on the test desktop.

## Reproduction

Follow the [daily task setup](daily-windows.md#reproduce-locally), then use fresh output directories.

```powershell
$dir = Join-Path 'dist' ('terra-' + [guid]::NewGuid().ToString('N'))
foreach ($task in 'pointer','pending','vision-check','documents') {
  uv run --no-sync python evals/daily_windows.py $task --out $dir
  if ($LASTEXITCODE) { throw "Failed: $task" }
}
foreach ($task in 'terra-edge','terra-office') {
  uv run --no-sync python evals/daily_windows.py $task --out "$dir/first"
  if ($LASTEXITCODE) { throw "Failed: $task" }
  uv run --no-sync python evals/daily_windows.py $task --reverse --out "$dir/second"
  if ($LASTEXITCODE) { throw "Failed: $task" }
}
```

[Trial data](benchmarks/2026-12-27-terra-windows.json) · [Model fixture](../evals/fixtures/daily_terra.py) · [Worker](../evals/fixtures/daily_worker.py)
