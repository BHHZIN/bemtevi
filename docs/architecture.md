# Arquitetura

```
┌───────────────────────────── Windows 11 ──────────────────────────────┐
│  Voz: hotkey global (Ctrl+Alt+Espaço)                                  │
│    InputMonitor (WH_KEYBOARD_LL / WH_MOUSE_LL)  ── PTT, Esc×2, Enter/Esc│
│         │                                                              │
│         ▼                                                              │
│  VoiceDaemon ── Recorder (sounddevice) ── STT (faster-whisper / nuvem) │
│         │  transcrição                                                 │
│         ▼                                                              │
│  roteador: Dive loop │ OpenCode (opencode run --continue) │ Hermes │ clipboard
│         │                                                              │
│  ┌──────┴──────────────── Runtime ──────────────────────────────────┐  │
│  │ DiveRunner: goal → observação → planner (stream de linhas) →     │  │
│  │   parser → PolicyEngine → (HUD confirm) → Executor → journal     │  │
│  │                                                                  │  │
│  │ Desktop: WindowsDesktop (FakeDesktop p/ testes)                  │  │
│  │   screen.py (mss + Pillow)  uia.py (uiautomation)                │  │
│  │   act.py (SendInput)        windows.py (pywin32)                 │  │
│  │ HUD (TkHUD/NullHUD)  Journal (JSONL)  InputMonitor (hooks.py)    │  │
│  └──────────────────────────────────────────────────────────────────┘  │
│         ▲ MCP stdio (bemtevi mcp)                ▲ MCP stdio           │
└─────────┴────────────────────────────────────────┴─────────────────────┘
     Hermes Agent (skill + mcp_servers.bemtevi)      OpenCode (skill + mcp.servers.bemtevi)
```

## Módulos

| Caminho | Responsabilidade |
|---|---|
| `src/bemtevi/core/grammar.py` | Tokenizer + `parse_line` (linguagem de comandos) + `InstantGrammar` (comandos PT/EN sem modelo) |
| `src/bemtevi/core/policy.py` | `PolicyEngine`: modos, deny-list de apps, elevação, senha, palavras/atalhos de risco, `auto` vs `review` |
| `src/bemtevi/core/executor.py` | Único caminho comando → política → confirmação (pill ancorado no alvo) → `Desktop`; resolve `#N`/coordenadas; background mode opcional (`background=`); cursor do agente (glide) + anotações explícitas; co-work multi-monitor (digitação background sem roubar foco, restauração de foco, fallback físico adiado) e `ActionResult.target` para o journal |
| `src/bemtevi/core/desktop.py` | `WindowsDesktop`: `observe(target_hwnd=…)` (captura do monitor + UIA da janela fixada ou do app em foco, ignorando o próprio popup; grava `pinned`/`human_foreground`; orçamento de tempo), `restore_foreground`, `validate_element`, ações de baixo nível com popup click-through (`_with_passthrough`) durante cada clique/tecla |
| `src/bemtevi/core/{screen,uia,act,windows,winapi}.py` | Captura/JPEG com marcador de cursor, árvore UIA compacta, SendInput (mouse/teclado/unicode), janelas/foco/`open`, `own_ui_pids`/`app_foreground_window`/`app_window_below_popup`/`set_popup_clickthrough` (ignorar e atravessar o próprio popup), DPI/elevação |
| `src/bemtevi/core/background.py` | Background/own-cursor lane: padrões UIA (Invoke/Toggle/SelectionItem/ExpandCollapse/Legacy/ValuePattern) + `SendMessageTimeoutW`/`PostMessage` (`WM_CHAR`, `WM_LBUTTON*`/`WM_*DBLCLK`, `WM_MOUSEWHEEL`, `WM_KEY*`), alvo top-level em Chromium/Electron, `ControlFromPoint` só com a janela no topo; nunca move o cursor |
| `src/bemtevi/core/hooks.py` | Hooks globais de teclado/mouse: PTT, `Esc`×2, Enter/Esc da confirmação, timestamp de atividade física com **escopo de monitor** (`scope_fn`; ignora eventos injetados e, em co-work, entrada no outro monitor) |
| `src/bemtevi/core/affinity.py` | `MonitorAffinity`: pin janela/monitor do agente, regras de rebind (segue foreground só no monitor fixado ou mesmo PID), TTL, `input_in_scope`, `observe_with_affinity` |
| `src/bemtevi/core/overlay.py` | `TkHUD`: pill de status no monitor da janela ativa, confirmação ancorada no alvo com contagem regressiva (botões + Enter/Esc + voz), anotações via `AnnotationLayer` (`core/annotations.py`: balões `callout`, `point`, `circle`/`rect`/`highlight` e o cursor persistente em camada Win32; sem halo/ripple/anel/rótulos automáticos; coordenadas absolutas em monitores com x/y negativos), excluído da captura (`BEMTEVI_CAPTURE_DEBUG=1` inclui nas capturas de debug) |
| `src/bemtevi/core/hermes_profile.py` | Detecta o perfil Hermes ativo (explícito → `HERMES_HOME` concreto → `Hermes/active-profile.json` do Desktop → `active_profile` fixo → padrão → mais recente), resolve escolha fixada nas Configurações (`home_for_profile`, `profile_choices`, `sync_preference_from_disk`) e alimenta o seletor de perfil do `SetupApp` |
| `src/bemtevi/core/speed.py` | Perfis de velocidade `fast`/`normal`/`slow` (`speed.profile`): escalas de glide/cursor/drag/digitação/clique/scroll/tecla e legenda; `sync_from_disk` para o bridge MCP aplicar mudanças do popup na próxima ação |
| `src/bemtevi/core/skydive_ui.py` | `CaptionOverlay` (bolha de resposta typewriter com caret, redimensionável por alça/roda, presa abaixo da unidade mini ou topo-centro, fade com dwell e pausa no hover) + `PresenceOrb` (orbe opcional topo-centro) + `orb_frame`/`orb_badge_frame` (orbe âmbar 40 px em badge circular com alpha binário no transparentcolor) |
| `src/bemtevi/core/journal.py` | `events.jsonl` por run, métricas (`summarize_events`), `format_replay`; observações gravam `capture`/`monitor`, comandos gravam `action.target` (sem imagens) |
| `src/bemtevi/core/history.py` | Camada de leitura do Console: resumo de runs, busca (`search_runs`), passos legíveis (`human_step`/`build_steps`), mapeamento para a prévia (`map_to_canvas`) |
| `src/bemtevi/core/remote_hud.py` | `RemoteHud`: ponte dos servidores MCP para o app flutuante (status/anotações/logs/confirmação pelo canal TCP autenticado; abre o app no primeiro uso; fallback TkHUD) |
| `src/bemtevi/onboard.py` · `src/bemtevi/ui.py` | `SetupApp`: wizard de primeiro uso (`bemtevi onboard`) e Configurações (`bemtevi settings`); modo embutido (`parent=..., embedded=True`, `on_close`, `on_saved`) usado dentro do popup pela engrenagem ⚙; temas (`midnight/aurora/daylight`), i18n pt/en/es (`tr(key)` + `tr3(pt, en, es)`, troca em Configurações → Segurança & visual → Idioma com reload ao vivo), cantos arredondados |
| `src/bemtevi/core/secrets.py` | Chaves de API protegidas por DPAPI do Windows (`secrets.dat`), carregadas no ambiente na inicialização |
| `src/bemtevi/console.py` | `ConsoleApp` (Tk): histórico pesquisável, lista de passos, prévia esquemática e replay somente-leitura |
| `src/bemtevi/core/consent.py` | Consentimento por provedor/host (`consent.json`) |
| `src/bemtevi/brain/loop.py` | `DiveRunner`: turnos, streaming de linhas, verificação de `done`, barge-in, guardas, limites |
| `src/bemtevi/brain/decider.py` | `LocalDecider` (heurísticas) / `ChatDecider` (`chat:provedor:modelo`) |
| `src/bemtevi/brain/prompts.py` | Prompt do planejador + mensagem de cada turno |
| `src/bemtevi/brain/providers/*` | `OpenAICompatProvider` (SSE, retries, catálogo), `OllamaProvider`, `FakeProvider`, `registry` (specs, cache, auto-effort) |
| `src/bemtevi/runtime.py` | Junta tudo, gerencia tarefas em background (`Task`/`snapshot`), consentimento, `run_goal` |
| `src/bemtevi/mcp_server.py` · `src/bemtevi/app_ui.py` | Servidor MCP (stdio) com as ferramentas `bemtevi_*` (inclui `bemtevi_popup`), autostart da barra (`popup.autostart`) e **MCP App** (`bemtevi_app`, `ui://bemtevi/app.html`) com botões que controlam a barra dentro do OpenCode Desktop |
| `src/bemtevi/popup.py` | `PopupChat`: barra flutuante estilo Skydive (Tk + Pillow), spawn por `pythonw` (`_gui_python`) sem console — composer autoexpansível, engrenagem ⚙ na barra do chat e na pílula mini (`mini_settings_btn`/`gear_icon`) abrindo a tela de Configurações embutida (`_open_settings`/`_close_settings`), drawer de conversa acima, bolhas/chips, confirmação ancorada, voz PTT, motores Dive/OpenCode/Hermes/Claude Code/Live, ícone próprio na barra de tarefas/bandeja, servidor de controle local (`--show/--ask/--transcript/new/reveal/expand/settings/speed`) |
| `src/bemtevi/core/proctree.py` | `kill_tree` (Toolhelp32 + `TerminateProcess`, netos primeiro) protegendo o PID do popup (`popup.json`) e o processo atual; `descendants_from_map`; usado por `EngineRun.stop()` para o botão Parar matar shim `.CMD` + motor + bridge MCP |
| `src/bemtevi/engines.py` · `src/bemtevi/bar_ui.py` | `HermesStreamParser`, `OpenCodeStreamParser`, `ClaudeCodeStreamParser` (`claude -p --output-format json`, `--continue`), builders de comando, `EngineRun`; `bar_ui`: superfícies arredondadas/ícones/orbe antialiased (Pillow) |
| `src/bemtevi/realtime/{protocol,backends,audio,session}.py` | Motor Live: protocolos WebSocket (Gemini Live, OpenAI Realtime, Qwen-Omni), backend fake, áudio PCM (sounddevice), frames ~1 fps e ferramentas `observe_screen`/`act` via Executor/política |
| `src/bemtevi/voice/*` | `Recorder`, `stt` (local/nuvem), `tts` (SAPI), `VoiceDaemon` (PTT → STT → roteador multi-agente), `OverlayVoice` (voz no MCP/TkHUD: wake word, sim/não, steer, parar), `intents` (respostas de confirmação compartilhadas) |
| `src/bemtevi/agents.py` | Builder do CLI headless do Claude Code (`claude -p --continue`) para o roteamento de voz |
| `src/bemtevi/integrations.py` | `setup hermes|opencode|claude-code`, snippets MCP, status/doctor |
| `skills/bemtevi/SKILL.md` | Skill (OpenCode/Hermes/Claude Code): regras, ferramentas, linguagem de comandos, segurança |

## O Dive loop em detalhe

1. `Runtime.run_goal(goal)` checa a **gramática instantânea** (`InstantGrammar.match`) com o ponteiro atual; se casar, executa os comandos direto pelo `Executor` **sem chamar modelo**.
2. Senão, exige consentimento do provedor e cria o planejador (`create_provider(planner_spec)`) e o decisor.
3. `DiveRunner.run()`:
   - `observe()` inicial (captura + UIA) → evento `observation`.
   - Para cada turno (até `planner.max_turns`):
     - monta `system` (gramática/regras) + `user` (objetivo, turno, modo, atualizações de voz, resumo da observação, histórico, screenshot JPEG);
     - `stream_chat(...)` e `iter_stream_lines(...)`: cada linha completa vira `Command` e é executada na hora (até `max_lines_per_turn`);
     - `Executor.execute`: política → confirmação (pill) → ação → `ActionResult`; tudo vai para o `events.jsonl` e para o histórico do próximo turno;
     - `say` → HUD (e TTS opcional); `point/circle/highlight` → overlay; `done` → (se decider não for local) verifica com o decisor e encerra; `fail` → encerra como falha;
     - nova fala (barge-in) → `_wake` interrompe o stream atual e entra como `USER UPDATES` no próximo turno;
     - ao fim do turno: `planner_turn` com `ttft_ms`, `total_ms`, `first_action_ms`, `lines`, `usage`/`allowance`; nova observação para o próximo turno.
   - `finish()` grava `run_end` + `run.json`.

### Relógios e métricas (`bemtevi replay --json`)

- `observation`: `capture_ms` (mss + Pillow + JPEG), `uia_ms`, tamanho da imagem, nº de elementos.
- `planner_turn`: `ttft_ms` (requisição → 1ª linha), `first_action_ms` (requisição → 1º comando não-`say`), `total_ms`, `lines`, `usage`, `allowance` (OpenCode Go devolve `usage.opencode`).
- `command`: `decision.verdict`, `action.ms` (inclui espera de confirmação), `ok/denied/dry_run/detail`.
- Resumo: p50/p95 por etapa, contagens de ok/negados/dry-run/confirmações.

## Popup (Dive Bar), motores, voz do overlay e Console

```
bemtevi popup [--engine dive|opencode|hermes|live] [--background] [--expanded] [--no-listen] [--mute]
   │
   ├─ Tk root (overrideredirect, topmost, WDA_EXCLUDEFROMCAPTURE):
   │    pílula (padrão): ⠿ 🐦 bemtevi ● <estado curto> [🎤][▾][✕]  (380 px, 1 linha)
   │    expansível: + chips [Dive][OpenCode][Hermes][Live] + transcript + status + ＋nova/■parar/🔊 + entry
   │    Overlays separados: cápsula de legenda (última fala), cápsula de confirmação ancorada no alvo (Sim/Enter · Não/Esc · voz)
   │
   ├─ InputMonitor (hooks): Ctrl+Alt+Espaço = PTT, Ctrl+Alt+B = mostrar/esconder,
   │    Enter/Esc = confirmação, Esc×2 = parar tudo
   ├─ ContinuousListener (voice/continuous.py): VAD por energia → SpeechSegmenter (pré-roll 300 ms,
   │    silêncio 750 ms, máx. 15 s, parciais a cada ~1,1 s) → faster-whisper → split_wake ("oi bemtevi") →
   │    janela de continuação (8 s) / steer quando ocupado / "parar" → stop imediato
   │    parciais: comandos instantâneos completos e "parar" executam ANTES de terminar a fala
   ├─ AnnotationLayer (core/annotations.py): callout (balão escuro arredondado + selo numerado âmbar + seta + anel no alvo),
   │    point/circle/highlight/rect, cursor próprio (seta azul-marinho com brilho amarelo) e cursor_path no arrasto;
   │    aditivo até `clear`; numeração automática; excluído da captura
   ├─ Runtime(hud=popup): motor Dive → run_goal(background, on_event=cb, background_mode=self.background_override)
   │    say → legenda + fala (TTS) + transcript; action → chip; note/error → chip/bolha; done → fim do turno
   ├─ EngineRun(Hermes): hermes chat -Q --format stream-json -s bemtevi [--resume sid] --query=...
   │    parser → text_delta (bolha em streaming), tool, result (sessão/tokens), exit → legenda + TTS
   ├─ EngineRun(OpenCode): opencode run --format json [--session sid|--continue] [--dir cwd] "texto"
   │    parser tolerante → text_delta, tool, error, exit (captura sessionID p/ continuar)
   ├─ RealtimeSession (motor Live, realtime/): WS (Gemini/OpenAI/Qwen/fake) ⇄ áudio PCM (sounddevice)
   │    + frames da tela ~1 fps (quando suportado) + tool calls observe_screen/act → Executor/política
   │    eventos → popup (transcrições, chips, interrupção/barge-in, status) e closed
   └─ servidor TCP 127.0.0.1 (popup.json com pid/porta/token): show/hide/toggle/quit/ask/transcript/status
```

- **Voz no overlay/MCP** (`voice/overlay_voice.py`): `run_mcp` inicia `OverlayVoice` quando `voice.always_listen`
  e `voice.overlay` estão ligados, há HUD com confirmação e **nenhum popup em execução** (um dono do microfone).
  Usa o mesmo `ContinuousListener`/`split_wake`/`intents` do popup: responde confirmação pendente
  (`hud.confirm_pending()`/`resolve_confirm`), redireciona tarefa Dive ativa (`inject_user_update`), para com “parar”
  e lança `run_goal(background=True)` em “oi bemtevi, …”. Diagnóstico só em stderr (stdio do MCP limpo).
- **Confirmação ancorada**: `Executor` calcula `anchor` do alvo e chama `hud.ask_confirm(..., anchor=)`; `TkHUD` e
  `PopupChat` usam `anchored_pill_position` (abaixo do alvo ou acima, preso ao monitor do alvo). `TkHUD` mostra
  contagem regressiva e dica de voz; `PopupChat` mantém a cápsula e aceita “sim”/“não” pela escuta contínua.
- **Background mode**: `Executor.use_background()` resolve `background=` → `executor.background_override` →
  `desktop.background`; ações chamam `*_background` do desktop (UIA + mensagens de janela) e, se
  `desktop.background_fallback=true`, repetem no modo clássico. `focus`/`open` continuam em primeiro plano.
- **Console** (`core/history.py` + `console.py`): lê `runs/*/events.jsonl` + `run.json`; `build_steps` gera passos
  legíveis com `capture`/`monitor`/`target`; a UI Tk tem busca, lista de runs/passos, canvas de prévia e playback
  somente-leitura (`--print`/`--json`/`--list` funcionam sem janela).

- Single instance: `popup_control` fala com a instância em execução; `ensure_popup` espera a nova instância responder
  antes de retornar (evita spawn duplo). O popup também recusa iniciar se já existir outro respondendo.
- **Loop reativo**: no motor Dive, depois de cada ação que muda a tela (abrir janela/menu/diálogo, enviar, trocar de
  app) o harness cancela o resto do plano e reobserva antes do próximo turno (`planner.reactive`, `planner.change_threshold`);
  ações negadas/falhas também disparam replanejamento imediato. Por isso o prompt do planejador pede: aja primeiro,
  encerre o turno logo após ações que mudam a tela, não empilhe `wait` + cliques às cegas.
- **Feedback na tela**: o cursor próprio desliza até `#N` (sem anel/ripple/halo automáticos) e a pílula mostra o
  status em português (`clicando em "Salvar"…`).
- **Início antecipado (popup, mãos livres)**: parciais de fala disparam comandos instantâneos ou “parar” na hora e podem
  iniciar uma tarefa provisória no planejador (`voice.early_start`); a fala final chega como atualização
  (“complemento da fala…” / “fala completa…”). `speech_start` durante o TTS interrompe a fala do agente (barge-in) e
  eleva o limiar do microfone (`voice.barge_in`, `voice.barge_in_rms`) enquanto o agente fala.
- **Memória do chat Dive**: o popup passa os últimos 6 turnos (`CONVERSA RECENTE`) ao planejador e limpa em `＋ nova`.
- O popup é o HUD do motor Dive: `ask_confirm` mostra a cápsula flutuante; `Enter/Esc` físicos chegam pelos hooks;
  `annotate` desenha os balões/destaques no `AnnotationLayer`.
- TTS (SAPI em thread própria, com `stop_speaking()` para barge-in) e escuta contínua usam o mesmo worker de STT com
  lock; `--mute` desliga a fala.

## Decisões de design

- **Streaming de linhas, não JSON**: menos tokens, primeira ação mais cedo, e o parser tolera lixo de markdown.
- **Híbrido visão + UIA**: o modelo vê a imagem e uma lista compacta `#N`; `#N` é revalidado antes de agir (nome/papel/posição). Sem UIA útil (apps de canvas), coordenadas da imagem funcionam.
- **Coordenadas em espaço de imagem**: toda observação carrega `capture` (retângulo na tela) e `image_size`; o mapeamento é linear e funciona mesmo com downscale/recorte (private mode).
- **Hooks para o que o Tk não garante**: Windows pode negar `SetForegroundWindow` para um processo em segundo plano; por isso Enter/Esc da confirmação, PTT e `Esc`×2 vêm dos hooks globais. Os botões do pill funcionam com clique físico sempre.
- **Sem SDKs de vendor**: todos os provedores são HTTP fino via `httpx` (fácil de auditar e trocar).
- **Injeção marcada**: todo input do agente usa `SendInput` (flag de injetado); o monitor de input ignora eventos injetados para detectar atividade física.

## v0.9.0 — núcleo nativo, stream ao vivo, takeover e cursor

```
┌─────────────────────────────── Python (mesmo cérebro) ───────────────────────────────┐
│ brain/loop.py  DiveRunner ── pause()/resume(), MOTION STRIP (extra_images), limites   │
│ realtime/session.py  RealtimeSession ── _stream_loop (pacing adaptativo), pause/resume│
│ runtime.py  Runtime ── human_paused, request_takeover()/resume(), monitor.on_activity  │
│ core/executor.py ── policy → pause_check/abort_check → ação → cursor/feedback          │
│ core/stream.py ── FrameRing (RAM) · LiveFrameSource · compose_strip · glide_positions  │
│ core/native.py ── NativeCore (singleton por processo, auto-restart, listeners)         │
└───────────────▲──────────────────────────────────────────────▲────────────────────────┘
                │ JSON-lines (stdin)                            │ frames [u32 total][u32 hlen][JSON][blob]
┌───────────────┴────────────── bemtevi-core.exe (Rust) ───────┴────────────────────────┐
│ capture.rs  GDI BitBlt→DIB · downscale área (BGRA→BGR) · cursor · JPEG (jpeg-encoder)  │
│             thumb 96×54 · diff · jpeg_diff (zune-jpeg)                                 │
│ uia.rs      IUIAutomation FindAll(Subtree) + GetCurrentPropertyValue lazy + validate   │
│ windows.rs  monitores (EnumDisplayMonitors) · foreground/z-order · foco · elevação     │
│ stream.rs   thread de captura: fps 0.2–30, mode all|changes, threshold, private follow │
│ server.rs   ping/info/capture/uia/validate/focus/jpeg_diff/stream_start|stop/bench      │
└─────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Fallback**: sem o binário (ou `BEMTEVI_NATIVE=0`) `screen.py`/`uia.py`/`windows.py` usam `mss`/Pillow/`uiautomation`/pywin32 e `LiveFrameSource` captura em Python; os testes unitários rodam sempre no caminho Python (`tests/conftest.py` força `BEMTEVI_NATIVE=0`; `tests/test_native.py` liga o núcleo explicitamente).
- **Pacing do Live**: `realtime.screen_mode=adaptive` (padrão) — keyframes em repouso (`screen_fps`, padrão 1 fps), rajadas quando `FrameRing.motion()` está ativo (`screen_active_fps`, limitado por `max_video_fps` do protocolo), keyframe forçado a cada `screen_keyframe_s`; `fixed` mantém taxa constante. O `FakeRealtimeBackend` aceita vídeo (`max_video_fps=30`) e grava `video`/`cancels` para testes offline.
- **Motion strip**: depois de uma ação reativa que muda a tela, `DiveRunner` compõe `compose_strip([antes, agora])` e envia como segunda imagem (`extra_images`) no próximo turno, com nota `MOTION STRIP anexado…` no texto do usuário.
- **Takeover**: `hooks.on_activity` (entrada física; injetados são filtrados) → `Runtime.request_takeover()` → pausa `DiveRunner` (para entre linhas, cancela o resto do plano, reobserva ao retomar com `USER UPDATE`), pausa `RealtimeSession` (para frames/áudio, limpa `obs`/refs `#N`, `send_cancel()` → `response.cancel` em OpenAI/Qwen) e notifica listeners (popup mostra chips). `Executor.pause_check` aborta ações em voo. `Runtime.resume()` retoma; `voice.intents.resume_intent` reconhece “continuar/retoma/segue/resume”.
- **Cursor do agente**: `Executor._cursor_item()` emite `{"kind":"cursor", x, y, from_x, from_y, ms, press}` (sem rótulo; camada Win32 `UpdateLayeredWindow` sobre uma única Toplevel Tk, click-through, `NOACTIVATE`, `WDA_EXCLUDEFROMCAPTURE`, seta azul-marinho com **brilho amarelo** (v0.23.1), animada por `CursorGlide`/minimum-jerk+Fitts, inclinação suave e squash de clique sem anel) em anotações, ações background/own e com `overlay.cursor=always`. `overlay.cursor=off` desliga. Feedback automático (halo/ripple/ring/key/scroll/type/trail) foi removido; ficam anotações explícitas e a pílula de confirmação. Cliques/roda físicos no monitor do agente contam como atividade (pausa/aborta) e há janela de silêncio/adiamento (`safety.human_quiet_ms`/`human_guard_max_wait_ms`); fallback físico aborta com movimento físico do mouse.
- **Monitor affinity**. `MonitorAffinity` mantém o alvo na troca de monitor. A política padrão preserva o mouse e o teclado físicos mesmo sem um alvo fixado. `desktop.own_cursor_fallback=never` e o antigo `auto` adiam entradas recusadas. Para detalhes de `focus`, `open`, `rebind`, `always` e restauração de foco, veja [entrada em segundo plano](background.md).
- **Guardrails**: `PolicyEngine` ganhou `secret_patterns`/`shell_patterns` (bloqueio duro na digitação, sem ecoar o segredo), quebra de linha (confirma), Enter/Ctrl+Enter/Alt+S após rajada de `type` no mesmo foco (`Executor._typed_burst`, `safety.send_text_min_chars`), `shift+delete`/Delete no Explorer, drag para lixeira/alvo de risco, `open_deny`/extensões perigosas/esquemas, `PolicyDecision.excerpt` na cápsula; `DiveRunner._limit_reason()` aplica `safety.max_actions`/`max_runtime_s`.
- **Bench**: `bemtevi bench -n N --compare [--stream] [--json]` → Python puro vs núcleo; `docs/benchmarks.md` publica os números com método e ressalvas.

## v0.10.0 — plugins nativos (Hermes Desktop + OpenCode) e Claude Code via skill/MCP

```
Hermes Agent / Desktop                         OpenCode (CLI 1.19+ / Desktop)
  plugins/bemtevi/                               plugins/bemtevi/ (um pacote, dois loaders)
    plugin.yaml                                    package.json exports "." -> index.js
    __init__.py                                    index.js default { id, setup(ctx) }   <- V2 (Desktop/servidor)
      register(ctx):                               index.js default.server()             <- V1 (opencode run / plugin)
        9x ctx.register_tool(toolset=bemtevi)      ctx.tool.transform(editor.add(...)) / hooks.tool
        /bemtevi-popup                            9 ferramentas bemtevi_* + guide forçado
      bridge (JSON-RPC stdio, env limpo)          mcp-client.js (JSON-RPC stdio, 1 filho)
              │                                             │
              └────────────► bemtevi mcp  (um filho por processo; sobe a barra flutuante) ◄──┘
Claude Code (fechado): skill + MCP (bemtevi setup claude-code --write) — inalterado.
```

- **Recursos no pacote**: `src/bemtevi/resources/plugins/hermes/bemtevi/` e `.../opencode/bemtevi/` (copiados pelo `setup` para `$HERMES_HOME/plugins/bemtevi/` e `~/.config/opencode/plugins/bemtevi/`).
- **Hermes**: `ctx.register_tool(...)` cria as ferramentas nativas (toolset `bemtevi`, plataformas padrão conforme `hermes plugins enable bemtevi`); `observe`/`act` retornam `{"_multimodal": True, "content": [text, image_url...]}`. O bridge remove `PYTHON*`/`__PYVENV_LAUNCHER__`/`VIRTUAL_ENV` do ambiente para o `bemtevi.exe` (venv 3.12) não herdar o venv 3.14 do Hermes, e captura stderr para diagnóstico.
- **OpenCode**: `setup opencode` instala em `~/.config/opencode/plugins/bemtevi/` (ou `.opencode/plugins/bemtevi/`), e `remove_opencode_mcp_entry()` tira `mcp.bemtevi`/`mcp.servers.bemtevi` do JSONC com backup. O loader V2 chama `setup(ctx)` e registra `editor.add({name, description, input: JSON Schema, options:{codemode:false}, execute})` retornando `{content: string | [{type:"text"}|{type:"file", uri:dataURL, mime}]}`. O loader V1 chama `server()` e devolve `{tool: {nome: tool({description, args: zod, execute})}, "tool.execute.before", ...}` com anexos `{type:"file", url:dataURL}`. `ctx.session.hook("prompt")`/`command.execute.before` detectam `/bemtevi-guia` e forçam `mode="guide"` em `bemtevi_act`.
- **Migração**: `setup hermes --write` remove `mcp_servers.bemtevi` (e o bloco vazio) do YAML e o plugin legado `bemtevi-popup`; `setup opencode --write` remove a entrada MCP; `--mcp` restaura o modo antigo. `integration_status()` ganhou `hermes_native`/`opencode_native` e o `doctor` aceita plugin nativo OU MCP.
