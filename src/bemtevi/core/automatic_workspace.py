"""Discover and launch registered applications in an unbound MCP session."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .affinity import TargetUnavailable
from .policy import PolicyContext
from .types import Command, Mode, Verdict
from .winapi import window_pid


@dataclass(frozen=True)
class App:
    name: str
    identity: str


def windows_catalog():
    from .workspace import workspace_windows

    entries = []
    for window in workspace_windows():
        pid = window_pid(window.hwnd)
        if pid:
            entries.append((f"hwnd:{window.hwnd}:pid:{pid}", window))
    return entries


def target_selector(target: str) -> str:
    key = target.strip().casefold()
    choices = windows_catalog()
    matches = [selector for selector, w in choices
               if key in (selector.casefold(), w.title.casefold(), w.process.casefold(),
                          w.process.casefold().removesuffix(".exe"))
               or (key in ("taskbar", "barra de tarefas") and w.class_name == "Shell_TrayWnd")]
    if len(matches) > 1:
        from .focus_mode import active_selector

        # Only a local operator choice can disambiguate an application name.
        approved = active_selector(choices)
        if approved in matches:
            return approved
    if len(matches) != 1:
        raise TargetUnavailable("Select exactly one current window using its listed target ID.")
    return matches[0]


def installed_apps() -> list[App]:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        folder = win32com.client.Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
        return [App(str(item.Name), str(item.Path)) for item in folder.Items() if item.Name and item.Path]
    except (pythoncom.com_error, AttributeError) as exc:
        raise TargetUnavailable("The Windows application catalog is unavailable.") from exc
    finally:
        pythoncom.CoUninitialize()


_ALIASES = {"bloco de notas": "notepad", "notas": "notepad", "mspaint": "paint", "calculadora": "calculator",
            "calc": "calculator", "gerenciador de tarefas": "task manager", "taskmgr": "task manager",
            "configurações": "settings", "configuracoes": "settings", "explorer": "file explorer",
            "explorador de arquivos": "file explorer"}
_SHELL = re.compile(r"(?:powershell|terminal|command prompt|registry editor|regedit|cmd\.exe|wscript|cscript|mshta|rundll32)", re.I)


def resolve_app(target: str, apps: list[App]) -> App:
    key = _ALIASES.get(target.casefold().strip(), target.casefold().strip())
    matches = [app for app in apps if app.name.casefold() == key]
    if len(matches) != 1:
        raise TargetUnavailable("Application name is missing or ambiguous. Use the installed-app catalog.")
    app = matches[0]
    if _SHELL.search(app.name + " " + app.identity) or not app.identity or any(c in app.identity for c in "\r\n"):
        raise TargetUnavailable("Opening this system or shell application is blocked.")
    return app


def authorize_open(policy, target: str, mode: Mode):
    decision = policy.evaluate(Command("open", {"target": target}), PolicyContext(mode=mode))
    if decision.verdict != Verdict.ALLOW:
        raise TargetUnavailable(decision.reason or "This launch requires separate local approval.")


def browser_request(target: str):
    """A request to open a new browser never adopts an existing account."""
    from .browser_cdp import _http_url

    value = target.strip()
    if _http_url(value):
        return "", value
    head, sep, url = value.partition(" ")
    aliases = {"brave": "brave.exe", "chrome": "chrome.exe", "edge": "msedge.exe",
               "browser": "", "navegador": ""}
    if value.casefold() in ("managed browser", "google chrome", "microsoft edge", "brave browser"):
        return {"google chrome": "chrome.exe", "microsoft edge": "msedge.exe",
                "brave browser": "brave.exe"}.get(value.casefold(), ""), "https://example.com/"
    if head.casefold() not in aliases:
        return None
    if sep and not _http_url(url.strip()):
        raise TargetUnavailable("Provide one public HTTP(S) address to open a managed page.")
    return aliases[head.casefold()], url.strip() if sep else "https://example.com/"


def launch(runtime, target: str, mode: Mode) -> str | None:
    """Apply the normal open policy; return a selector only for verified launches."""
    from ..config import data_dir
    from ..workspace_setup_ui import preferred_managed_rect

    authorize_open(runtime.policy, target, mode)
    key = target.strip().casefold()
    if key in {"blender", "managed blender"}:
        from pathlib import Path

        from .blender_events import find_blender, launch_managed_blender

        configured = runtime.config.get("desktop.blender_executable")
        exe = find_blender(Path(configured) if configured else None)
        binding = launch_managed_blender(data_dir() / "managed-blenders", blender=exe,
                                         window_rect=preferred_managed_rect())
        return f"hwnd:{binding.hwnd}:pid:{binding.pid}"
    page = browser_request(target)
    if page is not None:
        from .browser_cdp import installed_browser, launch_managed_browser

        name, url = page
        options = {"browser": installed_browser(name)} if name else {}
        binding = launch_managed_browser(data_dir() / "managed-browsers", url,
                                         window_rect=preferred_managed_rect(), **options)
        return f"hwnd:{binding.hwnd}:pid:{binding.pid}"
    app = resolve_app(target, installed_apps())
    authorize_open(runtime.policy, app.name, mode)
    import pywintypes
    import win32con
    from win32com.shell import shell, shellcon

    # AppsFolder identities are obtained from the local shell catalog. No
    # command line, model-supplied path or arguments are passed to the shell.
    try:
        shell.ShellExecuteEx(fMask=shellcon.SEE_MASK_FLAG_NO_UI, lpVerb="open",
                             lpFile="shell:AppsFolder\\" + app.identity,
                             nShow=win32con.SW_SHOWNOACTIVATE)
    except pywintypes.error as exc:
        raise TargetUnavailable("Windows could not confirm the registered app launch.") from exc
    return None
