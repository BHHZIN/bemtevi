"""Guard the user's foreground while a bound window receives background input."""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass

from . import windows
from .touch import TouchInterrupted
from .winapi import window_pid

_DIALOG_ROLES = {"ButtonControl", "MenuItemControl", "SplitButtonControl", "HyperlinkControl"}


def opens_dialog(role, name):
    if role not in _DIALOG_ROLES:
        return False
    label = name.partition("\t")[0].replace("&", "").strip().casefold()
    return label.endswith(("…", "...")) or label in {
        "open file",
        "abrir arquivo",
        "abrir archivo",
        "save as",
        "salvar como",
        "guardar como",
        "edit colors",
        "editar cores",
        "editar colores",
        "print",
        "imprimir",
        "choose file",
        "escolher arquivo",
        "seleccionar archivo",
        "selecionar arquivo",
        "browse",
        "procurar",
        "examinar",
    }


def dialog_trigger(kind, args, obs):
    """A text child or an icon should not hide its enclosing dialog button."""
    if kind == "press":
        keys = args.get("keys", "").lower().replace(" ", "").replace("control+", "ctrl+")
        return keys in {"ctrl+o", "ctrl+p", "ctrl+shift+s", "shift+ctrl+s", "ctrl+shift+o", "alt+f4"}
    if kind not in ("double", "click") or obs is None:
        return False
    if "ref" in args:
        el = obs.element(int(args["ref"]))
        if el is None:
            return False
        x, y = el.center
    else:
        x, y = obs.map_to_screen(args.get("x", 0), args.get("y", 0))
    return any(
        e.rect[0] <= x < e.rect[2] and e.rect[1] <= y < e.rect[3] and opens_dialog(e.role, e.name)
        for e in obs.elements
    )


def live_dialog_button(point, pid):
    """Check a WinUI button even if its icon was beyond the snapshot limit."""
    try:
        # Cache only metadata for each fresh element. WinUI can otherwise make
        # several cross-process UIA requests per ancestor for every canvas tap.
        import uiautomation as auto
        from uiautomation.uiautomation import _AutomationClient

        client = _AutomationClient.instance()
        request = client.IUIAutomation.CreateCacheRequest()
        for prop in (30002, 30003):  # ProcessId, ControlType
            request.AddProperty(prop)
        element = client.IUIAutomation.ElementFromPointBuildCache(wintypes.POINT(*point), request)
        for _ in range(5):
            if not element or int(element.GetCachedPropertyValue(30002)) != pid:
                break
            role = auto.ControlTypeNames.get(element.GetCachedPropertyValue(30003), "")
            if role in {"WindowControl", "DocumentControl", "EditControl"}:
                break
            if role in _DIALOG_ROLES and opens_dialog(role, element.CurrentName or ""):
                return True
            element = client.ViewWalker.GetParentElementBuildCache(element, request)
        return False
    except InterruptedError:
        raise
    except Exception:
        # A provider may refuse BuildCache, so keep the existing live walk.
        pass
    try:
        import uiautomation as auto

        control = auto.ControlFromPoint(*point)
        for _ in range(5):
            if not control or control.ProcessId != pid:
                break
            role = control.ControlTypeName
            if role in {"WindowControl", "DocumentControl", "EditControl"}:
                break
            if role in _DIALOG_ROLES and opens_dialog(role, control.Name or ""):
                return True
            control = control.GetParentControl()
    except InterruptedError:
        raise
    except Exception:
        # Custom-drawn surfaces may expose no UIA control. The WinEvent
        # listener and the per-sample window guard remain active.
        return False
    return False


@dataclass(frozen=True)
class Prior:
    handle: int
    pid: int
    started: float


class FocusFence:
    """Only recover an observed handoff to the target, never a user's choice.

    Poll immediately at action boundaries, and on a private message loop for
    asynchronous foreground events. No ALT tricks, input injection or global
    foreground locks. Keep no title or content from the other window.
    """

    def __init__(self, binding, monitor, *, restore=True):
        import win32gui

        self.gui = win32gui
        self.bind = binding
        self.monitor = monitor
        self.restore = restore
        self.exclusive = False
        self.focus_interruptions = 0
        self._lock = threading.RLock()
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.prior = None
        self.until = 0.0
        self.notice = ""
        self.busy = False
        self.worker = None
        self.available = False

    def _ours(self, hwnd):
        if not hwnd:
            return False
        if hwnd == self.bind.hwnd:
            return window_pid(hwnd) == self.bind.pid
        try:
            return (
                self.gui.GetAncestor(hwnd, 3) == self.bind.hwnd
                and window_pid(self.bind.hwnd) == self.bind.pid
            )
        except Exception:
            return False

    def _observe_focus(self):
        with self._lock:
            prev = self.prior
            if not prev or self.stop.is_set() or time.perf_counter() > self.until:
                self.prior = None
                return
            now = self.gui.GetForegroundWindow()
            if not now or now == prev.handle:
                return
            self.prior = None
            if not self._ours(now):
                # The operator or an unrelated program selected a third window.
                return
            if (self.exclusive and now == self.bind.hwnd and window_pid(now) == self.bind.pid
                    and self.keyboard_clear()):
                # Only the approved root can keep focus. No dialog inherits it.
                return
            self.focus_interruptions += 1
            self.notice = "O aplicativo assumiu o foco. Lote interrompido."
            moved = getattr(self.monitor, "global_input_since", None)
            if (
                not self.restore
                or not getattr(self.monitor, "hooked", False)
                or not moved
                or not self.gui.IsWindow(prev.handle)
                or self.gui.IsIconic(prev.handle)
                or window_pid(prev.handle) != prev.pid
                or not self.gui.IsWindowVisible(prev.handle)
                or self.gui.GetForegroundWindow() != now
                or moved(prev.started)
            ):
                return
            if windows.restore_foreground(prev.handle, wait_s=0.045):
                self.notice = "O aplicativo assumiu o foco. Foco devolvido e lote interrompido."

    def _watch(self):
        api = ctypes.WinDLL("user32", use_last_error=True)
        callback_type = ctypes.WINFUNCTYPE(
            None,
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.HWND,
            wintypes.LONG,
            wintypes.LONG,
            wintypes.DWORD,
            wintypes.DWORD,
        )

        @callback_type
        def foreground(_hook, _event, hwnd, *args):
            # Do not store other apps' names or event history.
            if hwnd and self.prior:
                self._observe_focus()

        api.SetWinEventHook.restype = wintypes.HANDLE
        api.SetWinEventHook.argtypes = [
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HMODULE,
            callback_type,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        api.UnhookWinEvent.argtypes = [wintypes.HANDLE]
        hook = api.SetWinEventHook(3, 3, None, foreground, 0, 0, 0)
        self.available = bool(hook)
        self.ready.set()
        if not hook:
            return
        try:
            while not self.stop.wait(0.01 if self.prior else 0.08):
                self.gui.PumpWaitingMessages()
                if self.prior:
                    self._observe_focus()
        finally:
            self.available = False
            api.UnhookWinEvent(hook)

    def keyboard_clear(self):
        """No physical keystroke data is retained, only a monotonic timestamp."""
        if not getattr(self.monitor, "hooked", False) or getattr(self.monitor, "_mods_down", None):
            return False
        stamp = getattr(self.monitor, "last_keyboard_ts", None)
        return stamp is not None and (stamp == 0 or time.perf_counter() - stamp >= 1.0)

    def arm(self):
        if not self.worker:
            self.worker = threading.Thread(target=self._watch, name="bemtevi-focus-watch", daemon=True)
            self.worker.start()
            self.ready.wait(1)
        if not self.available:
            raise TouchInterrupted("Monitor de foco indisponível")
        self.check()
        with self._lock:
            h = self.gui.GetForegroundWindow()
            pid = window_pid(h)
            authorized = self.exclusive and h == self.bind.hwnd and pid == self.bind.pid
            if self.busy or not pid or (self._ours(h) and not authorized) or self.notice:
                raise TouchInterrupted("Aguardando a janela principal do usuário")
            self.busy = True
            self.prior = Prior(h, pid, time.perf_counter())
            self.until = float("inf")

    def finish(self):
        with self._lock:
            self.busy = False
            self.until = time.perf_counter() + 1.5
            self.check()

    def check(self):
        self._observe_focus()
        with self._lock:
            if self.notice:
                raise TouchInterrupted(self.notice)
            if self.exclusive and not self.keyboard_clear():
                raise TouchInterrupted("Teclado em uso ou indisponível. Lote interrompido. Observe novamente.")
            if self.worker and not self.available:
                raise TouchInterrupted("Monitor de foco interrompido")

    def consume(self):
        with self._lock:
            result, self.notice = self.notice, ""
            return result

    def close(self):
        # Keep the hook alive for queued events when a one-shot CLI exits.
        if self.prior and not self.notice:
            self.stop.wait(0.15)
            self._observe_focus()
        with self._lock:
            self.prior = None
            self.stop.set()
        if self.worker:
            self.worker.join(1)
