# Historical long-task demo in Shotcut

This December 23, 2026 demonstration tested a multi-app creative workflow on Windows. The planned task was to create three 1280×720 sky illustrations in Paint (sun, cloud, bird), import them into Shotcut, place clips on a timeline and export a video. Use synthetic assets and a dedicated test desktop for a new recording.

The initial Dive attempt with deepseek-v4.1-flash opened Shotcut 26.11.15 but stopped after physical operator input. The later demonstration began with three existing images. Bemtevi actuated the playlist and Append controls to build three four-second clips on V1. A local UIA helper saved the project and Shotcut's melt.exe rendered it after the GUI export button proved unavailable. The longer recording covered 150 seconds (2,250 frames), with a replay accelerated 6×.

| Artifact | Result |
|---|---|
| [demo_shotcut.mlt](benchmarks/artifacts/demo_shotcut.mlt) | Saved project, 8,980 bytes |
| [demo_shotcut.mp4](benchmarks/artifacts/demo_shotcut.mp4) | 12.01-second render |
| [demo_shotcut_long.mlt](benchmarks/artifacts/demo_shotcut_long.mlt) | Later saved project |
| [demo_shotcut_long.mp4](benchmarks/artifacts/demo_shotcut_long.mp4) | 12.01-second render |

Local desktop recordings are excluded because they contain other windows. The demo verifies GUI playlist and timeline operations followed by assisted rendering. Record interventions, cuts, model and elapsed time for future demos. A full-frame recording containing personal windows should remain private. [Original run notes](https://github.com/BHHZIN/bemtevi/blob/98ed33d/docs/demo-long-task.md).
