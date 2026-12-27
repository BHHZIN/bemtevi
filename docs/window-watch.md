# Observação local durante um lote MCP

Em uma janela vinculada pelo modo `messages` ou na janela privada do Codex no Windows, o `bemtevi_act` acompanha chamadas com cliques, arrastos, digitação ou teclas em `review` ou `auto`. A observação termina com a chamada. Guia, simulação e toque ficam fora desse mecanismo. A [rolagem](action-effect.md) usa uma verificação própria.

A observação consulta só a janela vinculada pelo operador. O leitor verifica o vínculo antes e depois de pedir os pixels a `PrintWindow`. Se a janela mudar de processo, classe, posição, monitor ou título, ou se um diálogo modal bloquear o alvo, o lote para. A navegação com setas mantém a exceção para contadores numéricos do Chromium, com a verificação de documento do executor. A atividade física no escopo do agente e o pedido de parada também interrompem o lote.

Em geral, o leitor captura uma amostra antes da primeira ação, entre ações e no final. Uma ação demorada recebe amostras adicionais a cada 150 ms, ou 300 ms para sequências de setas, além do tempo de captura.

Em lotes só de setas com um documento do Chromium em foco na janela vinculada por `messages`, o leitor aguarda uma captura no início e outra no fim. As amostras periódicas continuam em segundo plano. O relatório mostra um único sinal para a sequência inteira, sem atribuir mudanças a teclas individuais. Antes de cada seta, o Bemtevi confere a janela, a política e as interrupções. Se o contador do título mudar entre setas, a leitura de acessibilidade pode ser refeita uma vez. O contador pode avançar novamente durante essa leitura se o documento em foco mantiver a mesma identidade e os mesmos limites. Nenhuma tecla é reenviada.

No Calc, a leitura de pixels acompanha a seleção inicial e cada célula concluída. Não ocorre durante a edição da célula. O executor confere o endereço por acessibilidade antes da digitação, antes da confirmação e após a mudança de célula. As regras de segurança, confirmação e interrupção continuam valendo.

Se houver cliques por coordenadas ou arrastos depois da primeira instrução, o leitor registra uma referência visual no início do lote. Antes de cada um desses comandos posteriores, pede uma amostra nova e compara regiões de 33 × 33 pixels em torno do clique ou das duas extremidades do arrasto. Se alguma região estiver diferente, ou se a leitura não terminar em 1,5 s, as ações restantes são canceladas. Use `bemtevi_observe` para planejar novamente. Uma mudança passageira que já desapareceu na nova leitura não impede a ação. Uma animação ainda visível sobre o botão pode impedir o clique.

O relatório traz a contagem de amostras e de mudanças na miniatura. O sinal `+` indica mudança visual e `?` indica que a amostra foi inconclusiva. Confira o resultado no aplicativo antes de prosseguir. Uma janela pode mudar entre a leitura e o envio, e controles diferentes podem ter a mesma aparência. A comparação começa no próprio lote e não cobre mudanças anteriores à primeira instrução. Prefira referências de controles quando disponíveis.

O leitor mantém em memória a miniatura mais recente de 96 × 54 pixels e assinaturas das regiões. Não salva os quadros em disco nem os transmite ao modelo. O cliente MCP recebe o relatório ao fim da chamada e a observação final conforme `include_image` quando o lote termina com sucesso. Em falha ou interrupção durante o acompanhamento, recebe apenas texto. Uma chamada nativa já iniciada pode demorar a retornar mesmo após a parada. O resultado atrasado é descartado e o processo limita a uma captura desse leitor por vez.

## English

The MCP client receives a summary of local window samples taken during input. Only the most recent thumbnail and small region fingerprints stay in memory. The interim frames are never sent to the model. The normal final image follows `include_image` for successful batches. A changed future click or drag location, an unexpected window change or an unavailable sample stops the batch.

The signs `+` and `?` indicate visible activity or an inconclusive observation. Check the application before claiming success. Calc samples cover the initial selection and each completed cell. Animations can cause a stop. A visual match cannot establish that the intended target is still present.

For arrow-only batches in a bound Chromium window using `messages` with a focused document, the reader waits for the initial and final captures. Periodic sampling continues in the background. One sign covers the whole sequence. Each key still goes through window, policy and interruption checks. A numeric title change can trigger one additional accessibility read. The same document must retain focus, identity and bounds. Keys are never replayed.
