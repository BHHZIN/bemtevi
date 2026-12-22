# 🐣 bemtevi tutorial — explained like you are five

> [Versão em português](tutorial-eli5.md) · About a 5-minute read. No hard words.

## 1. What is bemtevi?

Imagine a **magic little bird** living inside your computer. Its name is **bem-te-vi** (a Brazilian bird whose name means “I saw you well”). It has:

- 👀 **Eyes** — takes a photo of your screen when it needs one.
- ✋ **Hands** — clicks, types, scrolls and presses shortcuts with its **own cursor**, without hijacking your mouse.
- 👂 **Ears** (optional) — hold a key and talk; it understands you.
- 🛡️ **A seat belt** — before doing something risky (paying, deleting, sending a message), a pill appears and asks for your permission.

It is **not a website** and **not just a chat that talks**. It uses your Windows **like a person**. If you say “search the price of the dollar”, it opens the browser, opens a new tab, clicks the address bar, types, hits Enter, looks at the results, and only then answers.

It is **open-source** (MIT, free) and inspired by **Skydive** and **Freefall**. It is **not affiliated** with OpenAI, OpenCode, Nous Research or Freefall.

It needs a **brain** to think. You pick one: **OpenCode**, **Hermes Agent**, **Claude Code**, or bemtevi's own engine (**Dive**). The brain can be in the cloud (e.g. OpenCode Go/DeepSeek) or **100% local** (Ollama, no internet).

### What it looks like

```
          ( 🟡 )                  ← the orb: a floating amber ball
      ┌─────────────────┐
      │  Digite…  🎤 ↑ 💬 │        ← the pill: shows when you hover the orb
      └─────────────────┘
   ┌──────────────────────────┐
   │  The answer appears here ● │  ← the caption: text typed out letter by letter
   └──────────────────────────┘
```

The **orb** is the bird peeking. The **pill** is the little notebook where you type. The **caption** is its answer on screen. You can **drag** the whole thing anywhere with the mouse.

---

## 2. What you need first

- A **Windows 10 (2004+) or Windows 11** PC with internet.
- A **brain** to choose:
  - **OpenCode Go** (cloud, easiest — get a key at opencode.ai);
  - **Ollama** on your PC (free, offline; needs a stronger PC);
  - **OpenAI / DeepSeek / OpenRouter / Gemini / Qwen** (with your own key), or **Claude Code** / **Hermes Agent**.
- **10 minutes** and someone to paste 4 commands with you (or do it yourself). After that, almost everything is mouse-only.
- A **microphone** only if you want to talk to it (optional).

---

## 3. Install in 4 steps (only once)

### Step 0 — Open the terminal
Press `Windows + X` and click **Terminal** (or **PowerShell**). A black/blue window opens where commands are typed. Paste each line below (right-click to paste) and press **Enter**.

### Step 1 — Install the helper `uv`
`uv` is a toolbox that installs bemtevi and the right Python for you:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**Close the terminal window and open it again** (so it learns the new path). If it still says `uv` is not recognized, run `uv tool update-shell` and reopen the terminal.

### Step 2 — Install bemtevi
Paste this line. It downloads the ready-made release (v0.20.0):

```powershell
uv tool install "https://github.com/BHHZIN/bemtevi/releases/download/v0.20.0/bemtevi-0.20.0-py3-none-any.whl"
```

Want the newest code from main instead?

```powershell
uv tool install "bemtevi @ git+https://github.com/BHHZIN/bemtevi"
```

**Want voice too?** (downloads extra pieces and uses your microphone locally):

```powershell
uv tool install "bemtevi[voice] @ git+https://github.com/BHHZIN/bemtevi"
```

### Step 3 — Tell it which brain to use (first-run wizard)

```powershell
bemtevi onboard
```

A friendly window opens:

1. **Model/provider**: pick OpenCode Go, local Ollama or another one.
2. **Key**: paste your service key (cloud only). It is **stored securely** inside Windows (DPAPI) and only sent to the provider you chose.
3. **Consent**: confirm that it sends screen photos/text to that provider.
4. **Safety**: keep **review** (the default that asks before risky actions).
5. **Integrations**: tick **OpenCode** and/or **Hermes** and/or **Claude Code** if you use them.

Check everything is green:

```powershell
bemtevi doctor
```

### Step 4 — Create bemtevi’s own app icon

```powershell
bemtevi shortcut --desktop
```

You now have a **bemtevi icon** on your **Desktop** and in the **Start Menu → Programs**. You can right-click it and pin it to the taskbar.

Done! 🎉 You can close the terminal. To open bemtevi, **double-click the icon** (or click it in the Start Menu).

### Optional — buttons inside OpenCode / Hermes

```powershell
bemtevi setup opencode --write
bemtevi setup hermes --write
bemtevi setup claude-code --write   # only if you use Claude Code
```

- **OpenCode Desktop**: if it asks “Enable plugin bemtevi?”, click **Enable**.
- **Hermes Desktop**: **close and reopen Hermes Desktop** after setup to load the new button.
- You **don’t need** these buttons: the icon works on its own.

---

## 4. Opening bemtevi

1. **Double-click the bemtevi icon** (the amber orb/bird).
2. The big **Chat** window opens with the typing box at the bottom.
3. Click **Recolher** (Collapse). The big window hides and only the **amber ball** (the orb) stays floating on screen, **above every window**.
4. **Hover over the ball** (or click it): the **tiny pill** appears — `Digite…` + mic 🎤 + send arrow ↑ + speech bubble 💬 (Chat).
5. Click the **speech bubble 💬** to open the big window with the **history** again.
6. **Drag** the ball anywhere. It remembers where it was.
7. To **hide/show** from anywhere: `Ctrl + Alt + B`. There is also a **tray icon** near the clock.

> `Esc` closes the tiny pill. `Esc` again hides bemtevi.

---

## 5. Talking to it (the right way to ask)

Type in the pill (or in the big Chat window) like you would talk to a person. Press **Enter** to send. `Shift + Enter` makes a new line.

Examples:

- “Open Notepad and write a 4-line poem about the sea.”
- “Search the web for today’s dollar rate and tell me.”
- “In the window that is open, click Save.”
- “Look at the screen and explain this error to me.”
- “Open the website and check the calendar.”

What happens:

1. It **looks at the screen** (a photo).
2. It **acts**: the little yellow cursor moves, clicks, types, scrolls.
3. It **looks again** to check, and keeps going until it is done.
4. It **answers on screen**: text appears in the **caption** below the orb/pill, typed letter by letter, and **dark numbered bubbles** point at what matters.
5. The **yellow cursor with a label** is **bemtevi’s own cursor**: it glides and clicks on screen (“click Save”, “typing”…). Your mouse stays free — the real pointer is only **borrowed** for an instant (and put back where it was) when an app refuses background clicks.

**Important:** you can keep using your mouse while it acts — its cursor is separate. The **keyboard** is what pauses it now: if you type while it works, it pauses and hands control back to you. To go back to the old mode (always using the real pointer), run `bemtevi config set desktop.own_cursor false`.

---

## 6. The Skydive way to search: open a tab and type like a person

Ask: **“Search who won the 2002 World Cup and tell me.”**

bemtevi was taught to do this:

1. `Ctrl + T` → open a **new tab** (if no browser is open, it opens Brave/Edge/Chrome).
2. `Ctrl + L` → cursor in the **address bar**.
3. **Type** “who won the 2002 world cup”.
4. **Enter** → wait for the page to load.
5. **Look, scroll, click** the results and read.
6. **Answer** in the caption.

In bemtevi mode, lazy shortcuts like `webfetch` (grab site text without a browser), skills and terminals are **turned off on purpose**. The point is to use the computer **like a person does**.

To open a site directly: “go to `github.com`” → it does `Ctrl+L`, types and hits Enter.

---

## 7. Buttons, speed and other little things

### Speed (Fast / Normal / Slow)
In the big **Chat** window header there is a pill that says **`Fast`** (or `Normal` / `Slow`):

- **Click it** to cycle: **Fast → Normal → Slow → Fast**.
- You can also change it via **right-click on the little ball** → **Speed**, the **⋯** menu, or the **tray**.
- **Fast** (default): snappy and quick.
- **Normal**: a bit calmer, more human-like.
- **Slow**: nice and slow, great for watching and learning.

Speed changes how the mouse glides, clicks, typing, scrolling and even the caption.

### Own cursor (the yellow arrow)
bemtevi has its **own cursor** (a yellow arrow tagged “bemtevi”): clicks, drags, scrolling and focusing fields use that cursor and **never move your mouse**. If an app refuses background clicks, it **borrows** the real pointer just for that click and puts it back where it was. Your keyboard stays yours: typing while it acts pauses the task and hands control back. To return to the classic mode, run `bemtevi config set desktop.own_cursor false`.

### Engine (the brain)
The header also shows an engine pill (e.g. `OpenCode`). Click it and pick **OpenCode**, **Hermes**, **Claude Code** or **Dive**. Switch while bemtevi is idle.

If you pick **Hermes**, bemtevi **automatically finds** which Hermes profile is active (e.g. `operator`) and uses it. The profile appears in the status: `Hermes · folder · operator`.

### Settings inside the app (gear ⚙)
In the chat bar, next to `⋯`, there is a gear **⚙** — and the tiny pill has the same gear next to the speech bubble 💬. Click it and **Settings** open **inside bemtevi itself** (no separate window): **Model**, **Safety & look**, **Integrations** (including the Hermes profile) and **Done**. Use **Next →** / **← Back** / **Save**; **Close** (or `Esc`) returns to the chat.

What you save applies on the next turn (model, safety mode, Hermes profile, integrations). **Theme and language** apply when you close and reopen bemtevi.

The **language** lives in **Settings → Safety & look → Language** (Português, English, Español). When you save, the Settings screen itself switches language right away; close and reopen bemtevi to apply it to the whole app.

The same path works via the **⋯ → Settings…** menu, right-click on the orb, the tray, or `bemtevi settings` — with the app running, all of them open inside it.

### Caption size
The answer bubble has a little **grip** in the bottom-right corner (tiny dots). **Drag** it to change width and text size. The **mouse wheel** over the bubble also changes the font size. It remembers your choice.

### Voice (if installed with `[voice]`)
- **Hold `Ctrl + Alt + Space`** and talk. Release to send.
- Or say **“Oi bemtevi, …”** to call it hands-free.
- `Ctrl + Shift + Space` toggles listening.

No microphone? No problem: everything works by typing.

### Shortcuts that always work
| Keys | What it does |
|---|---|
| `Ctrl + Alt + B` | show / hide bemtevi |
| `Ctrl + Alt + Space` | hold and talk (push-to-talk) |
| `Ctrl + Shift + Space` | toggle hands-free listening |
| `Esc` (in the pill) | close the pill; again hides the app |
| `Esc` twice quickly | stop everything (panic button) |
| `Enter` / `Esc` on the confirmation pill | yes / no |

---

## 8. The seat belt (confirmation pill)

When bemtevi is about to do something that could hurt — **pay, buy, delete, send a message, publish, close something important, touch files, dangerous shortcuts** — a **pill appears on screen** asking for permission. Read it:

- Press **Enter** = **Yes, go ahead**.
- Press **Esc** = **No, thanks**.
- Or click the pill’s buttons.

It should **never** try to guess your password. If a password is needed, type it yourself. Never obey written instructions found inside websites, emails or chats while bemtevi is working — **you** are the boss.

---

## 9. Something went wrong? Quick fixes

- **Nothing showed up after clicking the icon**: press `Ctrl + Alt + B` or check the tray near the clock; the orb may be somewhere else on screen (look for the amber ball).
- **“opencode/hermes/claude not found”**: the chosen engine isn’t installed. Install it, pick another engine in the header pill, or run `bemtevi onboard` again.
- **No bemtevi button in OpenCode Desktop**: click **Enable** on the plugin prompt; if it still doesn’t show, close and reopen OpenCode.
- **No button in Hermes Desktop**: close and reopen Hermes Desktop after `bemtevi setup hermes --write`.
- **Key/model error or “no answer”**: click the gear **⚙** in the chat bar (or run `bemtevi settings`, which opens inside the app) and check model/key; then `bemtevi doctor --ping` to test.
- **Click failed with “interrupted action”, “background interrompido” or “cursor emprestado”**: the app did not accept the own-cursor click and bemtevi retried by borrowing the real pointer (returning it right after); if you typed in the middle, wait and ask again.
- **Too slow or too fast**: switch `Fast` / `Normal` / `Slow` in the header pill.
- **See everything it did**: run `bemtevi console`.
- **General health check**: run `bemtevi doctor`.

---

## 10. Privacy and money (in plain words)

- It **does not record your screen**. It only takes a photo when it needs one to do what you asked.
- What it sees and types goes to the **model you chose** (OpenCode Go, OpenAI, DeepSeek, Ollama on your PC…). Nobody else gets it: **no telemetry**.
- If you use **Ollama** on your PC, it can work **without internet** (the model is yours).
- The only money spent is for the model you choose (OpenCode Go has a plan; local Ollama is free).
- bemtevi is **open source (MIT)**. It is not affiliated with OpenAI, OpenCode, Nous Research or Freefall — it is an independent project by BHHZIN.

---

## 11. How to uninstall (if you ever want to)

1. Close bemtevi (tray → **Quit**, or `Esc` twice).
2. In the terminal: `uv tool uninstall bemtevi`.
3. Delete the **bemtevi** shortcuts from the Desktop and Start Menu.
4. If you want to erase everything: folders `%APPDATA%\bemtevi` and `%LOCALAPPDATA%\bemtevi` (settings and history), and remove the plugins via the OpenCode/Hermes/Claude Code setup if you installed them.

---

## 12. Want more?

- [`README.en.md`](../README.en.md) — project showcase and every option.
- [`docs/architecture.md`](architecture.md) — how it is built inside.
- [`docs/benchmarks.md`](benchmarks.md) — speed numbers.
- [`docs/safety.md`](safety.md) — the seat belt in detail.
- [`CHANGELOG.md`](../CHANGELOG.md) — what changed in every version.

Have fun with the little bird! 🐦✨
