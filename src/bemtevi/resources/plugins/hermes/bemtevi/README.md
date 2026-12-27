# bemtevi — plugin nativo do Hermes Agent / Hermes Desktop

Integra o bemtevi ao Hermes **sem `mcp_servers` no `config.yaml`**:

- registra as ferramentas nativas (toolset `bemtevi`): `bemtevi_observe`, `bemtevi_act`, `bemtevi_run_task`,
  `bemtevi_task_status`, `bemtevi_stop`, `bemtevi_set_mode`, `bemtevi_models`, `bemtevi_confirm`, `bemtevi_popup`;
- `bemtevi_observe`/`bemtevi_act` devolvem o screenshot no envelope multimodal do Hermes (`_multimodal`);
- oferece um botão no Hermes Desktop e a ferramenta `bemtevi_popup` no CLI;
- um único processo filho `bemtevi mcp` por processo do Hermes faz a ponte JSON-RPC (stdio) e sobe a barra
  flutuante quando `popup.autostart` está ligado.

## Instalação

```powershell
bemtevi setup hermes --write    # copia para ~/.hermes/plugins/bemtevi/ e roda `hermes plugins enable bemtevi`
```

O `setup --write` também remove a entrada antiga `mcp_servers.bemtevi` do `config.yaml` (com backup `.yaml.bak`) e o
plugin legado `bemtevi-popup`, para não duplicar ferramentas. O comando `/bemtevi-popup` só pertence ao modo
MCP direto, selecionado com `bemtevi setup hermes --mcp --write`.
