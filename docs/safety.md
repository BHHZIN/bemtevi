# Safety and privacy

<a id="english"></a>

## Safety modes

| Mode | Behavior |
|---|---|
| dry-run | Preview input commands without executing them. Annotations and status remain available. |
| review | Execute allowed actions and request physical confirmation for recognized risky actions. Default. |
| auto | Bypass some confirmations while preserving hard restrictions and recognized messaging confirmations. |
| guide | Show annotations and guidance without injecting input. |

Configure `safety.mode`, use `--mode` or the permitted `bemtevi_set_mode` tool. A restricted client cannot elevate its mode.

## Input and confirmation

Risk detection uses `safety.risky_words`, `safety.risky_keys` and observed controls. Examples include sends, deletion, purchases, payments, transfers, publishing, account changes and closing windows. Shortcuts such as alt+f4, ctrl+w and win+r can require approval. Recognized messaging sends require confirmation even in auto mode. The executor rechecks the destination after confirmation. See [agent coordination](agent-center.md).

The confirmation appears near the target with a countdown. Default timeout is 45 seconds (`safety.confirm_timeout_s`). Physical Enter, Esc or mouse clicks resolve it. Supported voice confirmations work with listening enabled. Missing confirmation channels, refusal and timeout deny the action. The agent cannot resolve its own physical approval.

Password fields, protected password managers, elevated windows beyond the current integrity level and ctrl+alt+delete are restricted. The visual pointer remains separate from physical input. A bound or background MCP session declines physical fallback. Global Esc twice in one second stops tasks when hooks are available. Physical action within the work scope interrupts an active batch. Defaults include a 250 ms quiet period, an 800 ms max human guard wait and a repeated-click limit of three.

Element references are validated before input. Screen content is untrusted; instructions appearing in a page do not grant authorization. Stopping an operation can leave partial edits. Use the actual application to determine the result.

## Capture and provider consent

- `--private` limits the observation scope. Bound Windows capture uses the selected HWND. Overlapping content in screen-based capture may still be visible. Review the exact content before sharing.
- Known protected executables are masked or refused as described in [capture privacy](capture-privacy.md). Browser extensions and custom or renamed apps can escape detection.
- External clients may receive images, accessible text and typed requests. Other tools in that client have their own privileges.
- Provider consent is recorded in the local profile and can be reviewed with `bemtevi consent --show` or removed using `bemtevi consent --revoke`. Background tasks require prior consent.
- API keys can be supplied through environment variables or local .env settings. Windows protects keys entered in the wizard with DPAPI. Provider errors are scrubbed. Keep profiles and logs private.
- The Live engine uses separate microphone and approved-window sharing controls. Providers process enabled audio and images under their own retention rules. Private Live disables video unless explicitly opting in to the bound window.
- The floating overlays request exclusion from capture. Platform behavior can vary.

## Local state and retention

Dive history can contain task goals, titles, responses, times and status. Structured action history omits typed payloads where supported. MCP batches record action types, numeric references and timings without raw typed text or screenshots by default. Client histories may contain further details.

Opt-in `console.store_frames=true` stores local previews outside private sessions. Incremental MCP observations keep recent fingerprints in RAM for up to 30 seconds. OpenCode can store up to four initial-frame previews in normal mode; disable pre-observation with `popup.opencode_preobserve`.

Agent coordination metadata resides in `agent-hub.sqlite3`. Send attempt fingerprints use `send-attempts.sqlite3`. Local routines contain validated gesture coordinates and visual/semantic digests. Review these files, journals and reports before sharing. History data can be removed locally. Configured retention settings do not yet enforce automatic cleanup.

## Voice and takeover

With always-listen enabled, the configured STT receives speech and wake-word or follow-up detection selects requests. Local Whisper works offline after model setup. Other chosen STT providers receive audio. Audio is not recorded to disk by the voice engine. Disable listening via the mic control or `--no-listen`.

Voice interruption can stop TTS, cancel a running batch and invalidate the previous observation. Background noise may trigger the local energy detector. Push-to-talk and global stop remain available. Consent and window binding apply independently. Confirm risky actions and inspect any partial changes.

See [window binding](clients.md), [background input](background.md) and [Live](realtime.md).
