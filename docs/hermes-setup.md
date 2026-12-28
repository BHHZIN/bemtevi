# Hermes Agent and Hermes Desktop

Bemtevi installs a native Hermes plugin under `$HERMES_HOME/plugins/bemtevi/`. The plugin registers the bemtevi toolset and starts one stdio server on demand. Use the Hermes Desktop button to open the floating app. The direct MCP configuration is available as a legacy option.

The catalog SDK integration requires Hermes Agent 1.1.0 or later. It delivers native screenshots with Python SDK 0.1.1-beta multimodal tool-result support ([Hermes PR #177618](https://github.com/NousResearch/hermes-agent/pull/177618)). SDK 0.1.0-beta returns text and accessibility data. The [published RC14 Windows installer](https://github.com/BHHZIN/bemtevi/releases/tag/v0.24.0rc14) contains the compatible Bemtevi runtime and retains the legacy native registration entry point.

## Install and update

```powershell
bemtevi setup hermes --write
hermes plugins show bemtevi
hermes plugins list
```

From a Windows installer use the Integrations step or the executable at `%LOCALAPPDATA%\Programs\bemtevi\app\bemtevi.exe`. Setup installs the skill, Python plugin, dashboard backend and desktop button, choosing the active profile. It backs up config and removes duplicate legacy plugin and MCP entries while preserving unrelated integrations. The setup checks plugin activation in a temporary profile first.

When using the catalog SDK plugin with the public installer, install the runtime first and select the catalog plugin in Hermes. Use the installed executable through `PATH` or `BEMTEVI_BIN`. The public installer's integration setup installs its bundled legacy plugin, so run it before installing the catalog SDK plugin if you use that setup workflow.

Fully quit Hermes Desktop and restart it, including its gateway. The RC12 installer primes MCP imports. The first connection allows up to 90 seconds for initialization. Subsequent tool timeouts are independent. A timed-out action triggers a stop request and must be checked in the application before retrying.

## Native toolset

The nine registered tools are bemtevi_observe, bemtevi_act, bemtevi_run_task, bemtevi_task_status, bemtevi_stop, bemtevi_set_mode, bemtevi_models, bemtevi_confirm and bemtevi_popup. Images use Hermes multimodal envelopes. If the host exposes tool_search, tool_describe and tool_call, find the tools and use one invocation per call.

Bemtevi 0.24.0rc14 shows the native BT · Hermes pointer during observations and actions even when the floating bar is closed. Use the local profile to opt a disposable Microsoft Paint window into secondary-touch drawing. This feature requires the rc14 or later Bemtevi runtime. See [the workspace transport setup](background.md#bind-a-secondary-monitor-window).

The backend serves `POST /api/plugins/bemtevi/open`, using the active profile and session directory to open the bar. The sidebar chip or command palette opens Bemtevi in Hermes mode. The bar launches `hermes chat -Q --format stream-json -s bemtevi -t bemtevi` and resumes with --resume. The isolated toolset excludes conflicting computer-use tools. The stdio process environment removes conflicting Python variables.

```powershell
bemtevi popup --show --quiet --engine hermes --hermes-home "$env:HERMES_HOME" --cwd (Get-Location)
uv run --no-sync python evals/verify_hosts.py hermes
```

The verification command uses an installed Hermes CLI, a disposable profile, a local planner and fake desktop.

## Legacy MCP

To use direct mcp_servers registration instead, run `bemtevi setup hermes --write --mcp`. The legacy slash command /bemtevi-popup applies only to this setup. Avoid duplicate registration of Bemtevi tools.

Use Hermes native voice input when available, or the optional Bemtevi voice daemon. See [client setup](clients.md), [permissions](safety.md) and [agent center](agent-center.md).
