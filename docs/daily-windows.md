# Windows · tarefas de uso diário e proteção de foco

> Registro histórico. As versões e condições deste documento não representam uma comparação oficial da RC12 ou da v1. [Protocolo de comparação](comparison-protocol.md).

Na medição de 27/12/2026 UTC, o Bemtevi concluiu **35 de 40** tarefas e o backend Computer Use do Hermes concluiu **30 de 40**. O resultado é específico desta máquina, destes programas e da entrada em segundo plano. Houve 25 pares em que ambos concluíram a mesma tarefa na mesma repetição. Nesses pares, a mediana de leitura mais execução foi de **261,1 ms** para o Bemtevi e **1.103,4 ms** para o Hermes.

## Resultados com os documentos abertos

| Aplicativo e resultado esperado | Bemtevi | Hermes | Mediana Bemtevi | Mediana Hermes |
|---|---:|---:|---:|---:|
| Writer, digitar uma pauta com acentos | 5/5 | 5/5 | 831,7 ms | 1.138,7 ms |
| Writer, aplicar negrito à seleção | 5/5 | 5/5 | 224,2 ms | 1.123,0 ms |
| Calc, selecionar C2 partindo de A1 | 5/5 | 5/5 | 147,0 ms | 838,0 ms |
| Calc, digitar a fórmula e pressionar Enter | 5/5 | 0/5 | — | — |
| Calc, digitar a fórmula e clicar no botão de aceitar | 5/5 | 5/5 | 655,8 ms | 979,5 ms |
| Edge, preencher nome e cidade e salvar na página | 5/5 | 0/5 | — | — |
| Edge, filtrar e marcar o pedido 72 como conferido | 5/5 | 5/5 | 187,5 ms | 2.027,7 ms |
| Edge, selecionar e confirmar uma data local | 0/5 | 5/5 | — | — |

As medianas excluem tentativas sem par bem-sucedido. A mediana geral foi calculada sobre as 25 somas individuais, sem tirar a média das medianas ou somar os percentis de cada etapa. Cada falha e recusa entra no denominador dos acertos. Não há estimativa de custo nem medição do raciocínio de modelos.

O Bemtevi em revisão pediu confirmação para o botão “Confirmar data”. Sem operador, recusou a ação nas cinco tentativas. O driver do Hermes recusou Enter no Calc e texto no Chromium em segundo plano. A alternativa testada no Calc, clicar no botão de aceitar, concluiu todas as tentativas de uso diário nos dois sistemas. Não houve escalada para o teclado ou o mouse físicos.

## Estresse com criação repetida de planilhas

O segundo cenário repetiu as cinco tarefas de escritório e criou uma planilha a cada tentativa de Calc. As anteriores permaneceram ocultas no processo temporário. **Ambos chegaram a 13/25**. Os dois fizeram 10/10 no Writer. No Calc, cada um acertou 2/5 seleções de célula, 0/5 com Enter e 1/5 pelo botão. O Bemtevi registrou nove interrupções ou recusas e três comandos aceitos sem o efeito esperado. No Hermes, foram cinco recusas e sete resultados incorretos após comandos aceitos. Esse cenário mostra que a troca de documentos e o estado do editor ainda afetam a precisão. Não some esses números aos da tabela.

## O que mudou

- **Foco.** Atalhos e controles de diálogo conhecidos são bloqueados antes do envio. A prova com uma caixa nativa do Windows confirmou a recusa de Ctrl+O e de “Open file...”. Um botão diferente abriu uma confirmação 110 ms depois do clique. O comando seguinte não chegou à janela bloqueada. A área de trabalho ativa do operador não foi trocada.
- **Recuperação.** Na segunda tela interativa, um observador de eventos do Windows acompanha o foco durante a ação e por até 1,5 segundo depois, enquanto a sessão está aberta. A tentativa de restauração depende da janela e do processo anteriores ainda existirem e de não ter ocorrido intervenção humana. Os testes verificaram o registro real do observador e simularam as transições de foco. A prova com os aplicativos usou uma área Win32 separada. Ela não comprova restauração universal. O [Windows restringe as solicitações de primeiro plano](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setforegroundwindow).
- **Precisão.** No Edge, o botão de teste mudou 370 pixels para a direita e outro ocupou o local antigo. A referência antiga foi bloqueada. Após nova observação, o clique chegou ao botão correto. O servidor MCP também compara referências com a última janela apresentada.
- **Leitura.** Na mesma página do Edge, com uma passagem de aquecimento e dez medições alternadas, a enumeração tradicional em Python levou 53,9 ms na mediana e trouxe oito controles. A consulta agrupada de propriedades UIA levou 31,8 ms e trouxe 47 controles. O botão de confirmação apareceu nas dez leituras novas e em nenhuma das anteriores. Este é um teste de leitura, separado da captura e da execução. A consulta não solicita o conteúdo de campos de texto e não reutiliza os controles entre observações.
- **Digitação.** O envio continua verificando interrupções e campos protegidos. No LibreOffice, a primeira mudança visível após o sinal de igual é conferida antes de enviar o resto da fórmula. Outra verificação precede o comando seguinte. Mudanças de pixels são um sinal de atividade. A verificação semântica da planilha ficou a cargo do avaliador independente.

## Protocolo e limites

A máquina usou Windows 11 x64 26300.10251, Python 3.12.10, duas telas 1920 × 1080, LibreOffice 26.2.6.2 e Microsoft Edge 159.0.4402.78. O código corresponde à candidata 0.24.0rc4, com alterações locais sobre `6d3d1b2`. O comparativo usou `WorkspaceDesktop` com mensagens, revisão, perfil temporário, sem interface Tk e sem motor Rust. No outro lado, carregamos `CuaDriverBackend` da instalação HermesBundled 2026.8563.939.0 em modo padrão, com `cua-driver` 0.34.0 e entrega explícita `background`. A [documentação de Computer Use do Hermes](https://hermesagent.com/docs/user-guide/features/computer-use) explica os caminhos de entrada disponíveis. O teste não atualizou o driver instalado.

As janelas foram abertas na mesma área de teste Win32, separada da área interativa. A execução usou programas reais, documentos de teste e uma página HTML local no Edge. Os roteiros foram fixos e a ordem dos dois executores foi alternada. Nenhuma mensagem ou inscrição foi enviada a terceiros. Cada tempo inclui uma observação e as chamadas de ação até a resposta. Exclui inicialização, preparação, tempo de validação independente e carregamento do modelo. A chamada ao executor do Bemtevi foi local. O backend instalado do Hermes usa seu próprio transporte para o driver. As fronteiras de medição, as verificações internas, a carga da máquina e a versão do driver influenciam os tempos. O resultado não compara chats completos nem agentes autônomos.

A API UNO só prepara e lê os documentos. O avaliador verifica o texto completo, peso da fonte, seleção de C2 e fórmula `=A2*B2` com resultado 210. No Edge o título reflete o estado concluído pela própria página. Os seletores de coordenadas foram calibrados em janelas de 1060 × 760. A imagem do Hermes era de 1044 × 751, com as margens descontadas. O verificador espera até 1,2 segundo por efeitos assíncronos. As tentativas de calibração foram excluídas antes da comparação final. Houve sessões interrompidas por perda da conexão UNO ao destruir uma planilha ainda em edição. Foram descartadas integralmente. O teste diário restaura o estado do documento aberto e, separadamente, o cenário `workbooks` retém cada planilha anterior sem destruí-la no meio do teste.

[Dados das 80 tentativas diárias, 50 de estresse e 20 leituras UIA](benchmarks/2026-12-27-daily-windows.json) · [Avaliador](../evals/daily_windows.py) · [Rotinas e verificação](../evals/fixtures/daily_worker.py)

## Reprodução em ambiente local

Use Windows com o monitor secundário à esquerda, escala de 100%, terminal na raiz do projeto, os aplicativos acima instalados nos caminhos padrão, Hermes Agent com o backend de Computer Use e `cua-driver` no PATH. Use uma pasta de saída nova para cada rodada. A preparação da dependência `psutil` separada evita carregar uma DLL privada da instalação MSIX no Python do projeto.

```powershell
uv sync --locked --inexact --extra dev --extra voice
uv pip install --target dist/daily/deps psutil==7.2.2
$env:PYTHONPATH = (Resolve-Path dist/daily/deps).Path
$env:BENCH_HERMES = Join-Path (Get-AppxPackage "*HermesBundled*").InstallLocation "app/resources/agent-payload/hermes-agent"
$dir = Join-Path 'dist' ('daily-' + [guid]::NewGuid().ToString('N'))
foreach ($task in 'dialog','relayout','office','edge','workbooks') {
  uv run --no-sync python evals/daily_windows.py $task --out $dir --trials 5
  if ($LASTEXITCODE -ne 0) { throw "Rodada incompleta em $task" }
}
uv run --no-sync python evals/daily_windows.py read --out $dir --trials 10
```

O teste usa um desktop temporário sem o ativar e um processo de avaliação com ciclo de vida controlado. O modo de entrada por mensagens só opera ali se comprovar que o processo e o alvo estão na mesma área de teste, distinta da área de entrada. O gesto de toque da tela secundária não é avaliado nesse cenário. O próximo passo é medir novamente o Calc sob troca intensa de documentos e investigar a disponibilidade real da célula antes de aceitar novos comandos.
