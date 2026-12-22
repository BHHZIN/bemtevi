"""MCP server (stdio) exposing bemtevi's desktop tools to OpenCode, Hermes Agent and Claude Code."""

from __future__ import annotations

import base64
import json
import os
import re
import threading
from typing import Any

from mcp import types as mcp_types

from .app_ui import APP_URI, BEMTEVI_APP_HTML
from .core import speed as speed_mod
from .core.executor import progress_text
from .core.grammar import parse_line
from .core.policy import mode_from_str
from .core.types import CommandParseError, Mode
from .runtime import Runtime

MCP_INSTRUCTIONS = (
    "bemtevi gives you eyes and hands on a Windows desktop: screen captures, UI Automation elements, "
    "click/type/scroll with a safety gate (risky actions show a confirmation pill to the human). "
    "Act like a person using the PC, Skydive-style: for web searches open a new tab (press ctrl+t), focus the "
    "address bar (press ctrl+l), type the query and press enter, wait, observe and click/scroll the results — never "
    "answer searches from memory or webfetch. Always call bemtevi_observe before bemtevi_act, prefer element "
    "references (#N) over pixel coordinates, keep batches short (2-6 commands, waits 200-900 ms) — each bemtevi_act "
    "already returns a fresh observation. When the user wants the bemtevi button/app inside an MCP-Apps Desktop "
    "(OpenCode Desktop), call bemtevi_app: it renders an interactive card with buttons that control the floating "
    "bemtevi bar."
)


def _text(text: str) -> mcp_types.TextContent:
    return mcp_types.TextContent(type="text", text=text)


def _image(jpeg: bytes, mime: str = "image/jpeg") -> mcp_types.ImageContent:
    return mcp_types.ImageContent(type="image", data=base64.b64encode(jpeg).decode("ascii"), mimeType=mime)


def _image_content(obs, text: str) -> list[Any]:
    out: list[Any] = [_text(text)]
    if obs.image:
        out.append(_image(obs.image, obs.image_mime))
    return out


def popup_tool_action(action: str = "show", message: str = "") -> str:
    """Control the floating bemtevi bar from MCP (show/hide/toggle/new/ask/status). Returns JSON text."""
    act = str(action or "show").strip().lower() or "show"
    msg = str(message or "").strip()
    try:
        from .popup import ensure_popup, popup_control
    except Exception as exc:
        return json.dumps({"ok": False, "detail": f"popup indisponível: {exc}"[:180]}, ensure_ascii=False)

    def _reply(ok: bool, detail: str) -> str:
        return json.dumps({"ok": bool(ok), "detail": str(detail)[:200]}, ensure_ascii=False)

    try:
        if act in ("show", "open"):
            ok, reply = ensure_popup(show=True, quiet=True)
            if ok and msg:
                ok, reply = popup_control("ask " + msg)
            return _reply(ok, "bemtevi: popup aberto" if ok and not msg else reply)
        if act == "hide":
            ok, reply = popup_control("hide")
            return _reply(ok, "bemtevi: popup oculto" if ok else reply)
        if act == "toggle":
            ok, reply = popup_control("toggle")
            if ok:
                return _reply(True, "bemtevi: popup alternado")
            ok, reply = ensure_popup(show=True, quiet=True)
            return _reply(ok, "bemtevi: popup aberto" if ok else reply)
        if act == "new":
            ok, reply = popup_control("new")
            if not ok:
                ok, reply = ensure_popup(show=True, quiet=True)
            return _reply(ok, "bemtevi: nova conversa" if ok else reply)
        if act in ("ask", "send"):
            if not msg:
                return _reply(False, "message vazia")
            ok, reply = popup_control("ask " + msg)
            if not ok:
                ok, reply = ensure_popup(show=True, quiet=True)
                if ok:
                    ok, reply = popup_control("ask " + msg)
            return _reply(ok, "bemtevi: mensagem enviada ao app" if ok else reply)
        if act == "status":
            ok, reply = popup_control("status")
            return _reply(ok, reply)
        return _reply(False, "ação inválida (use show, hide, toggle, new, ask ou status)")
    except Exception as exc:
        return _reply(False, f"{type(exc).__name__}: {exc}")


def _maybe_autostart_popup(cfg, *, fake: bool = False, headless: bool = False) -> bool:
    """Open the floating bar when an MCP server starts (config popup.autostart), without stealing focus."""
    if fake or headless:
        return False
    if os.environ.get("BEMTEVI_NO_POPUP") == "1" or os.environ.get("BEMTEVI_NO_AUTOSTART") == "1":
        return False
    try:
        if not bool(cfg.get("hud.enabled", True)) or not bool(cfg.get("hud.remote_popup", True)):
            return False
        if not bool(cfg.get("popup.autostart", True)):
            return False
        from .popup import ensure_popup, popup_control

        ok, _ = popup_control("status", timeout=0.25)
        if ok:
            return False

        def _spawn() -> None:
            try:
                ensure_popup(show=True, quiet=True, extra_args=["--no-activate"])
            except Exception:
                pass

        threading.Thread(target=_spawn, name="bemtevi-popup-autostart", daemon=True).start()
        return True
    except Exception:
        return False


def build_apps_extension():
    """MCP Apps extension (io.modelcontextprotocol/ui): interactive bemtevi card rendered inside OpenCode Desktop."""
    try:
        from mcp.server.apps import Apps
    except Exception:
        return None
    apps = Apps()

    @apps.tool(
        name="bemtevi_app",
        resource_uri=APP_URI,
        description=(
            "Show the bemtevi button/card inside an MCP Apps-capable harness Desktop (OpenCode Desktop) and open "
            "the floating bemtevi bar. Use when the user asks for the bemtevi app/button inside Desktop."
        ),
    )
    def bemtevi_app() -> str:
        try:
            res = json.loads(popup_tool_action("show"))
        except Exception as exc:
            return f"Cartão do bemtevi exibido, mas não consegui abrir a barra: {exc}"
        if res.get("ok"):
            return "Botão do bemtevi exibido no Desktop. A barra flutuante está aberta — use o botão para focar o app."
        return "Botão do bemtevi exibido, mas não consegui abrir a barra: " + str(res.get("detail", ""))[:160]

    try:
        apps.add_html_resource(
            APP_URI, BEMTEVI_APP_HTML, name="bemtevi", title="bemtevi",
            description="Botão e status do app flutuante do bemtevi", prefers_border=True,
        )
    except Exception:
        return None
    return apps


def build_server(runtime: Runtime):
    try:
        from mcp.server.mcpserver import MCPServer  # mcp >= 2
    except Exception:  # pragma: no cover - mcp 1.x
        from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[no-redef]

    cfg = runtime.config
    apps_ext = build_apps_extension()
    if apps_ext is not None:
        try:
            srv = MCPServer("bemtevi", instructions=MCP_INSTRUCTIONS, extensions=[apps_ext])
        except Exception:
            srv = MCPServer("bemtevi", instructions=MCP_INSTRUCTIONS)
    else:
        srv = MCPServer("bemtevi", instructions=MCP_INSTRUCTIONS)

    def _mode(mode: str | None) -> Mode:
        return mode_from_str(mode or getattr(runtime, "mode_override", None) or cfg.get("safety.mode"), Mode.REVIEW)

    def _observe(private: bool = False, include_image: bool = True, include_elements: bool = True):
        return runtime.desktop.observe(
            private=bool(private) or bool(cfg.get("safety.private", False)),
            include_image=include_image,
            include_elements=include_elements,
            max_width=int(cfg.get("capture.max_width", 1280)),
            max_elements=int(cfg.get("capture.max_elements", 120)),
        )

    @srv.tool(
        name="bemtevi_observe",
        description=(
            "Observe the desktop: returns a screenshot of the active monitor (or only the focused window with "
            "private=true) plus the foreground window and numbered UI Automation elements (#N) with their image-space "
            "rectangles. Call this before acting and whenever the screen changes."
        ),
    )
    def bemtevi_observe(private: bool = False, include_image: bool = True) -> list[Any]:
        obs = _observe(private=private, include_image=include_image)
        text = (
            obs.text_summary()
            + "\n\nNext: call bemtevi_act with command lines like `click #3` or `type \"olá\"`."
            + " To search the web like a person: `press ctrl+t`, `press ctrl+l`, `type \"termo\"`, `press enter`, `wait 900`."
        )
        return _image_content(obs, text)

    @srv.tool(
        name="bemtevi_act",
        description=(
            "Execute command lines on the desktop through the safety gate (risky actions may show a confirmation "
            "pill to the human). Search like a person (Skydive-style): press ctrl+t (new tab), press ctrl+l "
            "(address bar), type \"termo\", press enter, wait 900 — then observe/click/scroll the results; never "
            "answer web searches from memory or webfetch. Pass one command per line, e.g.:\n"
            "click #12\n"
            "type \"olá mundo\"\n"
            "press ctrl+s\n"
            "scroll 640 360 0 3\n"
            "wait 400\n"
            "Commands: click X Y|#N [left|right|middle] [xN], double, right, move X Y, drag X1 Y1 X2 Y2, "
            "scroll X Y DX DY, type [\"text\"] | type #N \"text\", press ctrl+s, focus \"window title\", "
            "open \"notepad\", wait MS, say \"...\", point/circle/highlight/clear, done \"summary\", fail \"reason\". "
            "Coordinates are screenshot pixels from the latest bemtevi_observe; prefer #N refs. background=true acts "
            "without moving the physical cursor (UIA patterns + window messages; best-effort per app). Returns "
            "per-command results and a fresh observation."
        ),
    )
    def bemtevi_act(
        commands: str, mode: str = "", private: bool = False, include_image: bool = True, background: bool | None = None
    ) -> list[Any]:
        use_mode = _mode(mode or None)
        speed_mod.sync_from_disk(cfg)
        lines = [ln.strip() for ln in str(commands or "").splitlines() if ln.strip()][:24]
        if not lines:
            obs = _observe(private=private, include_image=False, include_elements=False)
            return _image_content(obs, "nenhum comando recebido")
        # The UIA tree costs ~0.2-0.4 s per scan: only build it up-front when the batch references
        # elements (#N); coordinate-only batches start from a ~1 ms lightweight observation.
        needs_refs = any(re.search(r"#\d+", ln) for ln in lines)
        obs = _observe(private=private, include_image=False, include_elements=needs_refs)
        report: list[str] = []
        failed = 0
        for idx, raw in enumerate(lines):
            try:
                cmd = parse_line(raw)
            except CommandParseError as exc:
                failed += 1
                report.append(f"- {raw[:120]!r} -> INVALIDO: {exc}")
                try:
                    runtime.hud.log(f"› {raw[:90]} · inválido", "chip_err")
                except Exception:
                    pass
                continue
            if cmd.kind not in ("say", "wait", "done", "fail", "point", "circle", "highlight", "callout", "clear"):
                try:
                    runtime.hud.status(f"bemtevi: {progress_text(cmd, obs)[:70]}", "working")
                except Exception:
                    pass
            decision, result = runtime.executor.execute(cmd, obs, use_mode, allow_confirm=True, background=background)
            if result.dry_run:
                state = f"dry-run ({result.detail})"
                log_kind = "chip_warn"
            elif result.denied:
                state = f"DENIED ({result.detail})"
                log_kind = "chip_warn"
            elif result.ok:
                state = f"ok {result.ms}ms" + (f" ({result.detail})" if result.detail else "")
                log_kind = "chip_ok"
            else:
                failed += 1
                state = f"FAILED ({result.detail})"
                log_kind = "chip_err"
            report.append(f"- {raw[:160]!r} -> {state}")
            if cmd.kind not in ("say", "done", "fail", "wait", "point", "circle", "highlight", "callout", "clear"):
                try:
                    runtime.hud.log(f"› {raw[:90]} · {state[:70]}", log_kind)
                except Exception:
                    pass
            # No blanket intermediate re-observation: commands in a batch resolve #N/coordinates
            # against the observation the model just saw (the fresh one attached to the response).
            # Exception: focus/open change the foreground window, so if a later line uses #N refs,
            # refresh the observation+UIA tree once now so those refs resolve against the new window.
            if cmd.kind in ("focus", "open") and any("#" in rest for rest in lines[idx + 1 :]):
                try:
                    obs = _observe(private=private, include_image=False, include_elements=True)
                except Exception:
                    pass
        try:
            runtime.hud.status(
                f"bemtevi: {len(lines)} comando(s) — " + ("ok" if not failed else f"{failed} com falha/negada"),
                "ok" if not failed else "error",
            )
        except Exception:
            pass
        fresh = _observe(private=private, include_image=include_image)
        text = "RESULTADOS:\n" + "\n".join(report) + "\n\nOBSERVAÇÃO ATUAL:\n" + fresh.text_summary()
        return _image_content(fresh, text)

    @srv.tool(
        name="bemtevi_run_task",
        description=(
            "Start a hands-free Dive task in the background: bemtevi's own planner model loops "
            "(observe → command lines → safety gate → execute), optionally with voice/barge-in. "
            "Pass provider like 'opencode-go:deepseek-v4.1-flash' or 'ollama:qwen4' to override the planner for this "
            "task, and decider like 'local' or 'opencode-go:jev-1.16'. Returns a task_id; poll bemtevi_task_status. "
            "Simple instant commands (scroll, next tab, zoom, press key, open app) run with no model at all."
        ),
    )
    def bemtevi_run_task(
        text: str, mode: str = "", provider: str = "", decider: str = "", private: bool = False, max_turns: int = 0,
        background_mode: bool | None = None,
    ) -> str:
        speed_mod.sync_from_disk(cfg)
        res = runtime.run_goal(
            text,
            mode=_mode(mode or None),
            planner=provider or None,
            decider=decider or None,
            private=True if private else None,
            background=True,
            use_instant=True,
            interactive=False,
            max_turns=max_turns or None,
            background_mode=background_mode,
        )
        return json.dumps(res, ensure_ascii=False)

    @srv.tool(name="bemtevi_task_status", description="Status of a Dive task (task_id optional: active or latest task).")
    def bemtevi_task_status(task_id: str = "") -> str:
        t = runtime.get_task(task_id or None)
        if t is None:
            return json.dumps({"status": "none", "detail": "nenhuma tarefa ainda"})
        return json.dumps(t.snapshot(), ensure_ascii=False)

    @srv.tool(name="bemtevi_stop", description="Stop the active Dive task (or the given task_id).")
    def bemtevi_stop(task_id: str = "") -> str:
        stopped = runtime.stop_active(task_id or None)
        return json.dumps({"stopped": stopped})

    @srv.tool(name="bemtevi_set_mode", description="Switch the default safety mode: dry-run, review, auto or guide.")
    def bemtevi_set_mode(mode: str) -> str:
        m = mode_from_str(mode, None)  # type: ignore[arg-type]
        if m is None:
            return json.dumps({"ok": False, "error": "modo inválido (use dry-run, review, auto ou guide)"})
        runtime.mode_override = m.value  # type: ignore[attr-defined]
        return json.dumps({"ok": True, "mode": m.value})

    @srv.tool(name="bemtevi_models", description="List the configured planner/decider roles and the vision models available (cached catalog).")
    def bemtevi_models() -> str:
        from .brain.providers.registry import list_all_models

        lines = [
            f"planner={cfg.role('planner')}",
            f"decider={cfg.role('decider')}",
            f"stt={cfg.role('stt')}",
            f"mode={getattr(runtime, 'mode_override', None) or cfg.get('safety.mode')}",
            "",
        ]
        data = list_all_models(cfg, ["opencode-go", "ollama", "fake"], refresh=False)
        for pid, entry in data.items():
            lines.append(f"[{pid}]" + (f" erro: {entry['error']}" if entry.get("error") else ""))
            for card in entry.get("models", []):
                if not card.vision and pid != "fake":
                    continue
                lines.append(f"  {card.spec}  visao={'sim' if card.vision else 'nao'}  preco={card.price_str()}  go_mensal={card.usage_str()}")
        return "\n".join(lines)

    @srv.tool(name="bemtevi_confirm", description="Ask the human to confirm something using the on-screen pill (Enter=yes, Esc=no).")
    def bemtevi_confirm(question: str) -> str:
        timeout = float(cfg.get("safety.confirm_timeout_s", 45))
        ok = runtime.hud.ask_confirm(str(question)[:150], timeout_s=timeout)
        return "yes" if ok else "no"

    @srv.tool(
        name="bemtevi_popup",
        description=(
            "Control the floating bemtevi bar (the Skydive-style composer the human types into). action: "
            "'show' reveals or launches it, 'hide', 'toggle', 'new' resets the conversation, 'ask' sends "
            "the optional message to the bar, 'status' reports whether it is running."
        ),
    )
    def bemtevi_popup(action: str = "show", message: str = "") -> str:
        return popup_tool_action(action, message)

    return srv


def run_mcp(
    *,
    fake: bool = False,
    headless: bool = False,
    no_hooks: bool = False,
    assume_yes: bool = False,
    config=None,
) -> int:
    from .config import Config

    cfg = config or Config.load()
    remote_hud = None
    if (
        not fake and not headless and bool(cfg.get("hud.enabled", True))
        and bool(cfg.get("hud.remote_popup", True)) and os.environ.get("BEMTEVI_REMOTE_HUD", "1") != "0"
    ):
        try:
            from .core.remote_hud import RemoteHud

            remote_hud = RemoteHud(cfg, auto_spawn=True)
        except Exception:
            remote_hud = None
    _maybe_autostart_popup(cfg, fake=fake, headless=headless)
    rt = Runtime(cfg, fake=fake, headless=headless, no_hooks=no_hooks, assume_yes=assume_yes, hud=remote_hud)
    try:
        rt.start()  # global hooks (Esc×2 stop) + TkHUD thread when available
    except Exception:
        pass
    voice = None
    if remote_hud is None:
        # With the floating app bridge, the popup owns the microphone/voice. The overlay voice is only
        # used when the remote HUD is disabled (e.g. --headless / BEMTEVI_REMOTE_HUD=0).
        try:
            from .voice.overlay_voice import OverlayVoice

            voice = OverlayVoice(rt)
            voice.start()
        except Exception:
            voice = None
    srv = build_server(rt)
    try:
        srv.run("stdio")
        return 0
    finally:
        if voice is not None:
            try:
                voice.stop()
            except Exception:
                pass
        if remote_hud is not None:
            try:
                remote_hud.close()
            except Exception:
                pass
        rt.stop()
