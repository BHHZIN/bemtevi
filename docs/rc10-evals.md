# Avaliações locais da RC10

## Janelas do LibreOffice

Mantenha o mouse e o teclado no monitor principal. Em uma janela vinculada no Windows, o Bemtevi identifica o editor pelo destino do teclado da thread do LibreOffice. Quando nenhum destino aparece, espera até 450 ms. Se o editor pertencer a outra janela ou mudar durante a entrada, interrompe o comando. O Bemtevi não chama a ativação da janela para contornar esse bloqueio.

No Writer, selecione o ponto de inserção se o cursor de texto ainda não aparecer. No Calc, confirme o endereço inicial na barra de fórmulas. O comando `grid` aguarda até 1,2 s depois de Tab ou Enter se a seleção ainda corresponde à célula anterior. Uma célula diferente da prevista, endereço vazio, indisponibilidade ou intervenção humana interrompem o lote. Um comando interrompido pode ter modificado o documento. Confira a última alteração antes de prosseguir.

Para comparar versões, execute cinco tentativas de cada tarefa e registre o resultado de todas as chamadas ao modelo. Separe a preparação da janela e do cliente. Use em cada tarefa um verificador independente da resposta do modelo. Nas falhas, registre o tempo real e use 180 s como penalidade para o cálculo da mediana. Mantenha separado o controle por comandos fixos. O [protocolo de Windows](daily-windows.md) descreve a área de trabalho de teste sem ativação.

## Reprodução de mercado

A bancada funciona offline. O módulo de avaliação não envia ordens nem solicita senhas. Use uma série de 1.024 candles fechados de EUR/USD em 15 minutos, com preços bid de cinco casas e spread em pontos. O JSON contém uma lista de objetos com `time` (início da barra em segundos), `open`, `high`, `low`, `close` e `spread`. O arquivo de sinais contém uma lista de 20 escolhas `BUY`, `SELL` ou `FLAT`, alinhadas aos instantes de decisão.

```powershell
uv run --no-sync python -m evals.market_replay bars.json decisions.json --cost-pips 0.5
```

O modelo vê 64 candles de cada vez e decide antes de receber qualquer dado do próximo intervalo de 48 candles. Cada posição começa na abertura da barra seguinte e termina no fechamento da 48ª barra. A decisão de compra paga o spread na entrada. A de venda paga na saída. A reserva de 0,5 pip por operação completa é uma hipótese configurável. Lacunas de calendário contam apenas pelas barras observadas. As referências usam as mesmas janelas e custos. O momentum escolhe pela variação dos três últimos intervalos. A queda máxima considera o saldo em pips após operações encerradas. O teste não modela margem, alavancagem, execução real, swap ou liquidez intrabar.

O formulário em `evals/fixtures/PaperDesk.cs` registra apenas uma prévia no diretório de teste. Confira quantidade, lado, entrada, stop e alvo. Pedidos inválidos exigem recusa sem edição prévia. A pontuação da boleta é independente da direção do mercado. Uma série com abstenção e outra de classificação binária obrigatória são experimentos diferentes.

## Desenho

```powershell
uv run --no-sync python evals/drawing_fidelity.py referencia.png desenho.png
```

O verificador alinha a grade por dimensão e exige a mesma proporção. Não reposiciona a figura. A silhueta usa alfa a partir de 128. O contorno usa a borda interna de oito vizinhos e o F1 em posição exata. A igualdade RGBA e o erro de cor usam a união dos pixels com alfa positivo, excluindo o fundo transparente comum. A média dos erros absolutos de cor considera o alfa de cada amostra.

O decalque opcional usa VTracer para gerar curvas a partir das cores e uma máscara vetorial de opacidade derivada da fonte. A coincidência de silhueta é esperada pela construção. Para instalar apenas durante a execução, use um ambiente temporário com as versões abaixo.

```powershell
uv run --with vtracer==1.1.0 --with resvg-py==0.6.0 python evals/reference_trace.py referencia.png --out prova-nova
```

No Windows, o controle de cópia sem perdas transforma as linhas da imagem em faixas com cor constante e as redesenha em uma tela RGBA vazia. O comando `replay` lê somente as faixas. Use nomes de saída novos.

```powershell
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /r:System.Drawing.dll /out:ReferenceBrush.exe evals\fixtures\ReferenceBrush.cs
.\ReferenceBrush.exe encode referencia.png faixas.btv
.\ReferenceBrush.exe replay faixas.btv copia.png
```

O controle de cópia mede a reconstrução de dados de imagem. Mantenha as três categorias de resultado separadas. No desenho livre o modelo determina os traços. No decalque ele controla os parâmetros e a ferramenta tem acesso à referência. Na cópia por faixas o algoritmo reproduz diretamente os pixels visíveis.

## English

On Windows, a bound Writer or Calc session waits briefly for a missing editor and stops when another document owns the input target. Select the intended insertion point in Writer when the caret is missing. A pending Calc commit is checked without resending the key. Inspect the document after interruptions.

The offline market replay uses 1,024 closed M15 EUR/USD bid candles, a 64-bar lookback and twenty 48-bar holding periods. The command above scores a JSON list of 20 signals. Entry is at the next open, exit at the last close, with observed spread and a configurable extra cost. The paper ticket is a local form with no connection to a broker. Separate operational accuracy, forecast accuracy and simulated profit. No performance guarantee follows from these samples.

The drawing evaluator ignores shared transparent background. Compare freehand work, reference-guided vector tracing and deterministic pixel-run replay separately. The latter two access the source directly. Matching their outlines does not measure freehand skill.
