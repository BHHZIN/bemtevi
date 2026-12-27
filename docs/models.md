# Modelos e provedores

## OpenAI e Claude sem depender do DeepSeek

Abra **Configurações → Modelo**. As duas primeiras opções usam o login de um aplicativo instalado.
As duas seguintes conectam o Dive ao provedor escolhido por API. Qualquer uma delas pode receber
imagens da tela e textos da janela quando você autoriza o uso.

![Seleção de modelo com a conexão ChatGPT via Codex em destaque](media/providers.png)

| Opção | Como conectar | Exemplo |
| --- | --- | --- |
| ChatGPT · Codex MCP | Instale a CLI do Codex e rode `codex login`. Clique em **Verificar login**. | `codex:gpt-6.1-terra` |
| Claude Code · MCP | Instale o Claude Code, rode `claude auth login` e clique em **Verificar login**. | `claude-code:sonnet` |
| OpenAI API | Cole a chave no campo mascarado ou use `OPENAI_API_KEY`. | `openai:gpt-6.1-terra` |
| Claude API · Anthropic | Cole a chave no campo mascarado ou use `ANTHROPIC_API_KEY`. | `anthropic:claude-sonnet-5-6` |

Nos clientes MCP, a CLI escolhe a conta conforme seu login. O bemtevi inicia uma sessão por turno
em uma pasta temporária, envia o pedido pela entrada padrão e não grava a configuração global dos
clientes. A barra pode manter a última resposta do mesmo motor durante a conversa. Nova conversa
limpa esse contexto. Os dois clientes recebem apenas `bemtevi_observe` e `bemtevi_act` pelo servidor
restrito. O modelo não pode trocar o modo de revisão para automático por meio de uma chamada.
Confira as permissões e a cota da sua conta. O instalador não inclui as CLIs.

Nas APIs diretas, **Testar chave** faz uma consulta de catálogo sem enviar o desktop nem criar uma
resposta de modelo. O catálogo pode não listar todos os aliases. A cobrança das APIs é independente
dos logins. No Windows, a chave informada no app é protegida pela DPAPI do usuário. Se a proteção
falhar, a gravação é interrompida. Em outros sistemas, use as variáveis de ambiente. Nunca cole uma
chave no chat, no nome do modelo ou em um comando compartilhado.

### Usar no terminal

```powershell
codex login status
bemtevi choose planner --set codex:gpt-6.1-terra
bemtevi popup --engine codex --expanded
bemtevi popup --engine claude-code --expanded
bemtevi models --provider openai --refresh
bemtevi models --provider anthropic --refresh
bemtevi setup mcp
```

Para iniciar uma tarefa por CLI, use `bemtevi run --model codex:gpt-6.1-terra --mode guide "Explique a tela"`.
Revise o consentimento em **Segurança**. Para autorizar explicitamente a CLI do Codex,
use `bemtevi consent --spec codex:gpt-6.1-terra --yes`. O comando `bemtevi consent --revoke`
remove os consentimentos locais. Você também pode indicar outro modelo com `--model`.
Uma seleção por MCP preserva o planejador API do Dive para quando você voltar a esse motor.

Para outros clientes, clique em **Integrações → Copiar JSON MCP** ou execute `bemtevi setup mcp`.
O JSON descreve o servidor local por stdio. A conta e o modelo ficam a cargo do cliente.
Para expor somente as duas ferramentas de desktop, adicione `--client-mode` e `guide` ou `review`
aos argumentos do servidor. No Hermes continue usando o [plugin nativo](hermes-setup.md).

O adaptador da OpenAI usa [Responses com entrada visual](https://developers.openai.com/api/docs/guides/images-vision/)
e desativa o armazenamento de respostas com `store=false`. Para uma integração antiga, mantenha
`providers.openai.api_mode = "chat-completions"`. O adaptador da Anthropic usa
[Messages](https://platform.claude.com/docs/en/api/messages/create) e
[eventos de texto em streaming](https://platform.claude.com/docs/en/build-with-claude/streaming).
Os identificadores e os modelos disponíveis dependem de cada conta.

## Papéis do Dive

O bemtevi tem três papéis independentes, configurados em `%APPDATA%\bemtevi\config.toml`:

```toml
[roles]
planner = "opencode-go:deepseek-v4.1-flash"
decider = "local"
stt     = "local:faster-whisper:small"
```

| Papel | Quem usa | Precisa de | Observações |
|---|---|---|---|
| `planner` | Dive loop (`bemtevi run`, `bemtevi_run_task`, `bemtevi voice --target dive`) | **visão** (imagem) | Pode ser trocado por tarefa: `--model` / `provider=`. No modo agente (Hermes/OpenCode chamando `bemtevi_observe/act`), o planejador é o modelo do próprio agente |
| `decider` | verificações curtas ("a tarefa terminou?", "essa fala é pra mim?") | opcional | `local` = heurísticas offline (padrão). `chat:<provedor:modelo>` usa um modelo de texto rápido com JSON. `structured:...` é alias |
| `stt` | daemon de voz | microfone + extra `[voice]` | `local:faster-whisper:<tiny|base|small|medium>` (padrão `small`), `groq:whisper-large-v3-turbo`, `openai:gpt-4o-mini-transcribe`, `off` |

## Sintaxe `provedor:modelo`

| Provedor | Base URL padrão | Chave (env) | Lista de modelos |
|---|---|---|---|
| `opencode-go:<id>` | `https://opencode.ai/inference/go/openai/v1` | `OPENCODE_API_KEY` | `https://opencode.ai/inference/go/v1/models` (público) |
| `ollama:<modelo>` | `http://127.0.0.1:11434/v1` | opcional `OLLAMA_API_KEY` | `GET /api/tags` + `POST /api/show` (visão/tools) |
| `lmstudio:<modelo>` | `http://127.0.0.1:1234/v1` | opcional | `/models` |
| `vllm:<modelo>` | `http://127.0.0.1:8000/v1` | opcional | `/models` |
| `openai-compatible:<modelo>` | `providers.openai_compatible.base_url` | `OPENAI_COMPATIBLE_API_KEY` (opcional) | `/models` |
| `openai:<modelo>` | `https://api.openai.com/v1` | `OPENAI_API_KEY` | `/models` |
| `anthropic:<modelo>` ou `claude:<modelo>` | `https://api.anthropic.com/v1` | `ANTHROPIC_API_KEY` | `/models` |
| `openrouter:<modelo>` | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` | `/models` |
| `deepseek:<modelo>` | `https://api.deepseek.com/v1` | `DEEPSEEK_API_KEY` | `/models` |
| `fake:demo` (e outros) | offline | — | script roteirizado (testes/demo) |

Chaves são lidas do ambiente ou de um arquivo `.env` dentro da pasta de configuração
(`%APPDATA%\bemtevi\.env`), nunca de `config.toml` e nunca aparecem em logs (são removidas de mensagens de erro).

## OpenCode Go (padrão)

O **OpenCode Go** é a assinatura de modelos do OpenCode; o bemtevi fala com ele como um endpoint
OpenAI-compatível. Duas exigências do Go são atendidas pelo adapter:

- `User-Agent: bemtevi/<versão>` (cliente próprio, não SDK genérico);
- `x-opencode-session: ses_bemtevi_<id>` estável durante a sessão do processo (roteamento/cache).

O catálogo é lido ao vivo de `https://opencode.ai/inference/go/v1/models` e cacheado por 6 h em
`%LOCALAPPDATA%\bemtevi\cache\models.json`; `bemtevi models --refresh` força atualização.

### Modelos de visão (catálogo de dez/2026 — confira com `bemtevi models --vision-only`)

| Modelo | Preço in/out (US$/1M) | Limite mensal no Go (US$) | Visão | Uso sugerido |
|---|---|---|---|---|
| `deepseek-v4.1-flash` | 0,15 / 0,60 | 100 | sim | **padrão** — 1M ctx, tools, JSON, foco em computer use; ZDR 0 dias |
| `deepseek-v4.1-flash-fast` | 0,30 / 1,20 | 20 | sim | quando latência importa mais que cota |
| `hy4-flash` | 0,07 / 0,28 | 100 | sim | planejador barato; efforts: `none`/`high` |
| `glm-5.3-flash` | 0,15 / 0,50 | 60 | sim (+vídeo) | alternativa |
| `mimo-v2.6-flash` | 0,14 / 0,28 | 60 | sim (+áudio/vídeo) | alternativa |
| `qwen3.8-flash` | 0,15 / 0,47 | 30 | sim | alternativa |
| `gpt-6-luna`, `claude-haiku-5-5`, `kimi-k3`, `qwen3.8-max`, `gemini-4-argon`, `grok-4.7`, `step-5`… | vários | 15 cada | sim | “premium” pontual |
| `deepseek-v4-pro`, `glm-5.3`, `glm-5.3-fast`, `beam-contributor`, `iceman-contributor-free` | — | — | **não** | bloqueados como planner pelo `doctor`; servem como texto/decider |

Modelos de **decisão** (`jev-1.16`, `jev-1.14`, `gemini-decision-1/2`, `gpt-6-luna-decision`) existem no Go
para perguntas tipadas; o adapter de decisão nativo (Decision API/System One) está no roadmap — por ora use
`decider = "chat:opencode-go:hy4-flash"` (JSON via chat) ou `local`.

### Pegadinhas do Go

- **Região**: para usar DeepSeek/LongCat a partir do Brasil pode ser preciso, no Console do OpenCode →
  Settings → Privacy → Regions, selecionar **Global** (o padrão cobre Europa/EUA).
- **Cota**: os modelos dividem um allowance mensal (5 h = 20 %, semanal = 50 %). `deepseek-v4.1-flash` tem o
  maior limite (US$ 100/mês no plano Go) e custa ~1 % do allowance por US$ 1 gasto. Respostas trazem
  `usage.opencode.allowance` (registrado no journal como `allowance`).
- **Multiplicador**: DeepSeek tem fator 2× em janelas de horário (dias úteis 01–04 h e 06–10 h UTC).
- **Finalidade**: o Go é destinado a tráfego de agentes de código; o bemtevi envia os headers exigidos e você
  pode trocar de provedor a qualquer momento (`ollama:qwen4`, `openai-compatible:...`).

## Qwen 4 local (Ollama)

```powershell
ollama pull qwen4                # Qwen 4 (multimodal, 1M ctx); escolha a tag/quant conforme sua VRAM (ex.: qwen4:35b-a3b-...)
bemtevi choose planner           # escolha ollama:qwen4 na lista  (ou: bemtevi config set roles.planner "ollama:qwen4")
bemtevi doctor --ping --spec ollama:qwen4
bemtevi run --model ollama:qwen4 "resuma o que está na tela"
```

- 100% offline e privado: combine com `--private` (captura só da janela em foco).
- Mais lento que a nuvem; o `doctor` avisa se o Ollama não responde e o `models` marca modelos com visão
  (via `/api/show` → `capabilities` inclui `vision`).
- Ollama aceita `reasoning_effort`? Não enviamos esforço para provedores locais (só para `opencode-go`, com
  valor automático `low` quando o catálogo do modelo lista esse nível).

## Effort automático

Se `planner.reasoning_effort` estiver vazio, o adapter do OpenCode Go olha o cache do catálogo: quando o modelo
lista `low` em `capabilities.reasoning.effort` (ex.: `deepseek-v4.1-flash`, `qwen3.8-flash`, `glm-5.3-flash`),
envia `reasoning_effort: "low"` — menos “pensamento”, primeira ação mais rápida. Para fixar outro valor:
`bemtevi config set planner.reasoning_effort low|medium|high|max` (ou `""` para não enviar).

## Diagnóstico

```powershell
bemtevi doctor                   # papéis, catálogo, visão do planner, consentimento, integrações
bemtevi doctor --ping            # + chamada curta ao planejador (mostra ms e resposta)
bemtevi doctor --ping --spec opencode-go:qwen3.8-flash
bemtevi models --provider opencode-go --vision-only --refresh
```
