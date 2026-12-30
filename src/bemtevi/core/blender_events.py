"""Operator-managed Blender events and opt-in declarative scene creation."""
from __future__ import annotations

import io
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PIL import Image

from ..resources.blender.protocol import MAX_EVENTS, PROTOCOL, read, write
from ..resources.blender.scene_capture import CAPTURE_SECONDS, capture_path, read_capture
from ..resources.blender.scene_protocol import validate_primitives
from .affinity import TargetUnavailable
from .touch import TouchInterrupted

Point = tuple[int, int]
Rect = tuple[int, int, int, int]
_CLASS = "GHOST_WindowClass"
_REGISTER = "binding.json"
_RESOURCES = Path(__file__).resolve().parents[1] / "resources" / "blender"


def find_blender(blender: Path | None = None) -> Path:
    """Resolve a locally chosen executable, or discover a conventional installation."""
    if blender is not None:
        path = Path(blender).resolve()
        if path.is_file() and path.name.casefold() == "blender.exe":
            return path
        raise TargetUnavailable("Select a local Blender executable.")
    candidate = shutil.which("blender.exe")
    if candidate:
        return find_blender(Path(candidate))
    versions = []
    for root in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(root)
        if base:
            versions.extend((Path(base) / "Blender Foundation").glob("Blender*/blender.exe"))
            if root == "LOCALAPPDATA":
                versions.extend((Path(base) / "Programs" / "Blender Foundation").glob("Blender*/blender.exe"))
    for path in sorted(versions, reverse=True):
        if path.is_file():
            return path.resolve()
    raise TargetUnavailable("Blender was not found. Select its local executable in setup.")


def _identity(pid: int) -> tuple[str, float]:
    if os.name != "nt" or type(pid) is not int or pid <= 0:
        raise TargetUnavailable("Blender requires an identified Windows process.")
    import ctypes
    from ctypes import wintypes

    import win32api
    import win32process

    try:
        handle = win32api.OpenProcess(0x1000, False, pid)
        try:
            query = ctypes.WinDLL("kernel32", use_last_error=True).QueryFullProcessImageNameW
            query.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
            query.restype = wintypes.BOOL
            path = ctypes.create_unicode_buffer(32768)
            length = wintypes.DWORD(len(path))
            if not query(int(handle), 0, path, ctypes.byref(length)):
                raise OSError("QueryFullProcessImageNameW failed")
            executable = Path(path.value).resolve()
            created = win32process.GetProcessTimes(handle)["CreationTime"].timestamp()
        finally:
            handle.Close()
    except Exception as exc:
        raise TargetUnavailable("Managed Blender process is unavailable.") from exc
    if executable.name.casefold() != "blender.exe":
        raise TargetUnavailable("Managed application is not Blender.")
    return str(executable), created


def _windows(pid: int) -> list[int]:
    import win32gui
    import win32process

    found = []

    def visit(hwnd, _):
        if (win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd)
                and win32gui.GetClassName(hwnd) == _CLASS
                and win32process.GetWindowThreadProcessId(hwnd)[1] == pid):
            found.append(hwnd)

    win32gui.EnumWindows(visit, None)
    return found


def _client_rect(hwnd: int, pid: int) -> Rect:
    import win32gui
    import win32process

    if (not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd)
            or not win32gui.IsWindowEnabled(hwnd) or win32gui.GetClassName(hwnd) != _CLASS
            or win32process.GetWindowThreadProcessId(hwnd)[1] != pid):
        raise TargetUnavailable("Managed Blender window changed.")
    _, _, width, height = win32gui.GetClientRect(hwnd)
    left, top = win32gui.ClientToScreen(hwnd, (0, 0))
    if not (0 < width <= 16384 and 0 < height <= 16384 and width * height <= 25_000_000):
        raise TargetUnavailable("Managed Blender viewport has invalid dimensions.")
    return left, top, left + width, top + height


@dataclass(frozen=True)
class BlenderBinding:
    profile: str
    hwnd: int
    pid: int
    executable: str
    created: float
    project: str
    session: str
    window: int
    token: str = field(repr=False)
    allow_scene: bool = False

    @property
    def descriptor(self) -> Path:
        return Path(self.profile).parent / _REGISTER

    @property
    def directory(self) -> Path:
        return self.descriptor.parent / "events"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict) -> BlenderBinding:
        try:
            binding = cls(**value)
            profile = Path(binding.profile)
            valid = (
                profile.is_absolute() and profile.name == "profile"
                and profile.parent.name == "managed-" + binding.session
                and type(binding.hwnd) is int and binding.hwnd > 0
                and type(binding.pid) is int and binding.pid > 0
                and Path(binding.executable).is_absolute()
                and Path(binding.executable).name.casefold() == "blender.exe"
                and type(binding.created) in (int, float) and math.isfinite(binding.created) and binding.created > 0
                and (binding.project == "" or Path(binding.project).is_absolute()
                     and Path(binding.project).suffix.casefold() == ".blend")
                and re.fullmatch(r"[0-9a-f]{32}", binding.session)
                and re.fullmatch(r"[0-9a-f]{64}", binding.token)
                and type(binding.window) is int and binding.window > 0
                and type(binding.allow_scene) is bool
                and (not binding.allow_scene or Path(binding.project) == profile.parent / "Untitled.blend")
            )
        except (TypeError, ValueError, AttributeError) as exc:
            raise TargetUnavailable("Invalid managed Blender registration.") from exc
        if not valid:
            raise TargetUnavailable("Invalid managed Blender registration.")
        return binding

    def verify_local(self, hwnd: int, pid: int):
        if (hwnd, pid) != (self.hwnd, self.pid) or _identity(pid) != (self.executable, self.created):
            raise TargetUnavailable("Managed Blender process changed.")
        if _windows(pid) != [hwnd]:
            raise TargetUnavailable("Managed Blender must have exactly one visible window.")
        try:
            profile = Path(self.profile)
            if (profile.resolve(strict=True) != profile or self.directory.resolve(strict=True) != self.directory
                    or self.descriptor.resolve(strict=True) != self.descriptor):
                raise ValueError("registration moved")
            if self.allow_scene:
                project = Path(self.project)
                if (project != profile.parent / "Untitled.blend" or project.resolve(strict=True) != project
                        or not project.is_file() or project.is_symlink()):
                    raise ValueError("scene project moved")
            stored = BlenderBinding.from_dict(json.loads(self.descriptor.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            raise TargetUnavailable("Managed Blender registration unavailable.") from exc
        if stored != self:
            raise TargetUnavailable("Managed Blender registration changed.")


def _ready(folder: Path, token: str, session: str, pid: int, project: str):
    # The host's Python 3.12 monotonic clock uses GetTickCount64 on Windows;
    # Blender's Python 3.13 uses QPC. Use the cross-process QPC-backed
    # perf_counter_ns wire clock in both runtimes.
    try:
        data = read(folder / "ready.json", token)
        stamp = data.get("at")
        valid = (
            data.get("protocol") == PROTOCOL and data.get("session") == session
            and type(data.get("pid")) is int and data["pid"] == pid and data.get("project") == project.casefold()
            and type(data.get("window")) is int and data["window"] > 0
            and all(type(data.get(key)) is int and 0 < data[key] <= 16384 for key in ("width", "height"))
            and type(stamp) is int and 0 <= time.perf_counter_ns() - stamp <= 3_000_000_000
        )
    except (OSError, ValueError, TypeError) as exc:
        raise TargetUnavailable("Managed Blender event bridge unavailable.") from exc
    if not valid or type(data.get("scene_allowed", False)) is not bool:
        raise TargetUnavailable("Blender event bridge scope is stale or invalid.")
    return data


def launch_managed_blender(root: Path, *, blender: Path | None = None, project: Path | None = None,
                           window_rect: Rect | None = None, timeout: float = 45.0,
                           allow_scene: bool = False) -> BlenderBinding:
    """Explicit local operation only; the model cannot launch or authorize this bridge."""
    if type(allow_scene) is not bool or allow_scene and project is not None:
        raise ValueError("Scene creation requires an explicitly authorized new managed project.")
    if os.name != "nt":
        raise TargetUnavailable("Managed Blender input requires Windows.")
    import win32con
    import win32gui

    from .winapi import enable_dpi_awareness

    enable_dpi_awareness()
    exe = find_blender(blender)
    project_path = ""
    if project is not None:
        path = Path(project).resolve(strict=True)
        if not path.is_file() or path.suffix.casefold() != ".blend":
            raise TargetUnavailable("Select a local Blender project (.blend).")
        project_path = str(path)
    if window_rect is not None:
        l, t, r, b = window_rect
        if not l < r or not t < b:
            raise ValueError("Invalid managed Blender window rectangle.")
    session, token = uuid.uuid4().hex, secrets.token_hex(32)
    folder = Path(root).resolve() / f"managed-{session}"
    profile, events = folder / "profile", folder / "events"
    profile.mkdir(parents=True, exist_ok=False)
    events.mkdir()
    for directory in ("config", "scripts", "data", "temp"):
        (profile / directory).mkdir()
    env = {key: val for key, val in os.environ.items() if not key.upper().startswith(
        ("BLENDER_SYSTEM_", "BLENDER_USER_", "BTV_BLENDER_")) and key.upper() not in {"PYTHONPATH", "PYTHONHOME"}}
    env.update(BLENDER_USER_CONFIG=str(profile / "config"), BLENDER_USER_SCRIPTS=str(profile / "scripts"),
               BLENDER_USER_DATAFILES=str(profile / "data"), TMP=str(profile / "temp"), TEMP=str(profile / "temp"))
    # Keep the startup preference operation outside the event bridge, and
    # never load the user's addons/preferences or model-created scripts.
    prep = dict(env)
    if project is None:
        project_path = str(folder / "Untitled.blend")
        prep["BTV_BLENDER_NEW_PROJECT"] = project_path
        if allow_scene:
            prep["BTV_BLENDER_EMPTY_SCENE"] = "1"
    try:
        subprocess.run([str(exe), "--background", "--factory-startup", "--disable-autoexec",
                        "--python-exit-code", "1", "--python", str(_RESOURCES / "prepare_profile.py")],
                       env=prep, cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise TargetUnavailable("Could not initialize the disposable Blender profile.") from exc
    if not Path(project_path).is_file():
        raise TargetUnavailable("Managed Blender project unavailable after setup.")
    env.update(BTV_BLENDER_EVENT_DIR=str(events), BTV_BLENDER_EVENT_TOKEN=token,
               BTV_BLENDER_SESSION=session, BTV_BLENDER_PROJECT=project_path.casefold())
    if allow_scene:
        env["BTV_BLENDER_ALLOW_SCENE"] = "1"
    argv = [str(exe), "--disable-autoexec", "--enable-event-simulate", "-noaudio"]
    if project_path:
        argv.append(project_path)
    argv.extend(("--python-exit-code", "1", "--python", str(_RESOURCES / "event_bridge.py")))
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = win32con.SW_SHOWNOACTIVATE
    foreground = win32gui.GetForegroundWindow()
    proc = subprocess.Popen(argv, env=env, cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + max(1.0, min(120.0, timeout))
    positioned = False
    last_error = "Managed Blender did not become ready."
    try:
        while time.monotonic() < deadline and proc.poll() is None:
            try:
                windows = _windows(proc.pid)
                if len(windows) != 1:
                    raise TargetUnavailable("Waiting for one managed Blender window.")
                hwnd = windows[0]
                if not positioned:
                    if window_rect is not None:
                        l, t, r, b = window_rect
                        win32gui.SetWindowPos(hwnd, 0, l, t, r-l, b-t,
                                              win32con.SWP_NOACTIVATE | win32con.SWP_NOZORDER)
                    positioned = True
                if foreground and win32gui.IsWindow(foreground) and win32gui.GetForegroundWindow() == hwnd:
                    with suppress(Exception):
                        win32gui.SetForegroundWindow(foreground)
                info = _ready(events, token, session, proc.pid, project_path)
                if info.get("scene_allowed", False) is not allow_scene:
                    raise TargetUnavailable("Blender scene authorization was not verified.")
                executable, created = _identity(proc.pid)
                if Path(executable) != exe:
                    raise TargetUnavailable("Blender executable identity changed.")
                binding = BlenderBinding.from_dict(dict(profile=str(profile), hwnd=hwnd, pid=proc.pid,
                    executable=executable, created=created, project=project_path, session=session,
                    window=info["window"], token=token, allow_scene=allow_scene))
                binding.descriptor.write_text(json.dumps(binding.to_dict(), indent=2), encoding="utf-8")
                try:
                    connection = BlenderEvents.connect(binding, hwnd, proc.pid)
                    connection.close()
                except BaseException:
                    binding.descriptor.unlink(missing_ok=True)
                    raise
                return binding
            except TargetUnavailable as exc:
                last_error = str(exc)
                time.sleep(.12)
        raise TargetUnavailable("Could not prepare managed Blender input. " + last_error)
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
        raise


def try_connect(root: Path, hwnd: int, pid: int) -> BlenderEvents | None:
    """Only an explicit operator registration can select the cooperative route."""
    matches = []
    root = Path(root).resolve()
    for path in root.glob("managed-*/binding.json"):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict) or (raw.get("hwnd"), raw.get("pid")) != (hwnd, pid):
            continue
        binding = BlenderBinding.from_dict(raw)
        if binding.descriptor != path.resolve() or binding.descriptor.parent.parent != root:
            raise TargetUnavailable("Managed Blender registration moved outside its approved root.")
        matches.append(binding)
    if not matches:
        return None
    if len(matches) != 1:
        raise TargetUnavailable("Multiple registrations refer to the same managed Blender window.")
    return BlenderEvents.connect(matches[0], hwnd, pid)


@dataclass(frozen=True)
class _Viewport:
    rect: Rect
    width: int
    height: int

    def point(self, x: int, y: int) -> Point:
        l, t, r, b = self.rect
        if type(x) is not int or type(y) is not int or not l <= x < r or not t <= y < b:
            raise TargetUnavailable("Point is outside the managed Blender viewport.")
        return (min(self.width - 1, int((x-l)*self.width/(r-l))),
                min(self.height - 1, int((b-1-y)*self.height/(b-t))))


@contextmanager
def _request_lock(session: str, guard):
    import win32event

    mutex = win32event.CreateMutex(None, False, r"Local\BemteviBlender-" + session)
    acquired = False
    try:
        deadline = time.monotonic() + 3
        while not acquired:
            guard()
            state = win32event.WaitForSingleObject(mutex, 25)
            if state in (win32event.WAIT_OBJECT_0, 0x80):  # WAIT_ABANDONED: request marker is still checked.
                acquired = True
            elif time.monotonic() >= deadline:
                raise TargetUnavailable("Another managed Blender input request is still active.")
        yield
    finally:
        if acquired:
            win32event.ReleaseMutex(mutex)
        mutex.Close()


_KEYS = {
    "enter": "RET", "return": "RET", "esc": "ESC", "escape": "ESC", "tab": "TAB", "space": "SPACE",
    "backspace": "BACK_SPACE", "delete": "DEL", "del": "DEL", "up": "UP_ARROW", "down": "DOWN_ARROW",
    "left": "LEFT_ARROW", "right": "RIGHT_ARROW", "home": "HOME", "end": "END", "pageup": "PAGE_UP",
    "pagedown": "PAGE_DOWN", "insert": "INSERT", ".": "PERIOD", ",": "COMMA", "-": "MINUS",
    "=": "EQUAL", "/": "SLASH", "\\": "BACK_SLASH", ";": "SEMI_COLON", "'": "QUOTE",
    "[": "LEFT_BRACKET", "]": "RIGHT_BRACKET", "`": "ACCENT_GRAVE", "period": "PERIOD", "dot": "PERIOD",
    "decimal": "PERIOD", "plus": "EQUAL", "minus": "MINUS", "numpadperiod": "NUMPAD_PERIOD",
    "numpaddecimal": "NUMPAD_PERIOD", "numdecimal": "NUMPAD_PERIOD", "numpadplus": "NUMPAD_PLUS",
    "numpadminus": "NUMPAD_MINUS", "numpadenter": "NUMPAD_ENTER", "numpadslash": "NUMPAD_SLASH",
    "numpadasterisk": "NUMPAD_ASTERIX",
    **dict(zip("0123456789", ("ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE"), strict=True)),
}
_BUTTONS = {"left": "LEFTMOUSE", "right": "RIGHTMOUSE", "middle": "MIDDLEMOUSE"}


def _key_kind(key: str) -> str:
    key = key.casefold().replace("_", "")
    if key in _KEYS:
        return _KEYS[key]
    if len(key) == 1 and key.isascii() and key.isalpha():
        return key.upper()
    match = re.fullmatch(r"(?:numpad|num)([0-9])", key)
    if match:
        return "NUMPAD_" + match[1]
    if re.fullmatch(r"f(?:[1-9]|1[0-9]|2[0-4])", key):
        return key.upper()
    raise ValueError("Unsupported Blender key.")


def _event(kind, value, point, **modifiers):
    if value != "PRESS":
        # Blender accepts Unicode only on key press. Releases still carry the
        # modifier state, but must never repeat the character payload.
        modifiers.pop("unicode", None)
    return dict(type=kind, value=value, x=point[0], y=point[1], **modifiers)


class BlenderEvents:
    """Approved Blender-specific UI events under the ordinary workspace guards."""

    def __init__(self, binding: BlenderBinding):
        self.binding = binding
        self._lock = threading.RLock()
        self._last: Point | None = None
        self._closed = False
        self._scene_ready = False

    @property
    def scene_enabled(self) -> bool:
        return self.binding.allow_scene and self._scene_ready and not self._closed

    @classmethod
    def connect(cls, binding: BlenderBinding, hwnd: int, pid: int) -> BlenderEvents:
        binding.verify_local(hwnd, pid)
        client = cls(binding)
        client._viewport()
        return client

    def close(self):
        with self._lock:
            self._closed = True

    @property
    def closed(self) -> bool:
        return self._closed

    def reconnect(self) -> BlenderEvents:
        """Open a fresh connection after an authorized new window observation."""
        with self._lock:
            if not self._closed:
                return self
            request = self.binding.directory / "request.json"
            if request.exists() or request.is_symlink():
                raise TargetUnavailable("A previous Blender request remains unacknowledged. Inspect the window.")
            return BlenderEvents.connect(self.binding, self.binding.hwnd, self.binding.pid)

    def native_viewport_rect(self) -> Rect:
        return _client_rect(self.binding.hwnd, self.binding.pid)

    def _viewport(self) -> _Viewport:
        if self._closed:
            raise TargetUnavailable("Managed Blender input is closed. Observe before reconnecting.")
        self.binding.verify_local(self.binding.hwnd, self.binding.pid)
        info = _ready(self.binding.directory, self.binding.token, self.binding.session,
                      self.binding.pid, self.binding.project)
        if info["window"] != self.binding.window:
            raise TargetUnavailable("Managed Blender internal window changed.")
        self._scene_ready = info.get("scene_allowed", False)
        rect = self.native_viewport_rect()
        # Blender reports its client dimensions; allow DPI scale but no aspect
        # distortion or wrong native target during launch/resize.
        sx, sy = info["width"] / (rect[2]-rect[0]), info["height"] / (rect[3]-rect[1])
        if not .25 <= sx <= 4 or not .25 <= sy <= 4 or abs(sx/sy - 1) > .025:
            raise TargetUnavailable("Blender viewport geometry is not yet verified.")
        return _Viewport(rect, info["width"], info["height"])

    def viewport_rect(self) -> Rect:
        return self._viewport().rect

    def _anchor(self, viewport: _Viewport) -> Point:
        if self._last is not None:
            return viewport.point(*self._last)
        return viewport.width // 2, viewport.height // 2

    def _send(self, viewport, events, abort_check=None, delay=0.0, samples=None, on_sample=None,
              *, scene=False, capture=False):
        if not events and not capture:
            return True, "No Blender UI input requested"
        if len(events) > MAX_EVENTS or not 0 <= delay <= .1:
            raise ValueError("Blender input event budget exceeded.")
        binding = self.binding
        folder = binding.directory
        request = folder / "request.json"
        ident = uuid.uuid4().hex
        frame_path = capture_path(folder, ident) if capture else None
        expected_count = 1 if capture else len(events)

        def guard():
            if abort_check is not None and abort_check():
                raise TouchInterrupted("Managed Blender input interrupted.")
            if self.native_viewport_rect() != viewport.rect:
                raise TouchInterrupted("Managed Blender viewport changed.")

        guard()
        with _request_lock(binding.session, guard):
            guard()
            if request.exists() or request.is_symlink():
                raise TargetUnavailable("A previous Blender request remains unacknowledged. Inspect the window.")
            if scene or capture:
                # Revalidate both the local registration and authenticated bridge
                # after obtaining the same mutex used by ordinary UI events.
                if self._viewport() != viewport or not self.scene_enabled:
                    raise TargetUnavailable("Managed Blender scene authorization is unavailable.")
                guard()
            duration = min(115, max(4, len(events) * max(.04, delay + .02) + 4))
            if capture:
                duration = CAPTURE_SECONDS
                if frame_path.exists() or frame_path.is_symlink():
                    raise TargetUnavailable("Unexpected Blender capture path.")
            elif scene:
                duration = 30
            expiry = time.perf_counter_ns() + int(duration * 1e9)
            body = {
                "protocol": PROTOCOL, "session": binding.session, "pid": binding.pid,
                "window": binding.window, "project": binding.project.casefold(), "id": ident,
                "width": viewport.width, "height": viewport.height,
                "expires": expiry,
            }
            if capture:
                body["capture"] = True
            elif scene:
                body["primitives"] = events
            else:
                body.update(events=events, delay=delay)
            try:
                write(request, body, binding.token)
            except (OSError, ValueError) as exc:
                action = "capture" if capture else "scene" if scene else "UI"
                raise TargetUnavailable(f"Could not queue the Blender {action} request.") from exc
            notified = 0
            try:
                while time.perf_counter_ns() < expiry:
                    guard()
                    if on_sample is not None and samples:
                        try:
                            progress = read(folder / "progress.json", binding.token)
                        except (OSError, ValueError):
                            progress = {}
                        if (progress.get("session") == binding.session and progress.get("id") == ident
                                and type(progress.get("completed")) is int and notified < progress["completed"] <= len(events)):
                            upto = progress["completed"]
                            for index in range(notified, upto):
                                if index in samples:
                                    on_sample(samples[index])
                            notified = upto
                    try:
                        result = read(folder / "response.json", binding.token)
                    except (OSError, ValueError):
                        result = {}
                    if result.get("id") != ident:
                        time.sleep(.015)
                        continue
                    if (result.get("protocol") != PROTOCOL or result.get("session") != binding.session
                            or type(result.get("ok")) is not bool or type(result.get("completed")) is not int
                            or (scene and result.get("kind") != "scene")
                            or (capture and result.get("kind") != "capture")):
                        action = "capture" if capture else "scene" if scene else "input"
                        raise TouchInterrupted(f"Managed Blender {action} receipt is unverified.")
                    # The bridge publishes its response before retiring the
                    # request. Do not overwrite a pending request even after an ack.
                    if request.exists():
                        time.sleep(.008)
                        continue
                    guard()
                    completed = result["completed"]
                    if not result["ok"] or completed != expected_count:
                        action = "capture" if capture else "scene" if scene else "UI action"
                        raise TouchInterrupted(f"Blender {action} incomplete. Inspect before continuing. "
                                               + str(result.get("detail", ""))[:180])
                    if on_sample is not None and samples:
                        for index in range(notified, len(events)):
                            if index in samples:
                                on_sample(samples[index])
                    if capture:
                        image = self._capture_image(viewport, frame_path, result.get("image"))
                        guard()
                        if self._viewport() != viewport or not self.scene_enabled:
                            raise TouchInterrupted("Blender capture scope changed.")
                        return image
                    if scene:
                        return {"status": "completed", "created": completed, "request_id": ident}
                    return True, "Managed Blender UI events acknowledged"
                action = "capture" if capture else "scene" if scene else "UI delivery"
                raise TouchInterrupted(f"Blender {action} timed out. Inspect before continuing.")
            except BaseException:
                # No replay/reconnect. Even a vanished host cannot leave the
                # bridge sending indefinitely: requests have a hard expiration.
                with suppress(OSError, ValueError):
                    write(folder / "cancel.json", {"session": binding.session, "id": ident}, binding.token)
                self._closed = True
                raise
            finally:
                if frame_path is not None:
                    with suppress(OSError):
                        frame_path.unlink(missing_ok=True)

    @staticmethod
    def _capture_image(viewport: _Viewport, frame_path: Path, expected: dict) -> Image.Image:
        try:
            payload, description = read_capture(frame_path)
            if not isinstance(expected, dict) or description != expected:
                raise ValueError("Blender capture receipt mismatch.")
            left, top, right, bottom = viewport.rect
            native_size = (right - left, bottom - top)
            dimensions = (description["width"], description["height"])
            if dimensions not in ((viewport.width, viewport.height), native_size):
                raise ValueError("Blender capture size mismatch.")
            with Image.open(io.BytesIO(payload), formats=["PNG"]) as source:
                if source.size != dimensions or getattr(source, "n_frames", 1) != 1:
                    raise ValueError("Invalid Blender capture image.")
                source.load()
                image = source.convert("RGB")
            if not any(high > 5 for _low, high in image.getextrema()):
                raise ValueError("Blender capture has no rendered content.")
            if image.size != native_size:
                image = image.resize(native_size, Image.Resampling.BILINEAR)
            return image
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise TargetUnavailable("Managed Blender capture is invalid or unavailable.") from exc

    def capture_scene(self, abort_check=None) -> Image.Image:
        """Capture only the locally authorized disposable scene's visible client."""
        with self._lock:
            viewport = self._viewport()
            if not self.scene_enabled:
                raise TargetUnavailable("Managed Blender scene authorization is unavailable.")
            return self._send(viewport, [], abort_check, capture=True)

    def add_scene(self, primitives: list[dict], abort_check=None) -> dict:
        """Add bounded primitives to an authorized new managed scene."""
        normalized = validate_primitives(primitives)
        with self._lock:
            viewport = self._viewport()
            if not self.scene_enabled:
                raise TargetUnavailable("Managed Blender scene authorization is unavailable.")
            return self._send(viewport, normalized, abort_check, scene=True)

    def move(self, x: int, y: int, abort_check=None):
        with self._lock:
            viewport = self._viewport()
            result = self._send(viewport, [_event("MOUSEMOVE", "NOTHING", viewport.point(x, y))], abort_check)
            self._last = (x, y)
            return result

    def click(self, x: int, y: int, button="left", count=1, abort_check=None):
        if button not in _BUTTONS or type(count) is not int or not 1 <= count <= 4:
            raise ValueError("Invalid Blender click button/count.")
        with self._lock:
            viewport = self._viewport()
            point = viewport.point(x, y)
            kind = _BUTTONS[button]
            events = [_event("MOUSEMOVE", "NOTHING", point)]
            for i in range(count):
                events.extend((_event(kind, "DOUBLE_CLICK" if i % 2 else "PRESS", point),
                               _event(kind, "RELEASE", point)))
            result = self._send(viewport, events, abort_check)
            self._last = (x, y)
            return result

    def stroke(self, points: list[Point], abort_check=None, delay: float = 0.0, *, on_sample=None):
        if not 2 <= len(points) <= 4096:
            raise ValueError("Invalid Blender pointer path.")
        with self._lock:
            viewport = self._viewport()
            path = [viewport.point(*point) for point in points]
            events = [_event("MOUSEMOVE", "NOTHING", path[0]), _event("LEFTMOUSE", "PRESS", path[0])]
            events += [_event("MOUSEMOVE", "NOTHING", point) for point in path[1:]]
            events.append(_event("LEFTMOUSE", "RELEASE", path[-1]))
            samples = {1: points[0], **{i+2: point for i, point in enumerate(points[1:])}}
            result = self._send(viewport, events, abort_check, delay, samples, on_sample)
            self._last = tuple(points[-1])
            return result

    def scroll(self, x: int, y: int, dx: int, dy: int, abort_check=None):
        if type(dx) is not int or type(dy) is not int or dx or not -30 <= dy <= 30:
            return False, "Managed Blender only supports vertical wheel events."
        with self._lock:
            viewport = self._viewport()
            point = viewport.point(x, y)
            events = [_event("MOUSEMOVE", "NOTHING", point)]
            events += [_event("WHEELUPMOUSE" if dy < 0 else "WHEELDOWNMOUSE", "PRESS", point) for _ in range(abs(dy))]
            result = self._send(viewport, events, abort_check)
            self._last = (x, y)
            return result

    def type_text(self, text: str, abort_check=None):
        if not isinstance(text, str) or len(text) > 512 or any(not ch.isprintable() for ch in text):
            raise ValueError("Invalid Blender text input.")
        with self._lock:
            viewport = self._viewport()
            point = self._anchor(viewport)
            events = []
            for char in text:
                try:
                    kind = _key_kind("space" if char == " " else char)
                except ValueError:
                    kind = "TEXTINPUT"
                modifiers = {"unicode": char, "shift": char.isupper()}
                events.append(_event(kind, "PRESS", point, **modifiers))
                if kind != "TEXTINPUT":
                    events.append(_event(kind, "RELEASE", point, **modifiers))
            return self._send(viewport, events, abort_check)

    def press(self, keys: str, abort_check=None):
        if not isinstance(keys, str) or len(keys) > 64:
            raise ValueError("Invalid Blender key chord.")
        if 1 < len(keys) <= 32 and re.fullmatch(r"-?(?:\d+(?:\.\d*)?|\.\d+)", keys):
            # A modal numeric value is a sequence of ordinary key events,
            # not a chord. Keep the sequence in one authorized request.
            return self.type_text(keys, abort_check=abort_check)
        tokens = [part.strip().casefold() for part in keys.split("+")]
        tokens = [{"control": "ctrl"}.get(key, key) for key in tokens]
        plain = [key for key in tokens if key not in {"ctrl", "shift", "alt"}]
        if len(plain) != 1 or any(key in {"win", "meta", "super", "oskey", "cmd"} for key in tokens):
            raise ValueError("Use one Blender key and optional Ctrl, Alt or Shift modifiers.")
        kind = _key_kind(plain[0])
        fields = {modifier: modifier in tokens for modifier in ("ctrl", "shift", "alt")}
        if kind in {"F4", "F11"} and fields["shift"]:
            raise ValueError("Opening a code editor requires the operator.")
        if len(plain[0]) == 1 and not (fields["ctrl"] or fields["alt"]):
            fields["unicode"] = plain[0].upper() if fields["shift"] else plain[0]
        with self._lock:
            viewport = self._viewport()
            point = self._anchor(viewport)
            events = [_event(kind, "PRESS", point, **fields), _event(kind, "RELEASE", point, **fields)]
            return self._send(viewport, events, abort_check)
