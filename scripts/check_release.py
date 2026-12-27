"""Check release archives against the checkout. Report paths only, never file contents."""

from __future__ import annotations

import argparse
import re
import tarfile
import tomllib
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
BLOCKED = {"agents.md", "memory.md", "retomada.md", "secrets.dat", "config.toml", "credentials.json"}
SUFFIXES = (".key", ".pem", ".pfx", ".log", ".local", ".sqlite", ".sqlite3", ".pyc", ".pyo")


def path_markers(*paths: Path) -> tuple[bytes, ...]:
    """Catch native crash paths, escaped JSON strings and Windows wide strings."""
    markers = set()
    for path in paths:
        value = str(path.resolve())
        if len(value) < 5:
            continue
        for form in (value, value.replace("\\", "/"), value.replace("\\", "\\\\")):
            for encoding in ("utf-8", "utf-16-le"):
                markers.add(form.encode(encoding).lower())
    return tuple(markers)


def check_file(name: str, data: bytes, markers: tuple[bytes, ...]) -> None:
    path = PurePosixPath(name.replace("\\", "/").lower())
    if path.is_absolute() or ".." in path.parts or re.match(r"^[a-z]:", path.as_posix()):
        raise ValueError("Invalid archive path")
    if (
        path.name in BLOCKED or path.name == ".env" or path.name.startswith(".env.")
        or path.name.endswith(SUFFIXES) or ".sqlite-" in path.name or ".sqlite3-" in path.name
        or any(part in {".git", ".venv", ".codex", ".hermes", "__pycache__", "runs"} for part in path.parts)
        or path.as_posix().startswith("evals/results/")
    ):
        raise ValueError(f"Local state in archive: {name}")
    lower = data.lower()
    if any(marker in lower for marker in markers):
        raise ValueError(f"Local machine path in {name}")


def check_runtime(folder: Path) -> None:
    markers = path_markers(Path.home(), ROOT)
    for item in folder.rglob("*"):
        if item.is_file() and "__pycache__" not in item.parts:
            data = item.read_bytes().lower()
            if any(marker in data for marker in markers):
                raise ValueError(f"Local machine path in runtime: {item.relative_to(folder)}")


def check_packages(directory: Path) -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    stem = "bemtevi-" + version
    markers = path_markers(Path.home(), ROOT)
    sources = set()
    with tarfile.open(directory / f"{stem}.tar.gz") as source:
        for member in source:
            if member.isdir():
                continue
            if not member.isfile() or not member.name.startswith(stem + "/"):
                raise ValueError("Invalid source archive member")
            name = member.name.removeprefix(stem + "/")
            data = source.extractfile(member).read()
            check_file(name, data, markers)
            if name in sources:
                raise ValueError(f"Duplicate source member: {name}")
            sources.add(name)
            if name != "PKG-INFO" and data != (ROOT / name).read_bytes():
                raise ValueError(f"Source file differs: {name}")
    for required in ("README.md", "README.en.md", "CHANGELOG.md", "skills/bemtevi/SKILL.md", "uv.lock"):
        if required not in sources:
            raise ValueError(f"Missing {required}")
    with zipfile.ZipFile(directory / f"{stem}-py3-none-any.whl") as wheel:
        modules = set()
        for item in wheel.infolist():
            name = item.filename
            data = wheel.read(item)
            check_file(name, data, markers)
            if name.startswith("bemtevi/"):
                target = "skills/bemtevi/SKILL.md" if name == "bemtevi/resources/SKILL.md" else "src/" + name
                if target not in sources or (ROOT / target).read_bytes() != data:
                    raise ValueError(f"Wheel differs from checkout: {name}")
                modules.add(name)
        for path in (ROOT / "src/bemtevi").rglob("*.py"):
            if path.relative_to(ROOT / "src").as_posix() not in modules:
                raise ValueError(f"Missing Python module: {path.name}")
        if "bemtevi/resources/SKILL.md" not in modules:
            raise ValueError("Missing packaged skill")
    print(f"Release files OK | {version} | sdist {len(sources)} | package {len(modules)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    check_packages(parser.parse_args().directory)
