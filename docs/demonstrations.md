# Learn by demonstration

<a id="english"></a>

On Windows, run `bemtevi routines` and explicitly pick one visible window.
Replay hides the pointer overlay during visual checks. Follow progress in the agent center.
Start recording with the visible recording indicator, give the target
window foreground focus, and demonstrate simple clicks, straight left
drags and wheel events on accessible controls. Pause, resume, stop and
inspect the versioned JSON routine or cancel to discard it. Recording
expires after 120 seconds by default (up to 300 seconds and 128 gestures).

Use `bemtevi routines preview PATH.json` and
`bemtevi routines play PATH.json --hwnd N`. Choose the destination explicitly,
review the preview and enter `REPRODUZIR` in the interactive terminal.
Replay requires review mode, the same application identity, window size and
DPI, matching visual/semantic control evidence and an unobstructed
secondary-monitor window. AgentHub coordinates access, and Executor
applies the safety policy. Intervention, a changed target, unverified
delivery or a risky action stops the remaining gestures. The physical
pointer and foreground remain under operator control.

The recorder observes mouse gestures only. The routine stores local
coordinates, validated action types and non-readable visual/semantic
hashes. It stores no keystrokes, audio, field values, labels, titles,
clipboard content or image files. A missing indicator invalidates the
recording. Exact visual evidence means appearance changes and
unsupported accessibility providers can prevent replay. Editing fields,
curved drags and modified gestures are unsupported. Prior delivered
actions cannot automatically be undone. Tests use synthetic local
fixtures.
