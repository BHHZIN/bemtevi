# Historical Reflex Bench

December 22, 2026, version 0.22.0. Three short local browser tasks, two repeats per profile, server-side verification and OpenCode sessions. The after profile used lower effort, compact context and initial observation. Fast also changed the model to deepseek-v4.1-flash-fast.

| Metric | Before | After | Fast |
|---|---:|---:|---:|
| Success | 6/6 | 6/6 | 6/6 |
| Median task time (s) | 23.5 | 15.1 | 15.4 |
| Median action response (ms) | 2911.5 | 2786.0 | 1196.0 |
| Mean action response (ms) | 3264.0 | 2822.6 | 1266.0 |
| Mean steps | 5.0 | 3.17 | 3.83 |
| Median reasoning time (ms) | 323.5 | 441.0 | 118.0 |
| Reasoning tokens | 2983 | 2670 | 2352 |
| Final context p50 | 11980.5 | 9712.5 | 9848.5 |

A separate caption component test on roughly 4,300 characters measured 3.1% versus 100% visible text. Cursor tests measured roughly 125 fps in the 140–160 ms movement cases. These component metrics do not measure full-model latency.

A separate Dive pilot (one repetition of three tasks) completed 3/3 with Flash and 3/3 with Flash Fast; median task times were 11.4 s and 25.5 s. The two paths measure action response differently.

[Trial records](benchmarks/2026-12-22-reflex-v0.22.0.json) · [Dive pilot](benchmarks/2026-12-22-dive-pilot-v0.22.0.json) · [Fast Dive pilot](benchmarks/2026-12-22-dive-fast-pilot-v0.22.0.json)

See [evaluation commands](../evals/README.md) and [full historical measurements](https://github.com/BHHZIN/bemtevi/blob/98ed33d/docs/reflex-bench.md). This small local suite cannot be compared directly with long-task OSWorld results.
