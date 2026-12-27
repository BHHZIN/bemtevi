# First run and task recovery

<a id="english"></a>

Choose **ChatGPT · Codex MCP** or **Claude Code · MCP** and select **Check login** to use a signed-in CLI.
Use `codex login` or `claude auth login` if needed. Alternatively, choose **OpenAI API** or
**Claude API · Anthropic**. On Windows, enter your key in the masked field and select **Test key**.
The test lists models without sharing the screen. You can also set `OPENAI_API_KEY` or
`ANTHROPIC_API_KEY` in the environment. Review the safety mode and screen consent before saving.
For a different MCP client, use **Integrations → Copy MCP JSON for another client**.

Open `bemtevi onboard` and select **Try without a key** for an offline guide demo on a simulated desktop. **Find Ollama models** lists installed models. Choose one with vision support and review safety and consent. For Hermes, select the native plugin. It starts `bemtevi mcp` over stdio. Keep direct MCP registration separate. Existing direct setups require explicit selection to migrate. Restart Hermes and use the Desktop button.

Open `bemtevi console`, filter interrupted tasks with **Only resumable tasks**, then select **Prepare to resume…**. Review the original goal and remove sensitive details. **Review in bemtevi** opens an editable local draft. Check the provider, mode and monitor. Sending it manually starts a new conversation and requests a fresh screen observation. **Copy draft** explicitly copies the text to the system clipboard.
