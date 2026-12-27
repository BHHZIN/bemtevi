# Hermes CU Bench 0.22.0 — 2026-12-22T23:58:17-0300

Modelo: `opencode-go/deepseek-v4.1-flash-fast` · OpenCode 1.19.6 · monitor 1920x1080 · tarefas returns, browser_editor, spreadsheet, draw_cat · trials 1

## Hermes PR #173479 (publicado) x nosso espelho local

| Tarefa | Hermes padrão (pub.) | Hermes PR #173479 (pub.) | Nosso (sucesso, tempo, chamadas modelo, custo) |
|---|---:|---:|---|
| 3 escritório (total) | 191.3s / $1.218 | 159.4s / $0.989 | 3/3 · 45.1s · 17.0 chamadas · $0.0222 |
| returns | 59.0s / $0.364 | 40.4s / $0.288 | 1/1 · 17.1s · 6.0 chamadas · $0.0094 |
| browser_editor | 61.1s / $0.413 | 61.3s / $0.324 | 1/1 · 16.4s · 6.0 chamadas · $0.0074 |
| spreadsheet | 71.2s / $0.441 | 57.8s / $0.377 | 1/1 · 11.6s · 5.0 chamadas · $0.0054 |
| draw_cat | 337.3s / $1.383 | 132.1s / $0.785 | 1/1 · 23.1s · 8.0 chamadas · $0.0161 |

## Nosso resumo

| Tarefa | Sucesso | Tempo p50 (s) | Motor p50 (s) | Chamadas modelo (média) | Ferramentas (média) | Passos (média) | Tokens (total) | Custo (média) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| returns | 1/1 | 17.1 | 21.1 | 6.0 | 5.0 | 5.0 | 26427 | $0.0094 |
| browser_editor | 1/1 | 16.4 | 19.0 | 6.0 | 5.0 | 5.0 | 22338 | $0.0074 |
| spreadsheet | 1/1 | 11.6 | 15.4 | 5.0 | 4.0 | 4.0 | 15916 | $0.0054 |
| draw_cat | 1/1 | 23.1 | 39.1 | 8.0 | 7.0 | 7.0 | 36129 | $0.0161 |

## Execuções

| # | Tarefa | Trial | Sucesso | Tempo (s) | Motor (s) | Chamadas modelo | Ferramentas | Tokens (in/out/rea) | Custo | Erro |
|---:|---|---:|---|---:|---:|---:|---:|---|---:|---|
| 1 | returns | 0 | True | 17.07 | 21.14 | 6 | 5 | 25014/606/807 | $0.0094 |  |
| 2 | browser_editor | 0 | True | 16.38 | 19.01 | 6 | 5 | 21716/487/135 | $0.0074 |  |
| 3 | spreadsheet | 0 | True | 11.59 | 15.42 | 5 | 4 | 15442/367/107 | $0.0054 |  |
| 4 | draw_cat | 0 | True | 23.13 | 39.09 | 8 | 7 | 30671/1374/4084 | $0.0161 |  |

## Microbench de latência do nosso driver (não é ponta a ponta)

| Métrica | Valor |
|---|---:|
| 3 cliques + nova leitura UIA (p50 de 6 amostras) | 1571.0 ms |
| Só os 3 cliques (p50) | 1515.8 ms |
| Só a nova leitura de controles UIA (p50) | 53.2 ms |
| Cliques verificados no servidor | 18/18 |
| Controles vistos por leitura | [28, 28, 28, 28, 28, 28] |
| Erro |  |

_Espelho local das formas de tarefa do Hermes Agent PR #173479, NÃO comparação maçã-com-maçã: modelo (deepseek-v4.1-flash-fast vs gpt-6.3-astra low), harness (OpenCode + plugin bemtevi vs Hermes CLI com 17 toolsets), SO (Windows 11 vs Linux X11 privado), fixtures (app HTML local determinístico vs Excalidraw/Chrome/editor/Calc) e número de trials diferem. task_time_s = prompt/engine launch -> servidor local confirma o estado final; model_calls = respostas do assistente (SQLite do OpenCode; fallback eventos JSON); cost_usd = custo estimado do OpenCode (SQLite/eventos), quando disponível; o micro de driver é métrica interna do nosso Executor (3 cliques + re-leitura UIA), não latência de modelo nem ponta a ponta. Driver: PR body reports backend JSON read medians (not end-to-end): GTK full 5,487 bytes / 37.7 ms, query 2,589 / 35.9 ms; Chrome full 13,493 / 1,094.9 ms, query 4,640 / 906.8 ms. The 654 ms -> 38 ms driver-latency figure from earlier notes was not found in the PR body, comments or computer-use docs on 2026-12-22 and is therefore not used as a baseline._
