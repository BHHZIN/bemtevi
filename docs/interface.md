# Guia visual do bemtevi

A barra e o orbe dão acesso à [Central de agentes](agent-center.md), às [Demonstrações](demonstrations.md) e ao [Live com vídeo da janela](realtime.md). Na central, `Ctrl+1` abre os agentes e `Ctrl+2` mostra as demonstrações. Use Tab para alcançar os controles e Enter para ativar um botão. As janelas são identificadas pelo processo e pelo HWND. A gravação exige um indicador visível.

![Demonstração local com dados sintéticos](media/routines.png)

Em **⋯ → Decalque** ou no menu do orbe, abra um PNG. A área de desenho compara os mesmos pixels nas duas prévias e permite salvar o resultado localmente. [Modos e atalhos](trace.md).

Estas capturas usam dados de demonstração. A barra, o assistente e o histórico são janelas reais do
aplicativo Windows. O cartão MCP foi aberto no Edge com um cliente de teste.

## Painel de tarefas

Em Windows com dois monitores, **⋯ → Segunda tela** ou **Alt+2** abre a lista das janelas do
monitor secundário. Selecione uma janela com as setas e Enter. Um sinal de seleção e o nome
do processo na barra confirmam o vínculo. Durante uma tarefa ou confirmação, a seleção fica
indisponível. [Veja os limites de entrada e foco](background.md).

![Painel com comando de voz, escolha de modo e destino](media/popup.png)

Escreva ou dite a tarefa. **Simular** prepara o plano, **Guiar** aponta os controles e **Executar**
usa o modo de revisão. Se o operador já escolheu o modo automático nas configurações, a barra indica
**Automático**. Durante a tarefa, a troca de modo fica bloqueada. As sugestões preparam rascunhos editáveis.

![Painel em ação com tempo decorrido, lista de etapas e parada](media/popup-active.png)

**Atividade** mostra o pedido atual e as etapas mais recentes. **Detalhes** abre o texto completo.
O botão **Parar** interrompe a execução. A pausa e a retomada aparecem quando o motor ativo oferece
esse controle. A barra recolhida mostra o estado e uma parada rápida durante o trabalho.
Ocultar o painel mantém a tarefa em andamento. A janela de configurações foi preservada.

| Atalho na barra | Ação |
| --- | --- |
| Ctrl+L | Voltar ao campo de texto |
| Ctrl+N | Iniciar nova tarefa quando a barra estiver livre |
| Ctrl+, | Abrir configurações |
| Shift+Enter | Inserir uma linha |
| Enter | Enviar o texto ou aceitar uma confirmação pendente |
| Esc | Recusar uma confirmação, cancelar a tarefa ativa ou ocultar a barra ociosa |
| Esc duas vezes | Parada global quando os atalhos do sistema estiverem ativos |

## Confirmação

![Janela de confirmação com tempo restante, Recusar e Permitir](media/confirmation.png)

Confira a ação e o destino. Passe o ponteiro sobre a janela para pausar a contagem visual.
Na dúvida, recuse. Uma ação recusada cancela os comandos seguintes daquele lote.

## Primeiro uso e histórico

![Primeiro uso com demonstração offline e descoberta do Ollama](media/onboarding.png)

**Testar sem chave** usa uma tela simulada. **Buscar modelos no Ollama** consulta o servidor
configurado. Selecione as integrações no assistente e confira o resumo antes de salvar.

![Histórico, lista de passos e prévia esquemática de uma tarefa interrompida](media/history.png)

Abra o histórico pelo relógio na barra. Selecione a tarefa e o passo para examinar o resultado.
**Preparar retomada** cria um rascunho local. O envio manual inicia uma nova conversa. A prévia
esquemática indica a posição da ação. Ela não comprova que o aplicativo aceitou o comando.

## Painel MCP

![Painel integrado com atividade, modo e motor informados pela barra](media/mcp.png)

Para clientes que exibem MCP Apps, `bemtevi_app` oferece acesso à barra e ao seu estado.
Use **Atualizar** para consultar a atividade. A disponibilidade das ações depende da resposta
da barra. No Hermes Desktop, use o botão nativo do bemtevi.

![Painel estreito durante uma tarefa, com controle de parada](media/mcp-narrow.png)

## English quick guide

Choose the target, engine and mode before starting. Quick actions prepare an editable draft.
**Activity** shows recent steps. Open **Details** for the full text. The collapsed badge shows
the current state and a stop button. Pause and resume are available on supported engines.
Hiding the bar leaves the task running. Use Ctrl+L to focus the editor, Ctrl+N for a new task,
Ctrl+, for settings and Shift+Enter for a line break. In a confirmation, Enter approves and Esc
declines. The history window prepares an editable draft for interrupted tasks. Sending it starts
a new conversation. The MCP panel reports the bar's activity without exposing profile paths.
