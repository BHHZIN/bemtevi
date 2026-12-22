# OpenCode

No OpenCode (CLI 1.19+ e Desktop) o bemtevi é um **plugin nativo** (`opencode-bemtevi`) — sem entrada MCP no
`opencode.json(c)`. O ponto de entrada para abrir o app flutuante é um **botão no OpenCode Desktop**, não um
comando `/` no chat.

## O que o setup instala

1. **Plugin nativo** em `~/.config/opencode/plugins/bemtevi/` (ou `.opencode/plugins/bemtevi/` no projeto):
   - **servidor** (`index.js`, `mcp-client.js`, `package.json`): registra `bemtevi_observe`, `bemtevi_act`,
     `bemtevi_run_task`, `bemtevi_task_status`, `bemtevi_stop`, `bemtevi_set_mode`, `bemtevi_models`,
     `bemtevi_confirm`, `bemtevi_popup` direto no registro de tools do OpenCode (um único filho `bemtevi mcp` em
     modo bridge, screenshots como anexos); funciona nos loaders V1 (`server()` + zod, CLI `opencode run`) e V2
     (`id` + `setup(ctx)` via `ctx.tool.transform`, servidor/Desktop);
   - **botão GUI** (`plugin.toml` + `gui/init.js`, contrato GUI `1.22`, capability `process`): um pill **bemtevi**
     acima do composer da sessão e um comando na paleta. O `setup` grava no `gui/init.js` o caminho absoluto do
     `bemteviw.exe`/`bemtevi.exe` instalado (`gui_launch_command()`).
2. **Skill** `bemtevi` (`~/.config/opencode/skills/bemtevi/SKILL.md` ou `.opencode/skills/bemtevi/SKILL.md`).
3. **Sem comandos `/bemtevi*`**: o modo nativo não instala `commands/bemtevi*.md` e remove os antigos
   `bemtevi.md`, `bemtevi-guia.md`, `bemtevi-app.md` de `commands/` e `command/` (legado).
4. **Voz** (o OpenCode não tem entrada de voz nativa): `bemtevi voice --target opencode`.

## Instalação

```powershell
bemtevi setup opencode --write             # global: ~/.config/opencode/plugins/bemtevi + skill + botão
bemtevi setup opencode --write --project   # projeto atual: .opencode/plugins/bemtevi + skill + botão

# modo MCP legado (se preferir mcp.bemtevi no opencode.json(c) e comandos /bemtevi*):
bemtevi setup opencode --write --mcp
```

O `--write` nativo **remove** a entrada antiga `mcp.bemtevi` (flat) ou `mcp.servers.bemtevi` do
`opencode.json(c)` — com backup `.bak`, preservando comentários e as demais entradas MCP — para não duplicar
ferramentas. O plugin servidor usa `@opencode-ai/plugin` + `zod` do diretório de config; se faltar, rode
`npm install --prefix "$HOME/.config/opencode" @opencode-ai/plugin zod`. O plugin GUI declara `@opencode/plugin`
como biblioteca fornecida pelo host do Desktop (não precisa instalar nada para ele).

**Reinicie o OpenCode Desktop** (ou faça **Reload** em Settings → Extensions → Plugins) depois de instalar para
carregar o botão novo. Confira com `opencode plugins`/log do OpenCode e com o pill **bemtevi** acima do composer.

## Botão no OpenCode Desktop (sem comando `/`)

- **Pill “bemtevi” acima do composer** (`gui/init.js` → `ctx.AddComposerPill`, ícone de olho): aparece nas sessões
  do Desktop e, ao clicar, chama `Process.Spawn` com
  `bemteviw.exe popup --show --quiet --engine opencode --cwd <diretório da sessão>` (`detached`, sem terminal).
- **Palette command**: `bemtevi.open` (“bemtevi: abrir o agente flutuante”) faz o mesmo sem depender do pill.
- **Contexto ligado ao projeto**: o `--cwd` é a pasta da sessão OpenCode; o popup já abre com o motor OpenCode
  apontando para esse diretório (ou faz handoff para o popup aberto via canal de controle, trocando motor e
  contexto e reiniciando a sessão interna).
- **Sessão interna**: ao enviar uma mensagem na barra, o bemtevi roda
  `opencode run --pure --format json --dir <projeto> --session/--continue` em segundo plano e mostra apenas a
  resposta/streaming no app flutuante — nenhum terminal ou janela do OpenCode é aberta por cima. (`--pure` ignora
  plugins externos quebrados do OpenCode; desligue com `popup.opencode_pure=false`.)
- **Ferramentas nativas no chat do Desktop**: o plugin servidor continua registrando as 9 ferramentas
  `bemtevi_*` no OpenCode; o agente também pode chamá-las pelo chat normal ou pela paleta de comandos, sem
  precisar de `/bemtevi`. Em modo nativo o `bemtevi_act` aceita `mode="guide"` normalmente.
- **Legado MCP**: com `--mcp`, os comandos `/bemtevi`, `/bemtevi-guia` e `/bemtevi-app` continuam disponíveis
  como antes (o `/bemtevi` só injeta o modo bemtevi no chat, sem bloco de shell).

```powershell
# testar o botão manualmente (mesmo comando que o pill roda):
bemtevi popup --show --quiet --engine opencode --cwd C:\caminho\do\projeto
```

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

- **Voz no overlay (sem abrir popup)**: com o extra `[voice]` e `voice.always_listen = true`, o processo filho
  `bemtevi mcp` do plugin abre o microfone enquanto o OpenCode está aberto: diga **“oi bemtevi”** para iniciar uma tarefa, responder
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
