# Interface guide

The bar and orb menu open the [Agent center](agent-center.md), [Demonstrations](demonstrations.md), [Trace](trace.md) and the agent-window setup. Press Ctrl+1 or Ctrl+2 in the center to switch between agents and demonstrations. Tab reaches controls, Enter activates buttons.

Screenshots show real application windows or a test MCP card with synthetic data. The RC13 preview uses a shared theme and stable activity layout. Device discovery and large preview generation run in the background so navigation stays responsive.

![Demonstration routine](media/routines.png)

## Task panel

On Windows the **Agent window** submenu also controls [exclusive focus](clients.md#secondary-window-focus) for one secondary window. Choose **Agent window** or Alt+2 to select a window. The process name and selection indicator identify the target. The selector is unavailable during tasks or confirmations. In the saved window setup, choose **New browser** to start a managed web window with automatic independent input.

![Task panel](media/popup.png)

Type or speak the request. **Dry run** previews a plan, **Guide** points at controls and **Run** uses review mode unless automatic mode was explicitly configured. Quick actions prepare editable drafts. In the expanded panel, the editor keeps a fixed visible height and scrolls longer drafts, so typing does not resize the window. Compact mode continues to use a small composer.

![Recent actions](media/popup-active.png)

**Activity** shows recent steps. **Details** opens the full text. **Stop** interrupts execution. Pause and resume depend on the active engine. The collapsed bar shows status and a stop button.

| Shortcut | Action |
|---|---|
| Ctrl+L | Focus the text field |
| Ctrl+N | Start a new task when idle |
| Ctrl+, | Settings |
| Shift+Enter | Insert a line break |
| Enter | Submit or confirm |
| Esc | Decline confirmation, cancel a task or hide an idle bar |
| Esc twice | Global stop when system hooks are active |

## Confirmation

![Confirmation countdown](media/confirmation.png)

Review the action and target. Hover over the confirmation to pause the visual countdown. Declining cancels the remaining batch.

## Setup and history

![Setup wizard](media/onboarding.png)

**Try without a key** uses a simulated desktop. **Find Ollama models** queries the configured local server. Select desired integrations and check the settings summary.

![Task history](media/history.png)

Open history from the clock icon. Select a task and step. **Prepare resume** creates a local draft. Sending it starts a new conversation with fresh context. The schematic preview shows where a command was directed.

Follow-ups in the same Codex or Claude Code popup conversation retain recent user requests, assistant replies, visible progress and delivery outcomes in memory, including when the previous turn stopped or failed. The client obtains a fresh window observation before taking more action. Private mode keeps this conversation context in RAM without retaining tool screenshots, raw tool arguments or UI control references. **New chat** clears the conversation context.

## MCP panel

![MCP panel](media/mcp.png)

In clients supporting MCP Apps, `bemtevi_app` shows bar status and controls. Use Refresh to query its activity. In Hermes Desktop use the native Bemtevi button.

![Narrow MCP panel](media/mcp-narrow.png)

See [focus and input limitations](background.md).

[Local UI responsiveness measurements](ui-responsiveness.md)
