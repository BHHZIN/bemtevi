# Models and providers

## Codex, Claude Code and direct APIs

Open Settings → Model. The Codex and Claude Code MCP options use the installed CLI's login. Direct API options use independent keys and billing. Select a vision model for desktop planning.

Open the model dropdown to see the options reported by the selected CLI. **Refresh models** asks that client or the selected provider for its current list. You can also type a model ID. A catalog request sends no screenshots or prompts. Direct providers can list text-only models, and account permissions can vary. The dropdown preserves a typed or saved ID when a refresh finishes. OpenRouter variants such as `vendor/model:free` and local model tags retain their suffixes.

![Model selection](media/providers.png)

| Option | Setup | Example |
|---|---|---|
| ChatGPT · Codex MCP | Install Codex, run `codex login`, then Check login | `codex:gpt-6.1-terra` |
| Claude Code · MCP | Install Claude Code, run `claude auth login`, then Check login | `claude-code:sonnet` |
| OpenAI API | Masked key field or OPENAI_API_KEY | `openai:gpt-6.1-terra` |
| Claude API · Anthropic | Masked key field or ANTHROPIC_API_KEY | `anthropic:claude-sonnet-5-6` |

Model names depend on your account. The installer does not include external CLIs. The MCP engines use a temporary turn directory and a restricted desktop server. The operator controls the safety mode. A new conversation clears the engine's retained context. Direct API key tests list models without sending screen content. Keys entered in the Windows wizard use DPAPI. Environment variables or a local .env file are alternatives.

```powershell
codex login status
bemtevi choose planner --set codex:gpt-6.1-terra
bemtevi popup --engine codex --expanded
bemtevi popup --engine claude-code --expanded
bemtevi models --provider openai --refresh
bemtevi models --provider anthropic --refresh
bemtevi models --provider codex
bemtevi models --provider claude-code
bemtevi setup mcp
bemtevi run --model codex:gpt-6.1-terra --mode guide "Explain the screen"
```

Review consent before sending observations. `bemtevi consent --spec codex:gpt-6.1-terra --yes` authorizes that provider locally. `bemtevi consent --revoke` clears consent. Selecting the MCP engine preserves the separately configured API planner.

The OpenAI adapter uses the Responses API with image input and store=false. Set `providers.openai.api_mode = "chat-completions"` for a supported legacy endpoint. Anthropic uses Messages and streaming events. Check each provider's documentation and account availability.

## Dive roles

```toml
[roles]
planner = "opencode-go:deepseek-v4.1-flash"
decider = "local"
stt     = "local:faster-whisper:small"
```

Planner requires vision. Override per task with --model or provider=. A local decider uses heuristics. `chat:provider:model` uses a text model with JSON (structured: is an alias). The STT role can use local faster-whisper (tiny/base/small/medium), Groq, OpenAI transcription or off.

| Provider spec | Default URL | Environment key |
|---|---|---|
| opencode-go:MODEL | https://opencode.ai/inference/go/openai/v1 | OPENCODE_API_KEY |
| ollama:MODEL | http://127.0.0.1:11434/v1 | OLLAMA_API_KEY (optional) |
| lmstudio:MODEL | http://127.0.0.1:1234/v1 | optional |
| vllm:MODEL | http://127.0.0.1:8000/v1 | optional |
| openai-compatible:MODEL | providers.openai_compatible.base_url | OPENAI_COMPATIBLE_API_KEY (optional) |
| openai:MODEL | https://api.openai.com/v1 | OPENAI_API_KEY |
| anthropic:MODEL or claude:MODEL | https://api.anthropic.com/v1 | ANTHROPIC_API_KEY |
| openrouter:MODEL | https://openrouter.ai/api/v1 | OPENROUTER_API_KEY |
| deepseek:MODEL | https://api.deepseek.com/v1 | DEEPSEEK_API_KEY |
| fake:demo | offline | none |

OpenCode Go uses the provider's public model catalog, cached locally for six hours. Use `bemtevi models --refresh` for a fresh catalog and `--vision-only` to filter. The adapter sends its own versioned user-agent and a process-session routing identifier. Model prices, regional availability and limits change. Check the provider and consent settings. If `planner.reasoning_effort` is empty, the adapter uses low effort for Go models whose catalog supports it. Set it explicitly if needed.

## Local models

```powershell
ollama pull qwen4
bemtevi choose planner
bemtevi doctor --ping --spec ollama:qwen4
bemtevi run --model ollama:qwen4 "Summarize the screen"
```

Choose a tag compatible with your VRAM and with vision support. Local inference can run offline. Review capture scope with --private. Ollama model discovery checks capability data from /api/show. Bemtevi does not send reasoning effort to local providers.

## Diagnostics

```powershell
bemtevi doctor
bemtevi doctor --ping
bemtevi doctor --ping --spec opencode-go:qwen3.8-flash
bemtevi models --provider opencode-go --vision-only --refresh
```

See [client setup](clients.md).
