# OpenCode

No OpenCode o bemtevi fornece:

1. **Skill** `bemtevi` (`.opencode/skills/bemtevi/SKILL.md` ou `~/.config/opencode/skills/bemtevi/SKILL.md`);
2. **Servidor MCP local** em `opencode.json` (formato V2: `mcp.servers`);
3. **Voz** (o OpenCode não tem entrada de voz nativa): `bemtevi voice --target opencode`.

## Instalação

```powershell
bemtevi setup opencode --write             # global: ~/.config/opencode/skills + ~/.config/opencode/opencode.json
bemtevi setup opencode --write --project   # projeto atual: .opencode/skills + ./opencode.json
```

O `--write` faz backup do `opencode.json(c)` antes de mesclar a entrada. **Os dois formatos são suportados e
detectados automaticamente**: o OpenCode 1.19.x usa entradas planas em `mcp.<nome>` (como
`"mcp": { "bemtevi": { "type": "local", "command": ["bemtevi", "mcp"], "enabled": true } }`), enquanto a
documentação V2 usa `mcp.servers.<nome>`. Comentários e o restante do JSONC são preservados; se o arquivo
não for JSON/JSONC válido, nada é alterado e o trecho é mostrado para colar.

Exemplo no formato V2:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "bemtevi": {
        "type": "local",
        "command": ["bemtevi", "mcp"]
      }
    }
  }
}
```

Confira dentro do OpenCode com `/mcps` (deve aparecer `bemtevi` conectado) ou `opencode mcp list`.

## Botão no OpenCode: `/bemtevi` e `/bemtevi-guia`

O `bemtevi setup opencode` instala dois comandos em `~/.config/opencode/commands/` (e no diretório legado
`command/`; no escopo `--project`, em `.opencode/commands/`):

- **`/bemtevi <pedido>`** — o template tem um bloco de shell que roda `bemtevi popup --show --quiet`
  (abre a pílula flutuante) e instrui o OpenCode a carregar a skill `bemtevi` e operar o desktop pelas
  ferramentas `bemtevi_*`.
- **`/bemtevi-guia [pedido]`** — **só escreve na tela**: manda o OpenCode chamar `bemtevi_set_mode("guide")`,
  observar e desenhar 1–3 `callout #N "frase"` (balões verdes numerados ancorados nos elementos) e, no fim,
  restaurar `bemtevi_set_mode("review")`. Nenhum clique, digitação ou tecla é enviado.

```text
/bemtevi abra o Bloco de Notas e escreva "oi do OpenCode"
/bemtevi-guia me explique esta janela
/bemtevi-guia onde fica o botão de salvar?
```

- O pedido é submetido **no chat atual do OpenCode**; o popup aberto é o mesmo chat flutuante
  (você pode continuar por lá com o motor `OpenCode`, `Hermes` ou `Dive`).
- Se os comandos não aparecerem no menu `/`, confira `~/.config/opencode/commands/bemtevi*.md` e reinicie
  o OpenCode uma vez (ele recarrega comandos automaticamente ao salvar os arquivos).
- `@bemtevi` em qualquer prompt do OpenCode carrega a skill sem comando.
- O popup também tem seu próprio motor OpenCode (`bemtevi popup --engine opencode`): ele chama
  `opencode run --format json --session/--continue` e mostra a resposta em streaming. Se o `opencode run`
  estiver indisponível no seu ambiente, use `/bemtevi` dentro do OpenCode ou o motor `Dive`.

## Voz no OpenCode

```powershell
# num terminal, dentro do diretório do projeto:
bemtevi voice --target opencode
# ou com outra pasta de trabalho / modelo:
bemtevi voice --target opencode --dir C:\projetos\meu-app --model opencode-go:deepseek-v4.1-flash
```

- Segure `Ctrl+Alt+Espaço`, fale e solte. O bemtevi transcreve localmente (`faster-whisper`, `voice.language = pt`)
  e executa `opencode run --continue "<texto>"` no diretório informado (se `--continue` falhar por não haver
  sessão anterior, tenta sem `--continue`).
- O OpenCode então responde usando o modelo configurado nele (ex.: `opencode-go/deepseek-v4.1-flash`) e pode
  chamar as ferramentas `bemtevi_*` para operar o desktop.
- `--target dive` (padrão do `voice.target`) manda a fala para o Dive loop do próprio bemtevi;
  `--target clipboard` só copia; `--target hermes` usa `hermes chat -q`.
- Ajustes: `bemtevi config set voice.target opencode`, `voice.language`, `voice.hotkey`, `roles.stt`.

## Dicas

- Se você usa o OpenCode Go, o mesmo `OPENCODE_API_KEY` do ambiente serve para o OpenCode e para o planejador
  do bemtevi (`roles.planner = "opencode-go:deepseek-v4.1-flash"`).
- O OpenCode já tem concorrentes que o citam (ex.: iCode Dive). O diferencial do bemtevi aqui é ser o mesmo
  núcleo para Hermes e OpenCode, com planejador/decisor escolhíveis, confirmação física e modo
  privado/dry-run.
- Permissões: em `opencode.jsonc` você pode restringir ferramentas por agente com regras de permissão
  (`"action": "bemtevi_*"`), se quiser que só alguns agentes operem o desktop.
