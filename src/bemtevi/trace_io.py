"""Read only a locally selected file. No automatic network or clipboard input."""

from __future__ import annotations

import os
from pathlib import Path


def _check_drive(path: Path) -> None:
    if str(path).startswith(("//", "\\\\")):
        raise ValueError("Escolha um caminho local.")
    if os.name == "nt":
        import ctypes

        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4:
            raise ValueError("Escolha um disco local.")


def local_path(path: Path, *, new: bool = False) -> Path:
    _check_drive(path.absolute())
    if new and (path.is_symlink() or path.exists()):
        raise FileExistsError("Escolha uma pasta nova para o decalque.")
    resolved = path.resolve(strict=not new)
    _check_drive(resolved)
    return resolved


def read_source(path: Path) -> bytes:
    from .trace import MAX_INPUT_BYTES

    source = local_path(path)
    if not source.is_file():
        raise ValueError("Escolha um arquivo PNG.")
    with source.open("rb") as file:
        data = file.read(MAX_INPUT_BYTES + 1)
    if len(data) > MAX_INPUT_BYTES:
        raise ValueError("O PNG ultrapassa 8 MiB.")
    return data
