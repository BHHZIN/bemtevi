# Parallel pointers on Windows

<a id="english"></a>

On Windows, select two to four non-overlapping windows with independent HWNDs, including documents in the same application and process with `bemtevi workspaces`. Keep each window fully on a secondary monitor and work on the primary monitor. Pass each HWND separately in the order of the UTF-8 JSON batches shown above. Coordinates are native pixels relative to each window. Each numbered pointer supports `move`, single `click` and `drag`. Input uses Windows messages only. The command does not inject mouse, keyboard or touch input, access the clipboard, activate windows or restore focus. Applications can ignore them, so verify results in the app. Counts indicate completed commands.

Use separate windows for independent documents. Tabs in one window and owned dialogs are unsupported. Within a process, titles must differ beyond case and surrounding spaces or asterisks. A second `parallel` run in the same Windows session cannot use a reserved PID. A shared UI thread can process messages sequentially.

The command checks HWND, PID, executable, class, title and bounds throughout execution. Even an edit that changes the title interrupts all batches. Before each action, exposed UI Automation document controls must have stable IDs unique within the process. Without these controls, identification relies on window metadata. Different views of one file can look distinct. The command cannot verify file paths or isolate shared application state.

Rounds run concurrently after policy checks. Guide and dry-run modes block execution. Use a single session for actions requiring confirmation. Press Esc twice within one second or call `stop.set()` from another thread to cancel pending actions. Human intervention on the agent monitors, a moved window or a failure stops all batches. Already sent messages cannot be undone.

## Examples

Save the JSON batches in UTF-8 as batches.json. Replace the window IDs and coordinates with your test window values.

```json
[
  ["move 80 100", "click 80 100"],
  ["move 60 120", "drag 60 120 160 150"]
]
```

```powershell
bemtevi parallel --hwnd 123 --hwnd 456 --file batches.json
```

```python
from threading import Event
from bemtevi.parallel import run_parallel

stop = Event()
counts = run_parallel(
    [123, 456],
    [["move 80 100", "click 80 100"], ["move 60 120", "drag 60 120 160 150"]],
    stop=stop,
)
```
