# Desenho com GPT-6.1 Terra e entrada em segundo plano

> Registro histórico. As versões e condições deste documento não representam uma comparação oficial da RC12 ou da v1. [Protocolo de comparação](comparison-protocol.md).

Em 26/12/2026 o Bemtevi e o driver instalado do Hermes entregaram o mesmo traço em três tentativas cada. O Freefall entregou os eventos de pressionar e soltar, e a tela permaneceu em branco. O Paint do Windows recusou o arrasto de fundo do Bemtevi. O desenho da Miku usou o JS Paint em uma janela isolada. São experiências distintas.

## O que o teste mede

Windows 11 x64, dois monitores de 1920 × 1080, Python 3.12.10 e árvore de trabalho modificada do Bemtevi 0.24.0rc2 com base em `6d3d1b2`. A [janela de teste Win32](../evals/fixtures/BemteviDragTarget.cs) de 440 × 230 px ficava no monitor à esquerda, em (−1440, 475), sem ativação e sem capturar o mouse. O verificador comparou os pixels antes e depois de cada tentativa, os extremos e os eventos de movimento com o botão pressionado. [Medições individuais e hashes](benchmarks/2026-12-26-background-drag.json).

| Caminho utilizado | Linhas completas | Movimentos por linha | Pixels de tinta | Tempo mediano de uma chamada |
|---|---:|---:|---:|---:|
| Bemtevi por MCP | 3/3 | 14 | 871 | 266 ms |
| Driver do Hermes por MCP, `cua-driver` 0.34.0 | 3/3 | 14 | 871 | 785 ms |
| Freefall Windows 0.3.0, cliente real com planejador local roteirizado | 0/3 | 0 | 0 | Sem medição equivalente |
| Controle direto do executor do Bemtevi, sem transporte MCP | 3/3 | 14 | 871 | 222 ms |
| Skydive | Sem execução | — | — | — |

Os tempos medem a chamada de ação após a observação. O relógio para na resposta. O verificador de pixels roda depois. O servidor do Bemtevi utilizou a geometria fixa da janela em modo privado, sem captura ou árvore UIA na chamada. O driver do Hermes obteve a janela antes do arrasto. As diferenças de transporte, limites de taxa, observação e custo de cada resposta afetam o resultado. As tentativas ocorreram em grupos consecutivos e as amostras são pequenas. O primeiro tempo do driver foi 291 ms e os seguintes foram 785 e 787 ms. O teste não estabelece um multiplicador de velocidade entre produtos, nem avalia planejamento, qualidade artística, fala ou uso geral de aplicativos.

### Protocolo de reprodução

1. Compile a janela de teste no Windows com `csc.exe /target:winexe /r:System.Drawing.dll /r:System.Windows.Forms.dll /out:BemteviDragTarget.exe evals\fixtures\BemteviDragTarget.cs`. Execute `.\BemteviDragTarget.exe -1440 475` em uma região livre de um monitor com a mesma geometria. A janela expira em 90 segundos. Confira o PID, título e posição antes de cada ação.
2. Envie `WM_APP + 16` à janela para limpar e leia uma captura de controle com `PrintWindow`. O quadro branco tem uma barra azul. Use uma linha de (65, 91) a (265, 166) nas coordenadas locais, espessura 4 e cor `#39C5BB`. A janela recebe o mesmo gesto e desenha apenas ao receber `WM_MOUSEMOVE` com `MK_LBUTTON` entre o início e o fim.
3. No Bemtevi, use o executor Windows com observação restrita ao retângulo exato da janela em escala 1:1, processo fixado e retorno sem imagem. Envie `drag 65 91 265 166` com modo `review` e cursor próprio. No ensaio, os métodos de entrada física também tinham um bloqueio que gerava erro em caso de chamada. Rode uma série direta e outra pelo MCP via stdio.
4. No [driver usado pelo Hermes](https://hermesagent.com/docs/user-guide/features/computer-use), peça `get_window_state` com o PID e HWND da janela e limite de 2000 px. A imagem devolvida media 438 × 228, com um pixel de margem retirado em cada lado. A chamada `drag` usou (64, 90) a (264, 165), `duration_ms=200`, `steps=14` e `delivery_mode=background`. Uma calibração anterior produziu um deslocamento de um pixel e foi excluída antes das tentativas com os mesmos extremos.
5. O cliente [Freefall Windows 0.3.0](https://github.com/walidboulanouar/freefall/blob/v0.3.0/clients/windows/README.md) recebeu `--mode background --private BemteviDragTarget` com um servidor local em loopback e o provedor de teste do projeto. O cliente Windows usou a captura e a entrada reais. A captura privada de 456 × 246 tinha borda de 8 px. O script do planejador enviou `drag 73 99 273 174` e `done`. Não houve envio a serviços externos. Os eventos de botão nas duas pontas foram recebidos. O [código de fundo dessa versão](https://github.com/walidboulanouar/freefall/blob/v0.3.0/clients/windows/src/background.rs) guarda a posição das etapas intermediárias para os eventos seguintes de botão. Isso explica o resultado específico da janela de desenho. A [versão 0.3.1](https://github.com/walidboulanouar/freefall/releases/tag/v0.3.1) não foi instalada nem medida.
6. Após cada resposta, espere 320 ms. Leia os movimentos em `WM_APP + 17` e as coordenadas de início e fim em `WM_APP + 18` e `WM_APP + 19`. Confirme a caixa de tinta (64, 90, 267, 168), os 871 pixels coloridos e a igualdade das imagens. A janela não estava em primeiro plano nas verificações finais. Isso não monitora cada instante de foco.

## Paint e cursor próprio

No Microsoft Paint 11.2609.441.0, um teste do `cua-driver` informou entrega do arrasto em segundo plano, sem alteração na área de desenho. O executor reconhece que a janela WinUI não aceita esse caminho. Antes da correção, uma calibração em primeiro plano no Bemtevi marcou 874 pixels e o uso do ponteiro do Windows atrapalhou o usuário. A sessão física foi interrompida e não houve repetição em primeiro plano. O teste posterior incluiu `auto` e `never`, cada um com e sem alvo fixado. Os quatro casos recusaram a ação, com zero tentativas de entrada física, foco preservado e pixels inalterados.

A [política de cursor](background.md) agora exige uma escolha local para emprestar o mouse e o teclado. O cliente MCP não pode ativar o modo físico sozinho. A seta visível é uma indicação do alvo. Ela não cria um segundo dispositivo no Windows. Uma ação UIA pode ativar seu próprio aplicativo e os pedidos `focus` e `open` ainda podem mudar o foco.

## Desenho por ferramenta

O modelo `gpt-6.1-terra` usou Codex CLI, esforço `xhigh` e somente duas ferramentas MCP. O [adaptador experimental](../evals/paint_studio.py) executa o JS Paint 1.1.0 em Edge sem janela, com perfil temporário. O app vem do [código do JS Paint](https://github.com/1j01/jspaint/tree/v1.1.0) servido por rotas locais. Playwright recebe cliques e movimentos exclusivos dessa página. O adaptador prepara opções de cor e ferramenta, interpola os gestos e confirma cada edição no histórico do programa. Os polígonos, o lápis, as elipses, o balde e a borracha do próprio aplicativo aplicam as marcas. O servidor exporta os pixels do documento para PNG. A referência visual foi anexada ao modelo e não foi importada na tela de pintura.

É uma extensão de avaliação com gestos de alto nível. O servidor de desktop convencional não oferece esses comandos. Não houve corrida de quatro agentes desenhando Miku. O [benchmark publicado pelo Hermes](https://github.com/NousResearch/hermes-agent/pull/173479) mede outro desenho, modelo e ambiente. A [documentação do Skydive](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows) descreve voz, orientação e execução com cursor próprio. Não havia cliente Skydive utilizável para repetir a prova aqui.

### Resultados do Terra

| Desenho | Tamanho do PNG | Ações confirmadas no histórico | Segundos de sessão |
|---|---:|---:|---:|
| Retrato horizontal, antes de receber o modelo visual | 2400 × 1520 | 267 | 332,23 |
| Corpo inteiro usando a referência | 2058 × 2400 | 340 | 483,35 |
| Revisão de expressão, roupa e proporções | 2058 × 2400 | 136 | 263,12 |
| Ajuste final da silhueta | 2058 × 2400 | 65 | 180,50 |

O redesenho de corpo inteiro somou **541 ações** em três sessões, incluindo 13 usos de Desfazer. Foram **15min27s** no cliente, incluindo os retornos de imagem, sem os intervalos de preparação entre sessões. A revisão reabriu o PNG do próprio Terra. Conferimos o SHA-256 de cada etapa. O adaptador detectou três falhas de lote na primeira sessão de corpo inteiro, duas por ausência da edição esperada no histórico e uma pelo limite de linhas. O modelo retomou o trabalho. Os PNGs e a referência ficaram fora do pacote de distribuição. [Contagens, tempos e hashes](benchmarks/2026-12-26-terra-paint.json).

Na referência transparente de 343 × 400, comparamos o alfa de cada pixel à média da área correspondente de 6 × 6 no resultado. Consideramos ocupados os pixels com alfa de pelo menos 128. A interseção dividida pela união passou de 30.572 / 43.522 (70,2%) a 31.025 / 42.398 (73,2%). A métrica avalia a sobreposição espacial da silhueta. Ela ignora expressão, cores, sombras e outros detalhes internos. As revisões receberam tanto a imagem quanto medições de contorno em linhas selecionadas. O redesenho ficou mais frontal e simétrico, com mechas mais compactas e sombras mais marcadas.

### Como conferir o experimento de desenho

1. Descompacte [JS Paint v1.1.0](https://github.com/1j01/jspaint/releases/tag/v1.1.0) em uma pasta local. Neste ensaio o ZIP da tag, obtido via codeload do GitHub, teve SHA-256 `66ae29309054d5e87db84f1da3d4c49170dd952fdfd218fde15ecdf4f3a80895`.
2. Use um ambiente de avaliação com Bemtevi e Playwright Python. A rodada usou Playwright 1.66.1 e o canal `msedge`. Para outro Chromium do Playwright, instale o navegador no ambiente apropriado e omita `--channel msedge`.
3. Conecte o cliente MCP ao processo abaixo por stdio. Aponte `--out` para uma pasta nova. O argumento `--portrait` define as coordenadas lógicas 343 × 400 e a escala 6. Sem ele o modo horizontal usa 1200 × 760 e a escala 2. Para retocar apenas um desenho anterior do experimento, acrescente `--resume CAMINHO_DA_SESSAO_ANTERIOR` e mantenha a saída em outra pasta.

```powershell
uv run --no-sync --with playwright==1.66.1 python evals/paint_studio.py --app "D:\lab\jspaint-1.1.0" --channel msedge --portrait --out "D:\lab\desenho-01"
```

4. O cliente enxerga `bemtevi_observe`, com recorte opcional, e `bemtevi_act`, com até 20 gestos por lote. Por exemplo, `pen 147F87 1 M50 50 Q80 15 120 50`. Um arquivo `STOP` na pasta de saída interrompe o adaptador. O agente de teste não possui ferramentas de terminal, de arquivo ou de navegação. A seleção de modelo e o envio de uma imagem de referência ficam a cargo do cliente.
5. Confira `gestures.jsonl`, `drawing.png`, `view.png` e `window.png`. O histórico de desfazer usa até 32 passos ao final de cada lote na versão atual. Os arquivos de sessão ficam locais. O executável distribuído não inclui o JS Paint, o Playwright, as imagens do usuário ou o servidor de avaliação.

### Decisão para o produto

Primeiro, preservar o dispositivo humano e distinguir uma ação aceita pelo sistema de um resultado confirmado no aplicativo. Depois, oferecer superfícies isoladas onde o programa aceite entrada independente e verificar cada edição antes de prosseguir. Para comparar produtos, repetir tarefas completas com o mesmo modelo, a mesma versão do aplicativo, idênticas permissões e um verificador de resultado. Registrar também mudanças de foco, interferência física e retomada depois de interrupções. O desempenho de um arrasto isolado é insuficiente para escolher um vencedor geral.
