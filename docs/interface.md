# Guia visual do bemtevi

Estas capturas usam dados de demonstração. A barra, o assistente e o histórico são janelas reais do
aplicativo Windows. O cartão MCP foi aberto no Edge com um cliente de teste.

## Barra de conversa

Em Windows com dois monitores, **⋯ → Segunda tela** ou **Alt+2** abre a lista das janelas do
monitor secundário. Selecione uma janela com as setas e Enter. Um sinal de seleção e o nome
do processo na barra confirmam o vínculo. Durante uma tarefa ou confirmação, a seleção fica
indisponível. [Veja os limites de entrada e foco](background.md).

![Conversa aberta com o Hermes, modo Revisão e três sugestões editáveis](media/popup.png)

No topo, confira o agente, o contexto e o modo padrão da barra. Escolha uma sugestão para preencher
o campo. Você pode editar antes de enviar. Uma sugestão nunca substitui um rascunho existente.
Durante a execução, **Parar** ocupa o lugar de **Nova conversa**. Ocultar a barra mantém o trabalho
em andamento. Para parar, use o botão dedicado.

| Atalho na barra | Ação |
| --- | --- |
| Ctrl+L | Voltar ao campo de texto |
| Ctrl+N | Iniciar nova conversa quando a barra estiver livre |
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

Check the engine and the bar's default mode before starting. Select a starter to draft a request,
then edit and send it. The **Stop** control replaces **New chat** while a task is active.
Hiding the bar leaves the task running. Use Ctrl+L to focus the editor, Ctrl+N for a new chat,
Ctrl+, for settings and Shift+Enter for a line break. In a confirmation, Enter approves and Esc
declines. The history window prepares an editable draft for interrupted tasks. Sending it starts
a new conversation. The MCP panel reports the bar's activity without exposing profile paths.
