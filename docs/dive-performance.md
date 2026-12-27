# Local Dive simulation

Historical December 25, 2026 test on Windows with Python 3.12.10, version 0.23.1 and modified HEAD 6d3d1b2. Compared older blob c662191 against the updated loop. One trial per case per version using CountingDesktop, FakeDesktop, scripted planner, local decider and review mode.

| Case | Observations old → new | JPEG bytes old → new | Planner calls old → new |
|---|---:|---:|---:|
| Instant next tab | 1 → 1 | 36,131 → 0 | 0 → 0 |
| Save at turn end and finish next turn | 3 → 2 | 108,393 → 72,262 | 2 → 2 |
| Send without confirmation | 2 → 1 | 72,262 → 36,131 | 2 → 1 |

```powershell
uv run --no-sync pytest -qs tests/test_dive_performance.py
```

The verifier checks shortcuts, saved state and absence of input after refusal. The earlier loop could accept done after a denied send. Updated code stops on refusal. FakeDesktop returns a fixed JPEG. These counts reflect local synthetic work. Journal probe_bytes and planner_image_bytes distinguish local probes from model payloads before base64.

Instant actions retain accessible elements for policy. A reactive loop samples between valid plan lines and uses the next turn's observation at the end. Interruption invalidates the plan. Verified target identity is required after an open or focus. Repeated openings are blocked for the task. Chat completion checking requires a fresh consented observation. Local decider trusts done; use independent app verification for success.
