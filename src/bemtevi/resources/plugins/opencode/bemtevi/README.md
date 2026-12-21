# opencode-bemtevi — plugin nativo do bemtevi para OpenCode

Plugin de servidor do OpenCode (V1, compatível com OpenCode 1.19+) que integra o bemtevi **nativamente** —
sem entrada MCP em `opencode.json`:

- registra as ferramentas `bemtevi_observe`, `bemtevi_act`, `bemtevi_run_task`, `bemtevi_task_status`,
  `bemtevi_stop`, `bemtevi_set_mode`, `bemtevi_models`, `bemtevi_confirm` e `bemtevi_popup` direto no registro
  de tools do OpenCode (um único processo filho `bemtevi mcp` em modo bridge, iniciado sob demanda);
- em sessões abertas com `/bemtevi-guia`, força `mode="guide"` em `bemtevi_act` (garantia no plugin, além do
  prompt do comando);
- o bridge roda `bemtevi mcp`, que sobe a barra flutuante junto com o OpenCode (`popup.autostart`).

## Instalação

```powershell
bemtevi setup opencode --write     # copia este diretório para ~/.config/opencode/plugins/bemtevi/ (global)
bemtevi setup opencode --write --project   # .opencode/plugins/bemtevi/ no projeto
```

O OpenCode descobre `~/.config/opencode/plugins/<nome>/` automaticamente. O `setup --write` também **remove** a
entrada antiga `mcp.bemtevi` do `opencode.json(c)` para não duplicar ferramentas (use `--mcp` para voltar ao modo
MCP). Requer `bemtevi` no PATH (ou `BEMTEVI_BIN` apontando para o executável).
