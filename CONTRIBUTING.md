# Contribuindo com o bemtevi

Obrigado pelo interesse! O projeto é pequeno e direto:

```powershell
git clone https://github.com/BHHZIN/bemtevi
Set-Location bemtevi
uv sync --locked --extra dev --extra voice
uv run --no-sync pytest     # no Windows, os testes nativos incluem captura e UIA locais
uv run --no-sync ruff check src tests evals scripts
uv run --no-sync bemtevi demo        # demo no desktop falso
```

O teste opcional `uv run --no-sync bemtevi selftest --input` executa entrada real em uma janela própria. Use apenas numa sessão dedicada. Para comparar versões, consulte o [protocolo](docs/comparison-protocol.md).

## Regras do projeto

- Por padrão, use `FakeDesktop`, `httpx.MockTransport` e `NullHUD`. Testes de integração com Tk e captura nativa devem evitar entrada física e o registro de imagens ou títulos de janelas pessoais.
- **Nunca** grave chaves, capturas de tela ou valores de campos de senha em logs/journal.
- Toda ação que posta input deve passar pelo `Executor` (política → confirmação → ação) e virar evento no journal.
- Novos provedores: herde de `OpenAICompatProvider` (veja `ollama.py`) ou implemente `ChatProvider` em `brain/providers/base.py` e registre em `registry.py` + `config.DEFAULTS`.
- Novos comandos: adicione em `grammar.parse_line`, `executor.execute`, `prompts.PLANNER_SYSTEM`, `core/types.format_command` e nos testes.
- Texto voltado ao usuário em PT-BR (mensagens de erro claras), código e nomes em inglês.

## Publicando uma versão

1. Sincronize `pyproject.toml`, `__version__`, a versão dos plugins, `uv.lock` e `CHANGELOG.md`.
2. Confira a [lista de verificação](docs/release-readiness.md). Siga o [guia de distribuição](docs/windows-release.md) e registre a validação de cada artefato.
3. Revise os arquivos e o histórico antes de criar a tag e publicar uma versão aprovada.
