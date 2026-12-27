# Windows daily tasks and focus protection

Historical RC4 experiment on December 27, 2026 UTC. This series used fixed commands in real apps, separate from autonomous model comparisons.

Bemtevi completed 35/40 and the Hermes Computer Use backend completed 30/40. In 25 matched successful pairs, median observation plus action time was 261.1 ms and 1,103.4 ms respectively.

| Verified task | Bemtevi | Hermes | Bemtevi median | Hermes median |
|---|---:|---:|---:|---:|
| Writer, accented text | 5/5 | 5/5 | 831.7 ms | 1,138.7 ms |
| Writer, bold selection | 5/5 | 5/5 | 224.2 ms | 1,123.0 ms |
| Calc, A1 to C2 | 5/5 | 5/5 | 147.0 ms | 838.0 ms |
| Calc, formula and Enter | 5/5 | 0/5 | — | — |
| Calc, formula and accept button | 5/5 | 5/5 | 655.8 ms | 979.5 ms |
| Edge, fill and save form | 5/5 | 0/5 | — | — |
| Edge, filter and review order 72 | 5/5 | 5/5 | 187.5 ms | 2,027.7 ms |
| Edge, confirm date | 0/5 | 5/5 | — | — |

Medians only include matched successes. Date confirmation failed without a human in Bemtevi. Hermes refused Enter in Calc and typing in background Chromium. No physical fallback was used.

## Repeated workbook creation

Both completed 13/25. Writer was 10/10 for each. Calc selection was 2/5, Enter 0/5 and accept button 1/5. Bemtevi recorded nine interruptions or denials and three accepted actions without expected effects. Hermes recorded five denials and seven wrong effects. This scenario retained earlier workbooks in the temporary process.

Dialog tests blocked known triggers. An unknown dialog opening 110 ms after a click stopped the next action. An Edge button moved 370 px, and the stale reference was rejected. Batched UIA enumeration read 47 controls in 31.8 ms median versus eight controls in 53.9 ms with traditional Python enumeration (10 alternating reads).

## Environment

Windows 11 x64 26300.10251, Python 3.12.10, two 1920×1080 monitors, LibreOffice 26.2.6.2, Edge 159.0.4402.78, modified RC4 tree based on 6d3d1b2. Local message-based WorkspaceDesktop, review, temporary profile, without Tk/Rust. HermesBundled 2026.8563.939.0, cua-driver 0.34.0 and explicit background delivery.

Real test windows lived on a separate Win32 desktop. UNO prepared and verified text, weight, cell selection and formula =A2*B2 (210). Local HTML title reflected completion. Measurement excluded setup, external verification and model inference. Calibration trials and interrupted UNO sessions were excluded. Data: [raw trials](benchmarks/2026-12-27-daily-windows.json).

<a id="reprodução-em-ambiente-local"></a>

## Reproduce locally

Prepare Windows with the secondary monitor on the left at 100% scale, the required apps, installed Hermes backend and cua-driver on PATH.

```powershell
uv sync --locked --inexact --extra dev --extra voice
uv pip install --target dist/daily/deps psutil==7.2.2
$env:PYTHONPATH = (Resolve-Path dist/daily/deps).Path
$env:BENCH_HERMES = Join-Path (Get-AppxPackage "*HermesBundled*").InstallLocation "app/resources/agent-payload/hermes-agent"
$dir = Join-Path 'dist' ('daily-' + [guid]::NewGuid().ToString('N'))
foreach ($task in 'dialog','relayout','office','edge','workbooks') {
  uv run --no-sync python evals/daily_windows.py $task --out $dir --trials 5
  if ($LASTEXITCODE -ne 0) { throw "Incomplete trial group: $task" }
}
uv run --no-sync python evals/daily_windows.py read --out $dir --trials 10
```

See the [worker](../evals/fixtures/daily_worker.py) and [protocol](comparison-protocol.md).
