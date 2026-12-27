# Dive em simulação local

> Registro histórico. As versões e condições deste documento não representam uma comparação oficial da RC12 ou da v1. [Protocolo de comparação](comparison-protocol.md).

Em 25/12/2026 no Windows, Python 3.12.10, bemtevi 0.23.1 local, HEAD
`6d3d1b2` com alterações, comparei o loop anterior (blob `c662191`)
e o atualizado. Usei `CountingDesktop` derivado de `FakeDesktop`,
o planejador roteirizado `Script`, decisor local, modo review e cursor
clássico simulado. Uma tentativa por caso em cada versão, sem tarefas
puladas. O teste de regressão falhou como esperado na versão anterior.

| Caso | Observações antes → depois | Bytes JPEG antes → depois | Chamadas ao planejador antes → depois |
| --- | ---: | ---: | ---: |
| Próxima aba instantânea | 1 → 1 | 36.131 → 0 | 0 → 0 |
| Salvar no fim do turno e concluir no seguinte | 3 → 2 | 108.393 → 72.262 | 2 → 2 |
| Enviar sem confirmação | 2 → 1 | 72.262 → 36.131 | 2 → 1 |

Para repetir, rode `uv run --no-sync pytest -qs tests/test_dive_performance.py`.
Cada par impresso registra o tamanho do JPEG e o número de elementos da
observação. O verificador confere o atalho, o registro de salvamento e a
ausência de ações após a recusa. Antes, o roteiro podia declarar um envio
concluído após a recusa. Agora esse caso termina em falha.

O desktop falso devolve o mesmo JPEG até em capturas de baixa resolução.
Os números medem trabalho local sobre imagens sintéticas. Não estimam
tráfego de rede, latência, custo, desempenho físico ou sucesso em aplicativos
reais. No journal, `planner_turn` distingue as sondagens locais (`probes`,
`probe_bytes`) dos bytes de imagens destinadas ao planejador
(`planner_image_bytes`, antes de base64, incluindo a faixa de movimento).

O atalho instantâneo mantém os elementos da interface para a política.
O modo privado e a gravação opcional de quadros preservam a imagem. No
modo reativo, o loop só faz uma captura rápida quando chega outra linha
válida do mesmo plano. No fim do turno usa a observação nova do turno
seguinte para comparar as telas. Uma intervenção descarta o plano e a
retomada exige nova observação. Uma negativa ou falha de execução encerra
a tarefa mesmo com `planner.reactive=false`.

Após `open`, o Dive só aceita outra ação de entrada se o executor tiver
confirmado a nova janela. Após `open` ou `focus`, ele compara o identificador
da janela com uma observação atual antes da ação seguinte. A verificação
continua pendente entre turnos e após `wait` ou `say`. Aberturas idênticas
ficam bloqueadas durante a mesma tarefa. Uma solicitação de abertura
isolada pode terminar sem comprovar que o aplicativo abriu. Em `dry-run`
nenhuma janela é exigida e o decisor de chat não é chamado.

O decisor local continua confiando em `done`. Com um decisor de chat
configurado, a verificação após uma ação usa uma captura nova e exige
consentimento para aquele provedor. A proteção contra repetição vale
durante uma tarefa e identifica ações sensíveis pela política, pelos
comandos e pelo nome acessível de botões. Controles homônimos podem ser
bloqueados juntos. Caminhos diferentes para a mesma operação podem escapar
dessa identificação. O resultado no aplicativo ainda exige verificação.
