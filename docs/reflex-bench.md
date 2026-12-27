# Reflex Bench — o que o Skydive e os concorrentes usam, e o nosso A/B local (v0.22.0)

> Registro histórico. As versões e condições deste documento não representam uma comparação oficial da RC12 ou da v1. [Protocolo de comparação](comparison-protocol.md).

## 1. Benchmarks que Skydive e concorrentes usam (pesquisa em 2026-12-22)

| Benchmark / avaliação | Quem usa / cita | O que mede | Por que não roda direto aqui |
|---|---|---|---|
| **OSWorld 2.1** (xlang-ai; base do OSWorld 2.0, 108 tarefas longas, 31 sites próprios, mediana humana ~1,6 h) | **OpenAI Skydive** (post de lançamento, 2026-12-14; Windows anunciado em 2026-12-18) | Tempo por tarefa concluída + acurácia (binária/parcial). Skydive: **~2 min/tarefa vs 11 min** no computer use antigo do ChatGPT (mesmo GPT‑6.1 Terra); acurácia descrita como "similar", **sem % publicado**. Também mede "action response time" (ver informação nova → clicar): **17× (Default) / 26× (Fastest)** vs computer use antigo, sem ms absolutos. | Exige VMs/imagens de desktop (Ubuntu, apps reais) e runtimes de agente; o modelo do Skydive é fechado. |
| **OSWorld / OSWorld-Verified** (369 tarefas v1) | Leaderboards de computer use (Agent S3 etc.) | Sucesso binário por tarefa com verificadores próprios | Infra de VM (VMware/VirtualBox/Docker) |
| **WindowsAgentArena** (Microsoft, 154 tarefas Windows 11; WAA‑V2 141) | Pesquisa em agentes Windows (UI‑TARS‑2, CoAct‑1 etc.) | Sucesso por tarefa com verificadores no estilo OSWorld, em Windows real | Precisa de VM Windows/Azure ML; tarefas longas |
| **WebArena / AndroidWorld / ScreenSpot-Pro** | Leaderboards gerais de agentes | Web (navegação), Android (apps), grounding visual (clicar no elemento certo) | WebArena precisa de sites dockerizados; AndroidWorld precisa emulador; ScreenSpot‑Pro é só grounding em screenshots estáticas |
| **Skydive‑Arena** (MiniSkydive, pesquisa) | Comunidade acadêmica | 13 tarefas interativas de navegador, rodáveis offline; alega OSWorld‑Verified 47,5% | Outro agente/harness e outro modelo; não é o nosso motor |
| **Benchmarks próprios dos concorrentes** | Freefall (`BENCHMARKS.md`, 6 relógios por ação + 10 tarefas × 3 modelos), iCode Dive (48 tarefas de voz, relatórios datados), Opensky (`desktop-benchmarks` em Electron sandbox), DeskDive (latência X11/Windows) | Latência por etapa, sucesso/segurança por modelo, casos de ambiguidade | Cada um usa app simulado/modelo próprio; servem de método, não de placar comparável |

**Conclusão da pesquisa:** existe um benchmark externo que o Skydive usou (OSWorld 2.1), mas ele não
roda "out of the box" num Windows doméstico e os números publicados são relativos (17×/26×, 2 min vs
11 min) sem ms absolutos nem % de acurácia. O caminho honesto — o mesmo dos concorrentes abertos —
é publicar um benchmark local, reproduzível e com dados brutos que meça **as mesmas duas coisas**:
tempo de resposta da ação (ver a tela → agir) e tempo/sucesso por tarefa, comparando **antes vs
depois** com o mesmo modelo.

## 2. O nosso: `evals/reflex_bench.py`

- **App local determinístico** (HTML servido em `127.0.0.1`, janela Brave/Chrome/Edge `--app` no
  monitor secundário, sem abas/barra de endereço, tradução desligada), 3 tarefas:
  - `seq` — clicar em 8 números em ordem crescente (espalhados numa grade 4×2) e em CONCLUIR (9 cliques);
  - `form` — preencher Nome/Código/Cidade exatos e clicar em ENVIAR;
  - `pick` — marcar as 7 frutas entre 12 botões (e só elas) e clicar em CONFIRMAR.
- **Nota automática no servidor local**: ordem dos cliques, campos exatos, conjunto de frutas marcadas.
  O benchmark não depende de avaliação humana nem de leitura da tela pelo operador.
- **Motor real**: `opencode run --format json` com a mesma configuração isolada do popup
  (plugin nativo bemtevi, `bemtevi mcp` como bridge), sessão nova e diretório de trabalho novo por
  execução. `BEMTEVI_REMOTE_HUD=0`, `BEMTEVI_NO_VOICE=1`, `BEMTEVI_NO_AUTOSTART=1` para rodar em
  silêncio sem tocar no popup.
- **Perfis** (mesmo app/tarefas; sessão nova por execução):
  - `before` = comportamento v0.20.2: prefixo antigo do modo bemtevi + plugin OpenCode antigo
    (`evals/fixtures/`), sem `--variant`, sem compactação de contexto, dica antiga do `bemtevi_observe`,
    `opencode-go/deepseek-v4.1-flash` com esforço padrão e 1ª ida de `bemtevi_observe`;
  - `after` = padrões v0.22.0: prompt atual (reflexo + ELI5 + exemplo com `\n` literal), plugin atual
    (hook `experimental.chat.messages.transform` compactando histórico; `context.js`), `--variant low`,
    **pré-observação anexada ao prompt** (captura da tela + elementos `#N` via `-f` screenshot, sem o
    1º `observe`) e dica atual;
  - `fast` = igual ao `after`, mas com o planejador `opencode-go:deepseek-v4.1-flash-fast` (escolhido
    pela matriz de TTFT do `evals/ttft_bench.py`);
  - `dive` = loop Dive embutido (`python -m bemtevi run --json --max-turns 24`), métricas lidas do
    journal do run + conclusão no servidor (ver seção de Dive).
- **Métricas por execução** (tempos do banco SQLite do OpenCode, somente leitura; ver
  `session_metrics` no script):
  - `action_response_ms` = fim do resultado da ferramenta anterior → início da próxima chamada de
    ferramenta (o modelo vê a tela nova e age; inclui TTFT + raciocínio + emissão da ação);
  - `task_time_s` = lançamento do motor → servidor local confirma a tarefa concluída;
  - `success`, `steps`, `tool_calls`, `ttft_ms`, `reasoning_ms`, `tool_ms`, tokens (input/output/
    reasoning/cache read) e `context_end_tokens` (input + cache read da última chamada).
- **Microbenchmark de componente** (`micro_caption`): mesma resposta de ~4,3 mil caracteres na
  legenda antiga (4 últimas linhas) vs autofit v0.21 (mede texto visível, largura, fonte, linhas e
  ms por redraw num streaming simulado de 50 quadros).
- **Microbenchmark do cursor** (`micro_cursor`): mede o FPS real do cursor do agente (movimento
  `human_fast`: minimum-jerk + lei de Fitts, 140–160 ms), FPS sob carga do Tk (callback a cada 6 ms),
  quantas janelas Tk `Toplevel` existem depois de 1, 2 e 6 movimentos e se o segundo movimento parte
  do alvo anterior (continuidade sem "respawn" no ponteiro do usuário).
- **Harness reforçado (v0.21.1)**: a página avisa `ready` ao carregar; a janela precisa ter o título
  exato da tarefa e estar em primeiro plano antes de o motor iniciar; um vigia mata o motor se a
  janela sumir por mais de ~1 s; o fechamento só mata a árvore do navegador lançado e apaga o perfil
  temporário (sem tocar em janelas/processos alheios).

Comando (reproduzível; requer Windows com área de trabalho, Brave/Chrome/Edge e `opencode` no PATH):

```powershell
uv run python evals/reflex_bench.py --trials 2 --profiles before,after,fast --tasks seq,form,pick `
    --timeout 150 --out docs/benchmarks/2026-12-22-reflex-v0.22.0.json
```

Dados brutos: [`docs/benchmarks/2026-12-22-reflex-v0.22.0.json`](benchmarks/2026-12-22-reflex-v0.22.0.json)
(rodadas anteriores: v0.21.1 e v0.21.0 em `docs/benchmarks/`).

## 3. Resultados — rodada v0.22.0 (2026-12-22; before × after × fast, 18/18 execuções válidas)

`before` = v0.20.2 (prompt/plugin antigos, esforço padrão, sem contexto enxuto, 1ª ida de `observe`);
`after` = v0.21.1 + pré-observação anexada no prompt (`-f` screenshot + elementos `#N`, sem 1º `observe`), modelo `deepseek-v4.1-flash` low; `fast` = igual ao `after` com `opencode-go/deepseek-v4.1-flash-fast`.

# Reflex Bench 0.22.0 — 2026-12-22T23:16:20-0300

Modelo: `opencode-go/deepseek-v4.1-flash-fast` · OpenCode 1.19.6 · monitor 1920x1080 · tarefas seq, form, pick

| Perfil | Sucesso | Tempo/tarefa p50 (s) | Resposta-ação p50 (ms) | Média (ms) | Passos (média) | Ferramentas (média) | Raciocínio p50 (ms) | Tokens raciocínio | Contexto final p50 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| before | 6/6 | 23.5 | 2911.5 | 3264.0 | 5.0 | 5.0 | 323.5 | 2983 | 11980.5 |
| after | 6/6 | 15.1 | 2786.0 | 2822.6 | 3.17 | 3.17 | 441.0 | 2670 | 9712.5 |
| fast | 6/6 | 15.4 | 1196.0 | 1266.0 | 3.83 | 3.83 | 118.0 | 2352 | 9848.5 |

## Por tarefa

| Perfil | Tarefa | Sucesso | Tempo (s) | Passos | Resposta-ação p50 (ms) |
|---|---|---|---|---|---:|
| before | seq | [True, True] | [30.5, 19.22] | [6, 3] | 2639.0 |
| before | form | [True, True] | [27.7, 17.95] | [7, 4] | 2744.0 |
| before | pick | [True, True] | [40.35, 13.02] | [6, 4] | 3643.5 |
| after | seq | [True, True] | [31.46, 15.58] | [6, 2] | 2676.5 |
| after | form | [True, True] | [25.34, 14.52] | [6, 2] | 2876.0 |
| after | pick | [True, True] | [11.28, 11.11] | [1, 2] | 3332.0 |
| fast | seq | [True, True] | [16.72, 25.15] | [3, 5] | 1189.0 |
| fast | form | [True, True] | [14.06, 12.67] | [6, 4] | 1192.5 |
| fast | pick | [True, True] | [9.85, 19.11] | [2, 3] | 1373.0 |

## Microbenchmark da legenda (resposta de ~4,3 mil caracteres)

| Legenda | Texto visível | Texto inteiro? | Linhas | Largura×altura | Fonte | Redraw no streaming (ms) |
|---|---:|---|---:|---|---:|---:|
| v0.20.2 (4 últimas linhas) | 3.1% | False | 4 | 545x166 | 26 px | 5.1 |
| v0.21.0 (autofit) | 100.0% | True | 43 | 1878x925 | 16 px | 6.58 |

## Microbenchmark do cursor persistente

| Métrica | Valor |
|---|---:|
| FPS medido (movimento 1 de 140 ms) | 125.7 fps (18 quadros em 143.1 ms) |
| FPS medido (movimento 2 de 160 ms) | 125.2 fps (21 quadros em 167.7 ms) |
| Janelas Toplevel após 1 / 2 / 6 movimentos | 1 / 1 / 1 |
| Movimento 2 parte do alvo anterior | True (início [260.0, 180.0]; anterior [260.0, 180.0]) |
| FPS sob carga do Tk (callback a cada 6 ms) | 125.0 fps (21 quadros em 168.0 ms) |
| Posição final após 6 movimentos | [760.0, 470.0] |

## Execuções

| # | Tarefa | Perfil | Trial | Sucesso | Tempo (s) | Motor (s) | Passos | Ferramentas | Resposta-ação p50 (ms) | Erro |
|---:|---|---|---:|---|---:|---:|---:|---:|---:|---|
| 1 | seq | before | 0 | True | 30.5 | 35.65 | 6 | 6 | 2639.0 |  |
| 2 | seq | after | 0 | True | 31.46 | 38.84 | 6 | 6 | 2567.0 |  |
| 3 | seq | fast | 0 | True | 16.72 | 19.41 | 3 | 3 | 1209.5 |  |
| 4 | form | before | 0 | True | 27.7 | 32.54 | 7 | 7 | 2658.0 |  |
| 5 | form | after | 0 | True | 25.34 | 31.72 | 6 | 6 | 2240.0 |  |
| 6 | form | fast | 0 | True | 14.06 | 17.72 | 6 | 6 | 1105.0 |  |
| 7 | pick | before | 0 | True | 40.35 | 50.15 | 6 | 6 | 4747.0 |  |
| 8 | pick | after | 0 | True | 11.28 | 15.77 | 1 | 1 | None |  |
| 9 | pick | fast | 0 | True | 9.85 | 12.26 | 2 | 2 | 1239.0 |  |
| 10 | seq | before | 1 | True | 19.22 | 23.46 | 3 | 3 | 3920.0 |  |
| 11 | seq | after | 1 | True | 15.58 | 22.24 | 2 | 2 | 2786.0 |  |
| 12 | seq | fast | 1 | True | 25.15 | 29.15 | 5 | 5 | 1148.5 |  |
| 13 | form | before | 1 | True | 17.95 | 22.02 | 4 | 4 | 2858.0 |  |
| 14 | form | after | 1 | True | 14.52 | 18.5 | 2 | 2 | 4011.0 |  |
| 15 | form | fast | 1 | True | 12.67 | 16.21 | 4 | 4 | 1386.0 |  |
| 16 | pick | before | 1 | True | 13.02 | 20.53 | 4 | 4 | 3105.0 |  |
| 17 | pick | after | 1 | True | 11.11 | 18.28 | 2 | 2 | 3332.0 |  |
| 18 | pick | fast | 1 | True | 19.11 | 21.51 | 3 | 3 | 1493.5 |  |

_Small local A/B (same model, same deterministic tasks, fresh session per run). action_response_ms = previous tool result end -> next tool call start (model sees new screen info and acts); task_time_s = engine launch -> local app verifies completion; not directly comparable to OpenAI's closed OSWorld 2.1/Skydive numbers. The dive profile runs bemtevi's embedded Dive loop (`python -m bemtevi run --json`) and is measured from the run journal plus server-verified completion (metrics_source='dive_journal'): task_time_s is still server done_at - launch; steps/tool_calls/tool_ms/tokens/ttft_ms come from planner_turn/command events; action_response_ms approximates new-screen -> first action with each planner_turn.first_action_ms (from the turn's request start; first turn excluded, reported as first_action_ms); reasoning_ms is not separately logged (empty); tokens come from run_end usage when present, otherwise summed from planner_turn usage._


### Atualização v0.23.0 — cursor azul-marinho

O cursor foi redesenhado (seta azul-marinho com brilho ciano, `UpdateLayeredWindow`, sem rótulo/ondas/anel) com tick de 5 ms. `micro_cursor` em 2026-12-23: **146,4 fps** (140 ms), **150,4 fps** (160 ms), **145,0 fps sob carga do Tk**, 1 única Toplevel, continuidade do alvo anterior — contra 125,7/125,2/125,0 fps da v0.22.0. Os números de resposta/tarefa acima continuam sendo a referência da v0.22.0 (mesmo modelo/engine; a v0.23.0 não alterou prompt nem modelo padrão).

### Deltas principais (médias/medianas das execuções válidas)

| Métrica | before (v0.20.2) | after (flash + preobs) | fast (flash-fast + preobs) | Melhor vs before |
|---|---:|---:|---:|---:|
| Sucesso | 6/6 | 6/6 | 6/6 | — |
| Resposta-ação p50 / média (ms) | 2911 / 3264 | 2786 / 2823 | **1196 / 1266** | **−58,9% / −61,2% (2,43× / 2,58×)** |
| TTFT p50 / média (ms) | 2112 / 2362 | 2018 / 2112 | **1117 / 1067** | **−47,1% / −54,8%** |
| Passos por tarefa (média) | 5,0 | **3,17** | 3,83 | −36,6% (after) |
| 1ª ação p50 / média (ms) | 3941 / 3824 | 5656 / 6181 | **3443 / 3561** | −12,6% p50 (fast) |
| Tokens de raciocínio (total, 6 execuções) | 2983 | 2670 | **2352** | −21,2% |
| Tempo/tarefa p50 / média (s) | 23,5 / 24,8 | **15,1** / 18,2 | 15,4 / **16,3** | **−35,7% p50 (after) / −34,3% média (fast)** |
| Contexto final p50 (input + cache read) | 11 981 | 9 713 | 9 849 | −18,9% |

- **Pré-observação**: captura média de ~82–87 ms; o primeiro turno do `after`/`fast` já é `bemtevi_act` (não existe mais a ida de `bemtevi_observe`). Com o `deepseek-v4.1-flash`, anexar a imagem no 1º turno deixa a **1ª ação mais lenta** (5656 vs 3941 ms p50) porque o custo de visão entra já no primeiro turno — mas economiza uma rodada inteira: passos 5,0 → 3,17 e tempo médio −26,6%. Com o **flash-fast** a 1ª ação também cai (3443 vs 3941 ms) e a resposta-ação desaba para ~1,2 s.
- **Modelo**: a matriz de TTFT (`evals/ttft_bench.py`, `docs/benchmarks/2026-12-22-ttft-models.json`) mostrou `deepseek-v4.1-flash` low ~1,13 s (texto) / ~1,74 s (com imagem sintética) vs **`deepseek-v4.1-flash-fast` ~0,60–0,69 s** com imagem; `gpt-6-luna` ~0,57 s só texto (imagem não medida). Prompt de ~4 KB não pesa no TTFT; imagem adiciona ~80–600 ms. O perfil `fast` confirma o ganho no loop real.
- **Cursor (microbench)**: movimento `human_fast` = **minimum-jerk** (perfil de velocidade em sino) + duração por **lei de Fitts** (`45 + 95·log2(D/W+1)`, usando o tamanho do alvo), leve arco perpendicular, feedback de pressão no clique (escala 0,88× + anel) e movimento nativo `SetWindowPos`. Medido: **125,7 / 125,2 fps** (140/160 ms), **125 fps sob carga do Tk** (callback a cada 6 ms), **1 única Toplevel em 7 movimentos**, 2º movimento parte do alvo do 1º (260,180 → 980,520), sem salto. O mecanismo antigo (nova janela por movimento + `after(8)`) tinha teto medido de ~65 fps e 1 janela por ação.
- **Skydive**: a OpenAI publica em OSWorld 2.1 **17×/26×** na resposta da ação e **~5,5×** no tempo/tarefa (2 min vs 11 min, GPT-6.1 Terra, acurácia "similar" sem %). Com o perfil `fast`, nosso ganho antes→depois chega a **2,4–2,6× na resposta** e **~1,5× no tempo/tarefa** — o melhor até agora (v0.21.1 era 1,13–1,18×), mas **ainda longe do múltiplo publicado do Skydive** e sem comparação maçã-com-maçã (modelo fechado, 108 tarefas longas vs 3 tarefas curtas locais). O que dá para afirmar: a resposta-ação local caiu de ~2,9 s para ~1,2 s (−59%).
- **Servidor OpenCode quente**: investigado e **descartado** — `opencode run --attach` no CLI 1.19.6 encerra antes do loop SSE (perde eventos `text`/tool/`step_finish`; issue upstream). Pré-observação foi o ganho de baixo risco que ficou.
- **Live/realtime**: o motor `live` existe no repo, mas só há backend `fake:` offline sem chave Gemini/OpenAI/Qwen; não foi possível medir um realtime real nesta máquina (ficou fora do placar).
- **Dive (piloto)**: ver `docs/benchmarks/2026-12-22-dive-pilot-v0.22.0.json` e a seção abaixo.

### Piloto Dive (1 execução × 3 tarefas, `--max-turns 24`)

| Piloto Dive | Sucesso | Tempo/tarefa p50 (média) | Resposta-ação p50 (média) | Turnos do planner (média) | Comandos (média) | Tokens de raciocínio (total) |
|---|---:|---:|---:|---:|---:|---:|
| Dive + `deepseek-v4.1-flash` | 3/3 | 11,4 s (16,3 s) | 2516 ms (2570 ms) | 4,33 | 13,67 | 2131 |
| Dive + `deepseek-v4.1-flash-fast` | 3/3 | 25,5 s (20,9 s) | 1550 ms (2004 ms) | 7,67 | 18,33 | 6736 |

- O Dive (loop embutido do bemtevi) **empacota vários comandos por turno do planejador** (13–18 comandos em 4–8 turnos) e acertou 3/3 nas duas variantes com o orçamento de 24 turnos; antes, com o limite padrão de 12, o `seq` estourava o orçamento.
- São **1 execução por tarefa** (amostra mínima; `action_response_ms` do Dive é aproximado por `first_action_ms` de cada turno do journal e `reasoning_ms` não é registrado separadamente). Frente ao OpenCode `fast` (2 trials: resposta p50 1,20 s, tarefa p50 15,4 s), o Dive+flash tem tarefa p50 menor (11,4 s) mas resposta mais lenta (2,52 s); Dive+flash-fast tem resposta 1,55 s mas tarefa p50 25,5 s. **Não há vencedor claro nem ganho de híbrido comprovado com essa amostra** — o OpenCode `fast` segue como recomendação padrão e o Dive fica como alternativa viável a explorar com mais trials.
- JSONs: [`docs/benchmarks/2026-12-22-dive-pilot-v0.22.0.json`](benchmarks/2026-12-22-dive-pilot-v0.22.0.json) e [`docs/benchmarks/2026-12-22-dive-fast-pilot-v0.22.0.json`](benchmarks/2026-12-22-dive-fast-pilot-v0.22.0.json).

## 4. Limitações e como ler os números

- **Não é comparável em absoluto ao Skydive/OSWorld 2.1**: lá são 108 tarefas longas (mediana humana
  de 1,6 h, ~318 chamadas de ferramenta com Claude Opus) e um modelo fechado; aqui são 3 tarefas
  curtas (3–9 cliques) com `deepseek-v4.1-flash`/`flash-fast` e OpenCode. O que dá para comparar é o *conceito*:
  tempo de resposta da ação e tempo/sucesso por tarefa concluída.
- **Amostra pequena e variação do modelo**: 2 repetições × 3 tarefas = 6 execuções por perfil;
  `action_response_ms` tem dezenas de amostras, `task_time_s` tem 6. Uma execução isolada já variou
  de 34 s a 44 s na mesma tarefa/perfil; por isso o relatório usa mediana e mostra todas as execuções.
- **Perfil `before` é uma reconstrução fiel do v0.20.2** (prefixo e plugin arquivados em
  `evals/fixtures/`), não um checkout antigo rodando: o bridge MCP é o mesmo código para os três
  perfis (a dica de `bemtevi_observe` antiga é selecionada por `BEMTEVI_LEGACY_HINTS=1`).
- **Modelo e cota**: cada execução gasta tokens da assinatura OpenCode Go; o script nunca chama
  modelos fake nem esconde falhas — execuções que falham ou dão timeout aparecem no JSON.
- **Benchmark externo real** (OSWorld 2.1 ou WindowsAgentArena) continua sendo o próximo passo se
  houver uma VM/imagem disponível; este bench não substitui isso, ele prova o efeito local das
  mudanças de reflexo antes de investir nessa infraestrutura.
