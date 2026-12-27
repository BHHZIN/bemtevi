# Hermes CU Bench 0.23.0 · benchmark v2 — 2026-12-23T01:59:05-0300

Modelo: `opencode-go/deepseek-v4.1-flash-fast` · OpenCode 1.19.6 · monitor 1920x1080 · tarefas draw_cat · trials 1

## Hermes PR #173479 (publicado) x nosso espelho local

| Tarefa | Hermes padrão (pub.) | Hermes PR #173479 (pub.) | Nosso (sucesso, tempo, chamadas modelo, custo) |
|---|---:|---:|---|
| 3 escritório (total) | 191.3s / $1.218 | 159.4s / $0.989 | — |
| returns | 59.0s / $0.364 | 40.4s / $0.288 | — |
| browser_editor | 61.1s / $0.413 | 61.3s / $0.324 | — |
| spreadsheet | 71.2s / $0.441 | 57.8s / $0.377 | — |
| draw_cat | 337.3s / $1.383 | 132.1s / $0.785 | 1/1 · 118.5s (n=1) · 20.0 chamadas · $0.0784 |

## Nosso resumo

Tempo: valor único quando n=1; p50 somente quando n>1. Timeouts são contabilizados à parte.

| Tarefa | Sucesso | Tempo (s) | Motor (s) | Chamadas modelo (média) | Ferramentas (média) | Passos (média) | Tokens (total) | Custo (média) | Timeouts |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| draw_cat | 1/1 | 118.5s (n=1) | 120.8s (n=1) | 20.0 | 19.0 | 19.0 | 178039 | $0.0784 | 0 |

## Execuções

| # | Tarefa | Trial | Sucesso | Tempo (s) | Motor (s) | Chamadas modelo | Ferramentas | Tokens (in/out/rea) | Custo | Erro |
|---:|---|---:|---|---:|---:|---:|---:|---|---:|---|
| 1 | draw_cat | 0 | True | 118.52 | 120.81 | 20 | 19 | 151434/1970/24635 | $0.0784 |  |

## Artefatos

- draw_cat t0: PNG `docs/benchmarks/artifacts/draw_cat_f175a832db98.png`

_Hermes CU Bench v2 (schema 0.2.0). Espelho local das formas de tarefa do Hermes Agent PR #173479, NÃO comparação maçã-com-maçã: modelo (deepseek-v4.1-flash-fast vs gpt-6.3-astra low), harness (OpenCode + plugin bemtevi vs Hermes CLI com 17 toolsets), SO (Windows 11 vs Linux X11 privado), fixtures (app HTML local determinístico vs Excalidraw/Chrome/editor/Calc; draw_cat em Microsoft Paint real) e número de trials diferem. task_time_s = prompt/engine launch -> estado final (servidor local nas tarefas de escritório; PNG salvo pelo Paint no draw_cat); model_calls = respostas do assistente (SQLite do OpenCode; fallback eventos JSON); cost_usd = custo estimado do OpenCode (SQLite/eventos), quando disponível; o micro de driver é métrica interna do nosso Executor (3 cliques + re-leitura UIA), não latência de modelo nem ponta a ponta. Driver: PR body reports backend JSON read medians (not end-to-end): GTK full 5,487 bytes / 37.7 ms, query 2,589 / 35.9 ms; Chrome full 13,493 / 1,094.9 ms, query 4,640 / 906.8 ms. The 654 ms -> 38 ms driver-latency figure from earlier notes was not found in the PR body, comments or computer-use docs on 2026-12-22 and is therefore not used as a baseline._
