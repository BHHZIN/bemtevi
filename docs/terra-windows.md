# GPT Terra no Bemtevi e no Hermes Computer Use

> Registro histórico. As versões e condições deste documento não representam uma comparação oficial da RC12 ou da v1. [Protocolo de comparação](comparison-protocol.md).

Em duas rodadas de seis tarefas, o Bemtevi concluiu **9 de 12** e o Hermes Computer Use **10 de 12**. Na segunda rodada os dois terminaram cinco de seis. A amostra é pequena e uma tela do Writer na primeira rodada ficou ambígua. A diferença de um caso não permite declarar um vencedor geral.

| Meta verificada no aplicativo | Bemtevi | Hermes |
| --- | ---: | ---: |
| Writer · completar a pauta com texto acentuado | 2/2 | 2/2 |
| Writer · aplicar negrito à seleção | 1/2 | 2/2 |
| Calc · localizar o total e confirmar uma fórmula com resultado 210 | 2/2 | 2/2 |
| Edge · filtrar e conferir o pedido 72 | 2/2 | 2/2 |
| Edge · cadastrar João Prado em São Luís | 2/2 | 0/2 |
| Edge · marcar 16 de janeiro | 0/2 | 2/2 |
| Chamadas MCP | 29 | 32 |
| Tempo mediano do turno nos sete pares concluídos por ambos | 29,02 s | 31,38 s |

O Terra resolveu as duas fórmulas no Hermes usando o botão de aceitar depois que o driver recusou Enter em segundo plano. O Bemtevi aceitou Enter. No Edge, o Hermes recusou a digitação em segundo plano. O Bemtevi exigiu aprovação humana para confirmar a data e as duas tentativas sem operador foram contadas como falhas.

No primeiro teste de negrito com o Bemtevi, o Terra apenas observou a tela. A captura final parecia mostrar o botão já marcado e o verificador da seleção informou peso 100. Mantivemos a falha. A segunda rodada abriu um documento novo para cada tentativa de negrito, conferiu a seleção inicial e mediu o peso do texto inteiro com um cursor independente. Os dois executores passaram nessa rodada.

## Como foi medido

- A medição de 27/12/2026 UTC usou a árvore local sobre `6d3d1b2`, em desenvolvimento para 0.24.0rc5. Os executores já tinham a proteção da planilha, com os metadados de versão ainda em RC4. Windows 11 x64, duas telas, escala 100%, Edge 159.0.4402.78, LibreOffice 26.2.6.2, Python 3.12.10.
- Cada turno abriu uma sessão efêmera do Codex CLI 0.177.4 com `gpt-6.1-terra`, esforço médio e uma meta em português. Cada executor começou três tarefas por rodada. Invertida a ordem na segunda rodada. O nome das duas ferramentas era igual nos dois casos. O modelo recebeu a imagem da janela e escolheu todos os cliques, textos e teclas. Limites de 12 chamadas, cinco comandos por chamada e 180 segundos por turno.
- O protocolo comum de visão usa o executor local do Bemtevi em revisão, `WorkspaceDesktop`, mensagens, sem hooks ou núcleo Rust, e o `CuaDriverBackend` do HermesBundled 2026.8563.939.0 com `cua-driver` 0.34.0 e entrega `background`. As capturas nativas foram de 1060 × 760 e 1044 × 751, respectivamente. O teste compara os executores sob um cliente comum. O chat nativo do Hermes e outras ferramentas de cada produto ficam fora da medição.
- Os aplicativos rodaram em áreas Win32 temporárias, sem alternar a área de entrada ou usar o ponteiro físico. No Edge, o formulário era local e os dados sintéticos. Não houve envio a serviços de contato, pedidos ou agenda. O Codex conectado recebeu as capturas sintéticas. O avaliador usou o título atualizado pela página e a leitura do documento via UNO, sem fornecer o estado do verificador ao modelo.
- A mediana inclui inicialização da CLI, transporte, inferência, observações e execução até o fim do turno. Exclui a abertura dos aplicativos e a verificação externa. Compararam-se os sete pares com sucesso mútuo no mesmo índice de rodada e tarefa. As sessões de aplicativos distintos e outros testes locais puderam se sobrepor. A carga da máquina e da rede influencia os resultados. O [teste roteirizado anterior](daily-windows.md) tem outra unidade de tempo.

## Trocas de documento e interrupções

Em uma rodada separada, sem modelo, houve 30 planilhas novas no mesmo processo e dez tarefas de Writer por executor. Cada tentativa do Calc usou uma planilha diferente. A janela foi identificada pelo HWND fornecido pelo documento de teste. O verificador comparou as fórmulas e os valores do intervalo A1 a C5 das planilhas retiradas. **Nenhuma divergência nesse intervalo** foi detectada nas 50 verificações.

| Tarefa com roteiro fixo | Bemtevi | Hermes |
| --- | ---: | ---: |
| Writer · texto e negrito | 10/10 | 10/10 |
| Calc · selecionar C2 | 5/5 | 5/5 |
| Calc · confirmar fórmula por Enter | 3/5 | 0/5 |
| Calc · confirmar pelo botão | 3/5 | 1/5 |
| Total | **21/25** | **16/25** |

O Bemtevi interrompeu quatro entradas sem confirmação visual a tempo. O avaliador só limpa edições da planilha descartável **depois** de pontuar a tentativa. Essa separação evita que uma fórmula inacabada de um executor interfira na tarefa seguinte. O cenário anterior `workbooks` mantinha a edição aberta, portanto não é possível atribuir toda a diferença frente aos antigos 13/25 à mudança no produto. Houve falhas na inicialização de perfis do LibreOffice e ensaios de calibração, incluindo uma rodada com limpeza incompleta de células. Eles ficaram fora da tabela. A configuração do atualizador é modificada apenas no perfil descartável.

Na prova `pending`, com uma edição propositalmente aberta no documento anterior e endereço vazio na nova planilha, o Bemtevi bloqueou clique, texto e Enter. O produto deixa a resolução da edição ao operador. A identificação do endereço depende da acessibilidade do Calc. A prova `pointer` verificou uma seta visível em duas posições, passagem dos cliques e ausência de ativação no desktop de teste. O teste não garante o comportamento de todos os clientes externos nem o isolamento universal do foco no desktop interativo.

## Reproduzir

Siga a [preparação local](daily-windows.md#reprodução-em-ambiente-local) para configurar `BENCH_HERMES`, `PYTHONPATH` e o ambiente com uv. Mantenha o desktop principal desbloqueado e o monitor secundário à esquerda. Use uma pasta nova. Os dois últimos grupos usam a cota do Codex conectado e enviam as telas de teste ao modelo.

```powershell
$dir = Join-Path 'dist' ('terra-' + [guid]::NewGuid().ToString('N'))
foreach ($test in 'pointer','pending','vision-check','documents') {
  uv run --no-sync python evals/daily_windows.py $test --out $dir
  if ($LASTEXITCODE) { throw "Falha em $test" }
}
foreach ($test in 'terra-edge','terra-office') {
  uv run --no-sync python evals/daily_windows.py $test --out "$dir/primeira"
  if ($LASTEXITCODE) { throw "Falha em $test" }
  uv run --no-sync python evals/daily_windows.py $test --reverse --out "$dir/segunda"
  if ($LASTEXITCODE) { throw "Falha em $test" }
}
```

A versão atual do teste sempre usa o verificador revisado do Writer. Consulte os [dados por tentativa](benchmarks/2026-12-27-terra-windows.json), as [metas e ferramentas](../evals/fixtures/daily_terra.py) e o [avaliador](../evals/fixtures/daily_worker.py).
