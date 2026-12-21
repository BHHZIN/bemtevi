# Hermes Agent

O bemtevi entra no Hermes de duas formas complementares:

1. **Skill** (`bemtevi`) — playbook de como usar as ferramentas, regras de segurança e fluxo.
2. **Servidor MCP** (`bemtevi mcp`) — as funções `bemtevi_observe`, `bemtevi_act`, `bemtevi_run_task`, etc.

## Instalação automática

```powershell
bemtevi setup hermes --write
```

- copia `SKILL.md` para `~/.hermes/skills/desktop/bemtevi/SKILL.md` (ou `$HERMES_HOME/skills/...`);
- adiciona ao `~/.hermes/config.yaml` (com backup `.yaml.bak`) o bloco abaixo — se já existir uma seção
  `mcp_servers`, ele **não** mexe no arquivo e mostra o trecho para você colar;
- se `bemtevi` não estiver no PATH, usa `python -m bemtevi mcp` com o executável atual.

```yaml
mcp_servers:
  bemtevi:
    command: "bemtevi"
    args: ["mcp"]
    timeout: 120
```

Sem `--write`, só copia a skill e imprime o trecho.

## Instalação via GitHub (tap)

O repositório tem o layout de tap (`skills/bemtevi/SKILL.md`):

```powershell
hermes skills install BHHZIN/bemtevi/bemtevi
# ou
hermes skills tap add BHHZIN/bemtevi
hermes skills search bemtevi
```

## Botão no Hermes: `/bemtevi-popup`

O `bemtevi setup hermes` (mesmo sem `--write`) instala um plugin mínimo em
`$HERMES_HOME/plugins/bemtevi-popup/` (`plugin.yaml` + `__init__.py`) que registra o comando de barra
`/bemtevi-popup` — ele chama `bemtevi popup --show --quiet` e abre (ou traz) a barra flutuante do bemtevi.
`/bemtevi-popup hide` esconde. Se o comando ainda não aparecer, rode `hermes plugins enable bemtevi-popup`
e abra uma nova conversa.

Além dele, `/bemtevi <pedido>` já funciona como slash command da skill (modo bemtevi no chat atual), e
`/voice on` + `Ctrl+B` continuam sendo a voz nativa.

## Uso com voz (nativa do Hermes)

O Hermes já tem modo voz completo (`/voice on`, `Ctrl+B`, transcrição local faster-whisper, barge-in, TTS).
Com a skill e o MCP instalados:

1. `/voice on` no CLI/TUI (ou Voice Chat no Desktop).
2. Segure `Ctrl+B` e fale: “abra o Bloco de Notas e escreva um parágrafo sobre o mar”.
3. O turno chega ao agente; ele carrega a skill `bemtevi` e chama `bemtevi_observe` / `bemtevi_act` (ou
   `bemtevi_run_task` para o loop próprio com o planejador escolhido).
4. Ações de risco mostram o pill de confirmação na tela — responda com Enter/Esc físicos.

## Uso com o loop próprio

Para tarefas longas sem ocupar o raciocínio do agente, peça:

> “Rode no bemtevi: `bemtevi_run_task` com texto ‘organize as janelas e deixe o Bloco de Notas em foco’ usando
> o modelo `opencode-go:deepseek-v4.1-flash`.”

O agente inicia a tarefa em background e acompanha com `bemtevi_task_status` / `bemtevi_stop`.

## Dicas

- `hermes tools` → confirme que o servidor MCP `bemtevi` aparece com as 8 ferramentas.
- O Hermes também é cliente validado do **OpenCode Go** (v0.21.6+): dá para usar o mesmo provedor para o
  agente e para o planejador do bemtevi.
- No MCP, confirmações usam o HUD do processo `bemtevi mcp`. Sem HUD (`--no-hud`), elas são negadas.
- `bemtevi mcp --yes` permite que `bemtevi_run_task` envie tela ao provedor sem perguntar (consentimento
  prévio); sem `--yes`, aceite antes com `bemtevi consent --yes`.
- O Hermes tem `computer_use` nativo (cua-driver, age em segundo plano sem mover o cursor). O bemtevi soma o
  loop voz-first, HUD, confirmação física e o mesmo comportamento no OpenCode. Um backend nativo
  `ctx.register_computer_use_provider()` está no roadmap.
