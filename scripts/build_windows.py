"""Build an offline NSIS installer from a wheel and the locked base + Live environment.

Build on Windows x64 using uv and makensis. All staging is private to dist/.
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from zipfile import ZipFile

from check_release import check_runtime
from verify_install import verify

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
PYTHON = "3.12.15"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]


def run(*args, **kwargs):
    subprocess.run(args, cwd=ROOT, check=True, **kwargs)


def stage(wheel, workspace):
    runtimes = DIST / "build-tools" / "python"
    run("uv", "python", "install", "--no-bin", "--no-registry", "--install-dir", runtimes, PYTHON)
    runtime = runtimes / f"cpython-{PYTHON}-windows-x86_64-none"
    env = workspace / "env"
    python = env / "Scripts/python.exe"
    req = workspace / "base.txt"
    run("uv", "venv", "--relocatable", "--python", runtime / "python.exe", env)
    # uv's generated header contains the absolute output path of this build.
    run("uv", "export", "--quiet", "--locked", "--no-dev", "--extra", "live",
        "--no-header", "--no-emit-project", "-o", req)
    pip = ["uv", "pip", "install", "--python", python, "--link-mode", "copy"]
    run(*pip, "--require-hashes", "--only-binary", ":all:", "-r", req)
    run(*pip, "--no-deps", wheel)
    run("uv", "pip", "check", "--python", python)

    # Use the relocatable Windows console/GUI entry points next to the interpreter.
    # Exclude the build venv, absolute paths, pip and build-time caches.
    app = workspace / "app"
    app.mkdir()
    for pattern in ("python.exe", "pythonw.exe", "*.dll", "LICENSE*"):
        for source in runtime.glob(pattern):
            shutil.copy2(source, app)
    for folder in ("DLLs", "Lib", "tcl"):
        shutil.copytree(runtime / folder, app / folder, ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", "site-packages", "test", "tests", "idlelib", "ensurepip",
        ))
    shutil.copytree(env / "Lib/site-packages", app / "Lib/site-packages", ignore=shutil.ignore_patterns(
        "__pycache__", "*.pyc", "_virtualenv.*", "direct_url.json",
    ))
    for name in ("bemtevi.exe", "bemteviw.exe"):
        shutil.copy2(env / "Scripts" / name, app)
    (app / "python312._pth").write_text(".\nLib\nDLLs\nLib/site-packages\nimport site\n", "ascii")
    (app / "bemtevi-runtime.txt").write_text(f"bemtevi {VERSION}\n", "ascii")
    shutil.copy2(ROOT / "LICENSE", app / "LICENSE-bemtevi.txt")
    shutil.copy2(req, app / "requirements.lock")
    run(app / "python.exe", "-B", "-c", (
        "import tkinter, win32api, uiautomation, mcp, bemtevi, pathlib, sys;"
        "from websockets.sync.client import connect;"
        "from sounddevice import RawInputStream, RawOutputStream;"
        "from bemtevi.bar_ui import app_icon;"
        "from bemtevi.integrations import bundled_launcher;"
        "assert sys.flags.isolated and bundled_launcher() and bemtevi.__version__ == sys.argv[1];"
        "app_icon(256).save(sys.argv[2], format='ICO')"
    ), VERSION, app / "bemtevi.ico")
    verify(app / "bemtevi.exe")
    # No build-machine bytecode or mutable caches in the installer.
    for cache in app.rglob("__pycache__"):
        if cache.is_dir():
            shutil.rmtree(cache)
    check_runtime(app)
    return app


def compile_setup(app, compiler, output):
    # Generate an explicit uninstall list. Only files shipped by this build are removed.
    cleanup = app.parent / "remove.nsh"
    locks = app.parent / "locks.nsh"
    with cleanup.open("w", encoding="utf-8-sig") as f, locks.open("w", encoding="utf-8-sig") as checks:
        for entry in sorted(app.rglob("*"), reverse=True):
            if entry == app / "bemtevi-runtime.txt":
                continue
            rel = str(entry.relative_to(app)).replace("$", "$$")
            target = f"$INSTDIR\\app\\{rel}"
            if entry.is_dir():
                print(f'RMDir "{target}\\__pycache__"', file=f)
                print(f'RMDir "{target}"', file=f)
                continue
            if entry.suffix.lower() in {".dll", ".exe", ".pyd"}:
                print(f'!insertmacro CheckUnlocked "{target}"', file=checks)
            if entry.suffix == ".py":
                cached = entry.parent / "__pycache__" / (entry.stem + ".cpython-312.pyc")
                print(f'Delete "$INSTDIR\\app\\{cached.relative_to(app)}"', file=f)
            print(f'Delete "{target}"', file=f)
            print(f'IfFileExists "{target}" busy 0', file=f)
    env = dict(os.environ)
    if compiler.parent.name.lower() == "bin" and (compiler.parent.parent / "Include").is_dir():
        env["NSISDIR"] = str(compiler.parent.parent)
    run(compiler, "/V2", "/INPUTCHARSET", "UTF8", f"/DVERSION={VERSION}", f"/DAPP={app}",
        f"/DCLEANUP={cleanup}", f"/DLOCKS={locks}", f"/DOUTPUT={output}", ROOT / "scripts/windows.nsi", env=env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--makensis", default=shutil.which("makensis"))
    parser.add_argument("--out", type=Path, default=DIST / "rc")
    args = parser.parse_args()
    if sys.platform != "win32" or not args.makensis:
        parser.error("requires Windows x64 and makensis (NSIS 3)")
    compiler = Path(args.makensis).resolve(strict=True)
    out = args.out.resolve()
    wheel = out / f"bemtevi-{VERSION}-py3-none-any.whl"
    setup = out / f"bemtevi-{VERSION}-windows-x64.exe"
    core = "bemtevi/resources/bin/bemtevi-core.exe"
    with ZipFile(wheel) as z:
        if z.read(core) != (ROOT / "native/bemtevi-core/target/release/bemtevi-core.exe").read_bytes():
            raise RuntimeError("rebuild the wheel with the current Rust binary")
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DIST, prefix="win-") as scratch:
        workspace = Path(scratch)
        app = stage(wheel, workspace)
        compile_setup(app, compiler, workspace / setup.name)
        (workspace / setup.name).replace(setup)
    print(f"{setup.name} sha256={hashlib.sha256(setup.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
