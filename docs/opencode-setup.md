# OpenCode

Bemtevi supports native OpenCode CLI and Desktop integration. The plugin registers nine desktop tools through a single stdio child. The desktop integration provides a composer button and a command palette entry.

## Install

```powershell
bemtevi setup opencode --write
bemtevi setup opencode --write --project
```

Choose global or project setup. The global default is ~/.config/opencode/plugins/bemtevi and skills/bemtevi. A project setup uses .opencode. The native setup removes duplicate legacy MCP and slash-command entries, with backups of the affected configuration. The server plugin uses @opencode-ai/plugin and zod. If these are unavailable in the configuration directory, install them there using npm. The Desktop GUI plugin uses the host-provided SDK.

Restart OpenCode Desktop or reload the plugins. The Bemtevi pill appears above the composer. The palette command bemtevi.open launches the floating bar with the session's project path. A running bar receives a context handoff. The internal session uses `popup.opencode_mode_bemtevi=true` by default and prepares a dedicated config with the native plugin and skill. It reads existing OpenCode authentication and excludes unrelated tools. The command uses `opencode run --format json --dir PROJECT` and continues the session where possible. If isolated config preparation is unavailable, the app reports it and may use pure mode.

```powershell
bemtevi popup --show --quiet --engine opencode --cwd C:\path\to\project
uv run --no-sync python evals/verify_hosts.py opencode
```

Compact mode displays the response and annotations in the bar. Set `popup.harness_compact=false` to expand the conversation automatically.

## Voice

```powershell
bemtevi voice --target opencode
bemtevi voice --target opencode --dir C:\projects\my-app --model opencode-go:deepseek-v4.1-flash
```

Hold Ctrl+Alt+Space, speak and release. The configured STT transcribes the audio. OpenCode continues the session or starts a new one. Configure voice.language, voice.hotkey, roles.stt and voice.target. The daemon also supports Dive, Hermes and clipboard targets.

## Direct MCP option

```powershell
bemtevi setup opencode --write --mcp
```

Legacy setup registers the server in OpenCode configuration and installs /bemtevi, /bemtevi-guia and /bemtevi-app. These names remain for compatibility. The card tool `bemtevi_app` supports clients with MCP Apps enabled. See [MCP client setup](clients.md).
