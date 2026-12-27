# Ações locais na janela vinculada

No Windows, abra a janela de trabalho no monitor secundário, escolha **Alt+2** na barra e mantenha o transporte por mensagens. O MCP precisa de uma observação recente. Com Codex, a barra pode fornecer a primeira imagem no próprio pedido, com consentimento prévio. Cada ação passa pela política local. Ações que exigem aprovação não são repetidas automaticamente.

## Texto HTML

Coloque o cursor de edição em um campo de texto simples antes de digitar. A marcação deve ser uma string JSON com tags fechadas. O exemplo usa três comandos na mesma chamada de `bemtevi_act`. Ajuste as coordenadas aos controles que aparecem na sua imagem.

```text
click 250 215
type_html "<h1>Recados</h1><ul><li>Conferir os totais</li><li>Revisar</li></ul>"
click 610 122
```

O comando aceita html, head, body, title, h1 a h6, p, ul, li, strong, b e em, sem atributos ou scripts. O limite é de 2.000 caracteres. Quebras de linha podem pedir confirmação. O comando apenas digita o texto. Verifique o arquivo salvo e a página aberta separadamente.

## Tabelas do Calc

Com a planilha visível e fora do modo de edição, envie só uma linha. Aponte para o centro da célula inicial. O endereço e as coordenadas devem corresponder à janela observada.

```text
grid B2 198 212 [["Item","Unidades"],["Papel","25"],["Caneta","10"]]
```

Uma alternativa compacta usa vírgulas entre colunas e uma barra vertical entre linhas.

```text
grid B2 198 212 Item,Unidades|Papel,25|Caneta,10
```

Os dois formatos usam as mesmas verificações. O formato compacto não aceita aspas, campos vazios, espaços junto aos separadores ou separadores dentro de um valor.

A seleção inicial é um clique seguido por uma nova observação. O lote de dados aceita até 12 valores em uma matriz retangular de strings alfanuméricas, com espaços internos e até 64 caracteres por célula. A ferramenta não aceita fórmulas. Confirme que a área de destino pode ser preenchida. O comando pode substituir valores existentes e não desfaz edições parciais.

O executor verifica a seleção ao longo do lote. Uma mudança inesperada, recusa, interrupção ou controle de acessibilidade indisponível interrompe os próximos passos. Observe novamente e confira o conteúdo antes de decidir como continuar.

No Calc, as mensagens de clique podem esperar até 900 ms pela resposta do aplicativo enquanto a barra de fórmulas é atualizada. Essa espera termina assim que o aplicativo responde. O executor não repete um clique incerto. A [leitura visual da janela](window-watch.md) acontece entre células concluídas e preserva as verificações de seleção.

## English

The same checks apply to the compact form `grid B2 198 212 Item,Units|Paper,25|Pen,10`. Use commas between cells and a vertical bar between rows. Do not add spaces around delimiters or quote fields.

Bind a Windows Calc window using messages and observe it first. Send `grid CELL X Y JSON` as a standalone command. Specify the start cell and its visible center. The executor clicks the cell, verifies the address and types a rectangular array of at most 12 simple alphanumeric strings. Existing values can be overwritten. Partial edits are not rolled back. Check the resulting sheet.

Use `type_html` with a quoted JSON string in a plain text field. Only the passive tags listed above are supported, without attributes. Save and open the preview using the editor's controls. Verify the result in the application. Never resend an uncertain batch.

For Calc, each mouse button message can wait up to 900 ms for a response. Window sampling happens between completed cells. The executor still checks the address before typing, before committing and after advancing.
