# Visual pointer and background input

## Recognizing MCP actions

On Windows the separate pointer displays recognized MCP client labels (BT · Codex or BT · Hermes). The label comes from the connection and grants no permissions. Unknown clients appear as Bemtevi. Parallel batches use numbered pointers. The pointer follows clicks and drags even with the bar closed. While observing or typing, it indicates the accessible field, last agent location or window corner. Its position need not match the text caret. MCP sessions retain the marker for 30 seconds after the last update or until the session ends. It ignores hit testing and cannot take focus.

Use `overlay.cursor=off` to hide the pointer in supported contexts. Other programs and tools outside the Bemtevi executor have independent input behavior.

## Bind a secondary-monitor window

Move the work app to a secondary monitor. In the bar choose **⋯ → Second screen** or press Alt+2. Select the exact window. Return to the primary monitor. Choose the same menu to return to normal mode after the task stops. External MCP clients need their own window binding.

```powershell
bemtevi workspaces
bemtevi observe --workspace hwnd:123 --out window.png
bemtevi mcp --workspace hwnd:123
```

Replace 123 with the actual HWND. You can also select an exact title or an unambiguous process. Message-based sessions use `PrintWindow` at native resolution and verify the target's identity and monitor. An unavailable target or covered point stops input. A bound MCP server denies `open`, `focus`, `rebind=true` and `background=false` to change its target.

On Windows both `auto` and `messages` use window messages. Microsoft Paint's WinUI canvas rejects message-based drags. A user can explicitly enable the experimental secondary-touch transport for an exact Paint window in the local profile. MCP clients cannot select touch with a tool argument or use it as a fallback. Physical input hooks, monitor boundaries and the focus fence remain active.

In a disposable document on a second monitor, find its window handle and process ID with `bemtevi workspaces --json` and Task Manager. Configure the exact handle and PID locally, then restart the MCP connection (including Hermes if applicable). A mismatched, closed or replaced window cannot receive the gesture.

```powershell
bemtevi config set desktop.workspace "hwnd:123:pid:456"
bemtevi config set desktop.workspace_input touch
```

Inspect the observation before issuing a `stroke` of 2–1,024 coordinate pairs. To return to the normal transport, set `desktop.workspace_input` to `messages`, clear `desktop.workspace` and restart the connection. During contact Bemtevi temporarily applies the no-activate style to the exact Paint window and restores its previous style afterward. The input hooks also stop a gesture if synthetic mouse input is detected. Windows can still activate a window or promote a touch event, so the workspace stops on detected interference. Keep the physical pointer on the primary monitor and release modifier keys when a gesture pauses. Verify the ink in Paint after each batch.

The explicit local CLI transport remains available separately for compatible disposable windows.

```powershell
bemtevi act --workspace hwnd:123 --workspace-input touch "stroke 250 340 270 330 310 350 355 342"
```

The OS can translate touch into mouse events. For cooperative work, use messages. Esc twice stops pending actions when hooks are active.

## Document and dialog handling

Each bound session stays with its selected window. Choose a separate window with a distinct title or HWND for each document. Observe again when changing targets. In Calc a pending formula can refer to another sheet. An empty address field can indicate that state. Finish the pending edit manually, return to the intended window and ask the agent to observe again. If the address field is inaccessible, cell verification may be unavailable.

Bound input blocks recognized dialog triggers before dispatch, including Ctrl+O, Ctrl+P, Ctrl+Shift+S, Alt+F4 and buttons with ellipses. Perform necessary dialog steps manually. If a dialog still blocks an app, the next action fails and dependent actions are canceled.

The focus fence watches input and up to 1.5 seconds afterward. If the target activates, the batch stops. With `desktop.focus_restore=true` and active hooks, Bemtevi may restore the previous foreground when the operator has not intervened, target identity is unchanged and no third window superseded it. Windows can reject restoration.

References `#N` belong to the observed accessible controls. A changed identity, label or position requires another observation. In LibreOffice the input path verifies the editor and waits for selection or visual change. Verify document contents in the app.

Windows applications can activate their own windows. Paint 11 did so in a previous local launch and color dialog test. The operator stopped the drawing attempt. Background support varies by application.

## Unbound mode and configuration

The normal separate pointer uses UI Automation or messages. A failed action ends the MCP batch. Check the actual effect before retrying.

```powershell
bemtevi doctor --offline
bemtevi config set desktop.own_cursor true
bemtevi config set desktop.own_cursor_fallback never
bemtevi config set desktop.background_fallback false
bemtevi act --background 'click #6'
```

`desktop.own_cursor_fallback=never` is the default. Older auto settings also preserve physical input. Only an explicitly foreground local CLI session outside Codex and MCP can use shared physical devices. Guide mode has no input injection. Restart existing clients after updating.

`bemtevi_act(..., background=true)` and `bemtevi_run_task(..., background_mode=true)` request background delivery. Protected servers deny physical input overrides. Apps that query physical key state may ignore Ctrl/Alt combinations. Use accessible field references for typing. Custom canvases and games can ignore synthetic messages.

Historical Windows 11 checks delivered text through WM_CHAR in approximately 158 ms and UIA Invoke in approximately 681 ms in a background Notepad example. UIA Invoke may activate the target. These are isolated observations.

## Working simultaneously

Monitor isolation pins the initial agent monitor/window by default. Input on another monitor does not pause a scoped task. Same-process dialogs may be followed in unbound mode. `desktop.monitor_isolation_ttl_s` defaults to 120 idle seconds for interactive MCP sessions. Active Dive and Live tasks retain the pin. `safety.input_scope="monitor"` preserves independent monitor input, while global mode applies human interruption across the desktop. Esc twice, push-to-talk and physical confirmation keys remain global.

See [agent queues](agent-center.md), [desktop actions](desktop-actions.md) and [capture privacy](capture-privacy.md).
