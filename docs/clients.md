# Conectar o Bemtevi a um agente

A barra pode iniciar o cliente para você. Um chat externo também pode iniciar o Bemtevi como servidor MCP local por stdio. Escolha um caminho por cliente para evitar ferramentas duplicadas.

## Na barra

Abra o assistente de configuração, escolha **ChatGPT · Codex MCP** ou **Claude Code · MCP** e verifique o login da CLI. A cobrança segue a conta do cliente. O uso de uma chave própria no Dive é configurado à parte. Consulte [modelos e consentimento](models.md).

Para o [Hermes](hermes-setup.md), use o plugin nativo. Para o [OpenCode](opencode-setup.md), use a integração correspondente. Após atualizar o aplicativo, atualize também o plugin e reinicie o cliente. Para conferir o que seria alterado, rode `bemtevi setup hermes` ou `bemtevi setup opencode` sem `--write`.

## Em um chat externo

Use `bemtevi setup mcp` para ver a configuração local. Com a instalação por usuário, o executável fica em `%LOCALAPPDATA%\Programs\bemtevi\app\bemtevi.exe`. Em um checkout com uv, use o caminho absoluto de `.venv\Scripts\bemtevi.exe`. O caminho pode conter seu nome de usuário. Não publique o JSON gerado.

Em clientes que aceitam TOML, como o Codex, adapte o exemplo ao arquivo de configuração do cliente. Aponte `command` para o executável instalado. Comece no modo guia e mantenha a aprovação por ferramenta no cliente.

```toml
[mcp_servers.bemtevi_desktop]
command = "C:/CAMINHO/bemtevi.exe"
args = ["mcp", "--headless", "--background", "--private", "--client-mode", "guide"]
```

Em clientes com configuração JSON, use o mesmo comando e argumentos na entrada `mcpServers`.

```json
{
  "mcpServers": {
    "bemtevi_desktop": {
      "command": "C:/CAMINHO/bemtevi.exe",
      "args": ["mcp", "--headless", "--background", "--private", "--client-mode", "guide"]
    }
  }
}
```

Reabra o chat e peça *“Use bemtevi_observe para identificar a janela e me explique o que vê, sem clicar.”* O servidor restrito a um cliente expõe `bemtevi_observe` e `bemtevi_act`. O cliente pode ter outras ferramentas com permissões diferentes. O nome e a seta do agente não concedem acesso.

## Restringir o destino

- `--private` limita a observação à janela alvo. O cliente ainda recebe o conteúdo dessa janela.
- Para vincular uma janela específica, rode `bemtevi workspaces`. Acrescente `"--workspace", "hwnd:123", "--workspace-input", "messages"` à lista de argumentos, substituindo `123` pelo identificador atual. Volte a conferir o identificador se reabrir o aplicativo.
- Para permitir ações, substitua `guide` por `review` no cliente e reinicie a conexão. Uma confirmação de risco exige um meio de autorização disponível. Se ela não puder ser obtida, a ação será negada.
- `--headless` dispensa a barra. A seta do agente é visual. Se um aplicativo rejeitar a entrada em segundo plano, interrompa e confira o estado da janela.
- Use a mesma pasta de dados nos clientes que devem compartilhar a [fila](agent-center.md). Um novo processo precisa observar antes de agir. Não repita um envio incerto.

## English

Choose **ChatGPT · Codex MCP** or **Claude Code · MCP** to use an installed CLI from the bar. API keys for Dive are separate. For Hermes or OpenCode, configure the native integration once and restart the client after updating it.

For an external chat, run `bemtevi setup mcp` locally. Replace the placeholder executable in the TOML or JSON example with the absolute path to your installed `bemtevi.exe`. Under uv, use `.venv\Scripts\bemtevi.exe` from the checkout. Keep tool approvals enabled in the client. Start in `guide` and ask for an observation only. The selected window and its text can be sent to the client.

Run `bemtevi workspaces` to find a secondary-monitor window. Add `"--workspace", "hwnd:123", "--workspace-input", "messages"` using its actual ID. Change `guide` to `review` and restart the connection only when ready to execute. The bar's selection does not bind an external client. A missing confirmation channel can prevent a risky action. Check partial effects before proceeding.
