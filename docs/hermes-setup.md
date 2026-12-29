# Hermes Agent and Hermes Desktop

Bemtevi installs a native Hermes plugin under `$HERMES_HOME/plugins/bemtevi/`. The plugin registers the bemtevi toolset and starts one stdio server on demand. Use the Hermes Desktop button to open the floating app. The direct MCP configuration is available as a legacy option.

## Install and update

```powershell
bemtevi setup hermes --write
hermes plugins show bemtevi
hermes plugins list
```

From a Windows installer use the Integrations step or the executable at `%LOCALAPPDATA%\Programs\bemtevi\app\bemtevi.exe`. Setup installs the skill, Python plugin, dashboard backend and desktop button, choosing the active profile. It backs up config and removes duplicate legacy plugin and MCP entries while preserving unrelated integrations. The setup checks plugin activation in a temporary profile first.

Fully quit Hermes Desktop and restart it, including its gateway. The RC12 installer primes MCP imports. The first connection allows up to 90 seconds for initialization. Subsequent tool timeouts are independent. A timed-out action triggers a stop request and must be checked in the application before retrying.

## Native toolset

The nine registered tools are bemtevi_observe, bemtevi_act, bemtevi_run_task, bemtevi_task_status, bemtevi_stop, bemtevi_set_mode, bemtevi_models, bemtevi_confirm and bemtevi_popup. Images use Hermes multimodal envelopes. If the host exposes tool_search, tool_describe and tool_call, find the tools and use one invocation per call.

Use **Set up agent window** from the Bemtevi bar to configure the exact window for fast captures and independent input. Hermes uses ordinary observe and act results.

Bemtevi shows the native BT · Hermes pointer during observations and actions even when the floating bar is closed. The local agent-window setup selects the available independent transport automatically. See [the workspace transport setup](background.md#bind-an-agent-window). The published installer continues to use native plugin registration while the [catalog SDK integration](https://github.com/NousResearch/hermes-agent/pull/177602) and [SDK multimodal support](https://github.com/NousResearch/hermes-agent/pull/177618) are under review.

The backend serves `POST /api/plugins/bemtevi/open`, using the active profile and session directory to open the bar. The sidebar chip or command palette opens Bemtevi in Hermes mode. The bar launches `hermes chat -Q --format stream-json -s bemtevi -t bemtevi` and resumes with --resume. The isolated toolset excludes conflicting computer-use tools. The stdio process environment removes conflicting Python variables.

```powershell
bemtevi popup --show --quiet --engine hermes --hermes-home "$env:HERMES_HOME" --cwd (Get-Location)
uv run --no-sync python evals/verify_hosts.py hermes
```

The verification command uses an installed Hermes CLI, a disposable profile, a local planner and fake desktop.

## Legacy MCP

To use direct mcp_servers registration instead, run `bemtevi setup hermes --write --mcp`. The legacy slash command /bemtevi-popup applies only to this setup. Avoid duplicate registration of Bemtevi tools.

Use Hermes native voice input when available, or the optional Bemtevi voice daemon. See [client setup](clients.md), [permissions](safety.md) and [agent center](agent-center.md).
