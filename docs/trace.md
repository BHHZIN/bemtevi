# Decalque do Bemtevi

Abra **⋯ → Decalque** na barra ou clique com o botão direito no orbe e escolha **Decalque**. Para abrir a janela diretamente no terminal, execute `bemtevi trace`. Para começar com um arquivo, use `bemtevi trace "imagem.png"`.

![Janela de decalque com ampliação sincronizada](media/trace.png)

Escolha **Abrir PNG** e selecione o modo. A prévia da direita acompanha a escolha. Role sobre um detalhe para ampliar as duas imagens no mesmo ponto. Arraste para inspecionar os contornos. Dê um clique duplo ou use o botão com a ampliação atual para ajustar a imagem ao painel.

| Modo | Quando usar | O que a ferramenta faz |
|---|---|---|
| Curvas | Ilustrações com traços suaves | O VTracer constrói formas com curvas. A máscara de opacidade vem da referência. |
| Polígonos | Gráficos angulares e ícones | O VTracer usa segmentos retos. As cores e os detalhes podem mudar. |
| Cópia exata | Preservar o PNG na grade de pixels original | O Bemtevi agrupa faixas horizontais da mesma cor e reconstitui os pixels em uma tela vazia. O SVG pode conter muitos caminhos. |

**Salvar** pede uma pasta-pai e cria uma subpasta com o nome do arquivo seguido de `-trace`. Se o nome já existir, escolha outro diretório. Você recebe `trace.svg`, `trace.png` e `metrics.json`. Para guardar várias versões do mesmo desenho em uma pasta, use a linha de comando e indique destinos novos com nomes diferentes.

### Teclado

| Ação | Atalho |
|---|---|
| Abrir e salvar | Ctrl+O e Ctrl+S |
| Curvas, polígonos e cópia exata | Ctrl+1, Ctrl+2 e Ctrl+3 |
| Ampliar, reduzir e ajustar | Ctrl++, Ctrl+− e Ctrl+0 |
| Deslocar as prévias | Ctrl+setas |
| Fechar | Esc |

### Medidas e limites

- **Caminhos** conta os elementos SVG, inclusive os da máscara. Um caminho pode agrupar muitas faixas.
- **Silhueta** compara interseção e união dos pixels com alfa de pelo menos 128. A máscara derivada da referência favorece essa medida.
- **Pixels iguais · PNG** mede a proporção de pixels com os quatro canais RGBA idênticos na união visível. O fundo totalmente transparente comum não aumenta a pontuação. A cópia exata conserva o PNG visível. Leitores de SVG podem arredondar cores semitransparentes.
- **Erro de cor** é a média dos erros absolutos dos canais RGB ponderados pela opacidade, de zero a 255. Quanto menor, melhor.
- Escolha um PNG estático com até 8 MiB, 1.048.576 pixels, 4.096 pixels por lado e oito bits por canal. Referências inteiramente transparentes, animações e arquivos complexos demais são recusados. O SVG tem limite de 32 MiB. A cópia exata admite até 131.072 cores visíveis distintas. O processamento local não lê a área de transferência, não depende de modelo e remove os metadados do arquivo original.

## Terminal e MCP

```powershell
bemtevi trace "imagem.png" --mode spline --out "curvas"
bemtevi trace "imagem.png" --mode polygon --out "poligonos"
bemtevi trace "imagem.png" --mode exact --out "copia"
```

Com `--out`, o comando informa as métricas em JSON e não abre janelas. O executável e o instalador incluem as dependências necessárias.

Para uma sessão de automação, configure um servidor **separado** por stdio no cliente MCP. Escolha um nome distinto de `bemtevi_desktop`. Exemplo para um cliente que aceita a chave `mcpServers` no arquivo de configuração.

```json
{
  "mcpServers": {
    "bemtevi_trace": {
      "command": "bemtevi",
      "args": ["trace", "D:/Arte/entrada.png", "--mcp", "--out", "D:/Arte/saida-nova"]
    }
  }
}
```

O operador escolhe uma única imagem e um destino novo ao iniciar. Se o comando não estiver no PATH, indique o caminho absoluto de `bemtevi.exe`. O servidor aceita apenas duas ferramentas.

1. `bemtevi_observe` mostra a referência sem metadados ou a última prévia.
2. `bemtevi_act` com `mode` igual a `spline`, `polygon` ou `exact` gera a prévia. Nos modos vetoriais, `precision` vai de 4 a 8 e `difference` de 1 a 64. Os padrões são 8 e 1.
3. Depois de conferir a prévia, `bemtevi_act` com `mode="save"` grava a última conversão bem-sucedida uma vez. Uma nova tentativa de conversão que falhe invalida a prévia anterior.

As ferramentas não recebem caminhos e não controlam o desktop. O cliente MCP verá o conteúdo da referência ou da prévia quando solicitar imagens e poderá encaminhá-las ao modelo escolhido. Só use esse modo com arquivos que você autoriza compartilhar. A barra e a CLI sem MCP fazem a conversão inteiramente local.

## English

Choose **⋯ → Trace** in the bar or use the orb menu. Open a static local PNG with Ctrl+O. Choose Curves, Polygons or Exact copy with Ctrl+1, Ctrl+2 or Ctrl+3. Scroll to zoom both previews together, drag to pan, and double click or press Ctrl+0 to reset. Ctrl+S creates a new folder containing the SVG, PNG and measurements. Existing folders are never overwritten.

The CLI examples above work without a model or a desktop session. The PNG limit is 8 MiB, 1,048,576 pixels, 4,096 pixels on either side, and eight bits per channel. Both vector modes use VTracer with an opacity mask derived from the reference. Exact copy reconstructs visible RGBA samples from runs of color. Inspect the exported PNG for pixel equality. SVG viewers may round translucent colors differently. The metrics measure visible pixel equality, silhouette overlap, mean premultiplied color error and path count. These are reference-assisted operations, distinct from freehand drawing.

The separate stdio server uses only the local input and new output directory specified at launch. Use `bemtevi_observe` for the image, then `bemtevi_act` with `mode` set to `spline`, `polygon` or `exact`. Inspect the result and pass `mode="save"` once. It provides no desktop input or arbitrary file access. Only authorize references that you may share with the MCP client and its model.
