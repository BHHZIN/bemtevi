# Efeito visual da rolagem no Windows

O executor verifica `scroll X Y DX DY` na janela vinculada por mensagens e em sessões Windows com `shared_input_locked`, inclusive no Codex. Use um eixo por comando. Se os dois valores forem zero ou os dois forem diferentes de zero, o executor recusa a ação antes do envio.

O Bemtevi consulta a identidade e a geometria da janela antes e depois de cada captura. Ele usa `PrintWindow` no HWND do alvo, sem recortar o monitor. A comparação é local e mantém apenas uma faixa reduzida em memória entre leituras. Cada captura espera até 1,5 s. Se uma captura ficar bloqueada, outra verificação de rolagem falha enquanto a primeira ocupar o recurso.

Após um único envio do comando, o executor aguarda cerca de 100 ms para a repintura e compara faixas de até 192 × 1024 pixels junto ao ponto solicitado. Busca conjuntos de linhas únicas com deslocamento predominante, distribuídas pelo painel e com variação de contraste na coluna do ponto. Para `DY` positivo, espera que o conteúdo suba. Para `DX` positivo, espera que vá à esquerda. O resultado informa um deslocamento visual em pixels. Essa medida não confirma o número de passos consumidos nem qual item ficou visível.

No limite de uma lista, com pouco contraste, linhas repetidas, animações, repintura lenta ou salto maior que a área comparável, o resultado pode ser inconclusivo. A ação pode já ter ocorrido. O lote MCP para e o executor não repete o comando nem usa o mouse físico. Observe a janela novamente antes de decidir o próximo passo. Uma animação que simule a translação do painel ainda pode confundir a verificação.

## Validação

Os testes em `tests/test_action_effect.py` usam apenas janelas simuladas e imagens sintéticas. Para uma validação manual no Windows, use dois painéis independentes com linhas numeradas. Confira os dois sentidos de cada eixo, início e fim da lista e interrupção antes de um segundo comando. Verifique no aplicativo qual painel se moveu e se o foco e o ponteiro físico do usuário ficaram preservados no outro monitor.
