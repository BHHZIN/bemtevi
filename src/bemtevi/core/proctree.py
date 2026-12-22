"""Process-tree helpers (Windows): kill an engine and its children without touching the popup.

The popup spawns OpenCode through its npm ``.CMD`` shim, which itself launches ``opencode.exe`` and a
``bemtevi mcp`` bridge. ``Popen.terminate()`` only stopped the shim, leaving the real agent (and its
tools) running — so clicking **Parar** did not actually stop the task and the orphan kept acting.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable

TH32CS_SNAPPROCESS = 0x00000002
PROCESS_TERMINATE = 0x0001

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]


def own_popup_pid() -> int:
    """PID of the running bemtevi popup (from data_dir/popup.json), or 0."""
    try:
        import json

        from ..config import data_dir

        data = json.loads((data_dir() / "popup.json").read_text(encoding="utf-8"))
        return int(data.get("pid", 0) or 0)
    except Exception:
        return 0


def descendants_from_map(children: dict[int, list[int]], root: int, protect: Iterable[int] = ()) -> list[int]:
    """Pure helper: descendants of ``root`` in pre-order, skipping protected PIDs and their subtrees."""
    protected = {int(p) for p in protect if p}
    seen: set[int] = set(protected) | {int(root)}
    out: list[int] = []
    stack = list(reversed(children.get(int(root), [])))
    while stack:
        pid = int(stack.pop())
        if pid in seen:
            continue
        seen.add(pid)
        out.append(pid)
        stack.extend(reversed(children.get(pid, [])))
    return out


def _windows_children() -> dict[int, list[int]]:
    children: dict[int, list[int]] = {}
    if sys.platform != "win32":
        return children
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        k32.Process32FirstW.restype = wintypes.BOOL
        k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        k32.Process32NextW.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        invalid = ctypes.c_void_p(-1).value
        if not snap or snap == invalid:
            return children
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            ok = k32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                ppid = int(entry.th32ParentProcessID)
                pid = int(entry.th32ProcessID)
                if pid:
                    children.setdefault(ppid, []).append(pid)
                ok = k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            k32.CloseHandle(snap)
    except Exception:
        pass
    return children


def _terminate_pid(pid: int) -> bool:
    if sys.platform != "win32":
        try:
            os.kill(int(pid), 9)
            return True
        except Exception:
            return False
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.TerminateProcess.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        handle = k32.OpenProcess(PROCESS_TERMINATE, False, int(pid))
        if not handle:
            return False
        try:
            return bool(k32.TerminateProcess(handle, 1))
        finally:
            k32.CloseHandle(handle)
    except Exception:
        return False


def kill_tree(root_pid: int, *, protect: Iterable[int] = (), include_root: bool = True) -> list[int]:
    """Terminate ``root_pid`` and every descendant, skipping ``protect`` (and its subtree) and this process."""
    root = int(root_pid or 0)
    if root <= 0:
        return []
    protected = {int(p) for p in protect if p} | {os.getpid()}
    if root in protected:
        return []
    targets: list[int] = []
    if sys.platform == "win32":
        children = _windows_children()
        targets = descendants_from_map(children, root, protected)
    if include_root:
        targets.append(root)
    killed: list[int] = []
    # Deepest first so parents cannot respawn children mid-kill.
    for pid in reversed(targets):
        if pid in protected:
            continue
        if _terminate_pid(pid):
            killed.append(pid)
    return killed


__all__ = ["own_popup_pid", "descendants_from_map", "kill_tree"]
