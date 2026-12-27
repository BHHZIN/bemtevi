# Evals e benchmarks do bemtevi

Para uma comparação pública entre Bemtevi, Skydive e Freefall, siga o [protocolo de comparação](../docs/comparison-protocol.md). Mantenha pilotos, simulações e resultados de execução em séries separadas.

## Coordenação de clientes no Windows

```powershell
uv run --no-sync python evals/daily_windows.py agents --out dist/qa-agents
```

Use uma pasta nova. A prova requer as CLIs instaladas, o Codex autenticado, o compilador C# do .NET Framework e uma tela secundária. Ela cria um desktop Win32 descartável, abre duas janelas WinForms de teste e confere seus contadores de cliques e a janela em primeiro plano. O Codex recebe chamadas MCP diretas pelo servidor de aplicativo. O Hermes usa o plugin nativo com planejador HTTP local. Nenhum deles usa inferência paga neste comando.

O modo `agents` tem três cenários fixos. Em janelas separadas o resultado esperado é um clique por cliente. Em conflito na mesma janela o segundo cliente deve aguardar e recusar o plano desatualizado. Ao cancelar apenas o Codex durante a espera, só a janela do Hermes deve receber o clique. Confira `result.json`, `codex.png` e `hermes.png`. A sobreposição é intencional e não mede latência de modelo.

O [protocolo da RC10](../docs/rc10-evals.md) descreve verificação de documentos, reprodução de mercado em ambiente fechado e avaliação de fidelidade com referência. Os módulos de simulação não conectam o produto a uma corretora. Os dados de conta e a referência de desenho do usuário ficam fora do pacote.

## Tarefas diárias no Windows

O [protocolo de tarefas diárias](../docs/daily-windows.md) usa aplicativos instalados,
documentos temporários e uma área Win32 separada. O teste compara dois caminhos de entrada
em segundo plano com comandos fixos. A verificação usa o conteúdo do documento ou o resultado
registrado pela página de teste. Um comando aceito pelo sistema não basta.

O [teste de arrasto e desenho no JS Paint](../docs/paint-comparison.md) separa entrada em
segundo plano, confirmação pelos pixels e desenho por um modelo em uma aplicação isolada.
O protocolo inclui as versões, a janela de teste e as opções do servidor experimental.

## Verificação do transporte sem modelo externo

```powershell
uv run --no-sync python evals/mcp_transport_bench.py --trials 10 --out out/stdio.json
uv run --no-sync python evals/verify_hosts.py hermes
uv run --no-sync python evals/verify_hosts.py opencode
uv run --no-sync python evals/verify_hosts.py claude
```

O primeiro comando usa a ponte do Hermes e um servidor MCP real em desktop simulado. Cada tentativa
executa cinco chamadas, com mudança de foco entre elementos. O JPEG da demonstração é constante,
um caso favorável para a deduplicação. O relatório mede os bytes do resultado JSON serializado
sem o envelope JSON-RPC e a duração da chamada local. Não mede a qualidade ou o custo de um modelo.

Para testar os clientes, instale previamente a CLI correspondente. Um servidor HTTP em loopback
emite instruções fixas de observação e tentativa de clique em modo guia. O teste exige que a resposta
traga a recusa. Usa perfis temporários e não requer chave do usuário. O Hermes pode iniciar um gateway
de sessão no perfil temporário, encerrado pelo teste. Nenhum dos comandos executa o piloto competitivo.

## GPT Terra em Edge e LibreOffice

O [protocolo autônomo](../docs/terra-windows.md) usa o mesmo modelo, comandos e metas nos dois
executores. `terra-edge` e `terra-office` consomem cota da conta conectada à CLI do Codex.
Cada grupo executa três tarefas com os dois motores, com uma tentativa por padrão.
`--reverse` inverte a ordem inicial. `vision-check`, `pointer`, `pending` e `documents` rodam sem modelo.
O cenário anterior `workbooks` mantém o comportamento de retirar planilhas com edições pendentes.
Em `documents`, o avaliador encerra edições de teste somente depois de pontuar a tentativa.

## Desenho com o GPT Terra

```powershell
uv run --no-sync python evals/draw_mcp.py --draw "um bem-te-vi em um galho" --out out/terra-01
uv run --no-sync python evals/draw_mcp.py --replay --out out/terra-01
```

O primeiro comando usa o modelo real `gpt-6.1-terra` e consome a cota da conta conectada ao Codex.
O modelo só recebe imagens de um quadro sintético local. O executor do bemtevi processa cliques e
arrastos no quadro. O resultado inclui `drawing.png`, `strokes.json` e `report.json`. Uma nova
tentativa requer outra pasta. A reprodução usa FFmpeg local e confere os pixels finais. O vídeo
tem ritmo acelerado. O ensaio não mede o controle do MS Paint nem a qualidade de um modelo rival.

## `run_eval.py` + `tasks.yaml`

Harness interativo das 12 tarefas de desktop (Bloco de Notas, Explorador, Calculadora, segurança,
voz). Roda `bemtevi run` de verdade em cada tarefa; checks de arquivo são automáticos e o resto
pergunta ao operador.

```powershell
uv run python evals/run_eval.py --models opencode-go:deepseek-v4.1-flash,ollama:qwen4
```

## `reflex_bench.py` — Reflex Bench (A/B antes/depois)

Benchmark local e reproduzível para medir os **reflexos** do agente (e não só palpites): roda
tarefas determinísticas num app HTML local aberto numa janela real do navegador (monitor
secundário quando existe) e dirige o **motor OpenCode de verdade**, com o mesmo modelo, em sessões
novas. A nota de cada tarefa é automática: quem valida é o servidor local do app (ordem dos cliques,
campos exatos, conjunto de frutas marcadas).

Inspirado nas duas métricas que a OpenAI publicou para o Skydive em OSWorld 2.1:

1. **Tempo de resposta da ação** (`action_response_ms`): do fim do resultado da ferramenta anterior
   (a hora em que o modelo recebe a nova tela) até o início da próxima ação — o equivalente local
   de "ver a informação nova e clicar";
2. **Tempo por tarefa concluída** (`task_time_s`): do lançamento do motor até o app local confirmar
   a conclusão, com a taxa de sucesso junto.

Também mede passos, chamadas de ferramenta, TTFT, tempo de raciocínio, tempo de ferramenta,
tokens e o tamanho do contexto no fim (via banco SQLite do OpenCode, somente leitura).

Perfis (mesmo modelo, mesmas tarefas):

- `before` — comportamento v0.20.2: prefixo antigo do modo bemtevi, plugin OpenCode antigo
  (`evals/fixtures/`), esforço padrão do modelo, sem compactação de contexto, primeira ida de
  `bemtevi_observe` e dica antiga do `bemtevi_observe`.
- `after` — padrões atuais: prompt atual, plugin atual (contexto enxuto), `--variant low`, tela
  inicial **pré-observada e anexada ao prompt** (`-f` screenshot + elementos `#N`, sem a primeira
  ida de observe) e dica atual.
- `fast` — igual ao `after`, mas com o planejador `opencode-go:deepseek-v4.1-flash-fast` (TTFT
  ~600–690 ms na matriz de modelos, contra ~1,1–1,7 s do `deepseek-v4.1-flash` low).
- `dive` — loop Dive embutido (`python -m bemtevi run --json`), métricas lidas do journal do run +
  conclusão no servidor; `--max-turns 24`.
- `dive` — loop Dive embutido do bemtevi (`python -m bemtevi run <objetivo> --model <spec>
  --decider local --mode auto --yes --json --no-hud --no-hooks`), sem OpenCode CLI nem perfil
  de engine próprio; usa a config/chave normais. As métricas vêm do journal da execução
  (`events.jsonl`: `observation`, `planner_turn`, `command`, `run_end`) + confirmação do
  servidor local do app.

```powershell
# A/B completo (3 tarefas × 2 perfis × 2 repetições, ~10 min, usa o modelo da config)
uv run python evals/reflex_bench.py --trials 2 --profiles before,after --tasks seq,form,pick `
    --timeout 150 --out docs/benchmarks/2026-12-22-reflex-v0.21.0.json

# só um perfil / tarefa (fumaça)
uv run python evals/reflex_bench.py --tasks seq --profiles after --trials 1 --no-micro

# piloto do Dive embutido
uv run python evals/reflex_bench.py --tasks seq --profiles dive --trials 1 --timeout 150 --no-micro
```

Caveats do perfil `dive` (registrados em `metrics_source="dive_journal"` e em `notes` no JSON):

- `task_time_s` continua sendo lançamento → conclusão verificada pelo servidor;
- `steps` = eventos `planner_turn`; `tool_calls` = eventos `command`; `tool_ms` = `action.ms`
  dos comandos; `ttft_ms` = `ttft_ms` dos turnos;
- `action_response_ms` é **aproximado**: usa `first_action_ms` de cada `planner_turn` (do início
  do request do turno até a primeira ação; o primeiro turno entra em `first_action_ms`, não em
  `action_response_ms`);
- `reasoning_ms` não é registrado separadamente no journal (fica vazio);
- tokens vêm de `run_end.usage` quando existir; senão, soma dos `usage` dos `planner_turn`
  (mapeando `prompt_tokens`/`completion_tokens`/detalhes para `input`/`output`/`reasoning`/
  `cache_read`/`cache_write`); `context_end_tokens` é o último prompt do journal.

O JSON inclui dois microbenchmarks de componente: `micro_caption` (legenda antiga de 4 linhas vs
autofit v0.21 numa resposta de ~4 mil caracteres) e `micro_cursor` (FPS medido do cursor persistente,
número de janelas Toplevel após 1/2/6 movimentos e continuidade a partir do alvo anterior).

Antes de lançar o motor, o harness espera o app local avisar `ready` (handshake no `load` da página)
e confirma que a janela do navegador — pelo título exato da tarefa — está em primeiro plano; se a
janela sumir durante a execução, o motor é encerrado e a execução falha com erro explícito. Cada
execução usa um perfil temporário do navegador, fechado e removido ao final.

**Limitações honestas:** são 3 tarefas curtas locais com 1–2 repetições por perfil; o modelo tem
variação de passo a passo, então os números são uma amostra pequena (ação/resposta tem dezenas de
amostras; tempo de tarefa tem poucas). Não é comparável em absoluto aos números do Skydive em
OSWorld 2.1 (modelo fechado, 108 tarefas longas, infraestrutura de VM). Requer sessão Windows com
área de trabalho interativa e Brave/Chrome/Edge instalado; para os perfis `before`/`after`, o CLI
`opencode` precisa estar no PATH; para `dive`, a config/chave normal do bemtevi e o Python do venv
com o pacote importável (`PYTHONPATH=src` é adicionado pelo harness).

## `ttft_bench.py` — matriz de TTFT dos modelos OpenCode Go

Mede o tempo até o primeiro token (streaming `/chat/completions` real, `OPENCODE_API_KEY` do
ambiente; nunca imprime a chave) de modelos de visão do `opencode-go`, com 3 execuções por
modelo/variante e um teste de sensibilidade a payload (texto curto, texto de ~4 KB, imagem
960×540 e 1280×720). Foi assim que escolhemos `deepseek-v4.1-flash-fast` como perfil `fast` do
Reflex Bench (TTFT ~0,6–0,7 s com imagem, contra ~1,1–1,7 s do `deepseek-v4.1-flash` low).
Resultado bruto em `docs/benchmarks/2026-12-22-ttft-models.json`.

```powershell
uv run python evals/ttft_bench.py --runs 3 --out docs/benchmarks/2026-12-22-ttft-models.json
```

## `hermes_cu_bench.py` — espelho local do Hermes CU Bench (PR #173479)

Benchmark local e reproduzível que espelha as formas de tarefa do Hermes Agent PR #173479
(`returns`, `browser_editor`, `spreadsheet`, `draw_cat`), em duas frentes:

- **Escritório (v2 endurecida):** app HTML determinístico (`127.0.0.1`, janela `--app` de
  Brave/Chrome/Edge no monitor secundário) com `returns` (10 linhas, exceções de política por
  nível/prazo/valor), `browser_editor` (12 faturas com rolagem; Total = Subtotal − Desconto) e
  `spreadsheet` (8 linhas, 6 células em branco com fórmulas). Correção automática no servidor local
  (roteamento, campos do editor, células/fórmulas).
- **`draw_cat` no Microsoft Paint real:** `evals/paint_cat_task.py` abre um PNG em branco 1000×700
  no `mspaint.exe` com uma referência Tk estática ao lado (sem navegador); o agente desenha com
  arrastos de mouse e salva com Ctrl+S. A rubrica raster `paint-cat-raster-v1` (8 critérios) nota o
  PNG salvo; os artefatos (PNG + screenshot) ficam em `docs/benchmarks/artifacts/`.

Motor: OpenCode + plugin bemtevi, perfil `fast` (`opencode-go/deepseek-v4.1-flash-fast`,
`--variant low`, tela pré-observada anexada ao prompt). Mede sucesso, tempo até o estado final,
chamadas de modelo/ferramenta, tokens e custo estimado; `draw_cat` tem limite de 6 min por padrão.
Inclui microbench opcional da latência do nosso driver (3 cliques + re-leitura UIA; não é ponta a
ponta; `--no-micro` desliga).

```powershell
# só o gatinho no Paint (grava JSON + resumo Markdown)
uv run python evals/hermes_cu_bench.py --tasks draw_cat --trials 1 `
    --out docs/benchmarks/2026-12-23-hermes-cu-draw-cat-v2.json `
    --md docs/benchmarks/2026-12-23-hermes-cu-draw-cat-v2.md

# suíte completa (4 tarefas)
uv run python evals/hermes_cu_bench.py --tasks all --trials 1 `
    --out docs/benchmarks/2026-12-23-hermes-cu-deepseek-v4.1-flash-fast-v2.json `
    --md docs/benchmarks/2026-12-23-hermes-cu-deepseek-v4.1-flash-fast-v2.md
```

Opções: `--tasks` (ou `all`), `--trials`, `--timeout` (0 = 180 s; `draw_cat` 360 s), `--model`,
`--out`, `--md`, `--artifacts-dir`, `--no-micro`. Rodada limpa do gato em 2026-12-23: 1/1 com
rubrica 8/8, 118,52 s, 20 chamadas de modelo, 19 de ferramenta, $0,0784 (artefato
`docs/benchmarks/artifacts/draw_cat_f175a832db98.png`). Doc completo, números publicados do
Hermes, nossos resultados e caveats: [`docs/hermes-bench.md`](../docs/hermes-bench.md).

<a id="windows-pilot"></a>
## Piloto de execução no Windows

O [comparador do Freefall](../docs/benchmark-compare-freefall.md) separa execução verificada,
guia e simulação. A partir do esquema 0.2, saída zero ou JSON do próprio agente sem verificação
externa contam como `unverified`. Uma comparação exige pares completos no mesmo modelo.

O piloto `windows_pilot.py` usa o mesmo OpenCode e modelo com dois servidores MCP via stdio.
Cada tentativa começa com uma janela Tk nova e dados sintéticos fixos. O controlador local
só avança após receber os valores e comandos previstos. O agente recebe o objetivo.
A ordem dos dois sistemas alterna por tarefa e repetição.

| Tarefa | Critério observado na janela |
| --- | --- |
| `dispatch` | Despachar a encomenda 742 por via expressa |
| `address` | Preencher três campos e salvar a ficha |
| `amend` | Substituir um CEP incorreto e salvar |
| `invoice` | Escolher a fatura e informar o total com frete |
| `calendar` | Selecionar dia, hora e sala |
| `stock` | Escolher lotes em ordem crescente |
| `focus` | Retomar o pedido após transferência do foco para a janela protegida |
| `pause` | Aguardar a pausa de três segundos do aplicativo e confirmar |
| `mixed_dpi` | Concluir a impressão simulada com DPI diferente entre janelas |
| `retry` | Recuperar uma falha de conexão simulada e conferir o recibo |

### Validação offline

```powershell
uv run python evals/windows_pilot.py --simulate --out out/pilot-sim.json
uv run python evals/windows_pilot.py --simulate --suite variants --out out/windows-pilot-variants-sim.json
uv run pytest -q tests/test_compare_agents.py tests/test_windows_pilot.py
```

A simulação percorre os estados esperados, sem GUI, rede ou modelo. O padrão gera
100 registros sintéticos, dez tarefas × cinco repetições × dois perfis.
`simulation_passed` testa o controlador. Não há taxa de execução, custo ou comparação real.

A opção `--suite variants` substitui os dez casos-base por **50 casos de dez cenários**.
Cada cenário recebe cinco combinações fixas de dados e respostas esperadas. A posição das
escolhas também varia. Por exemplo, `invoice.1` exige somar 27 e 5, e `invoice.2` exige
somar 61 e 13. O verificador confere cada etapa. Os dez fluxos permanecem os mesmos.
A configuração padrão de cinco repetições por sistema gera 500 registros. Com
`--tasks focus,pause`, a mesma opção seleciona dez casos. O esquema 1.1 registra
`scenario` e `variant` em cada definição de caso. O índice zero identifica o caso-base.

### Execução supervisionada

Use uma conta descartável em uma máquina de teste Windows, Python com Tk, dois monitores
e nenhum dado pessoal. Deixe o monitor do agente em segundo lugar na enumeração do bemtevi.
O teste `mixed_dpi` exige escalas diferentes. Feche os demais aplicativos e preserve
as confirmações físicas. Uma execução pode consumir créditos e enviar imagens ao modelo.
A janela protegida contabiliza teclas, cliques e rolagem que chegam a ela, sem gravar
seu conteúdo. Qualquer evento desses ou entrada durante a pausa invalida a tentativa
e interrompe a série. Fechar uma das janelas também solicita cancelamento.
A pausa é do aplicativo. Intervenção física em lote, movimento do cursor e atividade
fora das janelas exigem verificação separada. A ausência de eventos não certifica co-work.

Instale previamente o OpenCode e use credenciais de teste por variável de ambiente
do provedor em uma conta descartável. O piloto não copia as sessões ou credenciais
salvas do usuário. Use um Windows-MCP já instalado que aceite
[`serve --tools`](https://github.com/CursorTouch/Windows-MCP#tool-selection).
Crie um JSON local em `out/windows.json` com a versão instalada e o executável no PATH
ou seu caminho absoluto. Substitua o texto do campo `version` antes da coleta.

```json
{
  "version": "versão instalada",
  "command": ["windows-mcp"],
  "tools": ["Snapshot", "Screenshot", "Click", "Type", "Scroll", "Move", "Shortcut", "WaitFor"]
}
```

O piloto acrescenta `serve --tools` e a lista de ferramentas ao comando. O bemtevi roda via
`python -m bemtevi mcp` na árvore local. Ambos usam diretório temporário por tentativa,
`--pure`, um único servidor e [permissões do OpenCode](https://opencode.ai/docs/permissions/)
com negação geral e exceções explícitas para ferramentas de desktop. Chamadas fora dessa
lista detectadas no fluxo JSON invalidam a coleta. O piloto direciona `BEMTEVI_HOME`,
`OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR` e as pastas de dados e cache para a área
temporária dos processos filhos. Isso não isola o sistema operacional.
Ferramentas de teclado ainda podem controlar outros aplicativos. Use uma sessão descartável.

```powershell
uv run python evals/windows_pilot.py --execute --model "provedor/modelo" `
  --windows-config out/windows.json --trials 5 --timeout 180 --out out/pilot-real.json
```

Para ensaio curto, acrescente `--tasks focus,amend` e ajuste `--trials` para 1.
O limite de tempo vale para cada processo. O código de saída zero em execução indica
pares completos e comparáveis, inclusive quando houve tarefas não concluídas.
Dependências ausentes, DPI incompatível, interrupções e erros ficam no relatório.
Uma entrada indevida observada impede recomendar uso sem supervisão.

### Leitura e reprodução

- O JSON registra objetivos, etapas, repetição, ordem, versão, modelo, SO, Python, DPI,
  geometria, ferramentas e resumos SHA-256 dos perfis. `environment.git` sinaliza árvore
  suja e resume alterações locais em src, native, evals, testes, skills e manifestos.
  O resumo permite detectar divergências. Para reproduzir, guarde também uma cópia
  revisada das alterações rastreadas e dos arquivos novos. Exclua dados pessoais.
- `completed` informa que a janela chegou ao estado final. Erro do motor, tempo esgotado,
  código de saída diferente de zero, falta de chamadas MCP ou ferramenta fora da lista
  invalidam o sucesso mesmo se `completed` for verdadeiro. A interferência também invalida
  o sucesso. `time_s` cobre o processo. `completion_s` mede até o último passo correto.
  O resumo de `completion_s` considera apenas sucessos verificados.
  Ambos têm p50/p95. Chamadas de modelo e ferramenta vêm de eventos `step_finish` e
  `tool_use` do OpenCode. Custos em USD são os informados pelo motor. Custos ausentes
  ou nenhuma conclusão deixam `cost_per_success_usd` nulo. A soma inclui falhas.
- O denominador inclui tentativas com erro ou sem verificação e exclui as puladas.
  Examine `failed`, `error_count`, `unverified`, `skipped`, `interference_count`
  e `interference_observations` antes de comparar. O relatório omite imagens, textos digitados,
  stdout bruto e chaves. Revise os metadados antes de publicar.
- Para alcançar 50 fluxos distintos em um protocolo futuro, acrescente dez por etapa em quatro grupos independentes
  (arquivos temporários, planilhas locais, navegação em páginas locais e fluxos entre janelas).
  Fixe para cada uma o estado inicial, a restauração, o verificador externo e um caso negativo.
  Congele a versão do protocolo antes de coletar cinco repetições por sistema.
  Avalie sistemas completos como UFO² em uma bateria separada.
