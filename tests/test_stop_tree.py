"""Stop button / engine lifecycle: killing the whole process tree (npm .CMD shim → opencode.exe → MCP)."""

from __future__ import annotations

import subprocess
import sys
import time

import pytest

from bemtevi.core.proctree import descendants_from_map

WINDOWS = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000 if WINDOWS else 0


def test_descendants_from_map_skips_protected_subtrees_and_cycles():
    children = {10: [11, 12], 11: [13], 12: [14, 15], 14: [16], 16: [10]}  # cycle back to root
    out = descendants_from_map(children, 10)
    assert set(out) == {11, 12, 13, 14, 15, 16}
    assert out.index(11) < out.index(13)  # pre-order
    # protected pid is neither killed nor descended into
    out2 = descendants_from_map(children, 10, protect={12})
    assert set(out2) == {11, 13}
    assert descendants_from_map(children, 999) == []


def _alive(pid: int) -> bool:
    if not WINDOWS or not pid:
        return False
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = wintypes.DWORD(0)
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def _wait_file(path, timeout=10.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if path.exists() and path.read_text(encoding="utf-8").strip():
            return True
        time.sleep(0.05)
    return False


def _wait_dead(pid: int, timeout=5.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return False


@pytest.mark.skipif(not WINDOWS, reason="process tree kill is Windows-specific (Toolhelp32 + TerminateProcess)")
def test_kill_tree_kills_descendants_but_never_the_protected_pid(tmp_path):
    from bemtevi.core import proctree

    grand_file = tmp_path / "grand.txt"
    child_code = (
        "import subprocess,sys,time\n"
        "c=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'])\n"
        f"open(r'{grand_file}','w').write(str(c.pid))\n"
        "time.sleep(60)\n"
    )
    protected = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"], creationflags=CREATE_NO_WINDOW,
    )
    parent = subprocess.Popen([sys.executable, "-c", child_code], creationflags=CREATE_NO_WINDOW)
    grand = 0
    try:
        assert _wait_file(grand_file), "grandchild pid file was not written"
        grand = int(grand_file.read_text(encoding="utf-8").strip())
        assert _alive(parent.pid) and _alive(grand) and _alive(protected.pid)
        killed = proctree.kill_tree(parent.pid, protect={protected.pid})
        assert parent.pid in killed and grand in killed
        assert _wait_dead(parent.pid) and _wait_dead(grand)
        assert _alive(protected.pid), "protected process (e.g. the popup) must survive"
        # a protected root is never killed
        assert proctree.kill_tree(protected.pid, protect={protected.pid}) == []
        assert _alive(protected.pid)
    finally:
        for pid in (parent.pid, grand, protected.pid):
            if pid:
                try:
                    proctree.kill_tree(pid)
                except Exception:
                    pass


@pytest.mark.skipif(not WINDOWS, reason="EngineRun process tree kill is Windows-specific")
def test_engine_run_stop_kills_the_whole_tree_and_emits_cancelled_exit(tmp_path):
    from bemtevi.engines import EngineRun

    class DummyParser:
        session_id = "ses_stop"

        def feed(self, line):
            return []

    grand_file = tmp_path / "grand_engine.txt"
    script = (
        "import subprocess,sys,time\n"
        "c=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'])\n"
        f"open(r'{grand_file}','w').write(str(c.pid))\n"
        "sys.stdout.write('started\\n'); sys.stdout.flush()\n"
        "time.sleep(60)\n"
    )
    events: list[dict] = []
    run = EngineRun([sys.executable, "-u", "-c", script], DummyParser(), on_event=events.append)
    run.start()
    grand = 0
    try:
        assert _wait_file(grand_file), "grandchild did not start"
        grand = int(grand_file.read_text(encoding="utf-8").strip())
        assert run.proc is not None and _alive(run.proc.pid) and _alive(grand)
        t0 = time.time()
        run.stop()
        while time.time() - t0 < 6.0 and not any(ev.get("type") == "exit" for ev in events):
            time.sleep(0.05)
        exits = [ev for ev in events if ev.get("type") == "exit"]
        assert exits and exits[0]["cancelled"] is True and exits[0]["code"] != 0
        assert _wait_dead(grand) and _wait_dead(run.proc.pid), "shim child/grandchild must not survive Parar"
    finally:
        try:
            run.stop()
        except Exception:
            pass
        if grand:
            try:
                from bemtevi.core import proctree

                proctree.kill_tree(grand)
            except Exception:
                pass


@pytest.mark.skipif(not WINDOWS, reason="Tk stop button + engine tree kill live on Windows desktop")
def test_popup_clicking_parar_kills_engine_tree_and_clears_busy(tmp_path):
    import queue

    tk = pytest.importorskip("tkinter")
    try:
        probe = tk.Tk()
        probe.withdraw()
        probe.destroy()
    except Exception:
        pytest.skip("Tk sem display")
    from bemtevi.config import Config
    from bemtevi.engines import EngineRun
    from bemtevi.popup import PopupChat

    class DummyParser:
        session_id = "ses_parar"

        def feed(self, line):
            return []

    grand_file = tmp_path / "grand_popup.txt"
    script = (
        "import subprocess,sys,time\n"
        "c=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'])\n"
        f"open(r'{grand_file}','w').write(str(c.pid))\n"
        "sys.stdout.write('started\\n'); sys.stdout.flush()\n"
        "time.sleep(60)\n"
    )
    p = PopupChat(Config(), engine="opencode", no_hooks=True, no_listen=True, expanded=True)
    run = EngineRun(
        [sys.executable, "-u", "-c", script], DummyParser(),
        on_event=lambda ev: p.q.put(("engine_event", ("opencode", ev))),
    )
    grand = 0
    try:
        p._setup_tk()
        p.root.update()
        p._engine_run = run
        p.busy = True
        p._sync_buttons()
        run.start()
        assert _wait_file(grand_file), "grandchild did not start"
        grand = int(grand_file.read_text(encoding="utf-8").strip())
        assert _alive(grand) and run.proc is not None and _alive(run.proc.pid)
        # Click the real Parar button in the drawer header.
        assert p.btn_stop.winfo_ismapped()
        p.btn_stop.event_generate("<Button-1>", x=4, y=4)
        p.root.update()
        t0 = time.time()
        while time.time() - t0 < 7.0 and p.busy:
            try:
                while True:
                    kind, payload = p.q.get_nowait()
                    p._handle(kind, payload)
            except queue.Empty:
                pass
            p.root.update()
            time.sleep(0.03)
        assert p.busy is False and p._engine_run is None
        assert "parado" in str(p._status_text).lower() or "parado" in "\n".join(
            p.text.get("1.0", "end") for _ in [0]
        ).lower()
        assert _wait_dead(grand) and _wait_dead(run.proc.pid), "Parar must kill shim + engine children"
    finally:
        try:
            run.stop()
        except Exception:
            pass
        if grand:
            try:
                from bemtevi.core import proctree

                proctree.kill_tree(grand)
            except Exception:
                pass
        try:
            p._quit()
        except Exception:
            pass
