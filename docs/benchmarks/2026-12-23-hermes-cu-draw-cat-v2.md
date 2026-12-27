# Hermes CU Bench 0.23.0 · benchmark v2 — 2026-12-23T01:59:05-0300

Model: `opencode-go/deepseek-v4.1-flash-fast` · OpenCode 1.19.6 · monitor 1920x1080 · tasks draw_cat · trials 1

## Hermes PR #173479 (published) and local mirror

| Task | Hermes baseline (pub.) | Hermes PR #173479 (pub.) | Local (success, time, model calls, cost) |
|---|---:|---:|---|
| 3 office tasks (total) | 191.3s / $1.218 | 159.4s / $0.989 | — |
| returns | 59.0s / $0.364 | 40.4s / $0.288 | — |
| browser_editor | 61.1s / $0.413 | 61.3s / $0.324 | — |
| spreadsheet | 71.2s / $0.441 | 57.8s / $0.377 | — |
| draw_cat | 337.3s / $1.383 | 132.1s / $0.785 | 1/1 · 118.5s (n=1) · 20.0 calls · $0.0784 |

## Local summary

Time: single value for n=1; p50 for n>1. Timeouts reported separately.

| Task | Success | Time (s) | Engine (s) | Model calls (mean) | Tools (mean) | Steps (mean) | Tokens (total) | Cost (mean) | Timeouts |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| draw_cat | 1/1 | 118.5s (n=1) | 120.8s (n=1) | 20.0 | 19.0 | 19.0 | 178039 | $0.0784 | 0 |

## Runs

| # | Task | Trial | Success | Time (s) | Engine (s) | Model calls | Tools | Tokens (in/out/rea) | Cost | Error |
|---:|---|---:|---|---:|---:|---:|---:|---|---:|---|
| 1 | draw_cat | 0 | True | 118.52 | 120.81 | 20 | 19 | 151434/1970/24635 | $0.0784 |  |

## Artifacts

- draw_cat t0: PNG `docs/benchmarks/artifacts/draw_cat_f175a832db98.png`

_Historical task mirror. Model, platform, harness, fixture, trial count and verifier differ from the published Hermes series. The full original report is retained in Git history._
