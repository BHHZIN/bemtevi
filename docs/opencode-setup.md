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
  **Palette command** `bemtevi.open` (“bemtevi: abrir o agente flutuante”) faz o mesmo.
- **Contexto ligado ao projeto**: o `--cwd` é a pasta da sessão OpenCode; o popup abre (ou faz handoff para o
  popup já aberto via canal de controle) com o motor OpenCode apontando para esse diretório e **mostra o contexto
  na barra**: `OpenCode · <projeto> · sessão nova` → depois `OpenCode · <projeto> · ses_…`. O cabeçalho do drawer
  e o chip de início gravam o caminho completo; quando a sessão é criada aparece `sessão ses_… · <caminho>`.
- **Modo bemtevi isolado (padrão `popup.opencode_mode_bemtevi=true`)**: ao enviar uma mensagem, o bemtevi prepara
  `~/.config/opencode/bemtevi-engine/opencode/` com um `opencode.json` próprio (modelo `popup.opencode_model` ou
  derivado do `roles.planner`) contendo **só** o plugin nativo do bemtevi (`plugin: ["./plugins/bemtevi"]`), a skill
  `bemtevi` e `mcp: {}` — sem os outros plugins/MCPs do seu `~/.config/opencode/opencode.jsonc` (portanto sem
  `open-computer-use`). O comando vira
  `opencode run --format json --dir <projeto> --session/--continue "<[MODO BEMTEVI ATIVADO] ...>"`; o prompt (em
  linha única, porque o CLI no Windows trunca argumentos multi-linha) exige `bemtevi_observe`/`bemtevi_act`,
  proíbe computer use externo e pede para mostrar o texto na tela com `say`/`callout`. A autenticação continua
  sendo lida de `~/.local/share/opencode/auth.json`. Se a preparação da config isolada falhar, o bemtevi avisa no
  transcript e cai no modo antigo `--pure` (`popup.opencode_pure`).
- **Texto na tela, não só no chat interno**: com `popup.harness_compact=true` (padrão), o envio **não expande** o
  drawer “Conversa”; a resposta aparece em streaming na **legenda flutuante** acima da barra (subtitle estilo
  Skydive), os `say`/`callout` das ferramentas bemtevi viram balões/legendas na tela (via RemoteHud → popup), e o
  botão **Conversa** continua abrindo o transcript completo quando você quiser. Para voltar a expandir o chat
  automaticamente: `bemtevi config set popup.harness_compact false`.
- **Ferramentas nativas**: a sessão interna recebe as 9 ferramentas `bemtevi_*` (plugin nativo, sem MCP) — as
  mesmas que o chat normal do OpenCode Desktop carrega pelo plugin global. O modo MCP legado (`--mcp`) continua
  instalando `/bemtevi`, `/bemtevi-guia` e `/bemtevi-app`, mas não é mais o caminho padrão.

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
- **Overlay do cursor**: `bemtevi_act` com `click/type/press/drag/scroll` mostra o cursor próprio (seta azul-marinho
  com brilho amarelo) deslizando até o alvo e, em arrastos, o caminho contínuo do cursor; a confirmação de risco aparece ancorada ao elemento com contagem regressiva.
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
