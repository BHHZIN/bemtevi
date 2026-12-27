# Historical Hermes CU Bench mirror

Based on [Hermes Agent PR #173479](https://github.com/NousResearch/hermes-agent/pull/173479). The local mirror uses returns, browser_editor, spreadsheet and draw_cat fixtures. Office v2 increases rows and exceptions, and uses independent server validation of the routing table, invoice fields and formulas. draw_cat opens Microsoft Paint with a blank 1000×700 image and static reference.

## Recorded Paint trial

December 23, 2026, one trial, Windows, OpenCode 1.19.6, deepseek-v4.1-flash-fast. All eight raster checks (ink, head, ears, eyes, nose, whiskers, colors, layout) passed. Time to saved PNG 118.52 seconds, total engine 120.81 seconds, 20 model and 19 tool calls, estimated cost $0.0784. Ink covered 62,617 px (35.8% of canvas). Input/output/reasoning tokens were 151,434/1,970/24,635.

![Saved Paint result](benchmarks/artifacts/draw_cat_f175a832db98.png)

The published Hermes sample used Astra Low, Excalidraw on Linux, 132.1 seconds, 18 calls and estimated $0.785. These different models, apps, platforms and grading systems prevent a direct ranking. Earlier local v1 completed 4/4 with a simpler browser canvas and weak rubric. See the [raw v1](benchmarks/2026-12-22-hermes-cu-deepseek-v4.1-flash-fast.json) and [v2](benchmarks/2026-12-23-hermes-cu-draw-cat-v2.json) data.

```powershell
uv run python evals/hermes_cu_bench.py --tasks draw_cat --trials 1 --no-micro --out out/cat.json --md out/cat.md
```

Use a dedicated test session for real input and independently inspect the saved image. [Original detailed protocol](https://github.com/BHHZIN/bemtevi/blob/98ed33d/docs/hermes-bench.md) and [evaluation instructions](../evals/README.md).
