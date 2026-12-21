# bemtevi

> **The bird that sees and speaks.** Open-source, voice-first computer use for **Hermes Agent** and **OpenCode** on Windows.

bemtevi (Brazilian great kiskadee — *bem-te-vi* literally means "I saw you well") is a computer-use companion
inspired by OpenAI's Skydive and by Freefall. It gives agents **eyes** (screen capture + Windows UI Automation),
**hands** (clicks, typing, scrolling, shortcuts), **voice** (global push-to-talk with local faster-whisper STT)
and a **safety gate** with a physical confirmation pill — packaged as a **skill + MCP server** so Hermes Agent,
OpenCode and any MCP client can drive your desktop with **any model you pick** (OpenCode Go, local Ollama/Qwen 4,
any OpenAI-compatible endpoint).

> Independent MIT project. **Not affiliated** with OpenAI, OpenCode, Nous Research or Freefall.

## Features

- **One core, two agents**: `bemtevi mcp` + `skills/bemtevi/SKILL.md` for Hermes Agent and OpenCode (no extra desktop app).
- **Model per role** (`provider:model`): `planner` (default `opencode-go:deepseek-v4.1-flash`), `decider` (`local` or a fast Go model) and `stt` (`local:faster-whisper:small`). Run `ollama:qwen4` fully offline or any other provider. See [`docs/models.md`](docs/models.md).
- **Freefall-inspired loop**: planner + decider, streaming line commands executed as the model writes, instant model-free commands ("scroll down", "next tab", "zoom in", "open notepad", "again"), modes `dry-run` / `review` / `auto` / `guide`, consent before the first frame, private mode (focused window only), offline demo (`fake:demo`), per-stage clocks in JSONL, `replay`, `bench`, `doctor --ping`.
- **Voice**: hold `Ctrl+Alt+Espaço`, speak (local faster-whisper, PT-BR/EN), release → routed to the Dive loop, OpenCode (`opencode run --continue`), Hermes CLI or clipboard. Barge-in while a task runs, optional spoken replies (Windows SAPI). Hermes' own native voice mode (`Ctrl+B`) works alongside.
- **Safety**: confirmation pill answered by physical Enter/Esc through global hooks (works without window focus), double-Esc kill switch, physical mouse/keyboard takeover pauses the agent, password fields and password managers blocked, elevated windows (UIPI) blocked, repeated-click guard, no frames saved to disk by default, prompt-injection resistant prompt.
- **Windows-first**: multi-monitor aware (captures the monitor of the focused window), per-monitor DPI aware, Unicode typing via `SendInput` (accents/emoji).

## Install

Requires Windows 10 2004+ / 11 and Python 3.12 (via [uv](https://docs.astral.sh/uv/)).

```powershell
uv tool install "bemtevi[voice] @ git+https://github.com/BHHZIN/bemtevi"
```

## Quick start

```powershell
bemtevi doctor --ping              # environment, capture+UIA, provider access
bemtevi consent --yes              # accept sending screen/text to the planner provider
bemtevi demo                       # offline demo on the fake desktop (no key, no network)
bemtevi run "Open Notepad and write a short paragraph about the sea"
bemtevi run --model ollama:qwen4 "Scroll down and take a look"   # pick a model per task
bemtevi voice                      # hold Ctrl+Alt+Space and speak (default target: dive)
bemtevi voice --target opencode    # spoken text becomes an OpenCode prompt

bemtevi setup hermes --write       # skill + MCP snippet for Hermes Agent
bemtevi setup opencode --write     # skill + MCP entry for OpenCode
```

## Popup chat (Skydive-style) and buttons inside OpenCode / Hermes

`bemtevi popup` (or just `bemtevi`) opens an always-on-top floating chat (Dive Bar): bubbles, streaming agent replies, action chips (`› click #12 · ok 225ms`), inline confirmation bar, push-to-talk mic button, Stop / New chat, and three engines — **Dive** (bemtevi's own planner), **OpenCode** (`opencode run --format json`, sessions continued with `--session`) and **Hermes** (`hermes chat -Q --format stream-json -s bemtevi`, then `--resume`). Global hotkeys: hold `Ctrl+Alt+Espaço` to talk (works while hidden), `Ctrl+Alt+B` to show/hide, `Esc`×2 stops everything.

- OpenCode: `setup opencode` installs `/bemtevi` — opens the popup and switches the current chat into bemtevi mode.
- Hermes: `setup hermes` installs the `/bemtevi-popup` slash command (plugin) and the `bemtevi` skill (`/bemtevi <request>`).
- Control: `bemtevi popup --show --quiet`, `--hide`, `--toggle`, `--ask "text"`, `--transcript`, `--quit`.
- The popup window is excluded from screen capture so it never pollutes the agent's own observations.

## MCP tools

`bemtevi_observe`, `bemtevi_act`, `bemtevi_run_task`, `bemtevi_task_status`, `bemtevi_stop`,
`bemtevi_set_mode`, `bemtevi_models`, `bemtevi_confirm`.

Command lines (one per line):

```
click 640 360 [left|right|middle] [x2] | click #12 [x2]
double #12 | right #12 | move 640 360 | drag 100 100 400 300
scroll 640 360 0 3                 (DX>0 right, DY>0 down; 1 = one wheel notch)
type "olá" | type #12 "texto" | press ctrl+s | focus "Calculator"
open "notepad" | open "https://example.com" | wait 600
point #12 "here" | circle #12 | highlight #12 | clear
say "short phrase" | done "summary" | fail "reason"
```

## Safety modes

`dry-run` (plan only, posts nothing) · `review` (default: risky actions show a confirmation pill; Enter = yes, Esc = no,
timeout = no) · `auto` (no soft confirmations; hard blocks remain) · `guide` (only points/explains).

Hard blocks: password fields (typing), password-manager apps, elevated windows when bemtevi is not elevated, `ctrl+alt+delete`.
`Esc` twice within 1 s stops everything. Physical mouse/keyboard input during an action interrupts it.

## Docs

- [`docs/architecture.md`](docs/architecture.md) — components and the Dive loop
- [`docs/models.md`](docs/models.md) — OpenCode Go catalog, local Qwen 4 via Ollama, roles, troubleshooting
- [`docs/safety.md`](docs/safety.md) — policy, confirmation flow, privacy, what leaves your computer
- [`docs/hermes-setup.md`](docs/hermes-setup.md) · [`docs/opencode-setup.md`](docs/opencode-setup.md)
- [`docs/competitors.md`](docs/competitors.md) — how it compares to Freefall, Opensky, DeskDive, iCode Dive and OpenAI Skydive

## License

MIT. See [`LICENSE`](LICENSE). Portuguese README: [`README.md`](README.md).
