# Busca local de um quadro por cor

Depois de `bemtevi_observe`, envie uma linha sozinha a `bemtevi_act` no formato
`seek_color COR DURAÇÃO_S PASSO X0 X1 Y ESQUERDA TOPO DIREITA BASE`. Meça a barra e a área da
imagem na observação atual. O tempo retornado é estimado. Confirme o resultado na nova imagem.
Não use em páginas sem uma barra linear visível ou em vídeos em reprodução.

Pause o vídeo em um player que aceite cliques em segundo plano e mantenha visíveis a imagem e a barra de tempo linear. A busca exige uma janela previamente vinculada pelo operador com transporte `messages`. O player deve permitir captura da janela pelo Windows. A função não abre arquivos, não ativa janelas e não usa um modelo.

Em `bemtevi.core.video_seek.find_frame`, forneça uma observação recente da janela com os controles disponíveis para a política. O chamador deve manter a exclusividade do desktop, verificar o modo do cliente e conectar a interrupção do lote ao executor e ao argumento `abort`. O executor avalia cada clique em `review`, inclusive quando o modo local é `auto`. Uma ação que exija confirmação encerra a busca. Os modos `guide` e `dry-run` bloqueiam os cliques.

## Coordenadas e amostragem

- `bar=(x0, x1, y)` indica os extremos clicáveis e a altura da barra na imagem da janela em pixels nativos.
- `region=(left, top, right, bottom)` delimita a parte do vídeo a analisar, com direita e base exclusivas. Exclua controles, bordas e legendas. A captura fica restrita à janela vinculada.
- `color` aceita nomes CSS, nomes em português como `vermelho`, `verde` e `azul`, ou `#RRGGBB`. Os nomes cromáticos usam matiz aproximada. Valores hexadecimais admitem variação de até 40 por canal RGB.
- Informe `duration_s` entre 0,1 e 3600 segundos. Em `PASSO` (`step_s`), use `auto` para uma busca rápida quando não souber quanto tempo a cor fica visível. A primeira passagem verifica até 24 posições distribuídas pela barra. Se nenhuma confirmar a cor, a segunda volta ao início da área de busca e examina até 24 posições intercaladas. A busca evita ambos os extremos da barra e não repete pixels. É preciso haver ao menos um pixel entre os extremos.
- Para percorrer a barra em ordem temporal, informe um passo numérico de 0,1 a 3600 segundos. A busca divide a duração em intervalos iguais de até um passo e clica nos centros, em ordem temporal. São permitidos até 48 intervalos e pelo menos um pixel de barra por intervalo. Com 20 segundos e passo de 0,8 segundo, há até 25 tentativas.

Nos dois casos, o limite é de 48 cliques no total. A busca confere o limite de 30 segundos entre operações. Chamadas bloqueantes ao player podem exceder esse tempo.

A área analisada é reduzida para até 64 × 64 pixels. A cor precisa ocupar pelo menos 10% da região em duas leituras consecutivas, com diferenças médias de até 4 por canal. A função intercala a leitura dos controles e a captura, aguarda mais tempo se a imagem não mudou ou parece corresponder à cor desejada e interrompe se nenhuma dupla estabilizar em cinco leituras. Movimento ou entrada detectados no escopo do monitor, pausa humana, parada do lote ou mudança da janela interrompem a sequência.

Quando a captura e a leitura dos controles levam mais de 17 ms, a busca pode iniciar a próxima captura até 8 ms antes do prazo normal de 12 ms. A segunda leitura mantém o prazo mínimo original. Se a captura antecipada ainda mostra a cena anterior e a segunda leitura muda sem encontrar a cor, a busca volta a 12 ms e desativa a antecipação até o fim da sequência.

Sem antecipação, se a primeira leitura ainda mostra a cena anterior e a segunda muda sem encontrar a cor, a busca adia a primeira leitura dos próximos cliques em incrementos de 17 ms, de 12 até 63 ms. Quando as duas primeiras leituras continuam mostrando a cena anterior, a espera inicial volta a 12 ms. O ajuste vale só para a busca atual e mantém todas as posições e a confirmação por duas leituras. Pode haver espera adicional se o player ficar mais rápido durante a busca.

O resultado inclui `found`, `status`, `detail`, `samples` e `time_s`. O tempo é uma estimativa pela posição clicada e só aparece como número em `found`. A busca para assim que confirma a cor. Com `auto`, uma ocorrência anterior pode estar entre os pontos da primeira passagem. Em `not_found`, o player permanece na última amostra. Trechos menores que o passo, decodificação lenta, barra imprecisa ou cliques ignorados podem causar erros. A ferramenta não lê o relógio interno do player e não comprova a ausência da cor entre amostras. Os demais estados são `denied`, `interrupted`, `failed` e `unstable`. Parâmetros inválidos geram `ValueError` antes de clicar.

## English

Pause a player with a visible linear seek bar in a window already bound by the operator using `messages`. Use native image pixels for `bar=(x0, x1, y)` and `region=(left, top, right, bottom)`, excluding the right and bottom edges. Specify a CSS color or `#RRGGBB`, duration in seconds and either a numeric step in seconds or `auto`. Each click runs through review policy. Guide and dry-run modes block input. No model call or foreground fallback is used.

A numeric step checks interval centers in chronological order. If the event duration is unknown, use `auto` to check up to 24 positions across the bar, then up to 24 interleaved positions only if needed. This requires at least one interior pixel and avoids both endpoints and repeated clicks. The search stops on confirmation, so an earlier occurrence may be missed. Both options allow at most 48 clicks total, with a 30-second budget checked between operations.

The first stable match requires at least 10% coverage in two consecutive readings. When capture and control inspection take more than 17 ms, the next initial read may start up to 8 ms early. The minimum confirmation time stays unchanged. If that early read shows the previous scene and the second changes without a match, the search returns to 12 ms and disables early reads for the rest of the sequence. Otherwise, if the first reading repeats the preceding scene and the second changes without a match, the initial delay increases from 12 ms in 17 ms steps up to 63 ms. Two initial readings that still show the preceding scene reset the delay to 12 ms. This adjustment lasts for one search and may add latency if the player speeds up. All positions and both confirming readings are retained. The player stays at the last sampled position. The time estimate assumes accurate seeking. Short events, delayed frames and ignored clicks can mislead the detector. A negative result applies only to sampled frames.
