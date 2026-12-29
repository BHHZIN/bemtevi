# Agent center

<a id="english"></a>

On Windows open **⋯ → Agent center**, or run `bemtevi agents`. Press `Ctrl+1` for agents and `Ctrl+2` for [demonstrations](demonstrations.md#english). Use `bemtevi agents list` to find the full session ID and `bemtevi agents cancel ID` to stop its batch. A client appears after its first observation or delegated task. Its label grants no permissions.

Use one profile and the same Bemtevi version in both clients. Bind each client to a different visible secondary-monitor window for concurrent work. MCP clients, delegated Dive tasks and routine playback share a first-in, first-out queue per HWND and PID. On Windows, release notifications wake queued agents immediately; independent windows can capture concurrently within the bounded worker limit. After another agent acts, inspect the new state before planning. Two windows on the same file can still conflict. Stopping an agent cannot undo delivered actions or stop an external model from responding. Expired sessions disappear after 15 seconds.

Recognized messaging applications require confirmation for detected sends even in `auto`. The executor rechecks the target. One send reservation per profile can be pending for up to 15 minutes. The retry guard lasts three minutes after an attempt. If the app exposes the recipient, the guard can match another window for that conversation. Identical display names may cause false positives. Unlabelled controls, changed titles and custom shortcuts can evade detection. Check the conversation after an uncertain result. The local coordination and send databases store metadata and keyed digests without message text.

![Agent center with sample clients](media/agents.png)

The local profile uses agent-hub.sqlite3 for session metadata and send-attempts.sqlite3 for keyed digests. The base timeout for inactive sessions is 15 seconds. Use the same BEMTEVI_HOME across clients. The center can also run with the bar closed.
