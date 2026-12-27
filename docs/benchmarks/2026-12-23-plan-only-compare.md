# bemtevi vs Freefall — 2026-12-23T12:51:48-0300

Model: `opencode-go:deepseek-v4.1-flash-fast` · Windows 11 · Python 3.12.10 · commit `6d3d1b2`

> **PLAN-ONLY**: each agent only produced a plan. Nothing was clicked or typed for grading, so `success` is always false: this is NOT task success.

| Adapter | Runs | Skipped | Success | Time p50 (s) | Action p50 (ms) | Model calls | Tool calls | Cost (USD) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| bemtevi-guide | 3 | 0 | 0/3 | 3.4 | None | 3 | 14 | None |
| freefall-guide | 3 | 0 | 0/3 | 2.9 | None | 0 | 5 | None |

| Adapter | Task | Plan lines | Targets named | Target ratio | Action named | Score | Time to plan (s) | Model calls |
|---|---|---:|---:|---:|---|---:|---:|---:|
| bemtevi-guide | seq | 0 | 0/8 | 0.0 | False | 0.0 | 2.24 | 0 |
| freefall-guide | seq | 0 | 0/8 | 0.0 | False | 0.0 | None | None |
| bemtevi-guide | form | 9 | 6/6 | 1.0 | True | 1.0 | 4.82 | 2 |
| freefall-guide | form | 5 | 6/6 | 1.0 | True | 1.0 | 1.59 | None |
| bemtevi-guide | pick | 5 | 7/7 | 1.0 | True | 1.0 | 3.04 | 1 |
| freefall-guide | pick | 0 | 0/7 | 0.0 | False | 0.0 | None | None |

| Adapter | Task | Trial | Success | Time (s) | Action p50 (ms) | Error / skip |
|---|---|---:|---|---:|---:|---|
| bemtevi-guide | seq | 0 | False | 2.24 | None | no plan lines captured from the bemtevi run |
| freefall-guide | seq | 0 | False | 16.25 | None | no plan lines captured from the Freefall client |
| bemtevi-guide | form | 0 | False | 6.99 | None |  |
| freefall-guide | form | 0 | False | 1.72 | None |  |
| bemtevi-guide | pick | 0 | False | 3.42 | None |  |
| freefall-guide | pick | 0 | False | 2.87 | None | no plan lines captured from the Freefall client |

## Notes

- PLAN-ONLY: each agent only planned; nothing was clicked or typed for grading, so success stays false and no task-success number exists.
- Results are only comparable when both adapters ran the same task with the same resolved model.
- action_response_ms is kept as samples per run; the summary reports n/p50/mean/min/max.
- cost_usd is null unless the adapter reports it.
- Not comparable to vendor-published benchmarks (different models, tasks, harnesses and machines).
- Planning is not task success: a plan can name the right targets and still fail if executed.
- Freefall's Windows preview never acts; bemtevi plans in guide mode, which also never acts.
- Model calls for Freefall are unavailable from the client (recorded as null); bemtevi count comes from its run journal.
