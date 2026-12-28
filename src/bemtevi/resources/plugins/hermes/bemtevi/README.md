# Bemtevi for Hermes Agent and Hermes Desktop

Bemtevi lets Hermes observe and control a local Windows desktop or selected application window. It provides a visible agent pointer, per-window coordination, an optional floating bar and a guide mode for pointing without injecting input.

## Installation

The plugin requires Hermes Agent 1.1.0 or later and a separate installation of the [Bemtevi desktop application](https://github.com/BHHZIN/bemtevi/releases). Install Bemtevi 0.24.0 RC13 from its Windows installer or follow the [source setup instructions](https://github.com/BHHZIN/bemtevi#try-it-without-an-api-key). For a catalog installation, make the `bemtevi` command available to Hermes through PATH or the `BEMTEVI_BIN` environment variable. The Windows installer leaves PATH unchanged. Its default executable is `%LOCALAPPDATA%\Programs\bemtevi\app\bemtevi.exe`.

For standalone installations, `bemtevi setup hermes --write` installs and enables the native plugin. For a catalog-managed installation, use Hermes's Plugins settings to install and update the integration. Choose one installation route for a profile. Restart Hermes, including its Desktop gateway, after installation.

The plugin registers nine tools in the `bemtevi` toolset through the public Python SDK and starts one persistent `bemtevi mcp` stdio process per plugin activation on demand. The SDK cleanup callback closes the child. The Desktop button launches the floating bar with the active Hermes profile and working directory. Use `hermes plugins show bemtevi` to inspect registration. See the [Hermes integration guide](https://github.com/BHHZIN/bemtevi/blob/main/docs/hermes-setup.md).

Native screenshots require Python SDK 0.1.1-beta multimodal tool-result support ([Hermes PR #177618](https://github.com/NousResearch/hermes-agent/pull/177618)). SDK 0.1.0-beta returns the full text and accessibility observation. The RC13 installer includes the earlier native integration for Hermes versions using the legacy registration API.

## Permissions and data

- Desktop observations may contain screenshots, window titles and accessibility text. Hermes and its selected model provider can receive these results. The user should select and authorize the intended window before acting.
- The plugin launches the local Bemtevi subprocess with the current user's permissions. Actions may include clicks, keyboard input, opening applications and editing data through the desktop. The floating bar can also launch a local Hermes chat process.
- Bemtevi applies its local safety policy, window checks and physical confirmation for recognized sensitive actions. Review is the default mode. Guide mode points without input, and auto mode reduces some confirmation prompts. Explicit calls to enable review or auto mode, and actions that request auto mode, pass through Hermes's approval gate. Human cancellation can leave partial edits.
- Optional Dive tasks use Bemtevi's separately configured model provider and require its recorded consent. The provider may receive the task text and observations. Bemtevi maintains local settings, provider credentials and task or action history as described in its [privacy documentation](https://github.com/BHHZIN/bemtevi/blob/main/docs/safety.md).
- The plugin itself communicates with the local subprocess over stdio. It reads an optional local launcher configuration and inherits the environment needed to locate the separately installed application. It has no plugin-level telemetry or Python package dependencies.

Use disposable files when testing. Windows is the validated desktop platform. The MCP integration has also been checked with an installed Hermes CLI and a simulated desktop using a local planner.
