"""No real HWND, monitor or credential data."""
import sys
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi.core import desktop, privacy, screen, workspace
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.types import WindowInfo

MON = {"left": -150, "top": -30, "width": 150, "height": 100}
VAULT = WindowInfo(1, "sintético confidencial", "Bitwarden.exe", "A", (-150, -30, -75, 70))
APP = WindowInfo(2, "Demo", "demo.exe", "A", (-150, -30, 0, 70))


@pytest.mark.parametrize("process", [
    "?", "", "1Password.exe", "1Password-BrowserSupport.exe", "Proton Pass.exe",
    r"C:\app\BITWARDEN.exe", "KeePassXC.exe", "KeePass.exe", "Dashlane.exe", "LastPass.exe",
])
def test_direct_window_capture_denied_before_win32(monkeypatch, process):
    monkeypatch.setattr(privacy.winapi, "window_pid", lambda hwnd: 33)
    monkeypatch.setattr(privacy, "current_process", lambda pid: process)
    with pytest.raises(TargetUnavailable):
        workspace.window_pixels(1, VAULT.rect)


def test_hidden_foreground_and_lists(monkeypatch):
    monkeypatch.setattr(desktop, "IS_WINDOWS", True)
    monkeypatch.setattr(desktop, "enable_dpi_awareness", lambda: None)
    monkeypatch.setattr(desktop, "list_monitors", lambda: [MON])
    monkeypatch.setattr(desktop, "window_pid", lambda hwnd: 33)
    monkeypatch.setattr(desktop, "process_elevated", lambda pid: False)
    monkeypatch.setattr(desktop.windows, "own_ui_pids", set)
    monkeypatch.setattr(desktop.windows, "list_windows", lambda *a, **kw: [APP, VAULT])
    monkeypatch.setattr(desktop.windows, "foreground_window", lambda: VAULT)
    monkeypatch.setattr(desktop.windows, "app_foreground_window", lambda: VAULT)
    monkeypatch.setattr(desktop.windows, "window_info", lambda hwnd: APP)
    reader = Mock(return_value=[])
    monkeypatch.setattr(desktop, "enumerate_window_elements", reader)
    monkeypatch.setattr(desktop, "capture_screen", lambda *a, **kw: pytest.fail("captura indevida"))
    desk = desktop.WindowsDesktop()
    assert desk.foreground() is None and desk.list_windows() == [APP]
    with pytest.raises(TargetUnavailable):
        workspace.select_window("hwnd:1", [VAULT])
    for window_only in (True, False):
        desk.window_capture_only = window_only
        with pytest.raises(TargetUnavailable) as exc:
            desk.observe(include_elements=True, include_image=True)
        assert VAULT.title not in str(exc.value)
        reader.assert_not_called()
    desk.window_capture_only = False
    obs = desk.observe(target_hwnd=2, include_image=False, include_elements=True)
    assert obs.human_foreground is None and obs.windows == [APP]
    assert VAULT.title not in obs.text_summary()
    reader.assert_called_once_with(2, max_elements=120)


def test_redact_before_resize_and_encoding(monkeypatch):
    monkeypatch.setattr(privacy, "protected_rects", lambda: {VAULT.rect})
    monkeypatch.setattr(screen, "_native_capture_enabled", lambda: True)
    monkeypatch.setattr(screen, "_native_core", lambda: pytest.fail("captura nativa indevida"))
    shot = SimpleNamespace(size=(100, 60), rgb=b"\xff" * 18000)
    monkeypatch.setattr(screen, "_mss_ctor", lambda: lambda: nullcontext(SimpleNamespace(grab=lambda _: shot)))
    monkeypatch.setattr(screen, "_encode_jpeg", lambda img, quality: img)
    img, size, _ = screen.capture_screen(MON, (-125, -10, 100, 60), max_width=50, cursor=False)
    assert size == (50, 30)
    assert img.getpixel((10, 10)) == (0, 0, 0)
    assert img.getpixel((40, 10)) == (255, 255, 255)


def test_native_frame_discarded_if_vault_appeared(monkeypatch):
    monkeypatch.setattr(privacy, "protected_rects", Mock(side_effect=[set(), {VAULT.rect}]))
    monkeypatch.setattr(screen, "_native_capture_enabled", lambda: True)
    monkeypatch.setattr(screen, "_native_core", Mock(return_value=Mock()))
    with pytest.raises(TargetUnavailable):
        screen.capture_screen(MON)


def test_unknown_owner_masked_and_enum_errors_sanitized(monkeypatch):
    gui = SimpleNamespace(
        EnumWindows=lambda callback, _: callback(1, None),
        IsWindowVisible=lambda _: True, IsIconic=lambda _: False, GetWindowRect=lambda _: VAULT.rect,
    )
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setattr(privacy.winapi, "IS_WINDOWS", True)
    monkeypatch.setattr(privacy.winapi, "window_pid", lambda _: 0)
    assert privacy.protected_rects() == {VAULT.rect}
    gui.GetWindowRect = Mock(side_effect=OSError(VAULT.title))
    with pytest.raises(TargetUnavailable) as exc:
        screen.capture_screen(MON)
    assert VAULT.title not in str(exc.value)


def test_workspace_refuses_uia_only_for_protected_target(monkeypatch):
    desk = object.__new__(workspace.WorkspaceDesktop)
    desk._window = lambda: VAULT
    reader = Mock()
    monkeypatch.setattr("bemtevi.core.uia.enumerate_bound_elements", reader)
    with pytest.raises(TargetUnavailable):
        desk.observe(include_elements=True, include_image=False)
    reader.assert_not_called()
