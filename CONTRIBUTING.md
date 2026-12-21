# Contribuindo com o bemtevi

Obrigado pelo interesse! O projeto é pequeno e direto:

```powershell
git clone https://github.com/BHHZIN/bemtevi && cd bemtevi
uv sync --extra dev --extra voice
uv run pytest              # tudo offline: sem rede, sem desktop real, sem chaves
uv run ruff check src tests
uv run bemtevi demo        # demo no desktop falso
bemtevi selftest --input   # teste real de clique + digitação numa janela própria
```

## Regras do projeto

- **Testes não tocam o desktop real nem a rede** (use `FakeDesktop`, `httpx.MockTransport`, `NullHUD`).
- **Nunca** grave chaves, capturas de tela ou valores de campos de senha em logs/journal.
- Toda ação que posta input deve passar pelo `Executor` (política → confirmação → ação) e virar evento no journal.
- Novos provedores: herde de `OpenAICompatProvider` (veja `ollama.py`) ou implemente `ChatProvider` em `brain/providers/base.py` e registre em `registry.py` + `config.DEFAULTS`.
- Novos comandos: adicione em `grammar.parse_line`, `executor.execute`, `prompts.PLANNER_SYSTEM`, `core/types.format_command` e nos testes.
- Texto voltado ao usuário em PT-BR (mensagens de erro claras), código e nomes em inglês.

## Publicando uma versão

1. Atualize `__version__` em `src/bemtevi/__init__.py` e o `CHANGELOG` (se houver).
2. `uv run pytest && uv run ruff check src tests`
3. `git tag vX.Y.Z && git push --tags` e crie o release no GitHub.
