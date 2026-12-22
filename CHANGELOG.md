# Changelog

## v0.13.2 — pílula do mini mais enxuta, um pouco mais comprida e mais afastada do orbe

- **Geometria do mini (`popup.py`)**: novas constantes `MINI_ORB_SIZE=40`, `MINI_ORB_GAP=8` (era 4), `MINI_PILL_H=40` (era 46), `MINI_MIN_HEIGHT=88`, `MINI_CHROME_W=120`, `MINI_MIN_INPUT_PX=80`; `_mini_pill_h = max(40, _mini_h - 48)`. `_layout_card` desenha a pílula com 40 px (raio 20) em `pill_y = h - pill_h` e o orbe em `y=0`, deixando 8 px de vão (nada de PNG sobre PNG); `_main` em `y = pill_y + 6` com 28 px de altura.
- **Pílula mais magra e comprida**: `mini_input_canvas` 34 → 28 px (pack `padx=(12,2)`), janela do `mini_entry` em (2,4) 20 px, placeholder em (3,5), ícones de microfone/enviar/conversa 28 → 26 px; `_layout_mini_input` centraliza entrada/placeholder no campo de 28 px e a linha de foco âmbar fica em `h-2`. `mini_width_for_px`: base ~200 px (era 184) e crescimento em passos de 4 px até `popup.mini_width=420`; modo voz ~176 px.
- **Config/migração**: `popup.mini_height` padrão 88; `meta.schema=15`; `_migrate_legacy_config` converte `mini_height <= 90` → 88 (schema < 15) preservando valores maiores; `Config.load` roda a migração para schema < 15. `_mini_w` inicial já sai de `mini_width_for_px`.
- **Testes/versão**: `test_mini_pill_width_hugs_the_input` cobre as constantes (40/8/40/88), base 200 px, meio 256, máximo 420, voz 176 e largura máxima configurável; `test_mini_mode_defaults_and_no_auto_expand` e `test_legacy_config_migration_preserves_custom_values` atualizados (88 px, schema 15, caso schema 14→15); 264 testes passando; versão 0.13.2 em pacote/plugins; wheel `bemtevi-0.13.2-py3-none-any.whl`.

## v0.13.1 — orbe flutuante idêntico ao ícone da barra de tarefas (sem anéis/barras pretas extras)

- **`core/skydive_ui.py::orb_badge_frame`**: reescrito para usar a mesma geometria/cores de `bar_ui.app_icon` (ícone da barra de tarefas): disco `pal["BAR"]` com anel âmbar `width=max(ss, 0.045*S)`, orbe radial de 14 camadas (raio 0.31·S, deslocado para baixo-direita no sombreado), highlight especular e rim no accent do estado (âmbar ocioso/trabalhando, `#ff7a45` ouvindo, branco confirmando, verde ok, vermelho erro, cinza pausado). Respiração sutil (`phase`: escala do orbe ±2,5% e accent +4% claro no pico). Máscara circular binária no final (pixels fora do disco = chave `BAR_SHADOW`) para manter borda limpa em qualquer fundo; removidos o anel cinza e o brilho escuro extras que pareciam barras pretas ao redor da bola. `mini_orb_canvas` continua 40×40 com `orb_badge_frame(40, ...)`.
- **Testes/versão**: asserção extra em `test_orb_badge_frame_flattens_edges_on_key` (anel âmbar na borda + orbe aceso no interior, além dos cantos na chave); 264 testes passando; versão 0.13.1 em pacote/plugins; wheel `bemtevi-0.13.1-py3-none-any.whl`.

## v0.13.0 — mini chat Skydive: orbe em cima + pílula minúscula que cresce com o input, aparece no hover/clique, legenda ajustável e sem anotações pinadas

- **Mini chat reformulado (`popup.py`, `bar_ui.py`, `core/skydive_ui.py`)**: `popup.mini=true` vira padrão. Unidade flutuante móvel = **orbe âmbar (badge circular 40 px via `orb_badge_frame`, fora do card, sem fringe no `-transparentcolor`)** em cima + **pílula de conversa minúscula** (46 px de altura; largura inicial ~184 px calculada por `mini_width_for_px`) embaixo. Campo de texto sem borda interna (estilo OpenAI), botões circulares de microfone/enviar (28 px) e novo `bar_ui.chat_icon` (balão de fala) que abre a barra grande com o drawer de histórico; onda animada de 6 barras no lugar do campo enquanto ouve/transcreve; linha de foco âmbar; placeholder `Digite…`.
- **Só dois modos: mini ou Conversa expandida (`popup.py`)**: removida a barra compacta intermediária (780×124) e o botão `mini` do cabeçalho (`btn_mini = None`; sobrou `Recolher` no cabeçalho da conversa expandida). `_enter_mini`, `_set_expanded(False)` e `_set_mini(True)` colapsam direto para o orbe; `_set_mini(False)` e o ícone de balão (`_mini_open_chat`) abrem a conversa expandida; `_set_mini(False)` não mostra mais barra compacta. A janela expandida abre para cima a partir da borda inferior do orbe (`_place`, prev mini); ao recolher sem arrastar, o orbe volta exatamente ao topo/centro anterior (`_mini_anchor`/`_bar_placed_pos`); se a janela grande foi arrastada, o orbe nasce no rodapé/centro dela. `_apply_open_context` (handoff de botão, harness compacto) colapsa para o mini e abre a pílula focada; `Esc` no mini com a pílula aberta colapsa a pílula primeiro (segundo `Esc` esconde o orbe). `--expanded` ou `popup.mini=false` inicia na conversa expandida. Testes `test_two_modes_only_mini_or_expanded_no_compact_bar` e `test_enter_mini_restores_orb_anchor_when_bar_not_dragged`.
- **Hover/click para revelar**: `_mini_open`/`_mini_hover`/`_mini_pinned` + polling no tick do orbe (`_mini_poll_pointer`, 90 ms) e `<Enter>` no orbe: colapsado vira só o orbe 40×40; passar o mouse abre a pílula; clicar fixa e foca o input; arrastar move; sair (vazio e sem foco), clicar fora (FocusOut) ou `_hide` colapsa de volta. `_set_mini_open` redimensiona a janela mantendo o orbe ancorado (centro x / topo y fixos em `_place`); posição salva como centro x + topo do orbe (`bar_center`, `_save_position`/`_restore_position`).
- **Pílula acompanha o input**: `_update_mini_width` mede o texto (ou o placeholder/status) com a fonte do campo e cresce em passos de 4 px até `popup.mini_width` (420, máximo configurável), encolhendo ao apagar; `_set_mini_open` já abre no tamanho certo; `popup.mini_height=90` (orbe 40 + folga 4 + pílula 46).
- **Legenda presa à unidade mini**: `CaptionOverlay(anchor_fn=...)` + `_caption_anchor`/`_refresh_caption_anchor` posicionam a bolha de resposta logo abaixo do orbe (colapsado) ou da pílula (aberta), centralizada e seguindo o arrasto; na barra grande fica no topo-centro e some (`hide_now`) quando o drawer expande para não cobrir o transcript; `_engine_caption_stream` não duplica legenda com o drawer aberto. `CaptionOverlay` ganhou redimensionamento interativo (alça no canto: largura 240–1100 px; vertical = fonte 11–28 px; roda do mouse = fonte; modo largura fixa após redimensionar), pausa do fade no hover, persistência em `popup.caption_width`/`popup.caption_font_px` e reaplicação da fonte no item de texto.
- **Sem anotações pinadas por padrão**: `overlay.annotations="off"` (default) — `_apply_annotate` filtra `callout`/`point`/`rect` (texto de callout vai para a legenda) e mantém apenas o feedback transitório de ação (ripple/halo/HUD/rótulo do cursor); `overlay.annotations="on"` restaura o comportamento antigo. `overlay.presence="off"` (default; o orbe agora vive no mini chat) e `overlay.cursor_ttl_s=1.2`.
- **Config**: `popup.mini=true`, `popup.mini_width=420` (largura máxima da pílula), `popup.mini_height=90`, `popup.caption_font_px=15`, `overlay.annotations="off"`, `overlay.presence="off"`, `overlay.cursor_ttl_s=1.2`; `meta.schema=14` + `_migrate_legacy_config` (schema <13: presence auto→off, cursor_ttl_s 4.0→1.2, mini false→true; schema <14: mini_height ≤100→90; nunca sobrescreve valores explícitos e grava o schema novo).
- **Correções**: mini não posicionava a janela no arranque quando `popup.mini=true` (early return de `_set_expanded(False, first=True)` agora chama `_place`); `_caption_anchor` usa `_pos` (winfo_x/y atrasam durante arrasto); legenda não fica mais sobre o drawer grande.
- **Testes/versão**: 264 testes passando (`test_mini_pill_width_hugs_the_input`, `test_orb_badge_frame_flattens_edges_on_key`, `test_mini_collapses_to_orb_and_reveals_on_hover_or_click`, `test_caption_attaches_under_mini_pill_and_recenters_when_free`, `test_caption_anchor_under_mini_chat`, `test_legacy_config_migration_preserves_custom_values`, `test_pinned_annotations_off_routes_callout_to_caption_and_drops_markers`, `test_caption_stream_skips_when_expanded_drawer_visible`, `test_mini_collapses_to_orb_and_reveals_on_hover_or_click`, `test_two_modes_only_mini_or_expanded_no_compact_bar`, `test_enter_mini_restores_orb_anchor_when_bar_not_dragged`); versão 0.13.0 em pacote/plugins; wheel `bemtevi-0.13.0-py3-none-any.whl`.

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
