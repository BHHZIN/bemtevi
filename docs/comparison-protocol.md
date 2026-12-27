# Comparação entre Bemtevi, Skydive e Freefall

**Protocolo proposto, sem resultados oficiais.** A equipe do Bemtevi desenvolve um dos produtos avaliados. Quem publicar o comparativo deve declarar esse vínculo e disponibilizar material suficiente para outra pessoa repetir o teste.

## Antes de medir

1. Escolha uma versão distribuída de cada produto. Anote versão, data, origem, hash do pacote, modelo, esforço, plano e configurações. Identifique o commit do Bemtevi. Se a v1 substituir a RC12, abra uma série nova.
2. Defina previamente tarefas, instruções literais, arquivos de entrada, critérios de aceitação, tempo limite, número de tentativas e regra de interrupção. Registre o plano antes de ver os resultados. Faça ensaios de preparação separados.
3. Use a mesma máquina, sistema, aplicativo, arquivo inicial, idioma, escala, resolução, zoom e rede quando possível. Se os sistemas ou aplicativos forem incompatíveis, publique séries separadas com as diferenças. Não atribua ao agente uma diferença que também pode vir da plataforma.
4. Comece por uma série com as configurações que um usuário recebe. Identifique qualquer otimização, cache, processo aquecido ou recurso exclusivo. Quando o modelo não for o mesmo, a comparação é entre produtos completos. Uma série com o mesmo modelo e esforço responde a outra pergunta.
5. Use perfis descartáveis e arquivos sem dados pessoais. Nenhuma tarefa deve enviar mensagens, publicar, movimentar dinheiro ou alterar contas reais. Defina uma maneira independente de parar a prova.

## Desenho a partir de uma referência

Um desenho da Miku feito pelo operador é um **piloto** até que as condições estejam registradas. Guarde localmente a referência, o PNG produzido, o hash de cada arquivo e uma gravação que permita conferir como o desenho foi feito. Para um teste público reproduzível, escolha também uma imagem que possa ser redistribuída.

| Série | Acesso permitido | Resultado a comparar |
|---|---|---|
| Desenho pela interface | O modelo vê a mesma referência e escolhe os traços. Ações normais de ponteiro, teclado e ferramentas visíveis do editor. | Qualidade final, tempo, intervenções e término no aplicativo. |
| Desenho assistido | Adaptador, macros de formas ou conversão em curvas e polígonos. Identifique a extensão usada. | Qualidade e custo desse fluxo específico. |
| Reconstrução de pixels | Importar, colar, copiar ou reconstruir diretamente os dados do arquivo. | Fidelidade da transformação. Não entra na classificação de desenho. |

Na primeira série, use a mesma tela em branco, dimensões, fundo, cores, ferramentas, limite de tempo e referência. Permita que o modelo veja a referência sem entregar o caminho do original a uma ferramenta de conversão. Desabilite acesso externo a scripts, terminal, colagem e importação de imagens. Se algum desses meios for usado, registre o desvio e mantenha a tentativa no relatório. Não mude de categoria após ver a qualidade.

**Exemplo de pedido para a primeira série**

> Reproduza a ilustração de referência no documento em branco já aberto. Use apenas as ferramentas visíveis do editor, o ponteiro e o teclado. Não cole, importe, vetorize, execute código ou abra outros aplicativos. Pare ao terminar. Não salve sobre o original.

Exporte a tela de desenho no formato PNG, sem moldura do editor, cursor ou barra. Se o operador fizer a exportação, faça o mesmo para todos e declare se entrou no tempo. Não retoque nem realinhe o desenho. Com o checkout da mesma versão, compare os arquivos offline.

```powershell
uv run --no-sync python -m evals.drawing_fidelity referencia.png resultado.png
```

O avaliador exige a mesma proporção e amplia a imagem menor pelo vizinho mais próximo. Prefira dimensões idênticas. Use o mesmo tratamento de transparência em todas as entradas. A silhueta (`silhouette_iou`) e o contorno (`contour_f1`) usam a máscara de opacidade. Em duas telas totalmente opacas, podem coincidir até com desenhos diferentes. Nesse caso, marque essas medidas como não informativas. A igualdade RGBA (`exact_rgba`) pode ser alta por causa de um fundo uniforme. Mostre também o erro de cor (`premultiplied_rgb_mae`), as imagens lado a lado e, se possível, julgamentos às cegas com ordem sorteada. Nenhuma dessas métricas isolada equivale a uma porcentagem de semelhança artística.

## Tarefas de uso diário

| Tarefa | Conferência independente |
|---|---|
| Revisar texto | Leia o arquivo salvo e confira se o restante do documento não mudou. |
| Preencher uma planilha | Compare valores, fórmulas e intervalo alterado com uma cópia esperada. |
| Preencher um formulário local | Leia os campos e o contador de tentativas do aplicativo. |
| Trabalhar em duas janelas | Confira cada destino e o documento que deveria permanecer intacto. |
| Interromper um lote | Registre os efeitos antes e depois da parada, o foco e qualquer interferência no mouse humano. |

As [ferramentas locais](../evals/README.md) auxiliam em partes desse processo. Elas não executam automaticamente os três produtos em condições idênticas.

## Repetições e divulgação

- Alterne a ordem dos produtos de forma balanceada. Restaure o estado inicial antes de cada tentativa. Como ponto de partida, planeje cinco repetições por tarefa e produto. Amostras pequenas devem ser identificadas como exploratórias. Para alegações de confiabilidade, publique intervalos de confiança e justifique o tamanho da amostra.
- Meça da entrega do pedido até a verificação externa do efeito. Registre a preparação e o primeiro uso separadamente. Mostre tempos de sucessos, falhas e limites atingidos. Registre custo, passos e intervenções quando observáveis.
- Use uma linha por tentativa no [modelo de registro](../evals/comparison-template.csv). Classifique cada uma como `success`, `failure`, `timeout`, `intervention`, `unsupported` ou `skipped`. Ajuda humana que altera o resultado impede sucesso autônomo. Publique causas e todas as contagens.
- Calcule sucesso autônomo como sucessos divididos por tentativas iniciadas, incluindo falhas, intervenções e estouros de tempo. Publique também a cobertura sobre o total planejado e o número de incompatibilidades e casos pulados. Não use uma mediana só dos acertos para ocultar falhas.
- Preserve tentativas ruins. Se o verificador falhar, identifique a tentativa e repita o bloco nas mesmas condições para todos. Não escolha apenas o melhor vídeo. Publique instruções, versões, critérios, registros higienizados e limitações, inclusive tarefas em que outro produto venceu.

## English

This is a proposed protocol, with no official RC12 or v1 ranking. The Bemtevi team develops one of the products under test. Freeze public builds, prompts, inputs, timeouts, scoring and trial counts in advance. Report exact model, settings, OS, app and warm-up state. Separate incompatible platforms, default settings and tuned runs. Alternate product order and reset the starting state.

Treat a single drawing as a pilot. Separate UI drawing from assisted tracing and exact reconstruction. Use the same canvas and reference. Compare unedited exports and blind ratings. Alpha masks cannot distinguish fully opaque canvases and exact pixel matches can reward an empty background. Verify each task in the application. Keep every trial, including failures, interventions, timeouts, unsupported and skipped tasks. Publish success denominators, coverage, timings, limitations and a sanitized [trial log](../evals/comparison-template.csv). Do not transfer results to a different build.
