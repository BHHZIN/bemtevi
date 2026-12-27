# RC10 local evaluations

<a id="english"></a>

On Windows, a bound Writer or Calc session waits briefly for a missing editor and stops when another document owns the input target. Select the intended insertion point in Writer when the caret is missing. A pending Calc commit is checked without resending the key. Inspect the document after interruptions.

The offline market replay uses 1,024 closed M15 EUR/USD bid candles, a 64-bar lookback and twenty 48-bar holding periods. The command above scores a JSON list of 20 signals. Entry is at the next open, exit at the last close, with observed spread and a configurable extra cost. The paper ticket is a local form with no connection to a broker. Separate operational accuracy, forecast accuracy and simulated profit. No performance guarantee follows from these samples.

The drawing evaluator ignores shared transparent background. Compare freehand work, reference-guided vector tracing and deterministic pixel-run replay separately. The latter two access the source directly. Matching their outlines does not measure freehand skill.

## Reproduction commands

Use independent verifiers and record all attempts. The market replay is offline. The drawing evaluator assumes the same aspect ratio. Record tracing and direct pixel replay separately from UI drawing.

```powershell
uv run --no-sync python -m evals.market_replay bars.json decisions.json --cost-pips 0.5
```

```powershell
uv run --no-sync python evals/drawing_fidelity.py reference.png drawing.png
```

```powershell
uv run --with vtracer==1.1.0 --with resvg-py==0.6.0 python evals/reference_trace.py reference.png --out new-proof
```

```powershell
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /r:System.Drawing.dll /out:ReferenceBrush.exe evals\fixtures\ReferenceBrush.cs
.\ReferenceBrush.exe encode reference.png runs.btv
.\ReferenceBrush.exe replay runs.btv copy.png
```
