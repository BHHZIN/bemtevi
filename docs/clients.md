# Connect Bemtevi to an agent

<a id="english"></a>

Choose **ChatGPT · Codex MCP** or **Claude Code · MCP** to use an installed CLI from the bar. API keys for Dive are separate. For Hermes or OpenCode, configure the native integration once and restart the client after updating it.

For an external chat, run `bemtevi setup mcp` locally. Replace the placeholder executable in the TOML or JSON example with the absolute path to your installed `bemtevi.exe`. Under uv, use `.venv\Scripts\bemtevi.exe` from the checkout. Keep tool approvals enabled in the client. Start in `guide` and ask for an observation only. The selected window and its text can be sent to the client.

Run `bemtevi workspaces` to find a secondary-monitor window. Add `"--workspace", "hwnd:123", "--workspace-input", "messages"` using its actual ID. Change `guide` to `review` and restart the connection only when ready to execute. The bar's selection does not bind an external client. A missing confirmation channel can prevent a risky action. Check partial effects before proceeding.

## External MCP configuration

Use the absolute path to the installed executable or your uv environment. Use the TOML example for Codex and the JSON example for clients that accept mcpServers.

```toml
[mcp_servers.bemtevi_desktop]
command = "C:/PATH/bemtevi.exe"
args = ["mcp", "--headless", "--background", "--private", "--client-mode", "guide"]
```

```json
{
  "mcpServers": {
    "bemtevi_desktop": {
      "command": "C:/PATH/bemtevi.exe",
      "args": ["mcp", "--headless", "--background", "--private", "--client-mode", "guide"]
    }
  }
}
```
