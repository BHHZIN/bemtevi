# Hermes CU Bench 0.22.0 — 2026-12-22T23:58:17-0300

Model: `opencode-go/deepseek-v4.1-flash-fast` · OpenCode 1.19.6 · monitor 1920x1080 · tasks returns, browser_editor, spreadsheet, draw_cat · trials 1

## Hermes PR #173479 (published) and local mirror

| Task | Hermes baseline (pub.) | Hermes PR #173479 (pub.) | Local (success, time, model calls, cost) |
|---|---:|---:|---|
| 3 office tasks (total) | 191.3s / $1.218 | 159.4s / $0.989 | 3/3 · 45.1s · 17.0 calls · $0.0222 |
| returns | 59.0s / $0.364 | 40.4s / $0.288 | 1/1 · 17.1s · 6.0 calls · $0.0094 |
| browser_editor | 61.1s / $0.413 | 61.3s / $0.324 | 1/1 · 16.4s · 6.0 calls · $0.0074 |
| spreadsheet | 71.2s / $0.441 | 57.8s / $0.377 | 1/1 · 11.6s · 5.0 calls · $0.0054 |
| draw_cat | 337.3s / $1.383 | 132.1s / $0.785 | 1/1 · 23.1s · 8.0 calls · $0.0161 |

## Local summary

| Task | Success | Time p50 (s) | Engine p50 (s) | Model calls (mean) | Tools (mean) | Steps (mean) | Tokens (total) | Cost (mean) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| returns | 1/1 | 17.1 | 21.1 | 6.0 | 5.0 | 5.0 | 26427 | $0.0094 |
| browser_editor | 1/1 | 16.4 | 19.0 | 6.0 | 5.0 | 5.0 | 22338 | $0.0074 |
| spreadsheet | 1/1 | 11.6 | 15.4 | 5.0 | 4.0 | 4.0 | 15916 | $0.0054 |
| draw_cat | 1/1 | 23.1 | 39.1 | 8.0 | 7.0 | 7.0 | 36129 | $0.0161 |

## Runs

| # | Task | Trial | Success | Time (s) | Engine (s) | Model calls | Tools | Tokens (in/out/rea) | Cost | Error |
|---:|---|---:|---|---:|---:|---:|---:|---|---:|---|
| 1 | returns | 0 | True | 17.07 | 21.14 | 6 | 5 | 25014/606/807 | $0.0094 |  |
| 2 | browser_editor | 0 | True | 16.38 | 19.01 | 6 | 5 | 21716/487/135 | $0.0074 |  |
| 3 | spreadsheet | 0 | True | 11.59 | 15.42 | 5 | 4 | 15442/367/107 | $0.0054 |  |
| 4 | draw_cat | 0 | True | 23.13 | 39.09 | 8 | 7 | 30671/1374/4084 | $0.0161 |  |

## Local driver latency microbenchmark (component only)

| Metric | Value |
|---|---:|
| 3 clicks + fresh UIA read (p50 of 6 samples) | 1571.0 ms |
| 3 clicks only (p50) | 1515.8 ms |
| Fresh UIA control read only (p50) | 53.2 ms |
| Clicks verified by server | 18/18 |
| Controls per read | [28, 28, 28, 28, 28, 28] |
| Error |  |

_Historical task mirror. Model, platform, harness, fixture, trial count and verifier differ from the published Hermes series. The full original report is retained in Git history._
