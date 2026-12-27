# Hermes Agent / Hermes Desktop

No Hermes (CLI e Desktop) o bemtevi é um **plugin nativo** (`$HERMES_HOME/plugins/bemtevi/`): as ferramentas
entram no registro nativo do Hermes (toolset `bemtevi`) — **sem `mcp_servers` no `config.yaml`** — e o app
flutuante é aberto por um **botão no Hermes Desktop**, não por um comando `/` no chat.

## Primeira conexão no Windows

O instalador da RC12 prepara os módulos do MCP durante a instalação. Se já usa o Hermes, atualize o plugin em
**Integrações** e reabra o cliente. No primeiro pedido, o plugin aguarda até 90 segundos pelo
`initialize` do processo filho e continua assim que recebe a resposta. O limite vale só para
a negociação de cada conexão. O plugin não reenvia cliques ou textos se a ação perder o prazo.

## O que o plugin nativo registra

- **Ferramentas nativas**: `bemtevi_observe`, `bemtevi_act`, `bemtevi_run_task`, `bemtevi_task_status`,
  `bemtevi_stop`, `bemtevi_set_mode`, `bemtevi_models`, `bemtevi_confirm`, `bemtevi_popup`. Os handlers falam com
  um único processo filho `bemtevi mcp` via JSON-RPC (stdio, sob demanda); `bemtevi_observe`/`bemtevi_act` devolvem
  o screenshot no envelope multimodal do Hermes (`_multimodal` + `image_url`), então o modelo vê a tela.
- **Sem comando `/bemtevi-popup`**: o plugin nativo não registra mais comando de barra; o legado `bemtevi-popup`
  (pasta e entrada em `plugins.enabled`) é removido pelo setup.
- **Metade Desktop** (`desktop/plugin.js`): chip **bemtevi** na status bar direita e comando `bemtevi: abrir o
  agente flutuante` na paleta do Hermes Desktop. O clique lê `host.state.cwd`/`host.state.profile` e chama
  `POST /api/plugins/bemtevi/open` no próprio gateway.
- **Backend Python** (`dashboard/manifest.json` + `dashboard/plugin_api.py`, montado em `/api/plugins/bemtevi/`):
  `POST /open` resolve o `bemteviw.exe`/`bemtevi.exe` instalado, o `$HERMES_HOME` do próprio plugin e a pasta da
  sessão, e lança `bemtevi popup --show --quiet --engine hermes --hermes-home <perfil> --cwd <pasta>` em processo
  destacado, sem console. O popup cria uma **sessão interna do Hermes** naquele perfil em **modo bemtevi**:
  `hermes chat -Q --format stream-json -s bemtevi -t bemtevi` (retomando com `--resume` depois). O `-t bemtevi`
  restringe a sessão ao toolset nativo do bemtevi (sem `computer_use`/cua-driver concorrente) e o pedido recebe o
  prefixo `[MODO BEMTEVI ATIVADO]` (linha única) instruindo a usar `bemtevi_observe`/`bemtevi_act` e mostrar o texto
  na tela com `say`/`callout`. Com `popup.harness_compact=true` (padrão) a barra fica compacta: a resposta aparece
  na legenda flutuante e nos balões da tela, sem expandir o drawer “Conversa”; o contexto visível na barra é
  `Hermes · <projeto> · <perfil> · sessão nova/ses_…`.
- O processo filho roda com ambiente sanitizado (remove `PYTHON*`/`__PYVENV_LAUNCHER__` do venv 3.14 do Hermes
  para não contaminar o venv 3.12 do bemtevi) e reinicia sozinho se cair.
- A skill `bemtevi` continua em `$HERMES_HOME/skills/desktop/bemtevi/SKILL.md` para o modelo saber usar as
  ferramentas; o ponto de entrada para abrir o app é o **botão**.

## Instalação automática

Se instalou pelo executável Windows, selecione **Hermes** na etapa **Integrações** do assistente.
O instalador não altera o PATH. Para usar o comando abaixo, entre na pasta do aplicativo ou use
`& "$env:LOCALAPPDATA\Programs\bemtevi\app\bemtevi.exe" setup hermes --write`.

```powershell
bemtevi setup hermes --write
```

- copia `SKILL.md` para `$HERMES_HOME/skills/desktop/bemtevi/SKILL.md`;
- instala o plugin nativo em `$HERMES_HOME/plugins/bemtevi/` (com `desktop/` e `dashboard/`);
- copia o botão para `<raiz>/desktop-plugins/bemtevi/plugin.js` e `$HERMES_HOME/desktop-plugins/bemtevi/plugin.js`
  (funciona no home padrão e em perfis como `profiles/operator`);
- remove o plugin legado `bemtevi-popup/` e a entrada `bemtevi-popup` de `plugins.enabled`;
- remove a entrada antiga `mcp_servers.bemtevi` do `$HERMES_HOME/config.yaml` (backup `.yaml.bak`; mantém os
  outros servidores MCP e o restante do arquivo; se `mcp_servers` ficar vazio, remove o bloco);
- verifica a ativação com `hermes plugins enable bemtevi` em perfil temporário antes de gravar a
  configuração original. Se a CLI falhar, a configuração anterior continua valendo.

Valide a instalação com `hermes plugins show bemtevi`. As nove ferramentas são declaradas em
`provides_tools`. Uma chamada que ultrapassa o prazo envia um pedido de parada ao mesmo servidor.
Confira a janela antes de qualquer nova tentativa, pois o comando anterior pode já ter tido efeito.

No Hermes 1.1.0, a sessão pode apresentar só `tool_search`, `tool_describe` e `tool_call` ao modelo.
O catálogo ainda contém as nove ferramentas do bemtevi. Use `tool_describe` para consultar o esquema e
uma entrada por vez em `tool_call`. Para verificar o fluxo em perfil descartável com um planejador
local e tela simulada, execute `uv run --no-sync python evals/verify_hosts.py hermes`.

> **Reinicie o Hermes Desktop / o gateway** se ele já estava aberto antes do setup: o processo em execução pode
> manter o módulo antigo em memória e não recarrega sozinho (é ele que causa `RuntimeError: bemtevi mcp encerrou`
> nas ferramentas nativas); um processo novo carrega o plugin, as ferramentas e o botão novos. Feche o Hermes
> Desktop de verdade (Quit, não só a janela) e reabra. O backend `/api/plugins/bemtevi/*` é montado no primeiro
> uso (hot-mount) quando o plugin está em `plugins.enabled`.

Modo MCP legado (se preferir `mcp_servers.bemtevi` no `config.yaml` e o comando `/bemtevi-popup`):
`bemtevi setup hermes --write --mcp`.

Confira com `hermes plugins list` (deve mostrar `bemtevi enabled`) e `hermes tools`. Para testar o botão sem clicar:

```powershell
# mesma ação do backend /open:
bemtevi popup --show --quiet --engine hermes --hermes-home "$env:HERMES_HOME" --cwd (Get-Location)
```

## Botão no Hermes Desktop

1. Abra o Hermes Desktop e clique no chip **bemtevi** na status bar (à direita) ou rode `bemtevi: abrir o agente
   flutuante` na paleta (Ctrl+K/⌘K).
2. O app flutuante abre já com o motor **Hermes**, usando o perfil ativo (`$HERMES_HOME`) e a pasta da sessão
   atual (`host.state.cwd`); se o popup já estiver aberto, o handoff troca o contexto sem abrir outra janela.
3. Digite ou fale na barra: o bemtevi conduz uma sessão interna do Hermes nesse perfil e mostra só a barra na
   tela. Para trocar de projeto, abra a sessão no projeto desejado e clique no botão de novo.

## Uso com voz (nativa do Hermes)

O Hermes já tem modo voz completo (`/voice on`, `Ctrl+B`, transcrição local faster-whisper, barge-in, TTS).
Com o plugin nativo e a skill instalados:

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

- `hermes tools` → confirme que as ferramentas `bemtevi_*` aparecem no toolset `bemtevi`.
- O Hermes também é cliente validado do **OpenCode Go** (v0.21.6+): dá para usar o mesmo provedor para o
  agente e para o planejador do bemtevi.
- Nas ferramentas nativas (e no modo MCP legado), confirmações usam o HUD do próprio bemtevi no popup/overlay. Sem HUD (`--no-hud`), elas são negadas.
- `bemtevi mcp --yes` permite que `bemtevi_run_task` envie tela ao provedor sem perguntar (consentimento
  prévio); sem `--yes`, aceite antes com `bemtevi consent --yes`.
- O Hermes tem `computer_use` nativo (cua-driver, age em segundo plano sem mover o cursor). O bemtevi soma o
  loop voz-first, HUD, confirmação física e o mesmo comportamento no OpenCode. Um backend nativo
  `ctx.register_computer_use_provider()` está no roadmap.
