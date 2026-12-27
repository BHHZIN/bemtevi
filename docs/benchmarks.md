# Histórico dos testes do Bemtevi

> Estes ensaios registram versões, ambientes e métodos diferentes. A comparação oficial da RC12 ou da v1 com Skydive e Freefall ainda não foi executada. Veja o [protocolo proposto](comparison-protocol.md).

Em 27/12/2026, o [teste de tarefas diárias no Windows](daily-windows.md) comparou entrada
em segundo plano no Writer, no Calc e no Edge com o backend Computer Use do Hermes.

Em 26/12/2026, o [teste de desenho e arrasto no Windows](paint-comparison.md) mediu o
Bemtevi e o driver do Hermes por MCP, e o cliente Windows do Freefall em uma janela privada.
As sessões artísticas do Terra usaram um adaptador próprio para JS Paint.

Local, reproducible measurements. **No Skydive multiplier claims** — only bemtevi's own numbers, commands and
the caveats that come with them. Raw JSON: [`docs/benchmarks/2026-12-21-native-v0.9.0.json`](benchmarks/2026-12-21-native-v0.9.0.json).

## Não lançado (2026-12-23) — core nativo: captura WGC e input SendInput

- `native/bemtevi-core`: captura **WGC opt-in** (`backend: "wgc"`) com sessão D3D11/frame-pool cacheada por monitor, e comandos de input `input_move/click/scroll/key/type` via **SendInput** (`input.rs`), expostos no protocolo e no cliente Python (`NativeCore.input_*`, com testes em `tests/test_native_input.py`).
- Medição GDI vs WGC (1920×1080 → 1280×720 JPEG q72, 25 execuções cada): captura p50 **19,19 → 8,37 ms** e p95 **20,39 → 9,04 ms** (~2,3× nos dois), roundtrip p50 23,98 → 13,25 ms / p95 27,49 → 16,31 ms; encode ~4,5 ms nos dois. JSON bruto: `docs/benchmarks/2026-12-23-native-wgc-gdi.json`; tabela e instruções em `native/bemtevi-core/README.md`.
- Limite honesto: WGC é opt-in com fallback GDI e depende de D3D11/composição; UIA COM já existia no core. O polling restante pode virar evento `FrameArrived` num próximo passo.

## v0.23.1 (2026-12-23) — cursor com brilho amarelo, conflito de cliques e gato no Paint real

- **Cursor**: o ponteiro azul-marinho continua; o brilho passou de ciano para **amarelo/dourado** (halo `rgba(255,196,70)`, rim `rgba(255,208,102)`, fallback Tk `#ffd36b`). Nenhum fps novo foi medido nesta release (a mudança é só de cor); os números da v0.23.0 (146,4/150,4; 145 sob carga do Tk; 1 Toplevel) continuam sendo a referência.
- **Hermes CU Bench v2 (`draw_cat` no MS Paint real)**: 1 trial em 2026-12-23, `--no-micro`: **1/1 sucesso, rubrica 8/8** (`paint-cat-raster-v1`), **118,52 s**, **20 chamadas de modelo / 19 de ferramenta**, **$0,0784** estimado; artefato `docs/benchmarks/artifacts/draw_cat_f175a832db98.png` e JSON/MD `docs/benchmarks/2026-12-23-hermes-cu-draw-cat-v2.json/.md`. **Não é maçã-com-maçã** com o Hermes PR #173479 (Excalidraw, Linux X11, Astra Low, 132,1 s / 18 chamadas / $0,785) nem paridade com o Skydive; a rodada v1 de 2026-12-22 (gato em canvas local, 23,13 s / 8 chamadas) fica como histórico em [`docs/hermes-bench.md`](hermes-bench.md).
- **Conflito com cliques do humano**: cliques/arrasto/roda físicos no monitor do agente contam como atividade mesmo com `mouse_takeover=False`; `safety.human_quiet_ms=250`, `safety.human_guard_max_wait_ms=800`; coberto por `tests/test_click_conflict.py` e `tests/test_hooks_scope.py`.
- **Suíte**: 484 testes passando, `ruff` limpo; wheel `bemtevi-0.23.1-py3-none-any.whl`.

## v0.23.0 (2026-12-23) — cursor azul-marinho (~146 fps), multi-monitor e Hermes CU Bench

- **Cursor**: novo ponteiro azul-marinho com brilho ciano (Pillow RGBA + `UpdateLayeredWindow`), sem rótulos e sem ondas/anel/ripple/halo. `micro_cursor` (`evals/reflex_bench.py`): **146,4 fps** (143,4 ms, 140 ms window), **150,4 fps** (166,3 ms, 160 ms), **145,0 fps** sob carga do Tk (callback a cada 6 ms), **1 Toplevel** após 1/2/6 movimentos, 2º movimento contínuo do 1º alvo. Na v0.22.0 eram 125,7/125,2 fps (125 sob carga); antes do cursor persistente o teto era ~65 fps e uma janela por ação.
- **Multi-monitor**: cena real com 2 monitores 1920×1080 (A `(0,0)`, B `(-1920,0)`): Notepad fixado em A + janela Tk em primeiro plano em B → `WindowsDesktop.observe(target_hwnd=notepad)` devolveu `pinned=True`, monitor A, `human_foreground=Tk`; `type #2 "cowork teste 123"` digitou via `WM_CHAR` no Notepad **sem roubar foco**; caminho de foco físico real devolveu o foreground à janela humana (`focus path 789`, 14 caracteres no Notepad, foco restaurado). Testes unitários: `test_affinity`, `test_desktop_affinity`, `test_hooks_scope`, `test_co_work`, `test_executor_cowork`.
- **Hermes CU Bench mirror** (`evals/hermes_cu_bench.py`, 1 trial/tarefa, `deepseek-v4.1-flash-fast`, OpenCode 1.19.6): `returns` 17,07 s / 6 chamadas; `browser_editor` 16,38 s / 6; `spreadsheet` 11,59 s / 5; **3 escritório 45,04 s / 17 chamadas / $0,022**; `draw_cat` **23,13 s / 8 chamadas** (canvas local, rubrica 8/8). Números publicados do Hermes PR #173479 (Astra Low, Linux X11 privado): 3 escritório **159,4 s / 37 chamadas / $0,989**; gato **132,1 s / 18 chamadas** (Excalidraw). **Não é maçã-com-maçã**; ver [`docs/hermes-bench.md`](hermes-bench.md) e o JSON `2026-12-22-hermes-cu-deepseek-v4.1-flash-fast.json`. Micro de driver nosso (3 cliques + releitura UIA, 6 amostras): p50 **1 571,0 ms** (cliques 1 515,8 + UIA 53,2), não ponta a ponta.

## Reflex Bench v0.22.0 (2026-12-22) — before × after × fast + cursor humano-rápido + pré-observação

Benchmark local próprio (`evals/reflex_bench.py`) com 3 tarefas determinísticas num app HTML local
(janela real de navegador no monitor secundário): `seq` (8 números em ordem crescente + CONCLUIR),
`form` (3 campos exatos + ENVIAR), `pick` (7 frutas entre 12 botões + CONFIRMAR). 2 repetições × 3 perfis
com sessão nova por execução, harness reforçado (handshake `ready`, título exato + primeiro plano antes
do motor, vigia que mata o motor se a janela sumir, cleanup só da árvore do navegador lançado):
**18/18 execuções válidas**, 6/6 sucesso em cada perfil.

- `before` = v0.20.2 (prompt/plugin antigos, sem contexto enxuto, 1ª ida de `bemtevi_observe`, `deepseek-v4.1-flash` esforço padrão).
- `after` = `deepseek-v4.1-flash` low + contexto enxuto + **pré-observação anexada no prompt** (`opencode run -f` screenshot 1280 + elementos `#N`, sem o 1º `observe`).
- `fast` = igual ao `after` com **`opencode-go/deepseek-v4.1-flash-fast`**.

| Métrica (6 execuções/perfil) | before (v0.20.2) | after (flash + preobs) | fast (flash-fast + preobs) | Melhor vs before |
|---|---:|---:|---:|---:|
| Sucesso | 6/6 | 6/6 | 6/6 | — |
| Resposta-ação p50 / média (ms) | 2911 / 3264 | 2786 / 2823 | **1196 / 1266** | **−58,9% / −61,2% (2,43× / 2,58×)** |
| TTFT p50 / média (ms) | 2112 / 2362 | 2018 / 2112 | **1117 / 1067** | **−47,1% / −54,8%** |
| Passos/tarefa (média) | 5,0 | **3,17** | 3,83 | −36,6% (after) |
| 1ª ação p50 / média (ms) | 3941 / 3824 | 5656 / 6181 | **3443 / 3561** | −12,6% p50 (fast) |
| Tokens de raciocínio (6 execuções) | 2983 | 2670 | **2352** | −21,2% |
| Tempo/tarefa p50 / média (s) | 23,5 / 24,8 | **15,1** / 18,2 | 15,4 / **16,3** | **−35,7% p50 / −34,3% média** |
| Contexto final p50 (input + cache read) | 11 981 | 9 713 | 9 849 | −18,9% |

- **Pré-observação**: captura ~82–87 ms; o 1º turno vira `bemtevi_act` direto (sem `bemtevi_observe`). Com `deepseek-v4.1-flash` a imagem no 1º turno encarece a 1ª ação (5656 vs 3941 ms) mas economiza uma rodada (passos 5,0→3,17; tempo médio −26,6%). Com `flash-fast` até a 1ª ação cai (3443 ms) e a resposta-ação despenca para ~1,2 s.
- **Matriz de TTFT** (`evals/ttft_bench.py`, [`docs/benchmarks/2026-12-22-ttft-models.json`](benchmarks/2026-12-22-ttft-models.json), n=3, max_tokens=8): `gpt-6-luna` 572 ms (texto; imagem não testada); **`deepseek-v4.1-flash-fast` 608 ms (texto) / ~690 ms (com imagem sintética)**; `claude-haiku-5-5` 791 ms; `qwen3.8-flash` 1137 ms; `deepseek-v4.1-flash` low 1130 ms (texto) / ~1743 ms (imagem); `glm-5.3-flash` 1234–1414 ms. Prompt de ~4 KB não penaliza; imagem adiciona ~80–600 ms.
- **Cursor** (`micro_cursor`): movimento `human_fast` = **minimum-jerk** + **lei de Fitts** pelo tamanho do alvo + leve arco + feedback de pressão (0,88× + anel) + `SetWindowPos` nativo. **125,7 / 125,2 fps** (140/160 ms), **125 fps sob carga do Tk**, **1 única Toplevel em 7 movimentos**, continuidade do alvo anterior confirmada. Mecanismo antigo (nova janela por ação + `after(8)`): teto ~65 fps e 1 janela por movimento.
- **Legenda** (microbench de 4 374 caracteres): antes 3,1% visível → autofit **100%**; redraw 5,1 → 6,6 ms/quadro.
- **Skydive**: a OpenAI publica em OSWorld 2.1 **17×/26×** na resposta e **~5,5×** no tempo/tarefa (2 min vs 11 min, GPT-6.1 Terra, acurácia "similar" sem %). Nosso melhor perfil (`fast`) chega a **2,4–2,6× na resposta** e **~1,5× no tempo/tarefa** vs nosso v0.20.2 — avanço grande sobre a v0.21.1 (1,13–1,18×), mas ainda longe do múltiplo do Skydive e **não comparável em absoluto** (modelo fechado, 108 tarefas longas vs 3 tarefas curtas locais).
- **Dive (piloto, 1 trial × 3 tarefas, `--max-turns 24`)**: 3/3 nos dois pilotos — Dive+`flash` p50 11,4 s / resposta 2516 ms (4,33 turnos, 13,67 comandos); Dive+`flash-fast` p50 25,5 s / resposta 1550 ms (7,67 turnos, 18,33 comandos). Amostra mínima e sem vencedor claro frente ao OpenCode `fast`; JSONs `2026-12-22-dive-pilot-v0.22.0.json` e `2026-12-22-dive-fast-pilot-v0.22.0.json`.
- **Servidor quente `opencode serve --attach`**: descartado (CLI 1.19.6 perde eventos SSE no modo attach). **Live/realtime**: sem chave Gemini/OpenAI/Qwen nesta máquina, só backend `fake:` offline — não medido.
- Dados brutos: [`docs/benchmarks/2026-12-22-reflex-v0.22.0.json`](benchmarks/2026-12-22-reflex-v0.22.0.json); rodadas anteriores: `2026-12-22-reflex-v0.21.1.json` (12/12) e `2026-12-22-reflex-v0.21.0.json` (1 falha de harness documentada). Reproduza com:
  `uv run python evals/reflex_bench.py --trials 2 --profiles before,after,fast --tasks seq,form,pick --timeout 150 --out docs/benchmarks/2026-12-22-reflex-v0.22.0.json`.

## Benchmarks anteriores — native core v0.9.0 (2026-12-21)

## Machine / method

- Windows 11 Pro build 26300, AMD Ryzen 7 9800X3D, 47 GB RAM, 2× 1920×1080 monitors (primary at 0,0).
- 1280 px capture width unless noted, JPEG quality 72, cursor marker on, `observe` includes UIA (`max_elements=120`).
- `bemtevi bench -n 12 --compare --json` → pure-Python path (`BEMTEVI_NATIVE=0`) and the Rust core
  (`bemtevi-core 0.9.0`, GDI `BitBlt` + area-average downscale + `jpeg-encoder`) measured back to back.
- Stream measured with the native core in `mode="all"` for 2 s per setting (every frame a real capture + JPEG).
- UIA timing depends heavily on the foreground app and on how many elements it exposes.

## Results (ms, p50 / p95)

| Stage | Python path | Rust core (`bemtevi-core`) |
|---|---:|---:|
| Capture (GDI/DIB + downscale to 1280×720) | 51.0 / 70.9 (mss + Pillow, includes JPEG) | **25.9 / 27.3** |
| JPEG encode (1280×720, q72, ~152 KB) | — (inside capture) | **8.0 / 8.7** |
| Capture + JPEG total | 51.0 / 70.9 | **34.1 / 35.2** |
| UIA tree (`max_elements=120`) | 35.0 / 81.5 (light Notepad window) | 175.1 / 193.7 (Chromium window, 72 elements) |
| Full `observe()` (capture + UIA + windows) | 88.9 / 181.6 | see raw JSON (UIA dominates) |

UIA is the variable stage: on the light Notepad window the Python path measured 35 ms; on a heavy Chromium/X
window both paths take 100–300 ms (the native core skips offscreen/unnamed nodes early with `FindAll(Subtree)` +
lazy `GetCurrentPropertyValue`). The UIA pair above is **not** like-for-like: different windows were in front.

### Live stream (`bemtevi-core stream_start`, every frame captured + JPEG-encoded)

| Target | Width × height | Quality | Measured fps | Frame time p50 / p95 |
|---:|---|---:|---:|---:|
| 30 fps | 768 × 432 | 68 | **30.1 fps** (61 frames in 2.03 s) | 28.0 / 33.5 ms |
| 30 fps | 960 × 540 | 66 | **29.9 fps** (60 frames in 2.01 s) | 28.4 / 36.6 ms |
| 15 fps | 1280 × 720 | 72 | **15.0 fps** (30 frames in 2.01 s) | 35.6 / 45.4 ms |

The Live engine does **not** send 30 frames/s to the model. Local capture runs at up to 30 fps; upstream pacing is
adaptive and provider-capped (idle keyframes + motion bursts, `max_video_fps`: Gemini 2, Qwen 2, OpenAI Realtime 0
in this adapter; the offline `fake:` backend accepts up to 30 fps so tests can exercise the stream).

### Real Dive task (planner loop, `opencode-go:deepseek-v4.1-flash`, mode auto, native core)

Goal: “Abra o Bloco de Notas (notepad) e escreva exatamente: Ola! bemtevi 0.9 com nucleo Rust e stream ao vivo. Depois pare.”

- Result: **done** in 4 turns / 4 commands (`open notepad` → `focus "Untitled - Notepad"` → `type #2 "…"` → `done`), 2 reactive replans.
- `open`/`focus`/`type` all passed the policy gate in `auto`; the typed text was verified on screen by the planner.
- Observation clocks inside the run: capture **33–44 ms**, UIA **133–741 ms**, 120 → 33 elements as the window simplified.
- Planner TTFT: **1.87–2.30 s** per turn; first action = first line (single-line plans).

## UI / input feel (v0.12.0)

Reference: Skydive's "fast mode" in the xQc stream (`docs/research/skydive-xqc-stream-analysis.md`): model speed and mouse
speed maxed out, "Okay, you're very fast. I like it." (11:29), plus the on-screen typewriter response bubble. Measured locally
on Windows 11 with Python timing loops (mouse sends stubbed only for the glide/type measurement; sleep/1 ms timers real):

| Metric | v0.11.1 | v0.12.0 (measured) | Notes |
|---|---|---|---|
| Pointer glide 120 px | 190 ms fixed | **85 ms** (computed 90 ms) | `glide_duration_ms`: 68 + 0.18 × distance, clamp 70–190 ms |
| Pointer glide 400 px | 190 ms fixed | **132 ms** (computed 140 ms) | short hops snap, long jumps stay readable |
| Pointer glide 1000 px | 190 ms fixed | **182 ms** | cap `safety.smooth_mouse_ms` 190 |
| Click hold | 0 ms (same SendInput batch) | **12 ms** separated down/up | more reliable for apps that ignore zero-hold clicks; same total as before |
| Drag (short path) | ~590 ms (190 + 50 + 320 + 40) | **~300–360 ms** | pre-glide 90 ms + 20 ms + 200–360 ms + 20 ms |
| Type 100 chars | 1500 ms (15 ms/char) | **1220 ms** (12 ms/char, ~82 cps) | abortable mid-string on takeover; config `safety.type_interval_ms` |
| `press ctrl+s` | ~43 ms | **~26 ms** | hold 18 ms, 4 ms modifier sleeps, no duplicated keyup |
| Scroll 3 notches | ~110 ms | **~60 ms** | 12 ms settle + 16 ms/notch |
| Overlay cursor glide default | 260 ms | **160 ms** | `overlay.cursor_ms` |
| Popup event pump while busy | 40 ms ticks | **16 ms ticks** + delta coalescing | text/status/cursor latency |
| OpenCode engine prepare (warm) | copies plugin dir each turn (cold ~17 ms+) | **2.7 ms** (stamp cache) | `prepare_opencode_engine` |
| RemoteHud per HUD message | 2 connections + 1 status probe | 1 connection after first (4 s fast path) | status probe skipped while popup alive |

Live verification (popup with `BEMTEVI_CAPTURE_DEBUG=1` for screenshots, engine OpenCode in bemtevi mode): presence orb window
`150×80` at top-center while busy; caption window grows from `185×42` to full width with typewriter caret; `bemtevi_act` produced
a dark callout with amber badge + amber cursor pill, and the engine used `bemtevi_observe`/`bemtevi_act` (not open-computer-use).
The response bubble and orb are independent topmost Tk Toplevels, excluded from captures in normal mode and click-through.

## Reproduce

```powershell
uv sync --extra dev
uv run bemtevi bench -n 12 --compare --json
uv run bemtevi bench --compare            # human-readable, includes native stream
cargo test --release  --manifest-path native/bemtevi-core/Cargo.toml
cargo build --release --manifest-path native/bemtevi-core/Cargo.toml
```

## Caveats / honest limits

- GDI `BitBlt` from the desktop costs ~12–20 ms on this machine (some displays/remote sessions are slower). The
  native core removes Python/Pillow overhead and gets capture+JPEG to ~34 ms at 1280×720; a
  `Windows.Graphics.Capture`/DXGI path is the next step (tracked in `docs/research/competitors-deep-dive.md`).
- UIA cost scales with the foreground app's tree; the native path is typically 1.5–2.5× faster on heavy Chromium
  windows in our measurements, and similar on tiny windows.
- `bemtevi bench` numbers are local latency, not task success. Task success/cost numbers should be published from
  `evals/` runs separately; do not present local latency as a model-quality benchmark.
