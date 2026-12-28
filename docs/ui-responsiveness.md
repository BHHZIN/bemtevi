# RC13 interface responsiveness

The local UI test runs on Windows. The baseline source revision for RC13 development was commit `87db776` (RC12); the candidate is RC13. Both used Python 3.12, Tk, the same machine, synthetic task data and separate Win32 desktops. No provider inference or physical pointer input was used.

With --trials 5, each interaction has 60 samples per theme/scale. The timer covers the generated widget operation and Tk event/idle processing. It does not include display compositor presentation, user input hardware latency or model response time. All values are milliseconds.

The shared Pillow renderer measures new card sizes, repeated button renders and repeated icon renders. The expanded composer reserves a predictable viewport with fewer visible lines on short screens and scrolling for longer drafts. Repeated renders reuse bounded cached images.

Onboarding and settings move local integration, profile and credential-name discovery off the Tk thread. Agent center updates preserve selection and scroll. History reads and image previews run asynchronously. Trace applies only completed previews matching the current zoom, viewport and source.

## Reproduce

```powershell
uv run --no-sync python evals/daily_windows.py ui --out dist/qa-ui --trials 5
```

For a historical baseline, point PYTHONPATH to the baseline worktree's src directory while using the same worker and Python environment. Keep other tests and expensive background work idle during each pair. The result contains individual samples and visual states.

The procedure measures local presentation work on Windows. Use the separate comparison protocol for computer-use task benchmarks.
