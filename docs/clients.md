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

## Interruptions and local commands

With the Codex or Dive panel, say “Before that, open Calculator” to interrupt a goal. After the second task succeeds the agent reobserves the original window and continues only the remaining work. “Use blue instead” is a correction. “Cancel this task and go back” discards the current task. “Clear pending tasks” removes suspended goals. “Resume previous task” requests a return after a pause. The stack holds up to four suspended goals. Failures, operator intervention and pending confirmations block automatic resumption. Sensitive requests may require an explicit return. Stop or double Escape cancels pending work.

For a new complete request the panel can launch a uniquely identified app or a fully specified HTTP(S) address locally. In an independently bound window it can resolve a named button, a short navigation shortcut or a scroll. A missing match may return to the planner before input is sent. An uncertain dispatch stops instead of triggering a second attempt. Guide, dry run, provisional speech and resumed tasks do not use this fast path.

Continuous local transcription compares consecutive partial hypotheses. Stable phrases can prepare the Codex client or pause stale Dive work while the rest of the request arrives. Stop and hold take priority. Codex acts on the finalized request. An incomplete phrase cannot authorize a new action. Provider-backed speech transcription does not send extra partial audio. The bounded conversation cache compacts older turns after each response and keeps the recent tail distinct. It is local to this panel conversation.

## Choosing the execution path

`bemtevi_act` accepts an optional `workflow` array in an observed, independently bound workspace. Omit commands, program, reflex and rebind. A simple selector with a single exact match uses its live UI reference. Dependent control steps use the bounded notebook, re-resolve targets and honor optional preconditions and postconditions. An ordinary command list stays on the normal UI path. The server never falls back after dispatch.

```json
{"workflow":[{"click":{"role":"ButtonControl","name":"Options"},"verify":{"role":"ButtonControl","name":"Close"}}]}
```

Each group can include one click, double or right action and optional `waitFor` and `verify` selectors. Do not mix group types. A locally enabled [new Blender project](background.md#optional-scene-creation) can instead receive declarative creation requests. Always inspect the result before claiming completion.

## Secondary window focus

Cooperative mode is the default. On Windows, open **Agent window → Exclusive focus on secondary display** and choose one application window. The local choice is shared by clients using that Bemtevi profile. The choice allows that exact window to take or keep keyboard focus while the independent pointer works. It does not borrow the system mouse or disable confirmation, privacy checks, the stop shortcut or the window queue.

The first physical key goes to whichever window Windows has focused. Typing on either display interrupts the current batch and new input waits for a quiet keyboard. Click your own window before typing. If the target is hidden, a dialog opens, the tab title changes, the monitor changes or the application restarts, reobserve and select the appropriate window again if needed. The local choice matches the process instance, handle, title and display. It does not grant access to unrelated tabs or windows by process name. It cannot distinguish two tabs with identical titles in the same native window, so use a dedicated window for a game.

Select **Cooperative mode** in the same menu to revoke the choice. The local CLI offers the equivalent commands. Replace the sample window identifier with one from your own machine.

```powershell
bemtevi focus-mode exclusive --workspace hwnd:1234:pid:5678
bemtevi focus-mode status --workspace hwnd:1234:pid:5678
bemtevi focus-mode cooperative
```

For a new web session ask the agent to open the website. The automatic window selector recognizes a standalone `open "Brave https://example.com/"`, `open "https://example.com/"`, or a supported browser name. The new page uses a dedicated managed profile. The agent can operate its content without taking focus. The profile does not import cookies from existing windows. For an existing login, select the original window by its exact ID. Use a fresh observation after any change. Never retry an uncertain click.

### Hermes profile updates

Use `bemtevi sync-hermes` to preview and `bemtevi sync-hermes --write` to update only existing native plugins in the default Hermes home and its profiles. Use `--home PATH` for a custom root. The command preserves configuration and unrelated plugin files. Restart the client or open a fresh session to pick up changed tool descriptions.

The native plugin requests compact responses for stable targets. With `include_image=false`, accessible references still work after observing. Use `since="start"` for a full list. Geometry changes, interruptions and periodic refreshes end the delta chain. A local notebook or visual reflex still needs an authorized image. After a focus interruption, the server cancels the pending suffix and tries one read under the existing lease. A reported menu transition is evidence about that control only.

## Teaching controls

Tell the agent what you want to achieve and how to recognize success. You can teach a control in plain language, for example “W moves the blue square forward. Try it once, stop when it reaches the green tile and remember how it works.” Ask the agent to list or forget routines whenever needed. The model chooses whether it has enough evidence to learn one.

The Windows Codex panel keeps the last verified window's routine records in volatile memory within the current chat. A new chat or closing the panel clears them. Switching windows, documents, modes, page loaders or geometry invalidates reuse. External MCP connections retain routines in their current notebook only. An interrupted or invalid cell can reset the notebook. This does not train model weights.

### Window focus in Chromium

An ordinary browser window on the shared desktop may report `coordinate_input=accessible_control_only`. Use visible, exact web control references. Direct mouse messages can activate the browser even with a separate cursor, so unsupported clicks and drags stop before dispatch. An application may still change focus on its own. The existing focus guard monitors the action and cancels pending input if that happens.

For canvas work, use locally authorized exclusive focus on a secondary window, ask Bemtevi to open the public URL in its managed browser, or choose **New browser** in window setup. That browser has an independent profile. It cannot inherit account access from an existing tab. Sign in yourself when needed. For a requested existing session, ask before switching to a different browser or profile.

### Notebook routines

A cell can learn a sequence of one to six steps. Learning performs those steps once. Each step requires an initially unmet condition and a fresh confirmed effect. Names use up to 48 ASCII letters, digits, underscores or hyphens and begin with a letter. Up to 12 routines and two routine invocations per cell are supported.

```js
return yield* learnRoutine("enableLabels", [{
  click: {role: "CheckBoxControl", name: "Include labels"},
  verify: {target: {role: "CheckBoxControl", name: "Include labels"}, state: "checked"}
}]);
```

Use `return listRoutines(true);` to inspect names and comparison areas. Reobserve the same window, then use `return yield* runRoutine("enableLabels");` or `return forgetRoutine("enableLabels");`. An already checked box pauses without toggling. Other supported states are `expanded`, `collapsed`, `unchecked`, `selected`, `unselected`, `visible` and `focused`.

For directional keys, use a step such as `{press:"w", verify:{metric:"similarity",min:0.95}}` with the same explicit `comparison` on both calls. Choose two distinct, meaningful regions of the same image. WASD and coordinate steps require visual evidence. Coordinate routines require the verified viewport of either a managed page or an explicitly authorized secondary Chromium window. A change elsewhere on an animated screen proves nothing about the requested action. Inspect the new observation when a routine returns `needs_observation`. Never replay an uncertain step. Routine definitions cannot contain free-form typing or executable helpers. Normal policy, cancellation, target and confirmation checks remain in force.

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
