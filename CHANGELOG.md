# Changelog

## v0.12.0 — polish visual e de comportamento estilo Skydive: legenda typewriter, orbe de presença e velocidade

- **Legenda de resposta (`core/skydive_ui.py::CaptionOverlay`)**: bolha escura arredondada única no topo-centro do monitor com texto em **typewriter** (`TypewriterBuffer`: ~85 cps, acelera com backlog), **caret** branco piscando, até 4 linhas com rolagem do excedente, fade in/out e dwell `dwell_seconds` (4,2–12 s); independente da barra, click-through/capture-excluded, sem duplicação. Alimentada por `append_stream` nos motores harness, `say` do Dive e `hud_say` remoto; corrigido `_add_stream` que zerava `_turn_text` a cada chip de ferramenta. Novos configs `popup.caption_{width,max_lines,cps,catchup_cps,top,dwell_s}`.
- **Orbe de presença (`PresenceOrb`)**: orbe âmbar respirando (28 frames Pillow antialiasados), rótulo `bemtevi`, ponto de estado e animação só enquanto ativo; estados working/listening/confirm/paused/ok/error; `overlay.presence=auto|always|off`; sincronizado em `_set_status`/`_paint_controls`/`_finish_busy`/`_on_takeover`/confirm.
- **Barra polida (`bar_ui.py`, `popup.py`)**: `pill_surface` (pills arredondados antialiasados com hover/danger/accent e menu `⋯` desenhado), `card_surface`/`input_surface` com SS 3–4 e cache (`_SURFACE_CACHE`), brilho interno sutil; botões engine/Conversa/menu/Parar/Nova/voz convertidos via `_set_pill`; status com truncamento que preserva o sufixo; chime de confirmação via `PlaySound("SystemNotification")` em vez de `MessageBeep(0)`.
- **Modo mini (pílula 420×64)**: novo botão `mini` no cabeçalho (`btn_mini`) + `_set_mini`/`_apply_mini_layout`/`_mini_open_bar`/`_mini_open_chat`: encolhe a barra para uma pílula com orbe, status e botões `Barra`/`Conversa`, mantendo o rodapé ancorado e o centro horizontal; `Conversa` restaura a barra grande com o drawer de histórico; `Barra`/clique no corpo volta à barra normal; arrasto move a pílula; persiste em `popup.mini`; configs `popup.mini_width=420`, `popup.mini_height=64`; controle `mini`/`bar` e status `mini=1`; `_should_expand_on_send` nunca abre o drawer em modo mini.
- **Overlay repaginado (`core/annotations.py`)**: callout = balão escuro arredondado `#0b0e14` com borda `#2b3345`, selo numerado âmbar `#ffd60a`, seta/anel âmbar, sombra; halo com pulso seno 40 ms; ripple com `_exclude` (capture-excluded/click-through); rótulo do cursor em pílula escura com borda âmbar; HUD `type` animado por revelação de caracteres; `key`/`scroll` reestilizados; contador de callouts reseta na expiração; `press_combo` não envia keyup duplicado.
- **Velocidade (estilo fast mode) (`core/act.py`, `core/executor.py`, `engines.py`, `core/remote_hud.py`)**: `glide_duration_ms` adaptativo (70–190 ms; medido 85 ms/120 px, 132 ms/400 px, 182 ms/1000 px vs 190 fixos); clique com hold de 12 ms em dois SendInput; arrasto 200–360 ms e pré-movimento 90 ms; digitação 12 ms/char (100 chars ≈ 1,22 s vs 1,50 s) com `abort_check`; `press_combo` hold 18 ms, sleeps 4 ms; scroll 12+16 ms/notch; `_pump` 16 ms ocupado + coalescência de `text_delta`; `prepare_opencode_engine` com stamp de arquivos (2,7 ms quente vs copiar plugin por turno); `RemoteHud` fast-path de 4 s sem sondar `status` e cache de `popup.json`; defaults `overlay.cursor_ms=160`, `safety.type_interval_ms=12`.
- **Feedback de ação antes/durante**: halo/type/key/scroll/trail emitidos antes da ação; cursor com rótulo de verbo (`clique em X`, `digitando`, `arrastando`, `tecla …`); teste garante HUD antes de `desktop.type_text`.
- **Pesquisa/benchmarks**: `docs/research/skydive-xqc-stream-analysis.md` (transcrição + frames do stream xQc `De2aCf-1fs8`) e nova seção de input feel em `docs/benchmarks.md`; 253 testes passando (novos `tests/test_skydive_ui.py`); versão 0.12.0 em pacote/plugins; wheel `bemtevi-0.12.0-py3-none-any.whl`.

## v0.11.1 — modo bemtevi de verdade nos botões: texto na tela, tools nativas e contexto visível

- **OpenCode interno isolado em modo bemtevi**: `engines.prepare_opencode_engine` cria/atualiza `~/.config/opencode/bemtevi-engine/opencode/{opencode.json,plugins/bemtevi,skills/bemtevi}` (só plugin nativo + skill + modelo; `mcp: {}`, `plugin: ["./plugins/bemtevi"]`) e o popup roda `opencode run --format json` com `XDG_CONFIG_HOME` apontando para essa base, **sem `--pure`** — antes o `--pure` ignorava o plugin do bemtevi e o OpenCode usava `open-computer-use`/MCPs externos do `opencode.jsonc`. `popup.opencode_mode_bemtevi=true` (padrão; fallback `--pure` em falha); `popup.opencode_model` opcional (deriva de `roles.planner`).
- **Prompt `[MODO BEMTEVI ATIVADO]` em linha única**: `engines.bemtevi_mode_prompt` injeta as regras (usar somente `bemtevi_observe`/`bemtevi_act`, nunca open-computer-use/computer_use, mostrar a resposta com `say`/`callout`) em OpenCode e Hermes. Linha única porque `opencode run` no Windows truncava a mensagem multi-linha na primeira quebra (o modelo só recebia o primeiro parágrafo).
- **Hermes interno em modo bemtevi**: `build_hermes_command(..., toolsets=...)` e o motor Hermes passam `-t bemtevi` além de `-s bemtevi`; a sessão interna fica restrita ao toolset nativo do bemtevi (testado: só as 9 ferramentas `bemtevi_*` aparecem) e recebe o mesmo prompt.
- **Texto na tela (não só no chat interno)**: com `popup.harness_compact=true` (padrão), `_send` não expande o drawer “Conversa” nos motores de harness; `_on_engine_event` transmite o texto em streaming para a legenda flutuante (`_engine_caption_stream` → `_show_subtitle`, throttle 250 ms) e o `say` das ferramentas via RemoteHud ganhou `hud_say` (BaseHUD.say/RemoteHud.say/Executor + handler `remote_say` no popup). O drawer continua acessível pelo botão Conversa (`popup.harness_compact=false` restaura o comportamento antigo).
- **Contexto visível**: barra ociosa mostra `OpenCode · <projeto> · sessão nova/ses_…` ou `Hermes · <projeto> · <perfil> · …` (`_context_summary`/`_idle_hint`); cabeçalho do drawer (`_update_drawer_header`) e chips de início de turno mostram projeto/caminho completo e perfil; ao capturar o session id o transcript grava `sessão ses_… · <caminho>`; o handoff de botão (`_apply_open_context`) mantém a barra compacta e mostra `bemtevi · <contexto>` na legenda; status de ferramentas remotas é aceito durante o turno do harness.
- **Scripts/versão**: versão 0.11.1 em `pyproject.toml`, pacote e plugins; wheel `bemtevi-0.11.1-py3-none-any.whl`.
- **Testes**: 240 testes (novos: `bemtevi_mode_prompt`, `prepare_opencode_engine`/`opencode_engine_model`, `-t bemtevi` no comando Hermes, resumo de contexto/compactação do popup).

## v0.11.0 — botões no OpenCode Desktop e Hermes Desktop, sessão interna e cursor Skydive amarelo

- **OpenCode Desktop — botão, não comando `/`**: o plugin nativo (`~/.config/opencode/plugins/bemtevi/`) ganhou a metade GUI (`plugin.toml` na raiz, `entry = "gui/init.js"`, contrato `1.22`, capability `process`): `ctx.AddComposerPill` desenha um pill **bemtevi** acima do composer e registra o comando de paleta `bemtevi.open`. O clique chama `ctx.GetService("Process").Spawn({ program: bemteviw.exe, args: ["popup","--show","--quiet","--engine","opencode","--cwd", props.directory], detached: true })` — sem terminal — e o popup roda uma sessão interna do OpenCode (`opencode run --pure --format json --dir ... --session/--continue`). `bemtevi setup opencode --write` grava o caminho do executável em `gui/init.js` e **remove** os comandos antigos `commands/bemtevi*.md` e `command/bemtevi*.md`; `--mcp` legado continua instalando os comandos.
- **Hermes Desktop — botão, não comando `/`**: o plugin nativo ganhou `desktop/plugin.js` (chip **bemtevi** na `STATUSBAR_AREAS.right` + comando na paleta `PALETTE_AREA`) e backend `dashboard/manifest.json` + `dashboard/plugin_api.py` (`POST /api/plugins/bemtevi/open`, montado pelo gateway em `/api/plugins/bemtevi/`). O backend resolve o `$HERMES_HOME` pelo próprio caminho do plugin, aceita `cwd`/`profile` e lança `bemtevi popup --show --quiet --engine hermes --hermes-home <perfil> --cwd <pasta>` destacado/sem console; o popup roda uma sessão interna do Hermes no perfil (`hermes chat -Q --format stream-json -s bemtevi`, `--resume`). O plugin não registra mais `/bemtevi-popup`; `setup hermes --write` instala o botão em `<raiz>/desktop-plugins/bemtevi/` e `$HERMES_HOME/desktop-plugins/bemtevi/` e remove a pasta legada `bemtevi-popup/` **e** a entrada órfã em `plugins.enabled`.
- **Contexto e handoff no popup**: novas opções `bemtevi popup --engine opencode --cwd <dir>` e `--engine hermes --hermes-home <perfil> --cwd <dir>`; se já houver um popup rodando, o cliente envia `open <payload>` pelo canal de controle (base64 JSON) e o `PopupChat._apply_open_context` troca motor/contexto, zera sessões internas (OpenCode/Hermes/Claude) e traz a barra para frente. `EngineRun` aceita `env_extra` para passar `HERMES_HOME` ao filho `hermes`. `popup_control("status")` agora informa `cwd` e `hermes_home`.
- **Cursor Skydive amarelo**: `core/annotations.py::_make_cursor` virou uma seta amarela `#FFD60A` com glow em camadas, contorno escuro, brilho e anel de pouso pulsante; o caminho usa `glide_curve` (novo em `core/stream.py`): ease-in-out cúbico a 120 Hz com leve arco perpendicular, terminando exatamente no alvo. `core/act.py::smooth_move` e `drag_at` agora usam easing in-out + arco + `timeBeginPeriod(1)` com espera até o deadline (120 Hz, sem jitter de `sleep(12ms)`), padrões `overlay.cursor_ms=260` e `safety.smooth_mouse_ms=190`; `Executor` emite cursor também em `drag` em background. Marcador de cursor na captura (`native/bemtevi-core/src/capture.rs` e fallback `core/screen.py`) mudou de laranja para amarelo `(255,214,10)`; binário `bemtevi-core.exe` recompilado.
- **Docs**: `README.md`, `README.en.md`, `docs/opencode-setup.md`, `docs/hermes-setup.md` reescritos para botão/sessão interna/contexto e cursor amarelo; removidas referências a `/bemtevi*` como entrada padrão no OpenCode/Hermes (mantidas só no modo MCP legado).
- **Testes**: 238 testes passando; novos testes para `glide_curve`/`ease_in_out_cubic`, para o caminho easing/curvo de `smooth_move` e para a limpeza de `plugins.enabled`; testes de setup OpenCode/Hermes atualizados para botão/remoção de comandos.

## v0.10.0 — native plugins: bemtevi inside Hermes Desktop and OpenCode (Claude Code stays skill + MCP)

- **Hermes Agent / Hermes Desktop → native plugin** (`plugins/bemtevi/`): registers `bemtevi_observe`, `bemtevi_act`, `bemtevi_run_task`, `bemtevi_task_status`, `bemtevi_stop`, `bemtevi_set_mode`, `bemtevi_models`, `bemtevi_confirm`, `bemtevi_popup` as **native Hermes tools** (toolset `bemtevi`) plus `/bemtevi-popup`, with screenshots returned in Hermes' multimodal envelope. **No `mcp_servers` block needed**. `bemtevi setup hermes --write` installs it, enables it with `hermes plugins enable bemtevi`, removes the legacy `bemtevi-popup` plugin and migrates the old `mcp_servers.bemtevi` entry out of `config.yaml` (backup `.yaml.bak`). The plugin bridges to one `bemtevi mcp` child with a sanitized environment (strips Hermes' Python 3.14 `PYTHON*`/`__PYVENV_LAUNCHER__` so the bemtevi 3.12 tool venv launches cleanly).
- **OpenCode (CLI + Desktop) → native plugin** (`~/.config/opencode/plugins/bemtevi/`, or `.opencode/plugins/bemtevi/` with `--project`): one package that works with both loaders OpenCode 1.19 uses — **V2** (`id` + `setup(ctx)` via `ctx.tool.transform`, loaded by the Desktop/server from the global plugins dir) and **V1** (`server()` hooks with zod tools, loaded by `opencode run` via the `plugin` entry). It registers the same 9 `bemtevi_*` tools directly in OpenCode's tool registry (one `bemtevi mcp` bridge child, screenshots as file attachments), enforces `mode="guide"` for `/bemtevi-guia` sessions, and starts the floating bar through the bridge. `bemtevi setup opencode --write` removes the old `mcp.bemtevi` / `mcp.servers.bemtevi` entry from `opencode.json(c)` (backup `.bak`, comments/other keys preserved).
- **Claude Code (closed source) → skill + MCP** unchanged (`bemtevi setup claude-code --write`).
- Legacy MCP mode remains available with `bemtevi setup hermes --mcp --write` / `bemtevi setup opencode --mcp --write`.
- Bundled plugin sources live in `src/bemtevi/resources/plugins/{hermes,opencode}/bemtevi/` (inside the wheel).
- Docs: rewrite of `docs/hermes-setup.md` + `docs/opencode-setup.md`, README “where it runs” wording updated.
- Tested live: Hermes 0.20.x plugin → native `bemtevi_observe` + `bemtevi_act` (guide callout) in a fresh Hermes home; OpenCode 1.19.6 → native `bemtevi_observe` + `bemtevi_act` with image attachment in the tool result.

## v0.9.0 — 2026-12-21 — “Skydive mode”: Rust core, live stream, hands-on takeover, guardrails

### Native Rust core (`native/bemtevi-core`, packaged in the wheel)
- New `bemtevi-core.exe` sidecar (JSON-lines stdin, framed binary stdout): GDI capture, area-average downscale,
  cursor marker, JPEG encode (`jpeg-encoder`), 96×54 luma thumb diff, UIA tree (`FindAll(Subtree)` + lazy
  property reads), monitors/foreground/z-order windows, focus, change-gated live stream and self-bench.
- Python client `bemtevi/core/native.py`: one daemon per process, auto-restart on failure, event listeners,
  `BEMTEVI_NATIVE=auto|0|1`, `BEMTEVI_CORE` override, graceful shutdown, `doctor` status.
- Wired into `core/screen.py` (capture, monitors, JPEG diff), `core/uia.py` (enumerate + validate),
  `core/windows.py` (foreground/list/focus). Pure-Python fallback stays when the binary is missing/disabled.
- `bemtevi bench --compare [--stream] [--json]` compares Python vs native and measures real stream fps.
- `scripts/build-native.ps1`, CI Rust build/test on Windows, wheel bundles `bemtevi/resources/bin/bemtevi-core.exe`.

### Live perception (“Skydive mode”)
- `core/stream.py`: RAM-only `FrameRing` (evicted by `stream.ring_s`), momentum decay (`stream.quiet_s`),
  `LiveFrameSource` (native change-gated stream when available, Python capture thread otherwise),
  `compose_strip` (before/after filmstrip) and `glide_positions` (cursor path).
- Live engine: adaptive upstream pacing — idle keyframes + motion bursts capped by the provider
  (`realtime.screen_mode`, `screen_fps`, `screen_active_fps`, `screen_keyframe_s`, `screen_quality`).
  `max_video_fps`: Gemini 2, Qwen 2, OpenAI 0. `observe_screen`/`act` return `motion` info.
  `FakeRealtimeBackend` now accepts video (`supports_video=True`, `max_video_fps=30`) and records frames/cancels.
- Dive planner: after a reactive screen change the next turn gets a **MOTION STRIP** (2 frames side by side:
  before → now) as a second image part (`planner.motion_strip`, `motion_strip_tile_w`), plus prompt guidance for
  progress bars/loading. `user_message()` accepts `extra_images`.

### Hands-on takeover (user input always wins)
- `Runtime` now wires the global hook activity callback: physical mouse/keyboard during a Dive task or Live
  session pauses the agent (`human_paused`), shows “pausado — você está no controle”, and listens for
  “continuar”/typed text/▶ to resume. Esc×2 / stop clears everything.
- `DiveRunner.pause()/resume()`: freezes between plan lines, cancels the rest of the plan, re-observes after
  resume and injects a `USER UPDATE` telling the planner the human acted. `Executor.pause_check` aborts in-flight
  actions. `RealtimeSession.pause_for_human()/resume()`: drops audio/frames, invalidates `#N` refs, sends
  `response.cancel` to OpenAI/Qwen backends, and `act` returns `paused_by_user`/`wait_for_user`.
- `voice.intents.resume_intent()` for “continuar”, “pode continuar”, “retoma”, “segue”, “resume”…
- Popup: registers takeover listener, pauses Live, shows chips, resumes on typed text/“continuar”, clears on stop.

### Safety guardrails (deterministic)
- Enter/Ctrl+Enter/Alt+S after a composed text burst (≥ `safety.send_text_min_chars`, same window, 3 min) now
  requires confirmation with an excerpt of the typed text in the capsule.
- `shift+delete`, `ctrl+enter`, `alt+s` added to risky keys; `Delete` in Explorer asks; drag onto trash/risky
  targets asks; `open` denies shells/system tools, dangerous schemes and shell metacharacters, and confirms
  mailto/tel/file/dangerous extensions.
- Typed-text guard: API keys/tokens/private keys are hard-denied (pattern name only, never the secret);
  destructive shell text is hard-denied; text containing line breaks asks for review.
- `Executor` now reports real `self_elevated` from `winapi`; `safety.max_actions` and `safety.max_runtime_s` are
  enforced by `DiveRunner` (journal `limit` event, status failed with reason).
- Expanded risky words: allow/permitir/sempre permitir/confiar/run anyway/executar assim mesmo/encaminhar/responder/
  confirmar envio.

### Overlay agent cursor
- `overlay.cursor = auto|always|off`: visible click-through cursor sprite glides to targets (classic arrow + amber
  dot + “bemtevi” tag) in `core/annotations.py`; emitted for `point`/`callout`/`circle`/`highlight` annotations
  and for background actions / `always` mode. Excluded from captures.

### Fixes
- Config round-trip: `None` values are no longer persisted as `""` (old configs with `planner.temperature = ""`
  no longer crash with `could not convert string to float`).
- Fake realtime backend records streamed video/cancels for offline tests.

### Docs / research
- `docs/research/competitors-deep-dive.md` — how Freefall, DeskDive, iCode Dive and Opensky are built (ideas only,
  no code copied) + adoption matrix.
- `docs/research/skydive-video-breakdown.md` — claim-by-claim teardown of “OpenAI Skydive Explained in 10 Mins”
  with the status of each idea in bemtevi.
- `docs/benchmarks.md` + raw JSON; `scripts/smoke_mcp.py` real MCP smoke test (OpenCode ↔ Hermes ↔ any MCP client).

### Tests
- New: `test_stream.py`, `test_takeover.py`, `test_policy_extra.py`, `test_motion_strip.py`, `test_agent_cursor.py`,
  `test_native.py` (Windows, skips when the binary is absent), Rust unit tests in `capture.rs`.
