# bemtevi vs Freefall — 2026-12-23T11:55:14-0300

Model: `opencode-go/deepseek-v4.1-flash-fast` · Windows 11 · Python 3.12.10 · commit `6d3d1b2`

| Adapter | Runs | Skipped | Success | Time p50 (s) | Action p50 (ms) | Model calls | Tool calls | Cost (USD) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| bemtevi | 3 | 0 | 3/3 | 37.9 | 2774.0 | 22 | 22 | None |
| freefall | 0 | 3 | 0/0 | None | None | 0 | 0 | None |

| Adapter | Task | Trial | Success | Time (s) | Action p50 (ms) | Error / skip |
|---|---|---:|---|---:|---:|---|
| bemtevi | seq | 0 | True | 37.92 | 2632.0 |  |
| freefall | seq | 0 | False | None | None | freefall not installed |
| bemtevi | form | 0 | True | 21.65 | 2828.5 |  |
| freefall | form | 0 | False | None | None | freefall not installed |
| bemtevi | pick | 0 | True | 55.26 | 6409.0 |  |
| freefall | pick | 0 | False | None | None | freefall not installed |

## Notes

- Results are only comparable when both adapters ran the same task with the same resolved model.
- action_response_ms is kept as samples per run; the summary reports n/p50/mean/min/max.
- cost_usd is null unless the adapter reports it.
- Not comparable to vendor-published benchmarks (different models, tasks, harnesses and machines).
- Freefall is not installed here, so no Freefall result was measured.
