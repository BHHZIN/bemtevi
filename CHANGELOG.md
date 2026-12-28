# Changelog

## 0.24.0rc14 · Windows cursor and Paint preview

- Show the native agent pointer during MCP observations for all clients, including Hermes, with a 30-second idle visibility period.
- Enable secondary-touch drawing in an exact Microsoft Paint window selected in the local profile. Keep message-based input as the default and monitor focus and synthetic mouse promotion during contacts.
- Keep native Hermes registration compatible with the released Hermes hosts while the catalog SDK integration and multimodal support are under review.

## 0.24.0rc13 · Windows visual preview

- Refine the shared desktop themes, focus and interaction states, floating panel, settings and activity views.
- Cache raster surfaces, icon states and fonts. Render only rounded corners at high resolution and schedule presence animation frames individually.
- Keep the expanded command editor at a stable height, bound event processing to short UI slices and reuse activity layout between updates. Target and engine appear before the editor.
- Discover local integrations asynchronously, preserve selection during agent refresh and read history and Trace previews on worker threads.
- The MCP card displays pending action feedback and supports narrow layouts. See the [interface guide](docs/interface.md) and [UI test procedure](docs/ui-responsiveness.md).

## 0.24.0rc12 · Windows preview

- Agent center with per-window queues, progress and individual cancellation. Different windows can run concurrently. A client refreshes its observation after another agent acts on its target.
- Recipient verification and duplicate send protection across processes in the same profile.
- Live streams the approved window when enabled. Voice interruption cancels pending actions and requires a fresh observation. Microphone and video controls are independent.
- Demonstrations record clicks, scrolls and straight drags for reviewed playback.
- Windows installer bundles Live audio and WebSocket dependencies. Native build paths are remapped.

## 0.24.0rc11 · Local preview

- Local tracing with synchronized previews and SVG, PNG and metrics export in curve, polygon or exact modes.
- Dedicated tracing MCP server restricted to a reference and output path.
- Visual pointer labels for recognized clients, automatic video seeking, verified Calc selection and improved Writer accessibility queries.

## 0.24.0rc10 · Local preview

- Writer and Calc validate the active editor and stop on unexpected focus or selection.
- Terra low effort records first-action timing and usage. Added drawing fidelity, tracing and offline market/form evaluation.

## 0.24.0rc9 · Local preview

- Revalidate prepared Codex account and server inventory. Attach the authorized first observation.
- Arrow batch checks for Chromium, compact grids for Calc and adaptive video decoding delays.

## 0.24.0rc8 · Local preview

- Fast Terra preparation and timing metadata.
- Local window watch, changed-coordinate and visual scroll displacement checks.
- Password manager masking on Windows. Parallel independent windows may share a process.

## 0.24.0rc7 · Local preview

- Prepare ephemeral Codex sessions before submission, capturing after the request.
- Visual pointer in headless Windows MCP, physical fallback blocked.
- Static HTML typing, Calc grid commands and video seek pacing.

## 0.24.0rc6 · Local preview

- Task panel with voice, window selection, activity and stop. MCP card reports target and status.
- Reuse Codex app-server for up to two idle minutes. Fresh threads per task.
- Arrow sequences, color-based video seeking and parallel batches for up to four windows.

## 0.24.0rc5 · Windows x64 preview · 2026-12-27

- Prepare MCP import cache. Hermes Windows plugin allows 90 seconds for initialization. Concurrent calls share one connection. Actions have separate deadlines.
- Portable installer checks image responses, child lifecycle and 31-second delayed read.
- Independent labeled MCP pointer, document change and pending Calc edit protection.
- Avoid Tk creation on worker threads on macOS.

## 0.24.0rc4

- Known dialog trigger blocking, focus monitoring and conditional restoration.
- Batched UIA, element identity and coordinate validation, LibreOffice visual typing checks.

## 0.24.0rc3

- Per-session secondary monitor window via Alt+2 or --workspace.
- Bound capture, visual pointer and continuous strokes with explicitly selected experimental local touch. Protected sessions reject target and transport overrides.

## 0.24.0rc2

- OpenAI Responses and Anthropic Messages with vision and streaming.
- Codex and Claude Code CLI sessions with restricted MCP, independent API planner settings, login checks and MCP configuration.

## 0.24.0rc1

- Bird identity, task panel, setup wizard, confirmation, timeline and MCP card.
- Per-user installer bundling Python, Tk and Rust core. Offline demo and Ollama discovery.
- Native Hermes tool registration and migration verification. Shared child lifecycle and stop requests.
- Validate gesture and keyboard targets, resumable drafts and incremental MCP observations.

## Earlier versions

| Version | Changes |
|---|---|
| 0.23.1 | Yellow pointer glow, Paint gesture path and input conflict protection |
| 0.23.0 | Persistent pointer and monitor-scoped cowork |
| 0.22.0 | Initial observation, fast model profile, adaptive pointer and Dive pilot |
| 0.21.1 | Cursor rendering and Reflex Bench repetition |
| 0.21.0 | Reduced context, low effort and larger response captions |
| 0.20.2 | Corrected integration status |
| 0.20.1 | Nonblocking settings save |
| 0.20.0 | Portuguese, English and Spanish localization |
| 0.19.0 | Separate agent pointer and engine stop |
| 0.18.1 | Settings gear in compact bar |
| 0.18.0 | Embedded settings |
| 0.17.1 | Expanded conversation shortcut |
| 0.17.0 | Ignore own popup and select Hermes profile |
| 0.16.0 | Active profile detection and app shortcuts |
| 0.15.0 | Fast, Normal and Slow input pacing |
| 0.14.1 | Browser UI navigation recipes |
| 0.14.0 | Native desktop tool use |
| 0.13.2 | Compact bar layout |
| 0.13.1 | Unified orb and taskbar icon |
| 0.13.0 | Compact floating bar and adaptive caption |
| 0.12.0 | Typewriter caption and pointer movement |
| 0.11.1 | Visible tool status and annotations |
| 0.11.0 | Native desktop buttons and internal sessions |
| 0.10.0 | Native plugins and Claude Code MCP |
| 0.9.0 | Rust core, live perception, takeover and guardrails |

[Detailed original version history](https://github.com/BHHZIN/bemtevi/blob/98ed33d/CHANGELOG.md) retains the original historical notes and measurements. See [evaluation history](docs/benchmarks.md).
