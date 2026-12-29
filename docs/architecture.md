# Architecture

Bemtevi exposes a desktop executor through MCP, native host plugins and a local floating bar. Models may plan locally or in external clients.

```mermaid
flowchart TD
    U[Operator] --> P[Bar and CLI]
    U --> C[Codex, Hermes, OpenCode or other MCP client]
    P --> R[Runtime]
    C --> M[MCP server]
    R --> D[Dive planner]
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
| `voice/` | Audio, local/cloud STT, TTS and interruption |
| `console.py`, `core/journal.py`, `core/history.py` | Local task history and replay |
| `agents_ui.py`, `demonstrations.py` | Agent center and gesture recording/replay |
| `trace.py`, `trace_io.py`, `trace_mcp.py` | Local PNG conversion and dedicated reference-only MCP server |
| `integrations.py`, `resources/plugins/` | Host setup and native bridge packages |

## Drive a task

Runtime first checks the instant grammar. Matching direct commands execute through the same policy without a model call. Other tasks require provider consent and a planner. Dive captures the work window, builds a prompt with observation and previous actions, streams complete command lines and executes within configured bounds. Every action passes policy, confirmation and delivery. A new observation updates planning. Human intervention invalidates pending commands. A delegated MCP task uses the same executor and acquires the agent queue.

MCP clients receive observations and invoke batches of up to 24 commands. A successful action may mutate the target's generation. The next client must observe again if its snapshot is stale. Different HWND/PID targets have independent queues. Windows on the same file may still conflict. External clients retain separate model lifecycles.

## Capture and input

On Windows, Bemtevi supports accessible controls and window messages. The bound session checks identity, geometry and focus. The visual pointer is a separate overlay. The Rust package supports native capture, compression, UIA, input and stream utilities, with Python fallback where appropriate. Protected message sessions reject physical fallback. macOS and Linux have experimental backends.

The local perception worker overlaps window snapshots and metadata reads. Voice interruption signals the active executor and drops stale responses.

## Metrics

The local journal records validated action types, results and timings. `bemtevi replay --json` exposes recorded events. Planner metrics include TTFT, first action, total time and model usage when available. Distinguish application effects, transport latency and full model time. See [evaluation tools](../evals/README.md).

## Design decisions

Keep reusable execution and policy independent of the planner. Keep human approval local. Treat screen text as untrusted. Preserve public tool names and config keys across clients. Use a deterministic fake desktop for basic tests. Use the native path only with appropriate platform support and fallback.

See [safety](safety.md), [background input](background.md), [agent queue](agent-center.md), [client setup](clients.md) and [release checklist](release-readiness.md).

## Coordinated computer use

Each agent owns its MCP connection and target observation. Sessions can execute concurrently on independent windows. A target `(HWND, PID)` has a FIFO writer queue and a generation counter that invalidates stale observations whenever another agent starts a mutation. Local Windows events wake the queue after a committed release, with timed polling as a fallback. The database retains authority over the lease. Protected clients use automatic independent transport selection: app-scoped UI Automation, window messages, or CDP for a verified, locally managed browser page. Use native WGC per window when available, with a window-only fallback. A verified isolated RDP session remains an explicit operator option. Legacy global touch remains restricted to local exclusive use.

A supervisor can plan across multiple agents on separate windows or independent artifacts and combine verified results. Concurrent blind mutations in a single shared application remain serialized at the window boundary. Visual completion gates verify the result in a current target frame instead of relying on a model's completion statement alone.

An optional notebook cell computes model-proposed geometry and conditional action groups locally. A bounded QuickJS subprocess exchanges only structured UI commands and sanitized observation metadata with the MCP server. It retains session-local notebook state and can pause at a `yield refresh()` checkpoint. The host holds the target lease, executes every command through the existing policy and executor, validates the refreshed target, and returns the final ordinary observation. Notebook code has no host bindings or direct input backend.

The local checkpoint can resume a cell only after the host certifies an already-delivered prefix and an unsent cancelled suffix. The notebook receives the checked observation and receipt for replanning. Local waits use the same fresh-frame and cancellation guards. Equal-pixel encoding reuse requires a newly acquired frame and verified target identity. Visual path evidence is collected from bounded fingerprints in the existing window watcher without storing window contents or introducing another capture loop.

Verified cooperative applications use the same pointer, key, text and path primitives as managed browsers. A locally launched Blender instance has a dedicated authenticated event endpoint and stable project identity. Its ordinary consecutive keyboard actions can share initial and final capture boundaries while the target, cancellation and action policy are checked for every primitive. A fresh observation is required to reconnect a closed event endpoint; a pending request prevents reconnecting.
