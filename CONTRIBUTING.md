# Contributing to Bemtevi

Use Python 3.11–3.13 and uv. Clone the repository and run the following from its root.

```powershell
git clone https://github.com/BHHZIN/bemtevi
Set-Location bemtevi
uv sync --locked --extra dev --extra voice
uv run --no-sync ruff check src tests evals scripts
uv run --no-sync pytest
uv run --no-sync bemtevi demo
```

On macOS use `--extra macos`. For real input tests, `uv run --no-sync bemtevi selftest --input` operates a test window. Run it in a dedicated session.

## Project guidelines

- Use English for public documentation, code comments and tool descriptions. Preserve localized UI strings and compatibility with existing users.
- Prefer `FakeDesktop`, `httpx.MockTransport` and `NullHUD`. Use synthetic data in UI tests. Avoid capturing personal windows or recording their titles.
- Keep secrets, screenshots and password field values out of logs and fixtures.
- All desktop input goes through `Executor` and its policy, confirmation and journal. Preserve operator takeover, monitor boundaries, guide mode and input protection.
- For new providers, extend `OpenAICompatProvider` or implement `ChatProvider` in `brain/providers/base.py`. Register it in `registry.py` and `config.DEFAULTS`.
- For new commands, update `grammar.parse_line`, `executor.execute`, `prompts.PLANNER_SYSTEM`, `core/types.format_command` and tests.
- Preserve public CLI options, MCP tool names and configuration keys. Use the same profile for cooperating clients.

## Releases

1. Synchronize `pyproject.toml`, package version, plugin versions, `uv.lock` and `CHANGELOG.md`.
2. Follow the [Windows build guide](docs/windows-release.md) and [release checklist](docs/release-readiness.md).
3. Review the included files and history before tagging. Record artifact hashes and verification results.

Use the [comparison protocol](docs/comparison-protocol.md) for published evaluations. Report the tested version, settings, environment and all attempted trials.
