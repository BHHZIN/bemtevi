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
| `src/bemtevi/core/executor.py` | Único caminho comando → política → confirmação (pill) → `Desktop`; resolve `#N`/coordenadas de imagem para pixels da tela; anotações |
| `src/bemtevi/core/desktop.py` | `WindowsDesktop`: `observe()` (captura do monitor da janela em foco + UIA da janela em foco, orçamento de tempo), `validate_element`, ações de baixo nível |
| `src/bemtevi/core/{screen,uia,act,windows,winapi}.py` | Captura/JPEG com marcador de cursor, árvore UIA compacta, SendInput (mouse/teclado/unicode), janelas/foco/`open`, DPI/elevação |
| `src/bemtevi/core/hooks.py` | Hooks globais de teclado/mouse: PTT, `Esc`×2, Enter/Esc da confirmação, timestamp de atividade física (ignora eventos injetados) |
| `src/bemtevi/core/overlay.py` | `TkHUD`: pill de status no monitor da janela ativa, confirmação (botões + Enter/Esc), anotações via `AnnotationLayer` (`core/annotations.py`: balões `callout`, anéis, retângulos; coordenadas absolutas funcionam em monitores com x/y negativos), excluído da captura (`SetWindowDisplayAffinity`) |
| `src/bemtevi/core/journal.py` | `events.jsonl` por run, métricas (`summarize_events`), `format_replay` |
| `src/bemtevi/core/consent.py` | Consentimento por provedor/host (`consent.json`) |
| `src/bemtevi/brain/loop.py` | `DiveRunner`: turnos, streaming de linhas, verificação de `done`, barge-in, guardas, limites |
| `src/bemtevi/brain/decider.py` | `LocalDecider` (heurísticas) / `ChatDecider` (`chat:provedor:modelo`) |
| `src/bemtevi/brain/prompts.py` | Prompt do planejador + mensagem de cada turno |
| `src/bemtevi/brain/providers/*` | `OpenAICompatProvider` (SSE, retries, catálogo), `OllamaProvider`, `FakeProvider`, `registry` (specs, cache, auto-effort) |
| `src/bemtevi/runtime.py` | Junta tudo, gerencia tarefas em background (`Task`/`snapshot`), consentimento, `run_goal` |
| `src/bemtevi/mcp_server.py` | Servidor MCP (stdio) com as ferramentas `bemtevi_*` |
| `src/bemtevi/popup.py` | `PopupChat`: Dive Bar flutuante (Tk) — chat inline com bolhas, chips de ação, confirmação inline, voz PTT, 3 motores, servidor de controle local (single instance, `--show/--ask/--transcript`) |
| `src/bemtevi/engines.py` | `HermesStreamParser` (`hermes chat -Q --format stream-json`, `--resume`), `OpenCodeStreamParser` (`opencode run --format json`, `--session/--continue`), builders de comando, `EngineRun` (subprocesso + eventos) |
| `src/bemtevi/voice/*` | `Recorder`, `stt` (local/nuvem), `tts` (SAPI), `VoiceDaemon` (PTT → STT → roteador, barge-in) |
| `src/bemtevi/integrations.py` | `setup hermes|opencode`, snippets MCP, status |
| `skills/bemtevi/SKILL.md` | Skill (Hermes/OpenCode): regras, ferramentas, linguagem de comandos, segurança |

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

## Popup (Dive Bar) e motores

```
bemtevi popup [--engine dive|opencode|hermes] [--expanded] [--no-listen] [--mute]
   │
   ├─ Tk root (overrideredirect, topmost, WDA_EXCLUDEFROMCAPTURE):
   │    pílula (padrão): ⠿ 🐦 bemtevi ● <estado curto> [🎤][▾][✕]  (380 px, 1 linha)
   │    expansível: + chips [Dive][OpenCode][Hermes] + transcript + status + ＋nova/■parar/🔊 + entry
   │    Overlays separados: cápsula de legenda (última fala), cápsula de confirmação (Sim/Enter · Não/Esc)
   │
   ├─ InputMonitor (hooks): Ctrl+Alt+Espaço = PTT, Ctrl+Alt+B = mostrar/esconder,
   │    Enter/Esc = confirmação, Esc×2 = parar tudo
   ├─ ContinuousListener (voice/continuous.py): VAD por energia → SpeechSegmenter (pré-roll 300 ms,
   │    silêncio 750 ms, máx. 15 s, parciais a cada ~1,1 s) → faster-whisper → split_wake ("oi bemtevi") →
   │    janela de continuação (8 s) / steer quando ocupado / "parar" → stop imediato
   │    parciais: comandos instantâneos completos e "parar" executam ANTES de terminar a fala
   ├─ AnnotationLayer (core/annotations.py): callout (balão verde numerado + seta + anel no alvo),
   │    rect/point; aditivo até `clear`; numeração automática; excluído da captura
   ├─ Runtime(hud=popup): motor Dive → run_goal(background, on_event=cb)
   │    say → legenda + fala (TTS) + transcript; action → chip; note/error → chip/bolha; done → fim do turno
   ├─ EngineRun(Hermes): hermes chat -Q --format stream-json -s bemtevi [--resume sid] --query=...
   │    parser → text_delta (bolha em streaming), tool, result (sessão/tokens), exit → legenda + TTS
   ├─ EngineRun(OpenCode): opencode run --format json [--session sid|--continue] [--dir cwd] "texto"
   │    parser tolerante → text_delta, tool, error, exit (captura sessionID p/ continuar)
   └─ servidor TCP 127.0.0.1 (popup.json com pid/porta/token): show/hide/toggle/quit/ask/transcript/status
```

- Single instance: `popup_control` fala com a instância em execução; `ensure_popup` espera a nova instância responder
  antes de retornar (evita spawn duplo). O popup também recusa iniciar se já existir outro respondendo.
- **Loop reativo**: no motor Dive, depois de cada ação que muda a tela (abrir janela/menu/diálogo, enviar, trocar de
  app) o harness cancela o resto do plano e reobserva antes do próximo turno (`planner.reactive`, `planner.change_threshold`);
  ações negadas/falhas também disparam replanejamento imediato. Por isso o prompt do planejador pede: aja primeiro,
  encerre o turno logo após ações que mudam a tela, não empilhe `wait` + cliques às cegas.
- **Feedback na tela**: cada clique/digitação em `#N` desenha um anel transitório no ponto (`ring`) e a pílula mostra o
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
