from contextlib import contextmanager
from threading import Barrier, Event
from types import SimpleNamespace

import pytest

from bemtevi import parallel
from bemtevi.cli import build_parser
from bemtevi.config import Config
from bemtevi.core import winapi
from bemtevi.core.types import ElementInfo, Observation, WindowInfo
from bemtevi.core.workspace import contains
from bemtevi.core.workspace_pointer import pointer_sprite


@pytest.fixture
def scene(monkeypatch):
    state = SimpleNamespace(
        windows=[],
        clicks=[],
        points=[],
        same_pid=False,
        titles={1: "Documento A", 2: "Documento B"},
        docs={},
        busy=set(),
        overlap=False,
        risk=False,
        sync=None,
        monitor=parallel.InputMonitor(),
    )
    monitor = state.monitor
    monitor.start = lambda: True
    monitor.stop = lambda: None
    monitor._mouse_hook = monitor._kbd_hook = 1
    monkeypatch.setattr(parallel, "InputMonitor", lambda **kw: monitor)
    monkeypatch.setattr(winapi, "self_elevated", lambda: False)

    @contextmanager
    def reserve(pid):
        if pid in state.busy:
            raise RuntimeError("Processo em uso")
        state.busy.add(pid)
        try:
            yield
        finally:
            state.busy.remove(pid)

    monkeypatch.setattr(parallel, "_reserve_process", reserve)
    monkeypatch.setattr(parallel, "_independent_window", lambda h: True)

    class Desktop:
        isolated = True

        def __init__(self, selector, *, transport, max_elements):
            assert transport == "messages"
            h = int(selector.split(":")[1])
            x = 100 if state.overlap else 100 * h
            self.bind = SimpleNamespace(hwnd=h, pid=1 if state.same_pid else h, monitor=(100, 0, 400, 100))
            self.window = WindowInfo(h, state.titles[h], "test.exe", "Test", (x, 0, x + 100, 100))
            self.pointer = SimpleNamespace(error=None)
            self.closed = False
            state.windows.append(self)

        def foreground(self):
            return self.window

        def connect_monitor(self, monitor, restore):
            assert not restore

        def input_in_scope(self, p, fg):
            return contains(self.bind.monitor, p) if p else fg == self.bind.hwnd

        def _guard(self, hwnd, point, abort):
            assert hwnd == self.bind.hwnd and not abort()

        def observe(self, **kwargs):
            elements = (
                [ElementInfo(1, "ButtonControl", "Delete", self.window.rect)]
                if state.risk and self.bind.hwnd == 2
                else []
            )
            if self.bind.hwnd in state.docs:
                elements.append(ElementInfo(
                    2, "DocumentControl", "", self.window.rect, runtime_id=state.docs[self.bind.hwnd]
                ))
            return Observation(
                0,
                (100, 0, 300, 100),
                (self.window.rect[0], 0, 100, 100),
                (100, 100),
                foreground=self.window,
                pinned=True,
                elements=elements,
            )

        def point_on_target(self, hwnd, x, y):
            assert contains(self.window.rect, (x, y))
            return True

        def matches_target(self, target):
            return target == self.window

        def target_elevated(self, obs):
            return False

        def cursor_pos(self):
            return self.window.rect[:2]

        def show_cursor(self, point):
            state.points.append((self.pointer.slot, point))

        def click_background(self, hwnd, x, y, *args, abort_check, **kwargs):
            if state.sync:
                state.sync()
            if abort_check():
                return False, "cancelado"
            state.clicks.append((hwnd, x, y))
            return True, "ok"

        def drag_background(self, hwnd, x1, y1, x2, y2, *, abort_check):
            assert hwnd == self.bind.hwnd
            assert contains(self.window.rect, (x1, y1)) and contains(self.window.rect, (x2, y2))
            state.sync()
            return not abort_check(), "arrasto"

        def close(self):
            self.closed = True

    monkeypatch.setattr(parallel, "WorkspaceDesktop", Desktop)
    return state


def run(**kwargs):
    return parallel.run_parallel(
        [1, 2], [["click 10 15", "click 12 16"], ["click 20 25"]], config=Config(), **kwargs
    )


@pytest.mark.parametrize("same_pid", [True, False])
def test_concurrent_scoped_messages(scene, same_pid):
    scene.same_pid = same_pid
    scene.docs = {1: "1.2", 2: "1.3"}
    barrier = Barrier(2, timeout=3)

    def sync():
        assert scene.busy == ({1} if same_pid else {1, 2})
        assert not scene.monitor.scope_fn((10, 10), 3)
        if not scene.clicks:
            barrier.wait()

    scene.sync = sync
    assert run() == [2, 1]
    assert not scene.busy
    assert sorted(scene.clicks) == [(1, 110, 15), (1, 112, 16), (2, 220, 25)]
    assert (2, (220, 25)) in scene.points and (1, (110, 15)) in scene.points
    assert all(d.closed for d in scene.windows)
    assert len({pointer_sprite(i).tobytes() for i in range(5)}) == 5


@pytest.mark.parametrize("reason", ["overlap", "risk", "hooks"])
def test_fail_closed(scene, reason):
    scene.same_pid = True
    setattr(scene, reason, True)
    if reason == "hooks":
        scene.monitor._mouse_hook = None
    with pytest.raises(RuntimeError):
        run()
    assert not scene.clicks and all(d.closed for d in scene.windows)


@pytest.mark.parametrize("reason", ["activity", "moved", "kill", "title", "class_name", "process", "hwnd", "pid"])
def test_global_abort(scene, reason):
    scene.same_pid = True
    stop = Event()

    def sync():
        if reason == "activity":
            scene.monitor._on_mouse(0x201, 150, 40, False)
        elif reason == "kill":
            scene.monitor.on_kill()
        elif reason == "pid":
            scene.windows[0].bind.pid = 9
        elif reason in {"hwnd", "title", "class_name", "process"}:
            setattr(scene.windows[0].window, reason, 9 if reason == "hwnd" else "Outro")
        else:
            scene.windows[0].window.rect = (100, 0, 201, 100)

    scene.sync = sync
    with pytest.raises(RuntimeError):
        run(stop=stop)
    assert stop.is_set() and not scene.clicks


@pytest.mark.parametrize(
    "cmd", ["press enter", "type abc", "focus App", "open App", "click #1", "stroke 0 0 10 10"]
)
def test_no_retarget_or_keyboard(scene, cmd):
    with pytest.raises(ValueError):
        parallel.run_parallel([1, 2], [["click 1 1"], [cmd]])
    assert not scene.windows


def test_cli(scene, tmp_path):
    path = tmp_path / "commands.json"
    path.write_text('[["click 1 2"], ["move 2 3"]]')
    args = build_parser().parse_args(["parallel", "--hwnd", "1", "--hwnd", "2", "--file", str(path)])
    assert args.hwnd == [1, 2]
    with pytest.raises(ValueError):
        parallel.run_parallel([1, 1], [["move 1 2"], ["move 2 3"]])
    with pytest.raises(RuntimeError):
        parallel.run_parallel(
            [1, 2], [["click 1 2"], ["click 2 3"]], config=Config({"safety": {"mode": "guide"}})
        )
    assert not scene.windows


@pytest.mark.parametrize("conflict", ["title", "blank", "owned", "shared", "missing", "busy"])
def test_same_process_conflict(scene, monkeypatch, conflict):
    scene.same_pid = True
    if conflict == "title":
        scene.titles[2] = " *documento a "
    elif conflict == "blank":
        scene.titles[2] = " "
    elif conflict == "owned":
        monkeypatch.setattr(parallel, "_independent_window", lambda h: h != 2)
    elif conflict == "shared":
        scene.docs = {1: "[1, 2]", 2: "1.2"}
    elif conflict == "missing":
        scene.docs = {1: ""}
    elif conflict == "busy":
        scene.busy.add(1)
    with pytest.raises(RuntimeError):
        run()
    assert not scene.clicks and all(d.closed for d in scene.windows)


def test_document_switched_between_rounds(scene):
    scene.same_pid = True
    scene.docs = {1: "1.2", 2: "1.3"}
    scene.sync = lambda: scene.docs.update({1: "1.4"})
    stop = Event()
    with pytest.raises(RuntimeError, match="documento"):
        run(stop=stop)
    assert stop.is_set() and not scene.busy
    assert sorted(scene.clicks) == [(1, 110, 15), (2, 220, 25)]


def test_same_process_cancel_both_drags(scene):
    scene.same_pid = True
    stop = Event()
    barrier = Barrier(2, action=stop.set, timeout=3)
    scene.sync = barrier.wait
    with pytest.raises(RuntimeError):
        parallel.run_parallel(
            [1, 2], [["drag 10 12 60 70", "click 40 42"]] * 2, config=Config(), stop=stop
        )
    assert stop.is_set() and not scene.clicks and not scene.busy
    assert all(d.closed for d in scene.windows)
