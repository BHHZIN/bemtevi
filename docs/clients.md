# Connect Bemtevi to an agent

<a id="english"></a>

Choose **ChatGPT · Codex MCP** or **Claude Code · MCP** to use an installed CLI from the bar. API keys for Dive are separate. For Hermes or OpenCode, configure the native integration once and restart the client after updating it.

For an external chat, run `bemtevi setup mcp` locally. Replace the placeholder executable in the TOML or JSON example with the absolute path to your installed `bemtevi.exe`. Under uv, use `.venv\Scripts\bemtevi.exe` from the checkout. Keep tool approvals enabled in the client. Start in `guide` and ask for an observation only. The selected window and its text can be sent to the client.

Run `bemtevi workspaces` to find a window on any monitor. Add `"--workspace", "hwnd:123", "--workspace-input", "auto"` using its actual ID. Change `guide` to `review` and restart the connection when ready to execute. The bar's session-only selection does not bind an external client. A missing confirmation channel can prevent a risky action. Check partial effects before proceeding.

External MCP and detected agent CLI sessions keep routine status and activity feedback off the desktop and leave the floating bar closed. On Windows the agent pointer remains visible. An explicit annotation or physical confirmation may display its own overlay. Tasks launched from the Bemtevi bar send visual feedback to that bar. To opt an external session into visible activity, set `hud.mcp_visible` to `true` in the local profile or set `BEMTEVI_MCP_UI=1` when launching the server. `--headless` disables the HUD, including physical confirmation dialogs.

## Fast window observations

Open the Bemtevi bar menu and choose **Set up agent window**, or run `bemtevi workspace-setup`. Select a window and authorize independent control. Reconnect the MCP client to adopt the saved selection. The setup enables automatic transport selection and bounded local snapshot preparation. For a managed web session, choose **New browser** in the same dialog or run `bemtevi browser https://example.com`. The managed browser uses a dedicated profile and page-scoped CDP input. Regular desktop windows use accessibility patterns and scoped messages where supported.

Codex, Hermes and other MCP clients receive images in ordinary tool results. The local perception worker overlaps native per-window capture with metadata reads and returns a fresh, generation-verified frame. Windows Graphics Capture reuses a local frame pool, with a window-scoped fallback where required. The worker retains a single image in memory. The exact locally selected window is required; human takeover clears the buffer. The local background sampling rate is controlled by `stream.mcp_fps`. No provider credentials or separate model are required.

Use the image returned by `bemtevi_act` as the next observation. Use `since="start"` followed by the returned token to omit identical images and unchanged elements. Batch predictable actions while preserving confirmation and verification.

### Window changes and action receipts

RC16 keeps an authorized window and its verified owned dialog in one queue. When a resize, monitor change, DPI change or dialog invalidates a batch, pending commands are canceled. Call `bemtevi_observe` for a fresh view before continuing. Only use references and coordinates from that view. Inspect what changed before deciding the next action. Never replay an uncertain input.

A dialog must have a verified ownership chain, the authorized process and a visible surface on the same monitor. An unrelated or ambiguous window stops the session. On the shared desktop, the existing focus guard still blocks actions known to steal focus. The inactive desktop benchmark does not establish that every application supports background dialogs.

An `ok` receipt acknowledges dispatch. `ACTION EFFECTS` can report a verified selection change, local visual change, lack of local change or inconclusive evidence. A pixel change alone cannot establish that a form was saved. Verify the final state in the application. A blocked repeat or pending completion calls for new evidence, a different safe action, or a report that the task is blocked.

## Visual detail and completion

Use `regions` on `bemtevi_observe` or `bemtevi_act` for up to four lossless detail crops of the current authorized screenshot. Coordinates are `[left, top, right, bottom]` in the full image. The crop keeps its native captured pixels; add its stated origin to local crop coordinates when acting. A bound Windows window is captured at its native resolution. Use `include_image=false` to return only the requested details and comparison output, avoiding the full image.

For a task that reproduces a visible reference, the agent can register a comparison before acting by passing `comparison={"reference":[L,T,R,B],"target":[L,T,R,B],"verify_on_done":true}` to `bemtevi_observe`. The reference and destination must be disjoint in the same approved image. Metrics include pixel/color agreement, foreground coverage, edge agreement and regions with larger errors. Optional `include_heatmap` adds a difference image. The completion gate stores only a reference digest and checks the latest verified frame when `done` is requested. It rejects a changed reference or an incomplete result. For unrelated visual inspection, comparisons work without enabling the gate. Successful observations and action batches return the active gate score automatically from the same fresh frame. The operator can enable `safety.require_visual_verification` to require a passing gate before completion. For an exact locally bound window, the operator can also set `safety.visual_verification` to the reference and target rectangles; the first observation then activates the gate automatically, without a separate model request.

The comparison includes matching reference and result bounds for the largest localized differences, including missing or extra foreground, incorrect colors and missing or extra edges when those features are measurable. Use the current image and those bounds to inspect and refine details. A pending gate requires another fresh verification. When the operator configures the exact local visual preset, `bemtevi run` with Codex can continue the original task within a bounded number of turns and the runtime limit, stopping on verification, a changed reference, interruption, or stalled progress. External MCP clients control their own model turns.

## Local visual reactions

For a fast response to a visible change in a bound window, observe first, then call `bemtevi_act` with `commands=""` and a `reflex` object. For example, `{ "region":[L,T,R,B], "condition":"color", "color":"#17a9ae", "action":"click_match", "timeout_ms":5000, "repeat":1 }` watches a bounded region and clicks a uniquely matched color component. `condition="change"` detects a change from the observed region and accepts a single fixed click, an unmodified key, or `action="observe"`. For color conditions, later reactions require a distinct appearance. The rule expires after its time or repeat limit and returns the resulting observation. The same independent-input policy, window checks, human takeover and confirmation requirements apply to each reaction. A confirmation-required action stops the rule for explicit review.

## Local UI notebook

The optional `program` string on `bemtevi_act` is the preferred interface for multi-step UI tasks in a locally bound independent window. Omit `commands` or pass `commands=""`. Use the notebook's UI primitives to calculate points, group actions and evaluate fresh authorized metadata. For example, `const before = ui(); click(x, y); const after = yield refresh(); return after.width;` uses model-proposed coordinates from a current observation. `state` and `define(name, fn)` retain local notebook data and helper functions within the same connection. `stroke(points)`, `curve(points)`, `drag(points)`, `key(keys)`, `type(text)`, `scroll(...)` and other UI primitives generate ordinary desktop commands. `yield refresh()` flushes the queued actions and obtains a checked result before continuing. The final tool response includes a screenshot and action receipts. Individual ordinary commands remain available, and completion still uses the registered visual gate and ordinary `done`.

Use `const next = yield checkpoint();` when a local program can replan from a certified unsent suffix. Its receipt reports `completed`, `cancelled` and `status` (`completed` or `replan`). Only the never-dispatched suffix may be replanned from the new authorized metadata. `yield* waitFor(obs => predicate, {attempts: 3, intervalMs: 100})` returns matching fresh metadata or `null` within the bounded notebook budget. It is useful for waiting on visible interface state. Comparison metrics include localized `issue_regions` and coordinate geometry. Set `comparison.include_details=true` to request bounded pairs of native-resolution detail crops.

`keys([key,...])` queues separate ordinary key presses in the same notebook cell. A managed Blender target exposes the verified `blender_events` capability automatically. Agents use the same pointer, text, key and notebook tools. Consecutive keys can share a visual checkpoint while every action retains the policy and interruption checks. Open a new managed project from the local agent-window picker or `bemtevi blender` to authorize the endpoint.

The interpreter runs in a bounded QuickJS subprocess with JSON-only communication. It has no host-language callbacks, arbitrary file or network access, browser DOM, OS commands, rendering functions or physical input fallback. All generated primitives use the existing executor, policy, target lease and cancellation checks. A confirmation-required action stops the cell for separate user review. Successful cells keep bounded JSON state and locally defined helpers; a failed, interrupted or unverified cell discards that interpreter state and reports `state_reset=true`. A stopped or uncertain batch is never replayed. Programs are scoped to a single authorized window and bounded by time, actions, memory and checkpoint limits.

In a locally bound window, `curve X0 Y0 C1X C1Y C2X C2Y X1 Y1 [C1X C1Y C2X C2Y X2 Y2 ...]` defines chained cubic Bézier segments with the same coordinate system as `drag`. Adaptive interpolation happens locally, with one continuous press and release. Window messages deliver the path where supported. Verified isolated RDP sessions can use their own native cursor with a locally authorized exact target. Unsupported background input stops the operation.

## External MCP configuration

Use the absolute path to the installed executable or your uv environment. Use the TOML example for Codex and the JSON example for clients that accept mcpServers.

```toml
[mcp_servers.bemtevi_desktop]
command = "C:/PATH/bemtevi.exe"
args = ["mcp", "--background", "--private", "--client-mode", "guide"]
```

```json
{
  "mcpServers": {
    "bemtevi_desktop": {
      "command": "C:/PATH/bemtevi.exe",
      "args": ["mcp", "--background", "--private", "--client-mode", "guide"]
    }
  }
}
```

## Desktop sessions in RC16

Fresh and prepared Codex desktop sessions share a short set of desktop instructions. The desktop connection uses the selected model and effort. Coding tools, personal skills and unrelated integrations stay outside this session. The launcher leaves the user's CLI configuration unchanged.

During an action batch the server pauses idle capture. Window identity checks, takeover checks, visual guards and requested snapshots continue. When a managed browser acknowledges a click or scroll and the resulting image exactly matches the last image, the scoped client can request one more local read before responding. This check never resubmits the action. An unchanged frame alone cannot prove that an action failed.

To measure local latency, set `BEMTEVI_MCP_TIMINGS=1` in the environment of the server process before launch. It writes `mcp-timings-<pid>.jsonl` in the local runs directory. Records contain tool names, elapsed milliseconds, stage names and numeric or boolean capture metadata. They exclude user text, tool arguments, account names, window titles and images. Timings are disabled by default. Stages can nest or overlap, so use the top-level elapsed time for totals. The provider's decision time and the host's startup time are outside the MCP measurement.

### Snapshot and notebook behavior

The desktop app can prepare an empty Codex turn after client consent. It rechecks the account, client configuration, selected model and target at submission. Private mode keeps the first screen observation inside the requested turn. Disconnecting, changing the window or revoking consent invalidates reuse. A cold start may follow a failed preparation before prompt submission.

In a scoped, single-client agent session, successful action results may continue from the previous snapshot automatically. The response identifies removed and changed controls and omits an identical image. A new observation without a token requests the full view. Clients can also request `since="start"`. The server periodically sends a full frame and invalidates the chain on target changes, interruption and uncertain delivery. All checks use fresh observations.

The local notebook can resolve exact visible controls with `findControl({role,name})` and execute grouped steps with `yield* runPlan(groups)`. A group can wait for a unique, enabled control with `waitFor` and check a subsequent control with `verify`. For a selection that enables an action, use `return yield* selectThen(selection, destination)`. The selection is a list of exact selectors or coordinate pairs, and the destination is an exact selector. Use the role and name from `ui().elements`. A result of `needs_observation` requires inspecting the fresh view. The worker only reconsiders a certified unsent suffix after checking its controls again. A dispatch receipt alone cannot prove the intended outcome.
