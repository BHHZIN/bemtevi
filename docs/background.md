# Visual pointer and background input

## Recognizing MCP actions

On Windows the separate pointer displays recognized MCP client labels (BT · Codex or BT · Hermes). The label comes from the connection and grants no permissions. Unknown clients appear as Bemtevi. Parallel batches use numbered pointers. The pointer follows clicks and drags even with the bar closed. While observing or typing, it indicates the accessible field, last agent location or window corner. Its position need not match the text caret. MCP sessions retain the marker for 30 seconds after the last update or until the session ends. It ignores hit testing and cannot take focus.

Use `overlay.cursor=off` to hide the pointer in supported contexts. Other programs and tools outside the Bemtevi executor have independent input behavior.

An external MCP session uses quiet desktop feedback by default. The native pointer stays visible independently of the status bar. Physical confirmation and explicit guide annotations remain available in sessions with the HUD enabled.

<a id="bind-a-secondary-monitor-window"></a>

## Bind an agent window

In the bar choose **⋯ → Agent window** or press Alt+2. Select the exact window on any monitor, then return to a different application. Choose the same menu to return to normal mode after the task stops. Physical input in the selected window pauses the agent. External MCP clients use their local saved window binding or the binding supplied on launch.

```powershell
bemtevi workspaces
bemtevi observe --workspace hwnd:123 --out window.png
bemtevi mcp --workspace hwnd:123 --workspace-input auto
```

Replace 123 with the actual HWND. You can also select an exact title or an unambiguous process. The client verifies the target's identity, monitor, geometry and physical input scope. Native Windows Graphics Capture keeps a bounded frame pool per approved window. `PrintWindow` is the window-scoped fallback, including for inactive Win32 desktops. A bound MCP server denies `open`, `focus`, `rebind=true` and `background=false` to change its target.

`auto` chooses the available independent transport. Exact accessible controls use UI Automation patterns when supported, with the target's identity and control geometry revalidated before invoking them. Coordinate actions use window messages when the target accepts them. A managed Chromium page uses its own CDP input for page content. The virtual pointer is drawn over the selected window where it is visible. Input does not switch transport after uncertain delivery.

### Managed browser

In **Set up agent window**, select **New browser** and enter a URL, or start one locally:

```powershell
bemtevi browser https://example.com
```

Bemtevi starts Edge or Chrome in a dedicated local profile and binds its exact app window. The CDP endpoint uses a randomly assigned loopback port. Its page ID, process creation time, native window and viewport are verified before use. Browser page clicks, held paths, wheel and keyboard events are delivered to that page. The ordinary MCP tools expose no arbitrary DevTools commands, page scripts, network access or DOM API. An existing personal browser window remains available through scoped Windows input. Reconnect existing MCP clients after binding the managed browser.

### Managed Blender

Choose **Blender…** in the agent-window setup to create a new project or open a local `.blend` file. Bemtevi discovers Blender or lets the local operator select a portable executable. The same `auto` window-input setting chooses the verified cooperative event route. The local CLI is also available:

```powershell
bemtevi blender
bemtevi blender --project C:\work\model.blend
```

Blender starts with disposable preferences and an authenticated local UI-event bridge using Blender's event simulation API. By default the bridge accepts only bounded input events for the bound project and window. It cannot execute model-proposed Python, read scene geometry for the model, or invoke arbitrary modeling operators. A new project is saved in its managed folder so that ordinary Save works. The operator can keep using another window and the physical mouse. A Blender window launched outside this explicit managed setup uses the existing independent Windows input route. Code editors and file dialogs remain outside protected input. Reopen an existing project through the managed launcher to bind its identity.

### Optional scene creation

For new projects only, run `bemtevi blender --allow-scene` locally. This opens an empty disposable project. Existing files and the normal UI-only mode do not grant this permission. Loading another file revokes scene creation. For UI-only comparisons, do not pass this flag.

After observing a window that reports `scene_creation=true`, an agent can send a single declarative batch through `bemtevi_act`.

```json
{"workflow":[{"create":{"kind":"box","dimensions":[4,3,2],"position":[0,0,1],"color":[1,0.8,0.3]}}]}
```

Supported kinds are box, sphere, cylinder, triangular_prism and pyramid. Dimensions are local XYZ sizes, positions are world coordinates, rotations use degrees and colors use components in the range 0–1. The per-request limit is 64 primitives or the lower local action budget. The session can add at most 512. Both endpoints check the entire request before adding geometry. The bridge can roll back only its own in-progress additions. It accepts no model-proposed Python, paths or general operator names. Saving remains a separate UI action and requires a fresh check. When a private test desktop cannot capture an OpenGL viewport, the bridge can provide an authenticated, temporary image of its own authorized Blender window.

### Other application limitations

Modern Microsoft Paint's WinUI canvas rejects message-based drags. Protected MCP and agent sessions use independent input even if an older profile selected touch. Windows can promote injected touch to mouse events and suppress the system cursor, so the legacy global touch transport is available only to a locally authorized exclusive CLI session. It requires the exact saved window selector, `desktop.workspace_input="touch"`, and `desktop.allow_legacy_global_touch=true`. Esc twice stops pending actions when hooks are active.

Cooperative input requires an application-provided event surface and an explicitly registered local host. Native Paint does not expose a supported external canvas event endpoint. WinUI accessibility controls remain available where supported. The automatic selector does not attach to an application by its executable name alone.

Observations automatically report the selected window input capabilities. A drag receipt includes bounded visual evidence sampled along the requested path where available. A dispatch without an observed local change requires inspection. The experimental Windows 11 monitor-mapped synthetic pen probe can test device construction in a private fixture. Availability does not certify independence from the physical pointer, and it is not selected by protected sessions.

An independent Windows RDP child session provides a separate interactive input context for applications that require native pointer gestures. The operator must provision and authenticate that session. An MCP server running inside a verified remote session can use its session-local foreground input when its own session ID and exact window selector are saved locally under `desktop.isolated_input_session` and `desktop.isolated_session_target`. The runtime verifies the process session, RDP protocol, separation from the active console session and exact foreground target before native input. A remote tool request cannot grant this permission. The child-session backend still requires real-session compatibility validation.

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

`desktop.own_cursor_fallback=never` is the default. Older auto settings also preserve physical input. Shared physical devices require an explicitly foreground local CLI session or a verified isolated session authorized in the local profile. Guide mode has no input injection. Restart existing clients after updating.

`bemtevi_act(..., background=true)` and `bemtevi_run_task(..., background_mode=true)` request background delivery. Protected servers deny physical input overrides. Apps that query physical key state may ignore Ctrl/Alt combinations. Use accessible field references for typing. Custom canvases and games can ignore synthetic messages.

Historical Windows 11 checks delivered text through WM_CHAR in approximately 158 ms and UIA Invoke in approximately 681 ms in a background Notepad example. UIA Invoke may activate the target. These are isolated observations.

### Platform limitations

Windows exposes a shared system cursor and one active input desktop per interactive window station. Raw Input lets applications distinguish different devices, but applications need to implement those separate input paths. UI Automation custom patterns similarly depend on a provider implementation. Therefore an independent transport can cover standard controls and applications that accept targeted input, with a separate browser page backend for web content. A custom surface that requires the physical input stream cannot be guaranteed on the shared Windows desktop. Microsoft Power Automate's picture-in-picture modes make the same distinction between UIA/selectors on a private virtual desktop and physical interaction in a child session. See the [Windows desktop rules](https://learn.microsoft.com/en-us/windows/win32/winstation/desktops), [Raw Input overview](https://learn.microsoft.com/en-us/windows/win32/inputdev/about-raw-input) and [Power Automate modes](https://learn.microsoft.com/en-us/power-automate/desktop-flows/run-desktop-flows-pip).

## Working simultaneously

Monitor isolation pins the initial agent monitor/window by default. Input on another monitor does not pause a scoped task. Same-process dialogs may be followed in unbound mode. `desktop.monitor_isolation_ttl_s` defaults to 120 idle seconds for interactive MCP sessions. Active Dive and Live tasks retain the pin. `safety.input_scope="monitor"` preserves independent monitor input, while global mode applies human interruption across the desktop. Esc twice, push-to-talk and physical confirmation keys remain global.

See [agent queues](agent-center.md), [desktop actions](desktop-actions.md) and [capture privacy](capture-privacy.md).

## Automatic application selection

An unbound Windows MCP session can discover windows with `bemtevi_observe(target="list")`, select a listed window with `bemtevi_observe(target="hwnd:…:pid:…")`, and keep that exact target until the next explicit selection. `bemtevi_observe(target="apps")` lists registered application names. `bemtevi_act(commands='open "Calculator"')` requests a registered app launch. `open "Blender"` or `open "browser"` prepares a dedicated managed surface; URLs can open a managed browser directly. After a launch, obtain a fresh observation before sending input.

Changing application clears prior control references, notebook state and window-queue reservations. Each selected surface independently resolves its transport. A local fixed window remains restricted to that target. Automatic selection never borrows the physical cursor. OS-level application launches may still activate their own windows, and inaccessible or blocked surfaces may refuse input. The taskbar is a separate Explorer-owned surface rather than a full desktop capture.
