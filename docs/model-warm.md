# Preparing and reusing Codex connections

<a id="english"></a>

Setup checks the entire MCP inventory and requires a single active server. At checkout the app-server receives the account and named connection queries together. The connection query identifies the prepared thread and the Bemtevi server. Both replies must pass validation before any prompt or image is sent. Changes to the profile or account invalidate the prepared session.

For a bound window with prior client consent, the panel can prepare an empty MCP thread.
The first frame is captured after submission and only when private mode is off. Fast mode
uses low reasoning effort. A prepared thread is reported as `prepared`.
The popup enables this option for Codex by default. Other entry points can set
`BEMTEVI_CODEX_WARM=1` to reuse a local Codex app-server for up to 120 idle seconds
within one Python process. Set it to `0` to disable reuse. Each request starts a fresh
ephemeral thread and MCP server. Caller-provided context and desktop consent still apply.
For prepared threads, Bemtevi sends account and MCP catalog reads back-to-back with a
shared ten-second deadline. Both checks and the authentication file recheck must pass
before initial MCP capture or turn submission. The server may serialize these reads.
An incompatible setup can fall back to `codex exec` only before prompt submission.
If a turn fails after submission, inspect the application before retrying.
`run.codex_transport` reports `cold` for exec, `started` for a new app-server or `reused`
for an existing process. Remote cache reuse and latency gains are unverified.

With `gpt-6.1-terra` and `effort="low"`, warm threads request desktop-specific base
instructions, eager MCP startup, low verbosity and no reasoning summary. They disable
automatic skill instructions, bundled skills and local `view_image` for the thread,
keeping inline images unchanged. Special service tiers trigger
cold fallback. A matching in-flight preparation can be joined for up to one second.
For authorized benchmarks, supply original PNG or JPEG bytes via `initial_images`
instead of `initial_observe=True`. Cold exec sends only text, so instruct the model
to observe if no frame is attached. After `wait()`, `run.codex_timings` reports
elapsed seconds from `start()` to account and catalog replies during prepared thread
revalidation (`account_s`, `catalog_s`), completed validation (`ready_s`), local turn write start and
end (`sending_s`, `submitted_s`), local turn acknowledgement (`accepted_s`), first model
tool start (`first_tool_s`) and first action tool start (`first_act_s`), when available.
Measure actual MCP receipt and application effects separately. `run.codex_first_usage`
holds only numeric input, cached input, output and reasoning counts from the first
valid usage update for this turn. It stays empty if no such update arrives.

## Python example

Use an authorized bound window and a model supported by the installed Codex client.

```python
from bemtevi.codex_warm import prewarm
from bemtevi.engines import EngineRun
from bemtevi.mcp_clients import CodexStreamParser, codex_command

# After consent, outside the UI thread.
env = {"BEMTEVI_CODEX_WARM": "1"}
cmd = codex_command(exe, "gpt-6.1-terra", server, effort="low")
prepared = prewarm(cmd, env_extra=env)

# Only after the user submits, with a bound window and private mode disabled.
run = EngineRun(
    cmd,
    CodexStreamParser(),
    prompt_stdin=prompt,
    initial_observe=True,
    env_extra=env,
    on_event=on_event,
)
run.start()
run.wait()
```
