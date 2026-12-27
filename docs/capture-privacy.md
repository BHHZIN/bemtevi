# Windows capture privacy

Bemtevi checks the executable owning a window before observing it. Known password managers, including 1Password, Bitwarden, Dashlane, KeePass, KeePassXC, LastPass, NordPass and Proton Pass, and windows with unknown owners are excluded from target lists and summaries. Observation is denied even for an accessibility-only request. A pinned public window remains available while the operator opens a vault on another monitor.

For window captures, Bemtevi checks the owner before and after PrintWindow. Screen captures enumerate visible windows, including untitled dialogs, before and after capture. Protected rectangles are masked in memory before resizing or encoding. This may cover portions of overlapping apps. Enumeration failures or changed rectangles discard the frame. Bound Live captures use the selected window and its validated identity.

## Limits

Protection depends on executable names. Browser extensions, renamed executables, taskbar thumbnails and content mirrored by another application can escape detection. Enumeration and capture are not atomic. Prefer a bound window and close vaults before sharing a monitor. Direct Rust calls and performance diagnostics bypass this Python layer.

`tests/test_capture_privacy.py` uses synthetic data.
