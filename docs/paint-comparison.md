# Drawing and background drag evaluation

Historical December 26, 2026 RC2 experiment based on 6d3d1b2, Windows 11 x64, two 1920×1080 monitors and Python 3.12.10. The test used a disposable 440×230 WinForms canvas on the secondary monitor.

| Input path | Complete strokes | Motion events | Ink pixels | Median action |
|---|---:|---:|---:|---:|
| Bemtevi MCP | 3/3 | 14 | 871 | 266 ms |
| Hermes MCP with cua-driver 0.34.0 | 3/3 | 14 | 871 | 785 ms |
| Freefall Windows 0.3.0 with scripted local planner | 0/3 | 0 | 0 | unavailable |
| Direct Bemtevi executor | 3/3 | 14 | 871 | 222 ms |
| Skydive | not run | — | — | — |

[Raw drag measurements](benchmarks/2026-12-26-background-drag.json). The timer covers the action call after observation, excluding pixel verification and planning. Different transports and observation boundaries affect timing. Freefall delivered button down/up but no ink. Windows Paint rejected Bemtevi's background drag. This small test cannot establish general desktop or drawing performance.

## Reproduce the canvas test

Compile [BemteviDragTarget.cs](../evals/fixtures/BemteviDragTarget.cs) with the .NET Framework C# compiler and System.Drawing/System.Windows.Forms. Launch with coordinates appropriate for a test-only secondary monitor (original -1440 475). The window expires in 90 seconds. Send WM_APP+16 to reset. Verify identity and pixels. Observe the target and send drag 65 91 265 166 in review mode. The target draws a four-pixel wide #39C5BB stroke only on motion messages with MK_LBUTTON between down and up.

## Separate model drawing trial

The reference drawing with GPT-6.1 Terra used an isolated JS Paint evaluation adapter, not ordinary Windows Paint execution. [Raw model trial data](benchmarks/2026-12-26-terra-paint.json). The adapter supports high-level drawing gestures. It is outside the normal bundled MCP toolset.

```powershell
uv run --no-sync --with playwright==1.66.1 python evals/paint_studio.py --app "D:\lab\jspaint-1.1.0" --channel msedge --portrait --out "D:\lab\drawing-01"
```

Use a fresh output folder. Portrait coordinates are 343×400 at scale six. Landscape uses 1200×760 at scale two. The adapter accepts up to 20 gestures per batch and stops when a STOP file appears in the session directory. Inspect gestures.jsonl, drawing.png, view.png and window.png. Reference images and sessions remain outside the published package.

Use the [comparison protocol](comparison-protocol.md) for future UI drawing, assisted drawing and pixel reconstruction tests. Full [historical laboratory notes](https://github.com/BHHZIN/bemtevi/blob/98ed33d/docs/paint-comparison.md).
