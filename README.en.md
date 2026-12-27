# Bemtevi

**Control a Windows application from Codex, Hermes or another MCP client.** Bemtevi shows the agent the selected window, displays its pointer and lets you stop one task while the others continue.

[Português](README.md) · [Windows setup](docs/windows-release.md#windows-quick-start) · [MCP clients](docs/clients.md#english) · [Privacy](docs/safety.md#english) · [Changes](CHANGELOG.md)

<p align="center">
  <img src="docs/media/popup-active.png" width="36%" alt="Bemtevi checking a sample spreadsheet">
  <img src="docs/media/agents.png" width="58%" alt="Codex and Hermes sharing a window queue">
</p>

*RC12 interface with sample data. Supported MCP sessions can display the agent pointer even when the bar is closed.*

## Try it without an API key

**0.24.0rc12** is a Windows x64 preview. Check the version on the [Releases page](https://github.com/BHHZIN/bemtevi/releases). If RC12 is not listed yet, use the source from this revision. Older builds may have different features.

**With an installer**, check the SHA-256 digest, run the installer and choose **Configurar o bemtevi → Testar sem chave**. The installer is unsigned. The demo uses a simulated desktop.

**From source**, open PowerShell at the repository root. Use [uv](https://docs.astral.sh/uv/) and Python 3.11 through 3.13.

```powershell
uv sync --locked --extra live
uv run --no-sync bemtevi --version
uv run --no-sync bemtevi demo
uv run --no-sync bemtevi onboard
```

Look for `status=done`. The setup wizard lets you pick a client, review permissions and configure integrations. For local Whisper transcription use `--extra voice` in place of `--extra live`.

## Connect a client

| Client | First step |
|---|---|
| **Codex** | Select **ChatGPT · Codex MCP** in the app and verify your CLI login. For an external chat, see [MCP setup](docs/clients.md#english). |
| **Hermes Agent or Desktop** | Enable the [native plugin](docs/hermes-setup.md) under Integrations and restart Hermes. The plugin starts its own stdio server. |
| **OpenCode** | Install the [OpenCode plugin](docs/opencode-setup.md) under Integrations. |
| **Claude Code or another MCP client** | Connect the [local server](docs/clients.md#english) and review tool approval settings. |
| **Direct API or local model** | Choose Dive and configure the [provider and consent](docs/models.md). |

## Try a disposable spreadsheet

1. Place a sample spreadsheet on a secondary monitor. Press `Alt+2` in the bar and select the window. External clients need their [own binding](docs/clients.md#english).
2. Choose **Guide** and ask *“Show me the sales total without editing the sheet.”* Check the highlighted target.
3. Choose **Execute** and ask *“Enter 42 in empty cell B2 and verify it. Leave the file unsaved.”* Check the result in the app.
4. Open **⋯ → Agent center** to check the queue or stop a batch. Clients can work concurrently on different windows. After one client acts, the next client on that window needs a fresh observation.

Protected input uses window messages and accessibility. Some apps reject background dragging or open dialogs that may take focus. Check for partial effects before retrying. [Window and pointer limits](docs/background.md).

## Explore RC12

| Feature | What you can do |
|---|---|
| [Agent center](docs/agent-center.md#english) | Track progress, stop individual batches and guard against duplicate sends in recognized apps. |
| [Demonstrations](docs/demonstrations.md#english) | Record clicks, scrolling and straight drags. Review the routine before replaying it on a compatible window. |
| [Live](docs/realtime.md#english) | Share an approved window and interrupt actions by voice. The microphone and window stream have separate controls. |
| [Trace](docs/trace.md#english) | Convert a PNG to curves, polygons or a pixel copy. Local tracing is separate from drawing in Paint. |
| [Desktop actions](docs/desktop-actions.md) | Fill a Calc grid, enter static HTML and detect changes to the target. |

## Privacy and validation

Your client or provider may receive window images and interface text. Use test files and review recipients. **Guide** points without injecting input. **Stop** cancels pending actions. Check for changes already made. [Privacy and limitations](docs/safety.md#english).

There is no official head-to-head result for this release against Skydive and Freefall. The [historical tests](docs/benchmarks.md) use different methods. See the [evaluation tools](evals/README.md) and [proposed comparison protocol](docs/comparison-protocol.md#english).

[Documentation](docs/README.md) · [Contributing](CONTRIBUTING.md) · [Issues](https://github.com/BHHZIN/bemtevi/issues) · [MIT license](LICENSE)

Independent project with no affiliation to the providers or projects mentioned here.
