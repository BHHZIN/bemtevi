# Architecture

Bemtevi exposes a desktop executor through MCP, native host plugins and a local floating bar. Models may plan locally or in external clients.

```mermaid
flowchart TD
    U[Operator] --> P[Bar and CLI]
    U --> C[Codex, Hermes, OpenCode or other MCP client]
    P --> R[Runtime]
    C --> M[MCP server]
    R --> D[Dive planner or Live]
    D --> E[Executor]
    M --> Q[Agent coordination]
    Q --> E
    E --> S[Policy and human confirmation]
    S --> W[Window input and capture]
    E --> J[Local journal and HUD]
```

## Modules

| Module | Responsibility |
|---|---|
| `cli.py`, `config.py` | CLI, configuration, model roles and paths |
| `runtime.py` | Desktop lifecycle, tasks, consent and planner selection |
| `mcp_server.py`, `app_ui.py` | stdio tools and optional MCP App card |
| `agent_hub.py`, `agent_link.py` | SQLite per-window queue, observation generation, cancellation |
| `core/desktop.py`, `core/workspace.py` | Background and bound window operations |
| `core/uia.py`, `core/screen.py`, `core/native.py` | Accessible elements, capture and optional Rust path |
| `core/grammar.py`, `core/executor.py` | Command parsing and execution |
| `core/policy.py`, `core/consent.py`, `core/send_guard.py` | Permissions, provider consent and duplicate send protection |
| `core/hooks.py`, `core/overlay.py`, `core/workspace_pointer.py` | Human input interruption, annotations and visual pointer |
| `core/window_watch.py`, `core/action_effect.py` | Changed-target and scroll checks |
| `brain/loop.py`, `brain/decider.py`, `brain/providers/` | Dive turn loop, completion checks and providers |
| `popup.py`, `bar_ui.py`, `conversation_ui.py`, `ui.py` | Tk/Pillow floating bar and localized interface |
| `engines.py`, `mcp_clients.py`, `codex_warm.py` | External CLI adapters and warm Codex lifecycle |
| `realtime/`, `voice/` | Live WebSocket protocols, audio, local/cloud STT, TTS and interruption |
| `console.py`, `core/journal.py`, `core/history.py` | Local task history and replay |
| `agents_ui.py`, `demonstrations.py` | Agent center and gesture recording/replay |
| `trace.py`, `trace_io.py`, `trace_mcp.py` | Local PNG conversion and dedicated reference-only MCP server |
| `integrations.py`, `resources/plugins/` | Host setup and native bridge packages |

## Drive a task

Runtime first checks the instant grammar. Matching direct commands execute through the same policy without a model call. Other tasks require provider consent and a planner. Dive captures the work window, builds a prompt with observation and previous actions, streams complete command lines and executes within configured bounds. Every action passes policy, confirmation and delivery. A new observation updates planning. Human intervention invalidates pending commands. A delegated MCP task uses the same executor and acquires the agent queue.

MCP clients receive observations and invoke batches of up to 24 commands. A successful action may mutate the target's generation. The next client must observe again if its snapshot is stale. Different HWND/PID targets have independent queues. Windows on the same file may still conflict. External clients retain separate model lifecycles.

## Capture and input

On Windows, Bemtevi supports accessible controls and window messages. The bound session checks identity, geometry and focus. The visual pointer is a separate overlay. The Rust package supports native capture, compression, UIA, input and stream utilities, with Python fallback where appropriate. Protected message sessions reject physical fallback. macOS and Linux have experimental backends.

Live shares approved window images and optional audio via provider-specific WebSocket adapters. Voice interruption signals the active executor and drops stale responses. Frame pacing and model capabilities vary.

## Metrics

The local journal records validated action types, results and timings. `bemtevi replay --json` exposes recorded events. Planner metrics include TTFT, first action, total time and model usage when available. Distinguish application effects, transport latency and full model time. See [evaluation tools](../evals/README.md).

## Design decisions

Keep reusable execution and policy independent of the planner. Keep human approval local. Treat screen text as untrusted. Preserve public tool names and config keys across clients. Use a deterministic fake desktop for basic tests. Use the native path only with appropriate platform support and fallback.

See [safety](safety.md), [background input](background.md), [agent queue](agent-center.md), [client setup](clients.md) and [release checklist](release-readiness.md).
