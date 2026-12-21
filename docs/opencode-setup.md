# OpenCode

No OpenCode (CLI 1.19+ e Desktop) o bemtevi agora é um **plugin nativo** (`opencode-bemtevi`) — sem entrada MCP no
`opencode.json(c)`:

1. **Plugin nativo** em `~/.config/opencode/plugins/bemtevi/` (ou `.opencode/plugins/bemtevi/` no projeto):

   - registra as ferramentas `bemtevi_observe`, `bemtevi_act`, `bemtevi_run_task`, `bemtevi_task_status`,
     `bemtevi_stop`, `bemtevi_set_mode`, `bemtevi_models`, `bemtevi_confirm`, `bemtevi_popup` **direto no registro
     de tools do OpenCode** (um único processo filho `bemtevi mcp` em modo bridge, sob demanda; screenshots vão
     como anexos `file` no resultado);
   - força `mode="guide"` em `bemtevi_act` nas sessões abertas com `/bemtevi-guia` (garantia no plugin, além do
     prompt do comando);
   - sobe a barra flutuante junto com o OpenCode (o bridge roda `bemtevi mcp`, que respeita `popup.autostart`);
   - funciona nos dois loaders do OpenCode 1.19: **V2** (`id` + `setup(ctx)` via `ctx.tool.transform`, usado pelo
     Desktop/servidor a partir do diretório global de plugins) e **V1** (`server()` com ferramentas zod, usado pelo
     `opencode run` via `plugin` no config).
2. **Skill** `bemtevi` (`~/.config/opencode/skills/bemtevi/SKILL.md` ou `.opencode/skills/bemtevi/SKILL.md`);
3. **Comandos** `/bemtevi`, `/bemtevi-guia`, `/bemtevi-app` em `~/.config/opencode/commands/` (ou `command/` legado);
4. **Voz** (o OpenCode não tem entrada de voz nativa): `bemtevi voice --target opencode`.

## Instalação

```powershell
bemtevi setup opencode --write             # global: ~/.config/opencode/plugins/bemtevi + skill + comandos
bemtevi setup opencode --write --project   # projeto atual: .opencode/plugins/bemtevi + skill + comandos

# modo MCP legado (se preferir mcp.<bemtevi> no opencode.json(c)):
bemtevi setup opencode --write --mcp
```

O `--write` (modo nativo) **remove** a entrada antiga `mcp.bemtevi` (flat) ou `mcp.servers.bemtevi` do
`opencode.json(c)` — com backup `.bak`, preservando comentários e as demais entradas MCP — para não duplicar
ferramentas. O plugin usa `@opencode-ai/plugin` + `zod` do próprio diretório de config; se `node_modules` não
existir, o `setup` avisa e basta rodar
`npm install --prefix "$HOME/.config/opencode" @opencode-ai/plugin zod` (ou instalar via `opencode plugin`).
O bridge encontra o CLI do bemtevi no `PATH` (ou `BEMTEVI_BIN` apontando para o `bemtevi.exe`).

**Reinicie o OpenCode/servidor** depois de instalar (no Desktop: Settings → Extensions → Plugins → Reload se
aparecer; o servidor recarrega `~/.config/opencode/plugins` ao salvar arquivos).

Confira com `/bemtevi-guia ...` no chat (o modelo chama `bemtevi_observe` e `bemtevi_act` nativos — sem prefixo
`mcp__`). `opencode run` com o `plugin` no config usa o loader V1; `opencode desktop` usa o V2.

## Botão no OpenCode: `/bemtevi` e `/bemtevi-guia`

O `bemtevi setup opencode` instala dois comandos em `~/.config/opencode/commands/` (e no diretório legado
`command/`; no escopo `--project`, em `.opencode/commands/`):

- **`/bemtevi <pedido>`** — entra no **modo bemtevi** no chat atual: instrui o OpenCode a carregar a skill
  `bemtevi` e operar o desktop pelas ferramentas `bemtevi_*` (MCP). O template **não tem bloco de shell**:
  não abre terminal nem janela extra. O app flutuante do bemtevi (barra estilo Skydive no rodapé, onde você
  digita) sobe junto com o servidor MCP (`popup.autostart=true`); o status e os balões verdes numerados
  (`callout #N "frase"`) aparecem na tela pelo overlay/app.
- **`/bemtevi-app [pedido]`** — pede ao agente para chamar a ferramenta MCP `bemtevi_app`, que desenha um **cartão/botão do bemtevi (MCP App `ui://bemtevi/app.html`)** dentro da resposta no OpenCode Desktop (requer `"experimental": {"mcp_apps": true}` no `opencode.jsonc`). Os botões **Abrir barra do bemtevi** e **Nova conversa** chamam `bemtevi_popup` pelo próprio Desktop; a ferramenta também abre a barra flutuante. Em clientes sem MCP Apps, ela só abre a barra e responde em texto.
- **`/bemtevi-guia [pedido]`** — **só escreve na tela**: chama `bemtevi_observe` e
  `bemtevi_act(..., mode="guide")` com 1–3 `callout #N "frase"` (ou `callout X Y "frase"`). O modo `guide`
  da política bloqueia click, type, press, drag, scroll e open — nenhum clique, digitação ou tecla é enviado.

```text
/bemtevi abra o Bloco de Notas e escreva "oi do OpenCode"
/bemtevi-guia me explique esta janela
/bemtevi-guia onde fica o botão de salvar?
```

- Os comandos rodam **no chat atual do OpenCode** e NÃO executam shell: nada de terminal aberto. A **barra
  flutuante do bemtevi** (estilo Skydive) sobe sozinha quando o OpenCode conecta o MCP; se você fechou/ocultou,
  use `bemtevi_popup(action="show")` pelo agente (ou o ícone do bemtevi na barra de tarefas/bandeja). O status, os
  `callout` e a confirmação ancorada aparecem na barra e no overlay (funciona em vários monitores).
- Para testar o app manualmente: `bemtevi popup --show --quiet` (ou `bemtevi popup --expanded`) e confira
  `bemtevi popup --transcript`. Para desligar o autostart: `bemtevi config set popup.autostart false`.
- **Sem voz, sem spam de screenshots**: esses comandos não usam microfone nem TTS (voz só no popup
  `bemtevi popup` ou no daemon `bemtevi voice`, ou no overlay quando `voice.always_listen=true`). Cada `bemtevi_observe` ou `bemtevi_act` devolve **um**
  screenshot do monitor ativo (JPEG até 1280px); não há captura contínua. Não precisa chamar `observe` de novo
  logo após `bemtevi_act` (ele já devolve a observação nova); `include_image=false` desliga a imagem.
  Para deixar o popup mudo também: `bemtevi config set popup.speak false` e
  `bemtevi config set voice.always_listen false` (ou `bemtevi popup --mute --no-listen`).
- Se os comandos não aparecerem no menu `/`, confira `~/.config/opencode/commands/bemtevi*.md` e reinicie
  o OpenCode uma vez (ele recarrega comandos automaticamente ao salvar os arquivos).
- `@bemtevi` em qualquer prompt do OpenCode carrega a skill sem comando.
- O app inicia por `pythonw`/`bemteviw` — **sem janela de terminal**; `bemtevi shortcut [--desktop]` cria um atalho no Menu Iniciar/Área de Trabalho com o ícone do orbe.
- O app também tem motores próprios: `bemtevi popup --engine opencode` chama `opencode run --pure --format json
  --session/--continue` (o `--pure` ignora plugins externos do OpenCode — um plugin de goal quebrado causava
  `Unexpected server error`; desligue com `popup.opencode_pure=false`) e mostra a resposta em streaming na barra;
  `--engine claude-code` chama `claude -p --output-format json`; `--engine hermes` chama `hermes chat`; `--engine dive`
  usa o planejador configurado. Se o `opencode run` estiver indisponível no seu ambiente (por exemplo, chave expirada),
  use `/bemtevi` dentro do OpenCode ou troque de motor na barra (Hermes, por exemplo).

## Voz no OpenCode

```powershell
# num terminal, dentro do diretório do projeto:
bemtevi voice --target opencode
# ou com outra pasta de trabalho / modelo:
bemtevi voice --target opencode --dir C:\projetos\meu-app --model opencode-go:deepseek-v4.1-flash
```

- Segure `Ctrl+Alt+Espaço`, fale e solte. O bemtevi transcreve localmente (`faster-whisper`, `voice.language = pt`)
  e executa `opencode run --continue "<texto>"` no diretório informado (se `--continue` falhar por não haver
  sessão anterior, tenta sem `--continue`).
- O OpenCode então responde usando o modelo configurado nele (ex.: `opencode-go/deepseek-v4.1-flash`) e pode
  chamar as ferramentas `bemtevi_*` para operar o desktop.
- `--target dive` (padrão do `voice.target`) manda a fala para o Dive loop do próprio bemtevi;
  `--target clipboard` só copia; `--target hermes` usa `hermes chat -q`.
- Ajustes: `bemtevi config set voice.target opencode`, `voice.language`, `voice.hotkey`, `roles.stt`.

## Extras do P1 disponíveis no chat do OpenCode

- **Voz no overlay (sem abrir popup)**: com o extra `[voice]` e `voice.always_listen = true`, o servidor MCP do
  bemtevi abre o microfone enquanto o OpenCode está aberto: diga **“oi bemtevi”** para iniciar uma tarefa, responder
  `sim`/`não`/`cancela` na cápsula de confirmação ancorada, redirecionar uma tarefa Dive em andamento ou “parar”.
  Para testar: `bemtevi config set voice.always_listen true` (o `popup` aberto tem prioridade sobre o microfone;
  `BEMTEVI_NO_VOICE=1` desliga).
- **Ações sem mover o cursor**: `bemtevi_act(commands, background=true)` (ou `bemtevi_run_task(text,
  background_mode=true)`). `click #N`/`type #N "texto"` usam UIA/`WM_CHAR`; é best-effort por app. Detalhes em
  [`docs/background.md`](background.md).
- **Overlay rico**: `bemtevi_act` com `click/type/press/drag/scroll` mostra halo, ripple, HUD de digitação/keycap,
  trilha e selo de scroll; a confirmação de risco aparece ancorada ao elemento com contagem regressiva.
- **Console/replay**: `bemtevi console` (ou `bemtevi console --print`) para auditar o que o agente fez, sem imagens
  gravadas.
- **Motor Live**: `bemtevi popup --engine live` (Gemini Live/OpenAI Realtime/Qwen-Omni/fake) para voz contínua +
  frames ~1 fps + function calling; veja [`docs/realtime.md`](realtime.md) e `bemtevi consent --yes --spec "..."`.

## Dicas

- Se você usa o OpenCode Go, o mesmo `OPENCODE_API_KEY` do ambiente serve para o OpenCode e para o planejador
  do bemtevi (`roles.planner = "opencode-go:deepseek-v4.1-flash"`).
- O OpenCode já tem concorrentes que o citam (ex.: iCode Dive). O diferencial do bemtevi aqui é ser o mesmo
  núcleo para Hermes e OpenCode, com planejador/decisor escolhíveis, confirmação física e modo
  privado/dry-run.
- Permissões: em `opencode.jsonc` você pode restringir ferramentas por agente com regras de permissão
  (`"action": "bemtevi_*"`), se quiser que só alguns agentes operem o desktop.
