import ctypes

import pytest

from bemtevi.core import monitor_pen as pen


def test_capability_never_confuses_available_api_with_independence():
    capability = pen.monitor_pen_capability()
    assert isinstance(capability.available, bool)
    assert not capability.independent


def test_pen_packet_contains_full_sized_pointer_union_and_pressure():
    packet = pen.pen_packet((12, 43), pen.POINTER_DOWN | pen.POINTER_INRANGE | pen.POINTER_INCONTACT)
    assert packet.type == pen.PT_PEN
    assert packet.penInfo.pointerInfo.pointerType == pen.PT_PEN
    assert packet.penInfo.pointerInfo.pointerId == 0
    assert (packet.penInfo.pointerInfo.ptPixelLocation.x, packet.penInfo.pointerInfo.ptPixelLocation.y) == (12, 43)
    assert packet.penInfo.pressure == 512
    assert ctypes.sizeof(pen._PointerData) >= ctypes.sizeof(pen._TouchInfo)
    assert pen.pen_packet((12, 43), pen.POINTER_UP).penInfo.pressure == 0


def test_gesture_maps_virtual_origin_and_releases():
    frames = []
    pen.pen_gesture([(-140, 15), (-110, 25)], (-200, 0, 0, 100), (-160, 5, -90, 50), (-200, 0),
                    emit=lambda p, f: frames.append((p, f)), guard=lambda: None, pause=lambda _: None)
    assert frames == [
        ((60, 15), pen.POINTER_DOWN | pen.POINTER_INRANGE | pen.POINTER_INCONTACT),
        ((90, 25), pen.POINTER_UPDATE | pen.POINTER_INRANGE | pen.POINTER_INCONTACT),
        ((90, 25), pen.POINTER_UP),
    ]


def test_outside_fixture_refused_before_sending_a_down():
    frames = []
    with pytest.raises(pen.PenProbeDenied, match="leaves"):
        pen.pen_gesture([(15, 15), (60, 60)], (0, 0, 100, 100), (0, 0, 40, 40), (0, 0),
                        emit=lambda p, f: frames.append((p, f)), guard=lambda: None, pause=lambda _: None)
    assert not frames


def test_cancel_uses_last_accepted_position_and_never_replays():
    frames = []

    def emit(point, flags):
        if flags & pen.POINTER_UPDATE:
            raise OSError("interrupted")
        frames.append((point, flags))

    with pytest.raises(OSError, match="interrupted"):
        pen.pen_gesture([(5, 5), (8, 8)], (0, 0, 10, 10), (0, 0, 10, 10), (0, 0), emit=emit,
                        guard=lambda: None, pause=lambda _: None)
    assert frames == [((5, 5), pen.POINTER_DOWN | pen.POINTER_INRANGE | pen.POINTER_INCONTACT),
                      ((5, 5), pen.POINTER_UP | pen.POINTER_CANCELED)]


def test_monitor_pen_lab_denies_unscoped_input_without_loading_native_api(monkeypatch):
    def forbidden_api():
        pytest.fail("Native API loaded before the lab was validated")

    monkeypatch.setattr(pen, "_pen_api", forbidden_api)
    with pytest.raises(pen.PenProbeDenied):
        pen.MonitorPenLab(0, 0)


def test_creation_probe_denies_unscoped_input_without_loading_native_api(monkeypatch):
    def forbidden_api():
        pytest.fail("Native API loaded before the private desktop was validated")

    monkeypatch.setattr(pen, "_pen_api", forbidden_api)
    with pytest.raises(pen.PenProbeDenied):
        pen.probe_device_creation(0, 0)
