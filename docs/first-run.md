# Primeiro uso e retomada de tarefas

## Testar sem chave

Abra `bemtevi onboard` e clique em **Testar sem chave**. O bemtevi usa um desktop simulado e o modelo de demonstração `fake:callout` em modo guia. O resultado aparece no rodapé e o histórico fica disponível em `bemtevi console`. Esse teste não salva a configuração, instala integrações ou envia dados a um provedor.

## Escolher o modelo

Para usar GPT Terra sem configurar uma chave, escolha **ChatGPT · Codex MCP** e **Verificar login**.
Se já usa a CLI da Anthropic, escolha **Claude Code · MCP**. Para usar uma chave, escolha a API
correspondente e **Testar chave**. Selecione o modo de segurança e salve. Consulte o [guia de modelos](models.md).

Para usar o Ollama, clique em **Buscar modelos no Ollama** e escolha um modelo instalado com suporte a imagens. **Atualizar** refaz a consulta. Se a lista estiver vazia, confira se o servidor está rodando com `ollama serve` e se há um modelo instalado. A descoberta consulta apenas a lista de modelos. Ela não baixa modelos nem verifica se eles reconhecem imagens.

O endereço padrão é `http://127.0.0.1:11434`. A descoberta respeita `BEMTEVI_OLLAMA_URL` e `OLLAMA_HOST`, nessa ordem. Se você mudou o endereço, confira também `providers.ollama.base_url` antes de usar o modelo. A execução usa o endereço dessa configuração com o caminho `/v1`.

Em **Segurança**, confira o modo antes de continuar. Use `guide` para receber orientações sem cliques ou digitação e `review` para pedir confirmação física em ações de risco. Revise também o consentimento ao provedor e a escuta de voz.

## Integrar com o Hermes

Em **Integrações**, marque **Hermes Agent** para instalar o plugin nativo. Ele inicia `bemtevi mcp` via stdio. Confira o perfil da barra e o resumo antes de salvar. Reinicie o Hermes e use o botão do bemtevi no Desktop.

Se já houver uma entrada direta em `mcp_servers.bemtevi`, o assistente deixa a opção desmarcada. Marque-a para migrar ao plugin ou mantenha a integração direta como alternativa. Evite deixar os dois registros ativos. Veja o [guia do Hermes](hermes-setup.md).

## Retomar com revisão

1. Abra `bemtevi console` e marque **Só tarefas que posso retomar**. A lista mostra execuções de `review` ou `auto` encerradas com falha ou interrupção, com objetivo registrado. Execuções privadas, demos com modelo fictício, guias e simulações ficam de fora.
2. Confira a data, o pedido e os últimos passos. O replay é local. A prévia é esquemática por padrão. Miniaturas só aparecem se `console.store_frames` estiver ativo na gravação e houver imagem daquele passo.
3. Selecione **Preparar retomada…**. Revise o objetivo original e remova dados sensíveis. O rascunho inclui contagens e pode indicar o tipo da última ação bem-sucedida. O Console não acrescenta imagens, conteúdo digitado, coordenadas, argumentos dos comandos nem respostas do modelo.
4. Clique em **Revisar no bemtevi**. Confira o modo, o provedor, o aplicativo e o monitor antes de enviar. Se a barra estiver ocupada, guarde o texto existente ou espere a tarefa terminar. **Copiar rascunho** usa a área de transferência do sistema somente quando você escolhe essa opção.
5. O envio manual inicia uma nova conversa. O rascunho pede uma nova observação da tela e a conferência do que já foi feito. Se houver dúvida sobre uma operação anterior, como o envio de uma mensagem, confira o resultado no aplicativo antes de autorizar outra tentativa.

## English quick start

Choose **ChatGPT · Codex MCP** or **Claude Code · MCP** and select **Check login** to use a signed-in CLI.
Use `codex login` or `claude auth login` if needed. Alternatively, choose **OpenAI API** or
**Claude API · Anthropic**. On Windows, enter your key in the masked field and select **Test key**.
The test lists models without sharing the screen. You can also set `OPENAI_API_KEY` or
`ANTHROPIC_API_KEY` in the environment. Review the safety mode and screen consent before saving.
For a different MCP client, use **Integrations → Copy MCP JSON for another client**.

Open `bemtevi onboard` and select **Try without a key** for an offline guide demo on a simulated desktop. **Find Ollama models** lists installed models. Choose one with vision support and review safety and consent. For Hermes, select the native plugin. It starts `bemtevi mcp` over stdio. Keep direct MCP registration separate. Existing direct setups require explicit selection to migrate. Restart Hermes and use the Desktop button.

Open `bemtevi console`, filter interrupted tasks with **Só tarefas que posso retomar**, then select **Preparar retomada…**. Review the original goal and remove sensitive details. **Revisar no bemtevi** opens an editable local draft. Check the provider, mode and monitor. Sending it manually starts a new conversation and requests a fresh screen observation. **Copiar rascunho** explicitly copies the text to the system clipboard.
