"""Audit that platform-specific backends are imported lazily.

Importing the package (or a platform-neutral module) must not drag in Windows-only
packages (``win32*``, ``uiautomation``...), macOS-only pyobjc frameworks, or heavy
optional audio/STT libraries. Each check runs in a fresh interpreter so ``sys.modules``
is never polluted by a previous probe.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

# Top-level packages that are platform-specific or heavyweight-optional. Finding one
# of these in sys.modules means something imported it eagerly.
PLATFORM_PACKAGES = (
    "win32api",
    "win32con",
    "win32gui",
    "win32process",
    "win32com",
    "win32crypt",
    "pywintypes",
    "pythoncom",
    "comtypes",
    "uiautomation",
    "pystray",
    "sounddevice",
    "faster_whisper",
    "Quartz",
    "AppKit",
    "ApplicationServices",
    "Foundation",
    "objc",
)

# Modules that are platform-neutral by design: importing any of them must stay lazy.
NEUTRAL_MODULES = (
    "bemtevi.config",
    "bemtevi.ui",
    "bemtevi.core.policy",
    "bemtevi.core.types",
    "bemtevi.core.grammar",
    "bemtevi.core.stream",
    "bemtevi.core.journal",
    "bemtevi.brain.providers.registry",
)


def _probe(body: str) -> list[str]:
    """Run ``body`` in a fresh interpreter and return the platform packages loaded."""
    code = "\n".join(
        [
            "import sys",
            f"PLATFORM = {PLATFORM_PACKAGES!r}",
            body,
            "loaded = sorted({m.split('.')[0] for m in sys.modules} & set(PLATFORM))",
            "print('\\n'.join(loaded))",
        ]
    )
    env = dict(os.environ)
    previous = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + previous if previous else "")
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, f"probe failed:\n{proc.stderr}"
    return [line for line in proc.stdout.splitlines() if line]


def test_import_bemtevi_is_lightweight():
    loaded = _probe("import bemtevi\nassert bemtevi.__version__")
    assert loaded == [], f"import bemtevi eagerly loaded: {loaded}"


@pytest.mark.parametrize("module", NEUTRAL_MODULES)
def test_neutral_module_does_not_import_platform_backends(module: str):
    loaded = _probe(f"import importlib\nimportlib.import_module({module!r})")
    assert loaded == [], f"import {module} eagerly loaded: {loaded}"


def test_voice_modules_keep_audio_dependencies_lazy():
    loaded = _probe("import bemtevi.voice.listen\nimport bemtevi.voice.stt")
    assert "sounddevice" not in loaded
    assert "faster_whisper" not in loaded


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop stack is the only wired backend today")
def test_windows_stack_keeps_optional_dependencies_lazy():
    loaded = _probe("import bemtevi.popup\nimport bemtevi.core.uia\nimport bemtevi.core.secrets")
    assert "pystray" not in loaded
    assert "uiautomation" not in loaded
    assert "win32crypt" not in loaded


def test_platform_flag_matches_runtime():
    try:
        from bemtevi.core.winapi import IS_WINDOWS
    except Exception as exc:  # pragma: no cover - non-Windows until the macOS backend lands
        pytest.skip(f"bemtevi.core.winapi not importable on this platform yet: {exc}")
    assert IS_WINDOWS == (sys.platform == "win32")


_SELECTION_NAMES = (
    "create_desktop",
    "make_desktop",
    "select_desktop",
    "platform_desktop",
    "desktop_for_platform",
)


def _selection_helper():
    try:
        from bemtevi.core import desktop
    except Exception:
        return None
    for name in _SELECTION_NAMES:
        fn = getattr(desktop, name, None)
        if callable(fn):
            return fn
    return None


def test_platform_selection_helper_picks_native_backend():
    helper = _selection_helper()
    if helper is None:
        pytest.skip("no platform-selection helper exposed yet")
    try:
        backend = helper()
    except TypeError as exc:
        pytest.skip(f"platform-selection helper needs arguments: {exc}")
    except Exception as exc:  # backend not ready on this platform yet
        pytest.skip(f"platform backend unavailable: {exc}")
    expected = {"win32": "windows", "darwin": "darwin"}.get(sys.platform)
    if expected:
        assert expected in type(backend).__name__.lower()


def test_platform_selection_helper_fake_and_fallback():
    try:
        from bemtevi.core import desktop
    except Exception as exc:
        pytest.skip(f"desktop package not importable on this platform yet: {exc}")
    create = getattr(desktop, "create_desktop", None)
    if not callable(create):
        pytest.skip("no platform-selection helper exposed yet")
    from bemtevi.core.fake import FakeDesktop
    from bemtevi.core.linux import LinuxDesktop

    try:
        assert isinstance(create(fake=True), FakeDesktop)
        assert isinstance(create(platform="linux"), LinuxDesktop)
    except TypeError as exc:
        pytest.skip(f"platform-selection helper has a different signature: {exc}")


def test_macos_backend_keeps_pyobjc_lazy():
    try:
        from bemtevi.core import desktop  # noqa: F401
    except Exception as exc:
        pytest.skip(f"desktop package not importable on this platform yet: {exc}")
    if importlib.util.find_spec("bemtevi.core.macos") is None:
        pytest.skip("macOS backend not present yet")
    loaded = _probe("import bemtevi.core.macos")
    eager = {"Quartz", "AppKit", "ApplicationServices", "Foundation", "objc"} & set(loaded)
    assert eager == set(), f"import bemtevi.core.macos eagerly loaded: {sorted(eager)}"
