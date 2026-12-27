# Hermes CU Bench — o que o Hermes Agent publicou (PR #173479) e o nosso espelho local

> Registro histórico. As versões e condições deste documento não representam uma comparação oficial da RC12 ou da v1. [Protocolo de comparação](comparison-protocol.md).

Pesquisa e medição em **2026-12-22/23**. Fontes primárias: o corpo do PR
[`NousResearch/hermes-agent#173479`](https://github.com/NousResearch/hermes-agent/pull/173479)
("feat(computer-use): speed up desktop tasks and reduce model costs in ordinary chats", merged
2026-12-20), a documentação de computer-use do Hermes
(`hermes-agent.nousresearch.com/docs/user-guide/features/computer-use`) e o código local instalado
do Hermes (somente leitura).

> **Foco atual: `draw_cat` no Microsoft Paint real (v2).** A v2 do harness também endureceu as três
> tarefas de escritório (`returns` 10 linhas com exceções de nível/prazo/valor; `browser_editor`
> 12 faturas com rolagem e Total = Subtotal − Desconto; `spreadsheet` 8 linhas, 6 células em branco
> com fórmulas), mas a rodada limpa dessas tarefas ficou para depois — aqui documentamos a rodada
> oficial do gatinho no Paint e mantemos a rodada v1 completa como baseline histórico.

## 1. O que o Hermes publicou no PR #173479

### Método (como o próprio PR descreve)

- **Chat comum** (`hermes chat`), todos os **17 toolsets padrão**, sem flag de seleção de ferramenta;
  **GPT‑6.3 Astra Low** (`gpt-6.3-astra`, low) na mesma rota de assinatura.
- Desktops **Linux X11 privados 1280×900**, perfis limpos, aprovações automáticas; **1 trial por
  build e por tarefa** (algumas execuções concorrentes); custo é **equivalente de API estimado**.
- Fixtures do conjunto original: **Excalidraw**, Chrome, editor de texto e Calc.

### Números publicados (chat comum, Astra Low)

| Tarefa | Hermes padrão | PR atualizado | Chamadas de modelo | Custo (padrão → PR) |
|---|---:|---:|---:|---:|
| Returns queue | 59,0 s | **40,4 s** | 11 → 9 | $0,364 → $0,288 |
| Browser → editor | 61,1 s | **61,3 s** | 13 → 14 | $0,413 → $0,324 |
| Spreadsheet | 71,2 s | **57,8 s** | 11 → 14 | $0,441 → $0,377 |
| **Total 3 escritório** | **191,3 s** | **159,4 s** | 35 → 37 | $1,218 → $0,989 |
| **Draw a cat (Excalidraw, 6 min)** | **337,3 s** | **132,1 s** | 18 → 18 | $1,383 → $0,785 |

- Gato: mesmo referencial, Excalidraw, sem importar arquivo/traçar/acessar canvas; cenas editáveis
  reabertas depois com **15 objetos editáveis** e geometria/cores conferindo. O PR também publicou
  uma suíte de 10 tarefas (503,4 → 453,3 s, 45/45 estados finais verificados) e leituras de backend
  (GTK/Chrome) que **não** são ponta a ponta; a nota "654 ms → 38 ms" não foi encontrada no PR e
  não é usada como baseline.
- **Limitações que o PR admite**: 1 trial por tarefa/build, fixtures privadas Linux X11, modelo
  fechado, custo estimado; não é a v1.0.8 final nem paridade Windows/macOS.

## 2. O nosso espelho local (`evals/hermes_cu_bench.py` v2)

App determinístico para escritório (`127.0.0.1`, janela Brave/Chrome/Edge `--app` no monitor
secundário) e **Microsoft Paint real** para o desenho. Motor real: **OpenCode** + plugin nativo
bemtevi (perfil `fast`: `opencode-go/deepseek-v4.1-flash-fast`, `--variant low`, pré-observação
anexada ao prompt), config isolada como no `evals/reflex_bench.py`.

| Tarefa | v2 | Correção automática |
|---|---|---|
| `returns` | 10 pedidos, tabela com rolagem, política com exceções de nível (VIP/Padrão), prazo (30/45 dias) e valor (> $500) | tabela de roteamento exata no SALVAR |
| `browser_editor` | 12 faturas com rolagem (INV-2087 perto do fim), editor com 5 campos, Total = Subtotal − Desconto (%) | campos normalizados no SALVAR |
| `spreadsheet` | 8 linhas (7 produtos + Frete), 6 células amarelas vazias (qtd/preço/desconto), fórmulas de total/subtotal/frete/TOTAL GERAL | células + valores calculados pelo JS no SALVAR |
| `draw_cat` | **Microsoft Paint real** (`mspaint.exe`) com `drawing.png` 1000×700 aberto do disco e referência (gato laranja/preto/rosa) numa janela Tk estática sem navegador ao lado; o modelo desenha à mão com `drag` e salva com Ctrl+S | `paint_cat_task.grade_cat_image` (raster, `paint-cat-raster-v1`): tinta/enquadramento, cabeça contornada/preenchida, 2 orelhas pontudas acima, 2 olhos compactos alinhados, nariz entre/abaixo, ≥2 bigodes laterais por lado, ≥2 cores visíveis significativas, layout; **PNG salvo + screenshot do Paint** em `docs/benchmarks/artifacts/` |

**Detalhes do `draw_cat` no Paint (`evals/paint_cat_task.py`, `evals/hermes_cu_bench.py`)**:

- `PaintCatSession` gera `drawing.png` em branco, abre no `mspaint.exe`, posiciona a janela no
  monitor secundário (`1900×1080` → Paint 1180×1032 à esquerda, referência 330×400 à direita),
  confirma via UIA `canvas_rect`/`1000 × 700px` e garante primeiro plano; nenhuma janela/processo
  pré-existente do usuário é tocada; `close()` encerra só o que foi criado.
- A referência é uma janela Tk estática, borderless, topmost, `WS_EX_NOACTIVATE|TRANSPARENT`
  (click-through) e sem relação com navegador. O vídeo do teste mostrou Paint + referência juntos.
- `PaintInputGuard` recomputa `GetForegroundWindow()==hwnd` e `WindowFromPoint` antes de cada
  clique/arrasto/atalho; `Ctrl+S` salva no próprio PNG (sem diálogo) e o arquivo é lido do disco.
- **Cursor próprio no desenho**: quando o app ignora mensagens sintéticas (`drag_background`
  detecta WinUI/Paint e falha rápido em vez de retornar sucesso falso), o `Executor` usa o fallback
  físico guardado, **esconde o cursor do Windows durante a ação** (`core/cursor_hide.py`, restaura
  no fim) e anima o cursor do bemtevi por um caminho contínuo (`CursorPath`/`cursor_path` no
  overlay, minimum-jerk) — o humano vê o cursor do bemtevi desenhando, não o ponteiro do sistema.
- **Rubrica** (8 critérios, todas booleanas): `ink` (tinta entre 0,6% e 45% do canvas, bbox entre
  1% e 88% — aceita gato grande mas não rabisco de tela inteira), `head` (cobertura de setores do
  contorno/preenchimento), `ears` (2 orelhas pontudas acima, separadas), `eyes` (2 componentes
  escuros compactos, mesma altura, separação/centro), `nose` (cluster compacto distinto do corpo
  entre/abaixo dos olhos), `whiskers` (≥2 traços quase horizontais saindo para fora do rosto em
  cada lado), `colors` (≥2 cores não-brancas com área significativa), `layout` (orelhas acima dos
  olhos, nariz abaixo, bigodes laterais).
- Testes: `tests/test_paint_cat_task.py` (57) cobrem gatos sintéticos bons (contorno, preenchido,
  hachura, descentrado, escalas, cores diferentes, 3 bigodes, etc.) e ruins (rabisco, pontos,
  faixas, uma cor, sem orelhas/olhos/nariz/bigodes, segundo pontinho de cor, tela inteira).

## 3. Resultados medidos

### `draw_cat` v2 — Paint real (2026-12-23, 1 trial)

Rodada: `uv run python evals/hermes_cu_bench.py --tasks draw_cat --trials 1 --no-micro --out docs/benchmarks/2026-12-23-hermes-cu-draw-cat-v2.json --md docs/benchmarks/2026-12-23-hermes-cu-draw-cat-v2.md`
(Modelo `opencode-go/deepseek-v4.1-flash-fast`, OpenCode 1.19.6, monitor secundário 1920×1080,
Paint em `[-1920,0,-740,1032]`, canvas UIA `[-1830,233,-830,933]`.)

| Métrica | Valor |
|---|---:|
| Sucesso (rubrica) | **1/1 · 8/8 critérios** |
| Tempo até o PNG salvo (`task_time_s`) | **118,52 s** |
| Processo do motor inteiro (`engine_s`) | 120,81 s |
| Chamadas de modelo / ferramentas | **20 / 19** |
| Tokens (input / output / raciocínio) | 151 434 / 1 970 / 24 635 |
| Custo estimado OpenCode | **$0,0784** |
| Rubrica | ink/head/ears/eyes/nose/whiskers/colors/layout = 8/8; tinta 62 617 px (35,8% do canvas), bbox 49,8% do canvas; cores preto 8 793, laranja 53 228, rosa 548, vermelho 48 |
| Limpeza | `paint_closed`, `viewer_closed`, `leftover_hwnd=0`, sem processos sobrando |

O [desenho salvo pelo Paint](benchmarks/artifacts/draw_cat_f175a832db98.png) está disponível para inspeção.
A captura do monitor ficou local por conter outras janelas. O gato final é uma cabeça grande laranja
com contorno preto grosso, duas orelhas pontudas, dois olhos redondos, nariz rosa com boca e
bigodes dos dois lados — reconhecível e salvo direto no PNG do Paint.

**Histórico anterior (v1, 2026-12-22, navegador/canvas local, 1 trial)**: 4/4, 3 escritório em
45,04 s / 17 chamadas / $0,0222; gato em canvas HTML em 23,13 s / 8 chamadas / $0,0161 com a
rubrica antiga de zonas (que aceitava rabisco — corrigida/descartada); JSON em
[`docs/benchmarks/2026-12-22-hermes-cu-deepseek-v4.1-flash-fast.json`](benchmarks/2026-12-22-hermes-cu-deepseek-v4.1-flash-fast.json).
A v1 tinha 6 linhas/5 faturas/3 células e um gato de navegador; a v2 troca o gato por **MS Paint
real** e endurece as tarefas de escritório (rodada final limpa das 3 de escritório pendente).

## 4. Comparação honesta com o Hermes

| `draw_cat` | Hermes PR #173479 (publicado) | Nosso v2 local |
|---|---|---|
| App | Excalidraw (Linux X11 privado, 1280×900) | **Microsoft Paint** (Windows 11, 1000×700, 1920×1080) |
| Modelo | GPT‑6.3 Astra Low (fechado) | `deepseek-v4.1-flash-fast` |
| Tempo | 132,1 s | **118,5 s** (1 trial) |
| Chamadas de modelo | 18 | **20** |
| Custo estimado | $0,785 (equivalente de API) | **$0,0784** (custo estimado OpenCode) |
| Correção | cenas editáveis reabertas (15 objetos, geometria/cores) | rubrica raster 8 critérios + PNG/screenshot; sem verificação manual de 15 objetos |
| Status | 1 trial, build selecionado | 1 trial; gato salvo com Ctrl+S; limpeza ok |

**O que dá para dizer**: nesta tarefa isolada de desenhar um gato, o nosso número de tempo ficou
próximo (118,5 s vs 132,1 s) e o número de chamadas quase igual (20 vs 18), agora num app real de
desenho (Paint) em vez de canvas de navegador — o que fecha boa parte do "gap" que existia na v1
(23,1 s num canvas trivial). **O que não dá para dizer**: que "ganhamos do Hermes" — modelo, SO,
app, referência, correção (rubrica automática vs revisão de cenas Excalidraw) e amostra (1 trial)
são diferentes; o custo menor reflete o modelo barato, não eficiência comprovada.

## 5. Limitações e próximos passos

- **Não é maçã-com-maçã**: modelo, harness (OpenCode + plugin bemtevi vs CLI do Hermes com 17
  toolsets), SO (Windows 11 vs Linux X11 privado) e app (Paint vs Excalidraw) diferem.
- **Rubrica raster**: usa PIL e critérios geométricos; é mais rigorosa que a v1 e testada com
  bons/ruins sintéticos, mas não substitui um humano olhando 15 objetos editáveis. O PNG salvo é
  o artefato auditável.
- **Desempenho**: no Paint o agente usa o fallback físico guardado porque o WinUI ignora mensagens
  sintéticas; o ponteiro do Windows é escondido durante cada ação e o cursor do bemtevi segue o
  traço, mas o ponteiro real ainda é movido internamente (empréstimo). Um driver de input
  realmente background no Paint precisaria de outro mecanismo (ex.: camada de caneta virtual).
- **Ruído**: 1 trial, desktop compartilhado; a rodada de escritório v2 encontrou contenção de
  janela em reruns e será refeita separadamente. O micro de driver (3 cliques + releitura UIA,
  1 571 ms p50 na v1) é métrica interna do nosso Executor, não ponta a ponta; nesta rodada focada
  no gato não foi executado (`--no-micro`).
- **Próximo passo**: repetir `--tasks draw_cat` com mais trials e, depois, fechar a rodada limpa
  das 3 tarefas de escritório v2 para atualizar o comparativo completo.
