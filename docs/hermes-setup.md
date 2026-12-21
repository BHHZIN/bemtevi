# Hermes Agent / Hermes Desktop

No Hermes (CLI e Desktop) o bemtevi agora é um **plugin nativo** (`plugins/bemtevi/`): as ferramentas entram no
registro nativo do Hermes (toolset `bemtevi`) — **sem `mcp_servers` no `config.yaml`**.

## O que o plugin nativo registra

- **Ferramentas nativas**: `bemtevi_observe`, `bemtevi_act`, `bemtevi_run_task`, `bemtevi_task_status`,
  `bemtevi_stop`, `bemtevi_set_mode`, `bemtevi_models`, `bemtevi_confirm`, `bemtevi_popup`. Os handlers falam com
  um único processo filho `bemtevi mcp` via JSON-RPC (stdio, sob demanda); `bemtevi_observe`/`bemtevi_act` devolvem
  o screenshot no envelope multimodal do Hermes (`_multimodal` + `image_url`), então o modelo vê a tela.
- **Comando** `/bemtevi-popup [hide]` (abre/esconde a barra flutuante do bemtevi).
- O processo filho roda com ambiente sanitizado (remove `PYTHON*`/`__PYVENV_LAUNCHER__` do venv 3.14 do Hermes
  para não contaminar o venv 3.12 do bemtevi) e reinicia sozinho se cair.
- A skill `bemtevi` continua em `~/.hermes/skills/desktop/bemtevi/SKILL.md` (comandos `/bemtevi`, `/bemtevi-guia`).

## Instalação automática

```powershell
bemtevi setup hermes --write
```

- copia `SKILL.md` para `~/.hermes/skills/desktop/bemtevi/SKILL.md` (ou `$HERMES_HOME/skills/...`);
- instala o plugin nativo em `$HERMES_HOME/plugins/bemtevi/` (e remove o plugin legado `bemtevi-popup/`);
- remove a entrada antiga `mcp_servers.bemtevi` do `$HERMES_HOME/config.yaml` (backup `.yaml.bak`; mantém os
  outros servidores MCP e o restante do arquivo; se `mcp_servers` ficar vazio, remove o bloco);
- roda `hermes plugins enable bemtevi` para habilitar o plugin (novas conversas já enxergam as ferramentas).

> **Reinicie o Hermes Desktop / o gateway** se ele já estava aberto antes do setup: o gateway em execução pode
> manter o módulo antigo em memória; um processo novo (CLI ou Desktop reaberto) carrega o plugin novo.

Modo MCP legado (se preferir `mcp_servers.bemtevi` no `config.yaml`): `bemtevi setup hermes --write --mcp`
(mantém o plugin mínimo `/bemtevi-popup`).

Confira com `hermes plugins list` (deve mostrar `bemtevi enabled`) e `hermes tools`: as ferramentas aparecem no
toolset `bemtevi`. `hermes skills install BHHZIN/bemtevi/bemtevi` continua funcionando como tap da skill.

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
