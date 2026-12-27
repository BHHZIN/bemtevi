# Central de agentes

No Windows, abra **⋯ → Central de agentes** na barra ou no orbe. Use `Ctrl+1` para ver os agentes e `Ctrl+2` para [gravar demonstrações](demonstrations.md). A central funciona mesmo com a barra fechada.

![Central com dois clientes de exemplo](media/agents.png)

## Coordenar duas tarefas

1. Use a mesma versão do Bemtevi e o mesmo perfil local nos dois clientes. Se definir `BEMTEVI_HOME`, use a mesma pasta. No Hermes, mantenha somente o plugin nativo ou a configuração MCP direta para o mesmo servidor.
2. Para trabalhar sem disputar o mouse, escolha uma janela de teste para cada cliente. Use [entrada em segundo plano](background.md) e mantenha as janelas visíveis na tela secundária. Oriente cada agente a observar antes de agir.
3. Confira o nome do cliente, a janela (HWND), o processo (PID), a fila e o progresso. O cliente MCP aparece após a primeira observação ou tarefa delegada. A identificação vem do cliente e serve apenas para exibição.
4. Selecione um agente para parar o lote dele. Aguarde a confirmação da parada. Uma ação já entregue pode ter efeito. Confira o resultado antes de mandar continuar.

```powershell
bemtevi agents
bemtevi agents list
bemtevi agents cancel ID_COMPLETO
```

Janelas diferentes têm filas independentes. Na mesma janela, a ordem é de chegada. Se o agente anterior começou a agir, o próximo precisa observar de novo. Abas que usam o mesmo HWND compartilham a fila. Duas janelas diferentes que mostram o mesmo arquivo ainda podem editar o mesmo conteúdo. A fila não detecta conflitos no arquivo.

A fila inclui processos MCP da RC12, tarefas Dive delegadas pelo MCP, o [Live vinculado](realtime.md) e a reprodução de rotinas. Clientes antigos e outros programas não participam. O arquivo local `agent-hub.sqlite3` guarda identificadores, contagens, estado e tipo da última ação. As sessões encerradas saem da lista e registros inativos expiram após 15 segundos. A central pode cancelar as próximas ações do Bemtevi. O modelo no cliente externo pode continuar respondendo.

## Envios

O executor verifica botões e atalhos de envio reconhecidos. Em aplicativos de mensagens identificados, um envio requer confirmação mesmo em `auto`. O Bemtevi verifica novamente o alvo após a confirmação. No mesmo perfil há uma reserva de envio pendente por vez, com limite de 15 minutos. Após uma tentativa, a proteção contra repetição dura três minutos. Se o resultado for incerto, confira a conversa antes de prosseguir.

Quando a interface expõe o destinatário, a proteção pode reconhecer a mesma conversa em janelas distintas do mesmo serviço. Nomes iguais podem causar bloqueios conservadores. Sem identificação acessível do destinatário, a comparação depende da janela e do título. Atalhos personalizados, botões sem nome ou aplicativos desconhecidos podem escapar à detecção. O arquivo `send-attempts.sqlite3` usa assinaturas das tentativas sem gravar títulos, destinatários ou rascunhos em texto aberto.

## English

On Windows open **⋯ → Agent center**, or run `bemtevi agents`. Press `Ctrl+1` for agents and `Ctrl+2` for [demonstrations](demonstrations.md#english). Use `bemtevi agents list` to find the full session ID and `bemtevi agents cancel ID` to stop its batch. A client appears after its first observation or delegated task. Its label grants no permissions.

Use one profile and the same Bemtevi version in both clients. Bind each client to a different visible secondary-monitor window for concurrent work. The RC12 MCP server, delegated Dive tasks, bound Live and routine playback share a first-in, first-out queue per HWND and PID. After another agent acts, inspect the new state before planning. Two windows on the same file can still conflict. Stopping an agent cannot undo delivered actions or stop an external model from responding. Expired sessions disappear after 15 seconds.

Recognized messaging applications require confirmation for detected sends even in `auto`. The executor rechecks the target. One send reservation per profile can be pending for up to 15 minutes. The retry guard lasts three minutes after an attempt. If the app exposes the recipient, the guard can match another window for that conversation. Identical display names may cause false positives. Unlabelled controls, changed titles and custom shortcuts can evade detection. Check the conversation after an uncertain result. The local coordination and send databases store metadata and keyed digests without message text.
