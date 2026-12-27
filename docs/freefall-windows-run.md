# Freefall on Windows: one bounded planning run

> Registro histórico. As versões e condições deste documento não representam uma comparação oficial da RC12 ou da v1. [Protocolo de comparação](comparison-protocol.md).

Date: 2026-12-23. Machine: Windows 11, Freefall **0.3.0** installed per-user by MSI at
`$env:LOCALAPPDATA\Programs\Freefall` (PATH not updated; entry points are
`freefall.cmd`, `freefall-brain.cmd` and `bin\freefall-windows.exe`, called by full path).

**Result:** the brain planned one short task (`abrir notepad`) in guide mode using the same
underlying model bemtevi uses on OpenCode Go (`deepseek-v4.1-flash-fast`). This run used guide mode, so the Windows client displayed the plan without sending any input. No API key was printed or
written to disk.

## 1. What the brain accepts as a provider

From the installed code (`brain\python\Lib\site-packages\freefall\providers\__init__.py` and
`config.py`), specs are `vendor:model`. Known vendors: `openai`, `openai-responses`,
`openai-realtime`/`realtime`, `anthropic`/`claude`, `gemini`/`google`, `gemini-live`,
`gemini-computer-use`, `openrouter`, `deepseek`, `vercel`, `openai-compatible` (aliases `ollama`,
`lmstudio`, `vllm`), `chatgpt`/`codex`, `fake`.

Any OpenAI-compatible `/chat/completions` server can be used through `openai-compatible` (or the
alias matching its port/name). Configuration is TOML:

- `~/.config/freefall/config.toml` (user) and `./freefall.toml` (working directory, untrusted), or
  any file passed with `--config` (trusted);
- API keys are **never** stored in the config: `[keys]` maps a vendor to the *name* of an
  environment variable;
- `[base_urls]` maps a vendor to its endpoint; `FREEFALL_<VENDOR>_BASE_URL` overrides it.

This run used an explicit `--config` file, so nothing depends on where the default config lives
on Windows.

## 2. OpenCode Go endpoint

`~/.cache/opencode/models.json` describes provider `opencode-go` as
`@ai-sdk/openai-compatible`, API `https://opencode.ai/inference/go/openai/v1`, key env
`OPENCODE_API_KEY`. It is OpenAI-compatible, but its router requires an `x-opencode-session`
header: a request without it is answered with

```
HTTP 400 ... Request is missing x-opencode-session and cannot be routed efficiently.
```

Freefall's `openai-compatible` provider sends only `content-type`, `authorization` and a fixed
user agent, and has no custom-header setting. The cheap fix used here (instead of downloading
Ollama) is a ~50-line loopback relay that forwards to OpenCode Go and injects that header:
`opencode_go_relay.py` in the session temp folder. It never reads the key; it passes the caller's
`Authorization` header through. The key stays in the process environment as `OPENCODE_API_KEY`
and is only referenced by name in the config.

## 3. Exact commands

Config (no secret; `[keys]` names the env var):

```toml
provider = "openai-compatible:deepseek-v4.1-flash-fast"
decider = "local"   # planning only: offline safety checker
stt = "off"         # no voice

[base_urls]
openai-compatible = "http://127.0.0.1:8790/v1"

[keys]
openai-compatible = "OPENCODE_API_KEY"
```

Start the relay (bundled Python already ships `httpx`):

```powershell
& "$env:LOCALAPPDATA\Programs\Freefall\brain\python\python.exe" -I -B `
  "$env:LOCALAPPDATA\Temp\opencode\opencode_go_relay.py" 8790
```

Start the brain (equivalent to `freefall-brain.cmd --config ... --only-named-hosted`, which
hardcodes `serve`):

```powershell
& "$env:LOCALAPPDATA\Programs\Freefall\brain\python\python.exe" -I -B `
  -m freefall.cli serve `
  --config "$env:LOCALAPPDATA\Temp\opencode\freefall-opencode-go.toml" `
  --only-named-hosted
```

It printed:

```
brain python: ...\Freefall\brain\python\python.exe (Python 3.13.17, not bundled)
brain listening on ws://127.0.0.1:8765/v1/session (provider=openai-compatible:deepseek-v4.1-flash-fast decider=local)
```

Run one bounded task with the Windows client:

```powershell
& "$env:LOCALAPPDATA\Programs\Freefall\bin\freefall-windows.exe" `
  --text "abrir notepad" --mode guide --seconds 30 --yes
```

`--yes` is required when there is no interactive terminal: without it the client refuses to send
the first frame ("Freefall needs your yes before the first frame, and no one could answer").

Stop everything afterwards: `Stop-Process -Id <pid>` for the brain and the relay (PIDs were saved
in `freefall-brain.pid` / `opencode-go-relay.pid` in the temp folder). Both ports 8765 and 8790
were verified closed afterwards; no Freefall process was left running.

## 4. Captured plan (client output, verbatim excerpt)

```
session s_1df1f6e6d50b4f2396a021843ff94e27 with freefall/0.2
brain not verified: this launch did not start the brain at ws://127.0.0.1:8765/v1/session
hosted services the brain sends screen, text or audio to: the OpenAI-compatible server set in the brain's config (planner)
consent: accepted on an earlier run for these recipients
Freefall is sharing your full screen (display 1) with the brain ... until this run ends.
c_000000000001 ok=true
c_000000000002 ok=false bad_command: unknown verb circle
c_000000000003 ok=true
c_000000000004 ok=true
c_000000000005 ok=true
say: Para abrir o Notepad, use a caixa de pesquisa do Windows na barra de tarefas: clique nela, digite notepad e pressione Enter.
say: Depois de digitar notepad, o Bloco de Notas aparece nos resultados; pressione Enter para abrir.
EXIT=0
```

The planner answered in Portuguese because the task was written in Portuguese. The `c_*` lines are
the brain's per-command validation (one line was rejected: unknown verb `circle`); the Windows
preview does not echo the command text itself.

## 5. Comparable with bemtevi, and what is not

Comparable (planning only):

- Same model and endpoint underneath: bemtevi uses `opencode-go/deepseek-v4.1-flash-fast`; this
  run used `openai-compatible:deepseek-v4.1-flash-fast` against the same OpenCode Go API.
- Both see the screen and the task text and produce a plan/guidance for the same desktop.

Not comparable:

- **Execution.** The [Windows 0.3.0 client](https://github.com/walidboulanouar/freefall/blob/v0.3.0/clients/windows/README.md) supports background input in a session bound to an app. Our December 23 guide run measured planning only. Our [December 26 comparison](paint-comparison.md) verified button delivery and measured the resulting pixels in a separate Win32 fixture.
- **Metrics.** The run produces no JSON timings or task grading. The execution adapter in
  `evals/compare_agents.py` still cannot grade this preview client, but the separate
  `--plan-only` mode (`freefall-guide` adapter) can drive it in guide mode and capture its plan
  lines and timing; see
  [benchmark-compare-freefall.md section 9](benchmark-compare-freefall.md#9-plan-only-comparison-guide-mode-2026-12-23).
  That compares plans, not task success.
- **Model plumbing.** The provider spec differs at the adapter layer (`opencode-go/...` vs
  `openai-compatible:...` + relay); the model id and endpoint are the same.

## 6. Blockers and rough edges

- The OpenCode Go router needs `x-opencode-session`; Freefall cannot set custom headers, hence the
  relay.
- The December 23 guide run had no input. The background path requires a private app target.
- The brain reports 0.3.0 while the client banner says `freefall/0.2` (protocol or client
  versioning mismatch; noted, not investigated).
- A hand-started brain has no owner token, so the client prints "brain not verified". Harmless
  for a local planning run but worth knowing.
- Ollama was not needed and was not installed.
