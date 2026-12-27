"""Exercise the actual installer in an isolated portable directory, including uninstall."""

import argparse
import os
import subprocess
import tempfile
import time
from pathlib import Path

from verify_install import check, verify


def check_installer(setup: Path, *, hermes=False, slow_start=False):
    setup = setup.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="bemtevi QA ") as tmp:
        base = Path(tmp)
        dest = base / "Instalação local"
        app = dest / "app"

        def launch(exe, options):
            # NSIS expects /D and _?= as the final, unquoted argument (including spaces).
            return subprocess.run(
                f'"{exe}" /S {options}', cwd=base, timeout=240, creationflags=subprocess.CREATE_NO_WINDOW
            ).returncode

        options = f"/PORTABLE /D={dest}"
        check(launch(setup, options) == 0, "installer failed")
        check((app / "bemtevi-portable.txt").exists(), "portable mode missing")
        packages = app / "Lib/site-packages"
        for module in ("bemtevi/mcp_server", "mcp/__init__", "mcp/server/mcpserver/__init__"):
            source = packages / (module + ".py")
            cache = source.parent / "__pycache__" / (source.stem + ".cpython-312.pyc")
            check(cache.is_file() and cache.stat().st_size > 16, f"missing startup cache for {module}")
        print("Windows installer OK | MCP cache before first launch", flush=True)
        check(launch(setup, options) == 2, "installer should refuse an occupied folder")
        verify(app / "bemtevi.exe", hermes=hermes, slow_start=slow_start)
        env = dict(os.environ)
        env.update(
            BEMTEVI_HOME=str(base / "state"), HERMES_HOME=str(base / "hermes"),
            XDG_CONFIG_HOME=str(base / "config"), HOME=str(base), USERPROFILE=str(base),
            BEMTEVI_NO_CLI_ENABLE="1", BEMTEVI_NO_VOICE="1", BEMTEVI_NATIVE="0",
        )
        subprocess.run(
            [app / "python.exe", "-B", Path(__file__).resolve().with_name("windows_ui_smoke.py")],
            cwd=base, env=env, timeout=60, check=True,
        )
        subprocess.run(
            [app / "python.exe", "-B", "-c",
             "import tkinter, win32api, uiautomation, bemtevi; "
             "from websockets.sync.client import connect; "
             "from sounddevice import RawInputStream, RawOutputStream; "
             "from bemtevi import agents_ui, demonstrations, agent_hub; "
             "from bemtevi.integrations import bundled_launcher; "
             "assert bundled_launcher(gui=True) and tkinter.Tcl().eval('info patchlevel')"],
            cwd=base, timeout=30, check=True,
        )
        core = app / "Lib/site-packages/bemtevi/resources/bin/bemtevi-core.exe"
        subprocess.run([core, "version"], cwd=base, timeout=15, check=True)
        uninstaller = dest / "Uninstall.exe"
        # A running interpreter must leave the installation repairable.
        with subprocess.Popen(
            [app / "python.exe", "-B", "-c", "import sys; print('ready',flush=True); sys.stdin.read()"],
            cwd=base, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        ) as child:
            try:
                check(child.stdout.readline().strip() == "ready", "could not hold runtime open")
                check(launch(uninstaller, f"_?={dest}") == 4, "busy uninstall should stop")
                check((app / "bemtevi-runtime.txt").is_file() and core.is_file(), "busy uninstall removed files")
            finally:
                child.communicate(timeout=15)
        check(launch(uninstaller, "") == 0, "uninstaller failed")
        deadline = time.monotonic() + 90
        while dest.exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        check(not dest.exists(), f"uninstall left files: {list(dest.rglob('*'))[:5]}")
        check(launch(setup, options) == 0, "reinstallation failed")
        marker = app / "user-file.txt"
        marker.write_text("preserve", encoding="ascii")
        check(launch(uninstaller, f"_?={dest}") == 0, "second uninstall failed")
        check(marker.read_text("ascii") == "preserve", "removed an unrelated file")
        leftovers = [f for f in app.rglob("*") if f.is_file() and f != marker]
        check(not leftovers, f"unexpected files after uninstall: {leftovers[:3]}")
    print("Windows installer OK | portable | busy | launcher | Tcl | Live imports | native | uninstall | reinstall")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("setup", type=Path)
    parser.add_argument("--hermes", action="store_true")
    parser.add_argument("--slow-start", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Windows required")
    check_installer(args.setup, hermes=args.hermes, slow_start=args.slow_start)
