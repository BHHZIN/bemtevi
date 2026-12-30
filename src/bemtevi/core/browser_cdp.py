"""Local, operator-created Chromium sessions with window-bound CDP input.

CDP is an application-specific input transport. We only connect to a dedicated
profile created locally by this module, never to a user's other browser/profile.
The public action surface contains no arbitrary protocol, DOM or script tools.
All actions are limited to the one registered page and its proven viewport.
"""
from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import subprocess
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from PIL import Image

from .affinity import TargetUnavailable
from .touch import TouchInterrupted

Rect = tuple[int, int, int, int]
Point = tuple[int, int]
_INSTALLED_BROWSERS = {
    "msedge.exe": "Microsoft/Edge/Application/msedge.exe",
    "chrome.exe": "Google/Chrome/Application/chrome.exe",
    "brave.exe": "BraveSoftware/Brave-Browser/Application/brave.exe",
}
_BROWSER_EXES = set(_INSTALLED_BROWSERS)
_IDENTIFIER = re.compile(r"[A-Za-z0-9-]{8,80}\Z")
_REGISTER = "binding.json"
_PROFILE = "profile"
_MAX_IMAGE_PIXELS = 25_000_000
_BUTTONS = {"left": 1, "right": 2, "middle": 4}


def _http_json(port: int, path: str):
    # Do not inherit HTTP proxy settings or follow discovery redirects.
    try:
        with httpx.Client(trust_env=False, timeout=2.0, follow_redirects=False) as client:
            response = client.get(f"http://127.0.0.1:{port}{path}")
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise TargetUnavailable("Managed browser debugging endpoint is unavailable.") from exc


def _http_url(value: str) -> bool:
    if not isinstance(value, str):
        return False
    try:
        url = urlsplit(value)
        return url.scheme in {"http", "https"} and bool(url.hostname) and url.username is None and url.password is None
    except (ValueError, AttributeError):
        return False


def _read_devtools(profile: Path) -> tuple[int, str]:
    try:
        lines = (profile / "DevToolsActivePort").read_text(encoding="ascii").splitlines()
        port = int(lines[0])
        browser_id = lines[1].removeprefix("/devtools/browser/")
    except (OSError, ValueError, IndexError) as exc:
        raise TargetUnavailable("Managed Chromium debugging is unavailable.") from exc
    if (len(lines) != 2 or not 1 <= port <= 65535 or lines[1] != f"/devtools/browser/{browser_id}"
            or not _IDENTIFIER.fullmatch(browser_id)):
        raise TargetUnavailable("Invalid Chromium debugging registration.")
    return port, browser_id


def _process_identity(pid: int) -> tuple[str, float]:
    if os.name != "nt" or type(pid) is not int or pid <= 0:
        raise TargetUnavailable("Managed Chromium requires an identified Windows process.")
    import ctypes
    from ctypes import wintypes

    import win32api
    import win32process

    try:
        handle = win32api.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        try:
            query = ctypes.WinDLL("kernel32", use_last_error=True).QueryFullProcessImageNameW
            query.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
            query.restype = wintypes.BOOL
            path = ctypes.create_unicode_buffer(32768)
            length = wintypes.DWORD(len(path))
            if not query(int(handle), 0, path, ctypes.byref(length)):
                raise OSError("QueryFullProcessImageNameW failed")
            name = Path(path.value).name.casefold()
            created = win32process.GetProcessTimes(handle)["CreationTime"].timestamp()
        finally:
            handle.Close()
    except Exception as exc:
        raise TargetUnavailable("Managed Chromium process is unavailable.") from exc
    if name not in _BROWSER_EXES:
        raise TargetUnavailable("Managed browser is not an approved Chromium process.")
    return name, created


def _browser_windows(pid: int) -> list[int]:
    import win32gui
    import win32process

    found = []

    def visit(hwnd, _):
        if (win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd)
                and win32gui.GetClassName(hwnd) == "Chrome_WidgetWin_1"
                and win32process.GetWindowThreadProcessId(hwnd)[1] == pid):
            found.append(hwnd)

    win32gui.EnumWindows(visit, None)
    return found


def _renderer_rect(hwnd: int) -> Rect:
    """Find the one native Chromium content host inside the pinned top-level window."""
    import win32gui

    outer = win32gui.GetWindowRect(hwnd)
    found = set()

    def visit(child, _):
        if win32gui.IsWindowVisible(child) and win32gui.GetClassName(child) == "Chrome_RenderWidgetHostHWND":
            rect = tuple(win32gui.GetWindowRect(child))
            l, t, r, b = rect
            if outer[0] <= l < r <= outer[2] and outer[1] <= t < b <= outer[3]:
                found.add(rect)

    win32gui.EnumChildWindows(hwnd, visit, None)
    if len(found) != 1:
        raise TargetUnavailable("Could not identify one Chromium content viewport in the managed window.")
    return found.pop()


@dataclass(frozen=True)
class BrowserBinding:
    profile: str
    hwnd: int
    pid: int
    process: str
    created: float
    port: int
    browser_id: str
    target_id: str
    window_id: int

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> BrowserBinding:
        try:
            binding = cls(**data)
            profile = Path(binding.profile)
            valid = (profile.is_absolute() and profile.name == _PROFILE
                     and re.fullmatch(r"managed-[0-9a-f]{32}", profile.parent.name)
                     and type(binding.hwnd) is int and binding.hwnd > 0
                     and type(binding.pid) is int and binding.pid > 0
                     and binding.process in _BROWSER_EXES
                     and type(binding.created) in {float, int} and math.isfinite(binding.created) and binding.created > 0
                     and type(binding.port) is int and 1 <= binding.port <= 65535
                     and _IDENTIFIER.fullmatch(binding.browser_id) and _IDENTIFIER.fullmatch(binding.target_id)
                     and type(binding.window_id) is int and binding.window_id > 0)
        except (TypeError, ValueError, AttributeError) as exc:
            raise TargetUnavailable("Invalid managed browser binding.") from exc
        if not valid:
            raise TargetUnavailable("Invalid managed browser binding.")
        return binding

    @property
    def descriptor(self) -> Path:
        return Path(self.profile).parent / _REGISTER

    def verify_local(self, hwnd: int, pid: int):
        if (hwnd, pid) != (self.hwnd, self.pid) or _process_identity(pid) != (self.process, self.created):
            raise TargetUnavailable("Managed browser window or process changed.")
        if _browser_windows(pid) != [hwnd]:
            raise TargetUnavailable("Managed browser must have exactly one visible app window.")
        try:
            profile = Path(self.profile).resolve(strict=True)
            if profile != Path(self.profile) or profile.parent != self.descriptor.parent.resolve(strict=True):
                raise TargetUnavailable("Managed browser profile moved.")
            stored = BrowserBinding.from_dict(json.loads(self.descriptor.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            raise TargetUnavailable("Managed browser registration is unavailable.") from exc
        if stored != self or _read_devtools(profile) != (self.port, self.browser_id):
            raise TargetUnavailable("Managed browser registration changed.")

    @property
    def page_ws(self) -> str:
        return f"ws://127.0.0.1:{self.port}/devtools/page/{self.target_id}"


def _check_version(port: int, browser_id: str):
    raw = _http_json(port, "/json/version")
    expected = f"ws://127.0.0.1:{port}/devtools/browser/{browser_id}"
    if not isinstance(raw, dict) or raw.get("webSocketDebuggerUrl") != expected:
        raise TargetUnavailable("Chromium debugging browser identity changed.")


def _single_page(port: int) -> dict:
    raw = _http_json(port, "/json/list")
    if not isinstance(raw, list):
        raise TargetUnavailable("Invalid managed Chromium page list.")
    pages = [item for item in raw if isinstance(item, dict) and item.get("type") == "page"]
    if len(pages) != 1:
        raise TargetUnavailable("Managed Chromium must have exactly one page.")
    page = pages[0]
    target_id = page.get("id")
    if (not isinstance(target_id, str) or not _IDENTIFIER.fullmatch(target_id)
            or page.get("webSocketDebuggerUrl") != f"ws://127.0.0.1:{port}/devtools/page/{target_id}"
            or not _http_url(page.get("url", ""))):
        raise TargetUnavailable("Managed Chromium page is not an approved web viewport.")
    return page


def installed_browser(name: str = "") -> Path:
    """Resolve a supported browser locally, never an executable path supplied by a client."""
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if not base:
            continue
        for exe, relative in _INSTALLED_BROWSERS.items():
            if name and name != exe:
                continue
            candidate = Path(base) / relative
            if candidate.is_file() and candidate.resolve().name.casefold() == exe:
                return candidate.resolve()
    raise TargetUnavailable("No matching Edge, Chrome or Brave installation was found.")


def _browser_exe(browser: Path | None) -> Path:
    if browser is not None:
        candidate = Path(browser).resolve(strict=True)
        if candidate.is_file() and candidate.name.casefold() in _BROWSER_EXES:
            return candidate
        raise TargetUnavailable("Select an installed Edge, Chrome or Brave executable.")
    return installed_browser()


class _Connection:
    """Serial request/response channel for an exact local page, never exposed to a model."""

    def __init__(self, url: str):
        try:
            import websocket

            self._socket = websocket.create_connection(url, timeout=3.0, suppress_origin=True,
                                                       http_no_proxy=["127.0.0.1", "localhost"], redirect_limit=0)
        except Exception as exc:
            raise TargetUnavailable("Could not connect to the managed Chromium page.") from exc
        self._seq = 0
        self.closed = False

    def close(self):
        if not self.closed:
            self.closed = True
            self._socket.close()

    def call(self, method: str, params: dict | None = None) -> dict:
        if self.closed:
            raise TargetUnavailable("Managed Chromium connection is closed.")
        self._seq += 1
        request_id = self._seq
        try:
            self._socket.send(json.dumps({"id": request_id, "method": method, "params": params or {}}))
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                reply = json.loads(self._socket.recv())
                if reply.get("id") == request_id:
                    if "error" in reply:
                        raise TargetUnavailable("Chromium refused the requested operation.")
                    result = reply.get("result", {})
                    if not isinstance(result, dict):
                        raise ValueError("invalid Chromium response")
                    return result
            raise TimeoutError("Chromium response timeout")
        except TargetUnavailable:
            raise
        except Exception as exc:
            # A lost receipt doesn't prove the input was not applied. Never retry.
            self.close()
            raise TouchInterrupted("Managed Chromium operation delivery is uncertain. Observe before continuing.") from exc


def launch_managed_browser(root: Path, url: str, *, browser: Path | None = None,
                           window_rect: Rect | None = None, timeout: float = 30.0) -> BrowserBinding:
    """Explicit operator entry point. Dedicated local profile and randomly assigned CDP port."""
    if os.name != "nt" or not _http_url(url):
        raise TargetUnavailable("Managed browser launch requires Windows and an HTTP(S) page.")
    from .winapi import enable_dpi_awareness

    enable_dpi_awareness()
    exe = _browser_exe(browser)
    folder = Path(root).resolve() / f"managed-{uuid.uuid4().hex}"
    profile = folder / _PROFILE
    profile.mkdir(parents=True, exist_ok=False)
    argv = [str(exe), f"--user-data-dir={profile}", "--remote-debugging-port=0",
            "--remote-debugging-address=127.0.0.1", f"--app={url}", "--no-first-run",
            "--no-default-browser-check", "--disable-sync", "--disable-extensions",
            "--disable-notifications", "--mute-audio"]
    if window_rect is not None:
        l, t, r, b = window_rect
        if not l < r or not t < b:
            raise ValueError("Invalid managed browser window rectangle.")
        argv.extend((f"--window-position={l},{t}", f"--window-size={r-l},{b-t}"))
    proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + max(1.0, min(60.0, timeout))
    last_error = "Managed Chromium did not become ready."
    try:
        while time.monotonic() < deadline and proc.poll() is None:
            try:
                port, browser_id = _read_devtools(profile)
                _check_version(port, browser_id)
                page = _single_page(port)
                windows = _browser_windows(proc.pid)
                if len(windows) != 1:
                    raise TargetUnavailable("Waiting for one managed browser window.")
                hwnd = windows[0]
                # The app may initially open on the primary monitor despite launch flags.
                if window_rect is not None:
                    import win32con
                    import win32gui

                    l, t, r, b = window_rect
                    win32gui.SetWindowPos(hwnd, 0, l, t, r-l, b-t, win32con.SWP_NOACTIVATE | win32con.SWP_NOZORDER)
                name, created = _process_identity(proc.pid)
                connection = _Connection(page["webSocketDebuggerUrl"])
                try:
                    window_id = connection.call("Browser.getWindowForTarget", {"targetId": page["id"]})["windowId"]
                finally:
                    connection.close()
                binding = BrowserBinding.from_dict(dict(profile=str(profile), hwnd=hwnd, pid=proc.pid,
                                                       process=name, created=created, port=port,
                                                       browser_id=browser_id, target_id=page["id"], window_id=window_id))
                # Confirm actual viewport geometry before registering this browser as CDP capable.
                _renderer_rect(hwnd)
                binding.descriptor.write_text(json.dumps(binding.to_dict(), indent=2), encoding="utf-8")
                try:
                    verified = BrowserCDP.connect(binding, hwnd, proc.pid)
                    verified.close()
                except Exception:
                    binding.descriptor.unlink(missing_ok=True)
                    raise
                return binding
            except (TargetUnavailable, TouchInterrupted) as exc:
                last_error = str(exc)
                time.sleep(.15)
            except (KeyError, OSError):
                time.sleep(.15)
        raise TargetUnavailable("Could not prepare a verified managed Chromium viewport. " + last_error)
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
        raise


def try_connect(root: Path, hwnd: int, pid: int) -> BrowserCDP | None:
    """Resolve only a registration created under the operator's managed browser root."""
    matches = []
    for path in Path(root).glob("managed-*/binding.json"):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict) or (raw.get("hwnd"), raw.get("pid")) != (hwnd, pid):
            continue
        binding = BrowserBinding.from_dict(raw)
        if binding.descriptor != path.resolve() or Path(binding.profile).parent.parent != Path(root).resolve():
            raise TargetUnavailable("Managed browser registration is not in its operator-approved folder.")
        matches.append(binding)
    if not matches:
        return None
    if len(matches) != 1:
        raise TargetUnavailable("Multiple registrations refer to the same managed browser window.")
    return BrowserCDP.connect(matches[0], hwnd, pid)


@dataclass(frozen=True)
class _Viewport:
    rect: Rect
    css_width: float
    css_height: float
    document: tuple[str, str] | None = None

    def point(self, x: int, y: int) -> tuple[float, float]:
        l, t, r, b = self.rect
        if not l <= x < r or not t <= y < b:
            raise TargetUnavailable("Point is outside the managed browser content viewport.")
        return (x-l) * self.css_width / (r-l), (y-t) * self.css_height / (b-t)


class BrowserCDP:
    """Input for the registered page only. All public coordinates are physical screen pixels."""

    def __init__(self, binding: BrowserBinding, connection: _Connection):
        self.binding = binding
        self._connection = connection
        self._lock = threading.RLock()

    @classmethod
    def connect(cls, binding: BrowserBinding, hwnd: int, pid: int) -> BrowserCDP:
        binding.verify_local(hwnd, pid)
        _check_version(binding.port, binding.browser_id)
        if _single_page(binding.port)["id"] != binding.target_id:
            raise TargetUnavailable("Managed Chromium page identity changed.")
        instance = cls(binding, _Connection(binding.page_ws))
        try:
            instance.viewport_rect()
        except BaseException:
            instance.close()
            raise
        return instance

    def close(self):
        with self._lock:
            self._connection.close()

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        return self._connection.call(method, params)

    def document_identity(self) -> tuple[str, str]:
        """The verified page loader, without its URL or document content."""
        with self._lock:
            return self._document()

    def _document(self) -> tuple[str, str]:
        frame = self._rpc("Page.getFrameTree").get("frameTree", {}).get("frame", {})
        frame_id, loader = frame.get("id"), frame.get("loaderId")
        if not isinstance(frame_id, str) or not frame_id or not isinstance(loader, str) or not loader or not _http_url(frame.get("url", "")):
            raise TargetUnavailable("Managed Chromium document identity is unavailable.")
        return frame_id, loader

    def _isolated_value(self, frame_id: str, expression: str):
        # Only static internal expressions below are used, never model text.
        world = self._rpc("Page.createIsolatedWorld", {"frameId": frame_id, "worldName": "bemtevi-internal"})
        context = world.get("executionContextId")
        if type(context) is not int:
            raise TargetUnavailable("Managed Chromium could not establish its read-only internal world.")
        result = self._rpc("Runtime.evaluate", {"expression": expression, "contextId": context, "returnByValue": True})
        return result.get("result", {}).get("value")

    def native_viewport_rect(self) -> Rect:
        """Cheap pre-dispatch routing check; actions still revalidate full CDP identity and scale."""
        b = self.binding
        if _browser_windows(b.pid) != [b.hwnd]:
            raise TargetUnavailable("Managed Chromium window changed.")
        return _renderer_rect(b.hwnd)

    def _viewport(self) -> _Viewport:
        b = self.binding
        b.verify_local(b.hwnd, b.pid)
        # Read the same TargetInfo fields and page cardinality in one snapshot.
        # The Chromium window ID is still verified independently of HWND.
        targets = self._rpc("Target.getTargets").get("targetInfos", [])
        if not isinstance(targets, list) or any(not isinstance(t, dict) for t in targets):
            raise TargetUnavailable("Managed Chromium page identity is unavailable.")
        pages = [t for t in targets if t.get("type") == "page"]
        if len(pages) != 1 or pages[0].get("targetId") != b.target_id:
            raise TargetUnavailable("Managed browser contains more than its approved page.")
        if not _http_url(pages[0].get("url", "")):
            raise TargetUnavailable("Managed Chromium page changed.")
        window = self._rpc("Browser.getWindowForTarget", {"targetId": b.target_id})
        if window.get("windowId") != b.window_id:
            raise TargetUnavailable("Managed browser page moved to another window.")
        rect = self.native_viewport_rect()
        document = self._document()
        metric = self._rpc("Page.getLayoutMetrics").get("cssVisualViewport", {})
        try:
            cw, ch = float(metric["clientWidth"]), float(metric["clientHeight"])
            if (not math.isfinite(cw) or not math.isfinite(ch) or cw <= 0 or ch <= 0
                    or abs(float(metric.get("scale", 1.0)) - 1.0) > .001
                    or abs(float(metric.get("offsetX", 0))) > .01 or abs(float(metric.get("offsetY", 0))) > .01):
                raise ValueError("unsupported visual viewport")
            width, height = rect[2]-rect[0], rect[3]-rect[1]
            # cssVisualViewport excludes scrollbars; the native content host
            # includes them. Browser DPR + inner dimensions independently
            # distinguish viewport scaling from scrollbar width (and zoom).
            dimensions = self._isolated_value(document[0], _GEOMETRY_CHECK)
            inner_w, inner_h, dpr = (float(dimensions[key]) for key in ("width", "height", "dpr"))
            if (not all(math.isfinite(n) for n in (inner_w, inner_h, dpr)) or not .25 <= dpr <= 10
                    or abs(width - inner_w*dpr) > max(2, dpr) or abs(height - inner_h*dpr) > max(2, dpr)
                    or not -2 <= inner_w-cw <= 80 or not -2 <= inner_h-ch <= 80):
                raise ValueError("inconsistent viewport scale")
        except (TypeError, KeyError, ValueError) as exc:
            raise TargetUnavailable("Could not map the Chromium CSS viewport to physical window pixels.") from exc
        if self._document() != document or self.native_viewport_rect() != rect:
            raise TargetUnavailable("Managed Chromium document or viewport changed while resolving geometry.")
        return _Viewport(rect, width/dpr, height/dpr, document)

    def viewport_rect(self) -> Rect:
        with self._lock:
            return self._viewport().rect

    def capture(self) -> Image.Image:
        return self.capture_with_rect()[0]

    def capture_with_rect(self) -> tuple[Image.Image, Rect]:
        """Fresh page pixels and the exact physical rectangle that they describe."""
        with self._lock:
            before = self._viewport()
            value = self._rpc("Page.captureScreenshot", {"format": "png", "fromSurface": True,
                                                         "captureBeyondViewport": False}).get("data")
            try:
                if not isinstance(value, str) or len(value) > 60_000_000:
                    raise ValueError("invalid screenshot")
                raw = base64.b64decode(value, validate=True)
                with Image.open(io.BytesIO(raw)) as image:
                    width, height = image.size
                    expected = (before.rect[2]-before.rect[0], before.rect[3]-before.rect[1])
                    if width*height > _MAX_IMAGE_PIXELS or image.size != expected:
                        raise ValueError("screenshot size differs from viewport")
                    pic = image.convert("RGB")
            except (ValueError, OSError) as exc:
                raise TargetUnavailable("Managed Chromium returned an unverified viewport image.") from exc
            if self._viewport() != before:
                pic.close()
                raise TargetUnavailable("Managed browser viewport changed during capture.")
            return pic, before.rect

    def _guard(self, viewport: _Viewport, abort_check=None):
        if abort_check is not None and abort_check():
            raise TouchInterrupted("Managed Chromium input interrupted.")
        # Cheap native check at every sampled event; full CDP identity is checked
        # before each action. No action can redirect to another HWND.
        if self.native_viewport_rect() != viewport.rect:
            raise TouchInterrupted("Managed Chromium viewport changed during input.")
        if viewport.document is not None and self._document() != viewport.document:
            raise TouchInterrupted("Managed Chromium document changed during input.")

    def _check_focus(self, *, editable=False):
        # The only internal JS expression reads focus type/role, never field
        # values. A fresh isolated world avoids page-defined JS replacements.
        # Unknown focus or a cross-origin frame is unsafe for keyboard input.
        frame, _ = self._document()
        value = self._isolated_value(frame, _FOCUS_CHECK)
        if not isinstance(value, dict) or value.get("safe") is not True or (editable and value.get("editable") is not True):
            raise TargetUnavailable("Managed Chromium keyboard input refused for protected or unverifiable focus.")

    def _mouse(self, event: str, point: tuple[float, float], *, button="none", buttons=0, click_count=0,
               delta_x=0.0, delta_y=0.0):
        params = dict(type=event, x=point[0], y=point[1], button=button, buttons=buttons, clickCount=click_count)
        if event == "mouseWheel":
            params.update(deltaX=delta_x, deltaY=delta_y)
        self._rpc("Input.dispatchMouseEvent", params)

    def _release_mouse(self, point: tuple[float, float], button: str, count: int):
        # Release only the input already held on this exact CDP page. Never
        # substitute host pointer input or reconnect/replay an uncertain press.
        if not self._connection.closed:
            self._mouse("mouseReleased", point, button=button, click_count=count)

    def move(self, x: int, y: int, abort_check=None):
        with self._lock:
            viewport = self._viewport()
            point = viewport.point(x, y)
            self._guard(viewport, abort_check)
            self._mouse("mouseMoved", point)
        return True, "Chromium page mouse move"

    def click(self, x: int, y: int, button="left", count=1, abort_check=None):
        if button not in _BUTTONS or type(count) is not int or not 1 <= count <= 4:
            raise ValueError("Invalid Chromium click button/count.")
        with self._lock:
            viewport = self._viewport()
            point = viewport.point(x, y)
            self._guard(viewport, abort_check)
            self._mouse("mouseMoved", point)
            for click in range(1, count+1):
                self._guard(viewport, abort_check)
                pressed = False
                try:
                    self._mouse("mousePressed", point, button=button, buttons=_BUTTONS[button], click_count=click)
                    pressed = True
                    self._guard(viewport, abort_check)
                finally:
                    if pressed:
                        self._release_mouse(point, button, click)
        return True, "Chromium page click"

    def stroke(self, points: list[Point], abort_check=None, delay: float = 0.0, *, on_sample=None):
        if not 2 <= len(points) <= 4096 or not 0 <= delay <= .1:
            raise ValueError("Invalid Chromium pointer path.")
        with self._lock:
            viewport = self._viewport()
            path = [viewport.point(*p) for p in points]  # Validate all points before pressing.
            self._guard(viewport, abort_check)
            self._mouse("mouseMoved", path[0])
            last = path[0]
            pressed = False
            try:
                self._mouse("mousePressed", last, button="left", buttons=1, click_count=1)
                pressed = True
                if on_sample is not None:
                    on_sample(points[0])
                for physical, point in zip(points[1:], path[1:], strict=True):
                    self._guard(viewport, abort_check)
                    self._mouse("mouseMoved", point, button="left", buttons=1)
                    last = point
                    if on_sample is not None:
                        on_sample(physical)
                    if delay:
                        time.sleep(delay)
            finally:
                if pressed:
                    self._release_mouse(last, "left", 1)
        return True, "Chromium page stroke"

    def scroll(self, x: int, y: int, dx: int, dy: int, abort_check=None):
        if not -30 <= dx <= 30 or not -30 <= dy <= 30:
            raise ValueError("Invalid Chromium wheel distance.")
        with self._lock:
            viewport = self._viewport()
            point = viewport.point(x, y)
            self._guard(viewport, abort_check)
            if dx or dy:
                self._mouse("mouseWheel", point, delta_x=dx*120, delta_y=dy*120)
        return True, "Chromium page scroll"

    def type_text(self, text: str, abort_check=None):
        if not isinstance(text, str) or len(text) > 2000 or "\x00" in text:
            raise ValueError("Invalid Chromium text.")
        with self._lock:
            viewport = self._viewport()
            self._guard(viewport, abort_check)
            if text:
                self._check_focus(editable=True)
                self._guard(viewport, abort_check)
                self._rpc("Input.insertText", {"text": text})
        return True, "Chromium page text"

    def press(self, keys: str, abort_check=None):
        sequence = _key_sequence(keys)
        with self._lock:
            viewport = self._viewport()
            held = []
            try:
                modifiers = 0
                for key, code, vk, bit, text in sequence:
                    self._guard(viewport, abort_check)
                    self._check_focus()
                    self._guard(viewport, abort_check)
                    modifiers |= bit
                    params = {"key": key, "code": code, "windowsVirtualKeyCode": vk, "modifiers": modifiers}
                    sent = dict(params, type="keyDown" if text and not modifiers & 7 else "rawKeyDown")
                    if text and not modifiers & 7:
                        sent["text"] = text
                    self._rpc("Input.dispatchKeyEvent", sent)
                    held.append((params, bit))
            finally:
                if not self._connection.closed:
                    for params, bit in reversed(held):
                        modifiers &= ~bit
                        self._rpc("Input.dispatchKeyEvent", dict(params, type="keyUp", modifiers=modifiers))
        return True, "Chromium page keys"


_MODIFIERS = {"ctrl": ("Control", "ControlLeft", 17, 2), "control": ("Control", "ControlLeft", 17, 2),
              "alt": ("Alt", "AltLeft", 18, 1), "shift": ("Shift", "ShiftLeft", 16, 8),
              "win": ("Meta", "MetaLeft", 91, 4), "windows": ("Meta", "MetaLeft", 91, 4),
              "cmd": ("Meta", "MetaLeft", 91, 4), "super": ("Meta", "MetaLeft", 91, 4)}
_SPECIAL = {"enter": ("Enter", "Enter", 13, "\r"), "return": ("Enter", "Enter", 13, "\r"),
            "tab": ("Tab", "Tab", 9, ""), "esc": ("Escape", "Escape", 27, ""),
            "escape": ("Escape", "Escape", 27, ""), "space": (" ", "Space", 32, " "),
            "backspace": ("Backspace", "Backspace", 8, ""), "back": ("Backspace", "Backspace", 8, ""),
            "delete": ("Delete", "Delete", 46, ""), "del": ("Delete", "Delete", 46, ""),
            "insert": ("Insert", "Insert", 45, ""), "ins": ("Insert", "Insert", 45, ""),
            "home": ("Home", "Home", 36, ""), "end": ("End", "End", 35, ""),
            "pageup": ("PageUp", "PageUp", 33, ""), "pgup": ("PageUp", "PageUp", 33, ""),
            "pagedown": ("PageDown", "PageDown", 34, ""), "pgdn": ("PageDown", "PageDown", 34, ""),
            "left": ("ArrowLeft", "ArrowLeft", 37, ""), "up": ("ArrowUp", "ArrowUp", 38, ""),
            "right": ("ArrowRight", "ArrowRight", 39, ""), "down": ("ArrowDown", "ArrowDown", 40, ""),
            "minus": ("-", "Minus", 189, "-"), "plus": ("=", "Equal", 187, "=")}
_SHIFT_DIGITS = ")!@#$%^&*("
_PUNCT = {"-": ("Minus", 189, "_"), "=": ("Equal", 187, "+"), "[": ("BracketLeft", 219, "{"),
          "]": ("BracketRight", 221, "}"), "\\": ("Backslash", 220, "|"), ";": ("Semicolon", 186, ":"),
          "'": ("Quote", 222, '"'), ",": ("Comma", 188, "<"), ".": ("Period", 190, ">"),
          "/": ("Slash", 191, "?"), "`": ("Backquote", 192, "~")}

_GEOMETRY_CHECK = "({width:window.innerWidth,height:window.innerHeight,dpr:window.devicePixelRatio})"

# No value, HTML, title, location, or arbitrary model-supplied script leaves
# this isolated world. Walk same-origin iframe/shadow focus only.
_FOCUS_CHECK = """(() => {
    let e = document.activeElement;
    for (let i = 0; i < 12 && e; i++) {
        if (e.shadowRoot && e.shadowRoot.activeElement) { e = e.shadowRoot.activeElement; continue; }
        if (e.tagName === 'IFRAME' || e.tagName === 'FRAME') {
            if (!e.contentDocument) return {safe:false, editable:false};
            e = e.contentDocument.activeElement;
            continue;
        }
        const tag = e.tagName;
        const type = tag === 'INPUT' ? String(e.type).toLowerCase() : '';
        const autocomplete = (e.getAttribute('autocomplete') || '').toLowerCase().split(/\\s+/);
        const role = (e.getAttribute('role') || '').toLowerCase();
        const css = e.ownerDocument.defaultView.getComputedStyle(e).webkitTextSecurity;
        const protectedInput = ['password','file','hidden'].includes(type) || role === 'password' ||
            autocomplete.some(a => ['current-password','new-password','one-time-code','cc-number','cc-csc'].includes(a)) ||
            (css && css !== 'none');
        return {safe:!protectedInput, editable:!protectedInput &&
            ((tag === 'INPUT' && ['text','search','email','url','tel','number'].includes(type)) ||
             tag === 'TEXTAREA' || e.isContentEditable)};
    }
    return {safe:false, editable:false};
})()"""


def _key_sequence(keys: str) -> list[tuple[str, str, int, int, str]]:
    tokens = [t.strip().lower() for t in str(keys).replace(" ", "+").split("+") if t.strip()]
    if not tokens or len(tokens) > 5:
        raise ValueError("Invalid Chromium key combination.")
    result = []
    mask = 0
    for token in tokens[:-1]:
        if token not in _MODIFIERS:
            raise ValueError("Chromium key combinations require modifier keys before the final key.")
        key, code, vk, bit = _MODIFIERS[token]
        if mask & bit:
            raise ValueError("Duplicate Chromium modifier.")
        mask |= bit
        result.append((key, code, vk, bit, ""))
    last = tokens[-1]
    if last in _MODIFIERS:
        key, code, vk, bit = _MODIFIERS[last]
        if mask & bit:
            raise ValueError("Duplicate Chromium modifier.")
        result.append((key, code, vk, bit, ""))
        return result
    # Browser/system chrome shortcuts are outside the CDP content transport.
    if (mask & 4 or last.startswith("f") and last in {"f1", "f5", "f6", "f10", "f11", "f12"}
            or mask & 1 and last in {"tab", "f4", "space"}
            or mask & 2 and last in {"l", "t", "w", "n", "tab", "r", "o", "p", "s", "j", "h", "d", "u", "k", "e"}):
        raise TargetUnavailable("Browser/system shortcut is outside the managed Chromium page.")
    shift = bool(mask & 8)
    if last in _SPECIAL:
        key, code, vk, text = _SPECIAL[last]
        if shift and last in {"minus", "plus"}:
            key = text = _PUNCT[key][2]
    elif len(last) == 1 and "a" <= last <= "z":
        key = text = last.upper() if shift else last
        code, vk = "Key" + last.upper(), ord(last.upper())
    elif len(last) == 1 and "0" <= last <= "9":
        key = text = _SHIFT_DIGITS[int(last)] if shift else last
        code, vk = "Digit" + last, ord(last)
    elif last in _PUNCT:
        code, vk, shifted = _PUNCT[last]
        key = text = shifted if shift else last
    elif re.fullmatch(r"f(?:[1-9]|1[0-2])", last):
        key = code = last.upper()
        vk, text = 111+int(last[1:]), ""
    else:
        raise ValueError("This key is not supported by the Chromium page transport.")
    result.append((key, code, vk, 0, text))
    return result
