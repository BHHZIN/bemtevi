"""Offline player with a secondary monitor to the left of the primary."""

import threading
from types import SimpleNamespace

import pytest
from PIL import Image

from bemtevi.config import Config
from bemtevi.core import video_seek, workspace
from bemtevi.core.batches import parse_batch
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import Mode, Observation, WindowInfo
from bemtevi.runtime import Runtime


class Player(FakeDesktop):
    isolated = True
    transport = "messages"
    window = WindowInfo(101, "Paused", "player.exe", "Player", (-300, 10, -80, 110))
    valid = True
    reads = 0

    def observe(self, *, include_image=False, include_elements=True, target_hwnd=101):
        assert not include_image and include_elements and target_hwnd == 101
        return Observation(0, (-320, 0, 320, 200), (-300, 10, 220, 100), (220, 100),
                           foreground=self.window, pinned=True)

    def matches_target(self, target):
        return self.valid and self.window == target

    def point_on_target(self, hwnd, x, y):
        return self.valid and hwnd == 101 and -290 <= x <= -90 and y == 100

    def pixels(self, hwnd, rect):
        assert hwnd == 101 and rect == self.window.rect
        self.reads += 1
        seconds = (self.calls[-1][2] + 290) / 10
        pic = Image.new("RGB", (220, 100), "red")
        pic.paste("#ed2525" if 7.9 <= seconds < 8.9 else "blue", (20, 10, 180, 80))
        return pic

    def input_in_scope(self, point, foreground):
        return point[0] < 0 if point else foreground == 101

    def show_cursor(self, point):
        pass

    def close(self):
        pass


@pytest.fixture
def player(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    cfg = Config()
    cfg.set("safety.mode", "auto")
    desktop = Player()
    monkeypatch.setattr(workspace, "window_pixels", desktop.pixels)
    monkeypatch.setattr(video_seek, "time", SimpleNamespace(sleep=lambda _: None,
                                                          perf_counter=video_seek.time.perf_counter))
    rt = Runtime(cfg, desktop=desktop, headless=True, no_hooks=True)
    yield rt
    rt.stop()


def seek(rt, **kwargs):
    args = dict(color="vermelho", bar=(10, 210, 90), region=(20, 10, 180, 80),
                duration_s=20, step_s=0.8, abort=lambda: False)
    return video_seek.find_frame(rt, rt.desktop.observe(), **(args | kwargs))


@pytest.mark.parametrize("color", ["vermelho", "red", "#ed2525"])
def test_first_match_only(player, color, monkeypatch):
    original = player.executor.execute

    def execute(command, obs, mode, **kwargs):
        assert mode == Mode.REVIEW and kwargs == {"background": True, "allow_confirm": False}
        return original(command, obs, mode, **kwargs)

    monkeypatch.setattr(player.executor, "execute", execute)
    result = seek(player, color=color)
    assert result["found"] and result["time_s"] == 8.4
    assert result["samples"] == len(player.desktop.calls) == 11
    assert player.desktop.reads == 22
    assert all(c[0] == "bg_click" for c in player.desktop.calls)


@pytest.mark.parametrize("mode", [Mode.GUIDE, Mode.DRY_RUN])
@pytest.mark.parametrize("step", [0.8, "auto"])
def test_no_entries(player, mode, step):
    player.mode_override = mode.value
    assert seek(player, step_s=step)["status"] == "denied"
    assert not player.desktop.calls


@pytest.mark.parametrize("change", [
    {"step_s": "fast"}, {"step_s": "auto", "duration_s": 0}, {"step_s": "auto", "bar": (10, 11, 90)},
    {"color": "unknown"}, {"step_s": 0.1}, {"duration_s": float("nan")}, {"step_s": float("inf")},
    {"bar": (-1, 5, 1)}, {"region": (10, 10, 9, 80)}, {"region": (0, 0, 221, 90)},
])
def test_invalid_before_click(player, change):
    with pytest.raises(ValueError):
        seek(player, **change)
    assert not player.desktop.calls


def test_no_transport_fallback(player):
    player.desktop.transport = "auto"
    assert seek(player)["status"] == "denied"
    assert not player.desktop.calls


def test_policy(player, monkeypatch):
    monkeypatch.setattr(player.policy, "app_denied", lambda _: True)
    assert seek(player)["status"] == "denied"
    assert not player.desktop.calls


@pytest.mark.parametrize("cause", ["stop", "motion", "window", "pause"])
def test_interrupt_during_capture(player, cause, monkeypatch):
    event = threading.Event()
    moved = threading.Event()
    monkeypatch.setattr(player.monitor, "physical_activity_since", lambda _: moved.is_set())

    def capture(*args):
        if cause == "stop":
            event.set()
        elif cause == "motion":
            moved.set()
        elif cause == "pause":
            player.human_paused.set()
        else:
            player.desktop.valid = False
        return player.desktop.pixels(*args)

    monkeypatch.setattr(workspace, "window_pixels", capture)
    assert seek(player, abort=event.is_set)["status"] == ("denied" if cause == "window" else "interrupted")
    assert len(player.desktop.calls) == player.desktop.reads == 1


def test_reject_transient_and_ignore_other_monitor(player, monkeypatch):
    colors = iter(["red", "green", "green", "green", "green"])
    monkeypatch.setattr(workspace, "window_pixels", lambda *_: Image.new("RGB", (220, 100), next(colors)))
    monkeypatch.setattr(player.monitor, "mouse_moved_since", lambda _: True)
    assert seek(player, step_s=10)["status"] == "not_found"
    assert len(player.desktop.calls) == 2


def test_unstable(player, monkeypatch):
    colors = iter(["red", "green"] * 3)
    monkeypatch.setattr(workspace, "window_pixels", lambda *_: Image.new("RGB", (220, 100), next(colors)))
    assert seek(player)["status"] == "unstable"
    assert len(player.desktop.calls) == 1


def test_stop_arrives_between_samples(player, monkeypatch):
    batch_stop = player.executor.batch_stop = threading.Event()
    original = player.desktop.observe

    def observe(**kwargs):
        if player.desktop.calls:
            batch_stop.set()
        return original(**kwargs)

    monkeypatch.setattr(player.desktop, "observe", observe)
    assert seek(player)["status"] == "interrupted"
    assert len(player.desktop.calls) == 1


def test_no_fallback_on_capture_error(player, monkeypatch):
    def capture(*args):
        raise RuntimeError("private title")

    monkeypatch.setattr(workspace, "window_pixels", capture)
    result = seek(player)
    assert result["status"] == "failed" and "private title" not in str(result)
    assert len(player.desktop.calls) == 1


@pytest.fixture
def clock(monkeypatch):
    now = 0.0

    def advance(seconds):
        nonlocal now
        assert seconds >= 0
        now += seconds

    timer = SimpleNamespace(sleep=advance, perf_counter=lambda: now)
    monkeypatch.setattr(video_seek, "time", timer)
    return timer


def test_slow_controls_count_toward_settling(player, monkeypatch, clock):
    desktop = player.desktop
    observe = desktop.observe
    controls = []

    def refresh(**kwargs):
        if desktop.calls:
            controls.append(len(desktop.calls))
            clock.sleep(0.025)
        return observe(**kwargs)

    def capture(*_):
        clock.sleep(0.005)
        return Image.new("RGB", (220, 100), "green" if len(desktop.calls) % 2 else "blue")

    monkeypatch.setattr(desktop, "observe", refresh)
    monkeypatch.setattr(workspace, "window_pixels", capture)
    result = seek(player)
    assert result["status"] == "not_found"
    assert [call[2] for call in desktop.calls] == list(range(-286, -90, 8))
    assert controls == list(range(1, 25))
    # Without overlapping the first delay the same sequence costs 1.185 s.
    assert clock.perf_counter() < 1.10


@pytest.mark.parametrize("old, new, expected", [
    ("red", "blue", "not_found"),
    ("blue", "red", "found"),
])
def test_delayed_first_decode(player, monkeypatch, clock, old, new, expected):
    def capture(*_):
        color = old if clock.perf_counter() < 0.055 else new
        return Image.new("RGB", (220, 100), color)

    monkeypatch.setattr(workspace, "window_pixels", capture)
    assert seek(player, step_s=20)["status"] == expected
    assert len(player.desktop.calls) == 1


def test_unpin_during_control_refresh(player, monkeypatch):
    desktop = player.desktop
    observe = desktop.observe

    def unpin(**kwargs):
        obs = observe(**kwargs)
        if desktop.calls:
            obs.pinned = False
        return obs

    monkeypatch.setattr(desktop, "observe", unpin)
    assert seek(player)["status"] == "denied"
    assert len(desktop.calls) == 1


def test_old_frame_after_second_click(player, monkeypatch, clock):
    desktop = player.desktop
    execute = player.executor.execute
    clicked = 0

    def click(*args, **kwargs):
        nonlocal clicked
        clicked = clock.perf_counter()
        return execute(*args, **kwargs)

    def capture(*_):
        decoded = len(desktop.calls) == 2 and clock.perf_counter() - clicked >= 0.055
        return Image.new("RGB", (220, 100), "red" if decoded else "blue")

    monkeypatch.setattr(player.executor, "execute", click)
    monkeypatch.setattr(workspace, "window_pixels", capture)
    result = seek(player)
    assert result["found"] and result["samples"] == 2
    assert len(desktop.calls) == 2

@pytest.mark.parametrize("latency_ms", [20, 40, 55])
def test_adapt_to_late_frames_without_skipping_positions(player, monkeypatch, clock, latency_ms):
    desktop = player.desktop
    execute = player.executor.execute
    clicks = []
    readings = []

    def click(*args, **kwargs):
        clicks.append(clock.perf_counter())
        readings.append([])
        return execute(*args, **kwargs)

    def capture(*_):
        age = clock.perf_counter() - clicks[-1]
        readings[-1].append(age)
        scene = len(clicks) - int(age < latency_ms / 1000)
        return Image.new("RGB", (220, 100), "green" if scene % 2 else "blue")

    monkeypatch.setattr(player.executor, "execute", click)
    monkeypatch.setattr(workspace, "window_pixels", capture)
    result = seek(player)
    assert result["status"] == "not_found"
    assert [call[2] for call in desktop.calls] == list(range(-286, -90, 8))
    for times in readings:
        assert times[-2] >= latency_ms / 1000
        assert times[-1] - times[-2] >= 0.017 - 1e-9
    assert sum(map(len, readings)) <= 54
    assert clock.perf_counter() < 2.20


def test_matcher_hsv_matches_reference_on_textured_images():
    from random import Random

    from PIL import ImageColor

    rng = Random(2026)
    for color in ("red", "blue", "yellow", "green", "magenta"):
        matches = video_seek._matcher(color)
        hue = ImageColor.getcolor(color, "HSV")[0]
        for stripe in range(8):
            pic = Image.frombytes("RGB", (64, 64), rng.randbytes(64 * 64 * 3))
            pic.paste(color, (0, 0, stripe, 64))
            hits = sum(
                n for n, (h, s, v) in pic.convert("HSV").getcolors(4096)
                if s >= 90 and v >= 65 and min(abs(h - hue), 256 - abs(h - hue)) <= 11
            )
            assert matches(pic) == (hits >= 4096 * 0.10)


@pytest.mark.parametrize("region", [
    (119, 3, 214, 237), (5, 8, 261, 73), (19, 17, 77, 510), (3, 4, 802, 461), (0, 0, 1280, 720),
])
def test_direct_sample_preserves_thumbnail_pixels(region):
    from random import Random

    frame = Image.frombytes("RGB", (1280, 720), Random(73).randbytes(1280 * 720 * 3))
    expected = frame.crop(region)
    expected.thumbnail((64, 64), Image.Resampling.BOX)
    first = video_seek._sample(frame, region, None)
    assert first == expected
    assert video_seek._sample(frame, region, first.size) == expected


@pytest.mark.parametrize("delayed", [False, True])
def test_capture_overlap_preserves_confirmation_deadlines(player, monkeypatch, clock, delayed):
    desktop = player.desktop
    execute = player.executor.execute
    observe = desktop.observe
    clicks = []
    ages = []

    def click(*args, **kwargs):
        clicks.append(clock.perf_counter())
        ages.append([])
        return execute(*args, **kwargs)

    def capture(*_):
        age = clock.perf_counter() - clicks[-1]
        ages[-1].append(age)
        clock.sleep(0.010)
        late = delayed and len(clicks) == 2 and age < 0.010
        scene = len(clicks) - int(late)
        return Image.new("RGB", (220, 100), "green" if scene % 2 else "blue")

    def refresh(**kwargs):
        if desktop.calls:
            clock.sleep(0.015)
        return observe(**kwargs)

    monkeypatch.setattr(player.executor, "execute", click)
    monkeypatch.setattr(workspace, "window_pixels", capture)
    monkeypatch.setattr(desktop, "observe", refresh)
    assert seek(player, step_s=5)["status"] == "not_found"
    assert len(ages) == 4
    assert ages[1][0] == pytest.approx(0.004)
    if delayed:
        assert ages[1][1] >= 0.065 - 1e-9
        assert len(ages[1]) == 3
        assert ages[2][0] == pytest.approx(0.012)
        assert ages[3][0] == pytest.approx(0.012)
    else:
        assert ages[3] == pytest.approx([0.004, 0.029])
    assert all(times[-1] >= 0.029 - 1e-9 for times in ages)


@pytest.mark.parametrize("step, expected", [("0.8", 0.8), ("auto", "auto")])
def test_seek_command_step(player, step, expected):
    command, = parse_batch([f"seek_color red 20 {step} 10 206 90 20 10 180 80"])
    assert command.args["step_s"] == expected
    result = seek(player, **command.args)
    assert result["found"] and result["samples"] == 11
    assert player.desktop.reads == 22
    if step == "auto":
        assert "aproximada" in result["detail"]
        assert result["time_s"] == pytest.approx(20 * 84 / 196)


@pytest.mark.parametrize("width", [2, 3, 10, 48, 49, 50, 197, 1000])
def test_auto_grid_interleaves_unique_interior_pixels(width):
    positions = video_seek._positions((1100, 100), (10, 10 + width, 90), (0, 0, 50, 50), 35, "auto")
    assert len(positions) == len(set(positions)) == min(48, width - 1)
    ordered = sorted(positions)
    assert 10 < ordered[0] <= ordered[-1] < 10 + width
    assert positions == ordered[::2] + ordered[1::2]


@pytest.mark.parametrize("hit", [True, False])
def test_auto_second_pass(player, monkeypatch, hit):
    reads = []

    def capture(*_):
        x = player.desktop.calls[-1][2] + 290
        reads.append(x)
        return Image.new("RGB", (220, 100), "yellow" if hit and x == 8 else "blue")

    monkeypatch.setattr(workspace, "window_pixels", capture)
    result = seek(player, step_s="auto", bar=(10, 206, 90), color="yellow")
    expected = list(range(4, 196, 8)) + ([8] if hit else list(range(8, 196, 8)))
    assert [call[2] + 290 for call in player.desktop.calls] == expected
    assert reads == [x for x in expected for _ in range(2)]
    assert result["samples"] == (25 if hit else 48)
    assert result["status"] == ("found" if hit else "not_found")
    if hit:
        assert result["time_s"] == pytest.approx(20 * 8 / 196)
    else:
        assert "entre elas" in result["detail"]


def test_auto_stop_before_second_pass(player, monkeypatch):
    stop = player.executor.batch_stop = threading.Event()
    original = player.desktop.observe

    def refresh(**kwargs):
        if len(player.desktop.calls) == 24:
            stop.set()
        return original(**kwargs)

    monkeypatch.setattr(player.desktop, "observe", refresh)
    result = seek(player, step_s="auto", color="yellow")
    assert result["status"] == "interrupted"
    assert len(player.desktop.calls) == 24
