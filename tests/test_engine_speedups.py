"""Latency wins for the popup's OpenCode engine: prompt-time pre-observation + `-f` attachments."""

from __future__ import annotations

import os
from types import SimpleNamespace

from bemtevi.config import Config
from bemtevi.engines import (
    bemtevi_mode_prompt,
    bemtevi_mode_prompt_with_observation,
    build_opencode_command,
)

SUMMARY = (
    "image: 1280x720px\n"
    "foreground: 'Bloco de Notas' [notepad.exe]\n"
    "#1 Edit 'nota.txt' img=(20,30)-(200,60)"
)
FAKE_JPEG = b"\xff\xd8\xff\xe0fakejpeg"


# ---------------------------------------------------------------------------
# prompt + command builders
# ---------------------------------------------------------------------------

def test_bemtevi_prompt_with_initial_observation_is_single_line_and_eager():
    base = bemtevi_mode_prompt("jogar")
    assert "[TELA INICIAL JÁ ANEXADA]" not in base
    assert base.endswith("Pedido do usuário: jogar")

    prompt = bemtevi_mode_prompt_with_observation("jogar", SUMMARY)
    assert prompt.startswith(base)  # old contract + request preserved
    assert "\n" not in prompt
    assert "[TELA INICIAL JÁ ANEXADA]" in prompt
    assert "Comece direto com bemtevi_act usando coordenadas em pixels da imagem anexada" in prompt
    assert "NÃO chame bemtevi_observe primeiro" in prompt
    assert (
        "OBSERVAÇÃO INICIAL: image: 1280x720px foreground: 'Bloco de Notas' [notepad.exe] "
        "#1 Edit 'nota.txt' img=(20,30)-(200,60)"
    ) in prompt
    # optional-arg form matches the helper; empty observation keeps the old prompt untouched
    assert bemtevi_mode_prompt("jogar", initial_obs=SUMMARY) == prompt
    assert bemtevi_mode_prompt_with_observation("jogar", "  \n ") == base
    assert bemtevi_mode_prompt("jogar", initial_obs="") == base


def test_build_opencode_command_attaches_files_before_double_dash(tmp_path):
    f1 = str(tmp_path / "preobs_abc.jpg")
    f2 = str(tmp_path / "extra.png")
    cmd = build_opencode_command(
        "opencode", "olá", session_id="ses_123", cwd=r"C:\proj", agent="build",
        pure=False, variant="low", files=[f1, f2],
    )
    assert cmd[:4] == ["opencode", "run", "--format", "json"]
    assert cmd[cmd.index("--variant") + 1] == "low"
    assert cmd[cmd.index("--session") + 1] == "ses_123"
    assert cmd[cmd.index("--dir") + 1] == r"C:\proj"
    assert cmd[cmd.index("--agent") + 1] == "build"
    assert cmd.index("--session") < cmd.index("--dir") < cmd.index("--agent") < cmd.index("-f") < cmd.index("--")
    first = cmd.index("-f")
    second = cmd.index("-f", first + 1)
    assert cmd[first + 1] == f1 and cmd[second + 1] == f2
    # `--` is required: without it yargs' `-f` array swallows the positional message as a file.
    assert cmd[second + 2:] == ["--", "olá"]

    # Old calls without pre-observation are unchanged.
    assert build_opencode_command("opencode", "olá") == ["opencode", "run", "--pure", "--format", "json", "olá"]
    assert build_opencode_command("opencode", "olá", cwd=r"C:\proj") == [
        "opencode", "run", "--pure", "--format", "json", "--dir", r"C:\proj", "olá",
    ]
    assert build_opencode_command("opencode", "olá", files=[]) == build_opencode_command("opencode", "olá")
    assert build_opencode_command("opencode", "olá", files=["", "  "]) == build_opencode_command("opencode", "olá")
    assert build_opencode_command("opencode", "olá", continue_last=True, files=None) == [
        "opencode", "run", "--pure", "--format", "json", "--continue", "olá",
    ]

    # Dash-leading message with files keeps a single separator.
    dashed = build_opencode_command("opencode", "-x", files=[f1])
    assert dashed[-4:] == ["-f", f1, "--", "-x"]
    assert dashed.count("--") == 1


def test_opencode_preobserve_config_default_merges_for_existing_configs():
    assert Config().get("popup.opencode_preobserve") is True
    assert Config({"popup": {"opencode_variant": "low"}}).get("popup.opencode_preobserve") is True
    assert Config({"popup": {"opencode_preobserve": False}}).get("popup.opencode_preobserve") is False


# ---------------------------------------------------------------------------
# popup _start_engine pre-observation
# ---------------------------------------------------------------------------

class _RecordingDesktop:
    def __init__(self, obs=None, exc: Exception | None = None):
        self.calls: list[dict] = []
        self.obs = obs
        self.exc = exc

    def observe(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc is not None:
            raise self.exc
        return self.obs


def _obs(summary: str = SUMMARY, image: bytes | None = FAKE_JPEG):
    return SimpleNamespace(image=image, text_summary=lambda: summary)


def _make_popup(tmp_path, monkeypatch, *, desktop=None, cfg_data=None):
    from bemtevi import popup as popup_mod

    captured: dict = {"runs": []}

    class FakeRun:
        def __init__(self, cmd, parser, *, cwd=None, on_event=None, env_extra=None):
            self.cmd = list(cmd)
            self.parser = parser
            self.cwd = cwd
            self.on_event = on_event
            self.env_extra = dict(env_extra or {})
            self.started = False
            captured["runs"].append(self)

        def start(self):
            self.started = True

    monkeypatch.setattr(popup_mod, "find_exe", lambda name: f"{name}.exe")
    monkeypatch.setattr(
        popup_mod, "prepare_opencode_engine", lambda cfg, planner=None: {"XDG_CONFIG_HOME": str(tmp_path / "xdg")},
    )
    monkeypatch.setattr(popup_mod, "EngineRun", FakeRun)
    monkeypatch.setattr(popup_mod, "data_dir", lambda: tmp_path)

    p = object.__new__(popup_mod.PopupChat)
    p.cfg = Config(cfg_data or {})
    p.cwd = str(tmp_path)
    p.planner = "opencode-go:deepseek-v4.1-flash"
    p.oc_session = None
    p.oc_continue = False
    p.hermes_session = None
    p.hermes_home = ""
    p.hermes_profile = ""
    p.expanded = False
    p.mini = False
    p.busy = False
    p._caption = None
    p._caption_begin = lambda: None
    p._set_status = lambda *a, **k: None
    p._add_chip = lambda *a, **k: captured.setdefault("chips", []).append(a)
    p._sync_buttons = lambda: None
    p._finish_busy = lambda: None
    p._context_summary = lambda *a, **k: "OpenCode"
    p._refresh_hermes_profile = lambda *a, **k: (None, "")
    p.rt = SimpleNamespace(desktop=desktop) if desktop is not None else None
    return p, captured


def test_popup_opencode_preobserves_and_attaches_screenshot(tmp_path, monkeypatch):
    desk = _RecordingDesktop(_obs())
    p, captured = _make_popup(
        tmp_path, monkeypatch, desktop=desk,
        cfg_data={"capture": {"max_width": 1024, "max_elements": 77}, "safety": {"private": False}},
    )
    p._start_engine("opencode", "abre o bloco de notas")

    assert desk.calls == [{
        "private": False,
        "include_image": True,
        "include_elements": True,
        "max_width": 1024,
        "max_elements": 77,
    }]
    cache = tmp_path / "cache"
    saved = sorted(cache.glob("preobs_*.jpg"))
    assert len(saved) == 1
    assert saved[0].read_bytes() == FAKE_JPEG

    run = captured["runs"][0]
    assert run.started is True
    cmd = run.cmd
    assert cmd.count("-f") == 1
    assert cmd[cmd.index("-f") + 1] == str(saved[0])
    assert cmd[-2] == "--"
    prompt = cmd[-1]
    assert "\n" not in prompt
    assert prompt.startswith(bemtevi_mode_prompt("abre o bloco de notas"))
    assert "[TELA INICIAL JÁ ANEXADA]" in prompt
    assert "Comece direto com bemtevi_act" in prompt and "NÃO chame bemtevi_observe primeiro" in prompt
    assert (
        "OBSERVAÇÃO INICIAL: image: 1280x720px foreground: 'Bloco de Notas' [notepad.exe] "
        "#1 Edit 'nota.txt' img=(20,30)-(200,60)"
    ) in prompt
    assert run.env_extra["XDG_CONFIG_HOME"] == str(tmp_path / "xdg")


def test_private_popup_does_not_stage_screens_or_summaries_in_cli_arguments(tmp_path, monkeypatch):
    desk = _RecordingDesktop(_obs())
    p, captured = _make_popup(
        tmp_path, monkeypatch, desktop=desk,
        cfg_data={"popup": {"opencode_preobserve": True}, "safety": {"private": True}},
    )
    p._start_engine("opencode", "revisar")
    assert desk.calls == [] and not list(tmp_path.rglob("preobs_*.jpg"))
    cmd = captured["runs"][0].cmd
    assert "-f" not in cmd and "OBSERVAÇÃO INICIAL" not in cmd[-1]


def test_popup_preobs_skipped_when_disabled_missing_rt_or_failure(tmp_path, monkeypatch):
    base_prompt = bemtevi_mode_prompt("jogar")

    # disabled by config
    desk = _RecordingDesktop(_obs())
    p, captured = _make_popup(
        tmp_path, monkeypatch, desktop=desk, cfg_data={"popup": {"opencode_preobserve": False}},
    )
    p._start_engine("opencode", "jogar")
    assert desk.calls == []
    cmd = captured["runs"][0].cmd
    assert "-f" not in cmd and "--" not in cmd
    assert cmd[-1] == base_prompt

    # no runtime/desktop (old tests / headless): skip
    p2, captured2 = _make_popup(tmp_path, monkeypatch, desktop=None)
    p2._start_engine("opencode", "jogar")
    cmd2 = captured2["runs"][0].cmd
    assert "-f" not in cmd2 and cmd2[-1] == base_prompt

    # observation raises -> fall back to the old prompt/flow, no file
    desk3 = _RecordingDesktop(exc=RuntimeError("capture boom"))
    p3, captured3 = _make_popup(tmp_path, monkeypatch, desktop=desk3)
    p3._start_engine("opencode", "jogar")
    assert len(desk3.calls) == 1
    cmd3 = captured3["runs"][0].cmd
    assert "-f" not in cmd3 and cmd3[-1] == base_prompt
    assert not (tmp_path / "cache").exists() or not list((tmp_path / "cache").glob("preobs_*.jpg"))

    # observation without an image (or summary) -> old behavior
    desk4 = _RecordingDesktop(_obs(image=None))
    p4, captured4 = _make_popup(tmp_path, monkeypatch, desktop=desk4)
    p4._start_engine("opencode", "jogar")
    cmd4 = captured4["runs"][0].cmd
    assert "-f" not in cmd4 and cmd4[-1] == base_prompt


def test_popup_preobs_skipped_outside_bemtevi_mode_and_non_opencode(tmp_path, monkeypatch):
    # opencode_mode_bemtevi = false (no bemtevi tools/plugin loaded)
    desk = _RecordingDesktop(_obs())
    p, captured = _make_popup(
        tmp_path, monkeypatch, desktop=desk, cfg_data={"popup": {"opencode_mode_bemtevi": False}},
    )
    p._start_engine("opencode", "jogar")
    assert desk.calls == []
    cmd = captured["runs"][0].cmd
    assert "-f" not in cmd and "--" not in cmd and cmd[-1] == bemtevi_mode_prompt("jogar")

    # non-opencode engines never pre-observe or attach files
    desk_h = _RecordingDesktop(_obs())
    p2, captured2 = _make_popup(tmp_path, monkeypatch, desktop=desk_h)
    p2._start_engine("hermes", "jogar")
    assert desk_h.calls == []
    cmd_h = captured2["runs"][0].cmd
    assert cmd_h[0] == "hermes.exe" and "-f" not in cmd_h


def test_windows_batch_shim_is_unwrapped_to_real_opencode_exe(tmp_path):
    """npm .cmd shims re-parse %* through cmd.exe (quotes/& in preobs prompts break); we call the .exe."""
    import sys

    import pytest

    if sys.platform != "win32":
        pytest.skip("shim só existe no Windows")
    from bemtevi.engines import _unwrap_windows_shim

    exe = tmp_path / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    shim = tmp_path / "opencode.cmd"
    shim.write_text(
        '@ECHO off\r\nSET dp0=%~dp0\r\n"%dp0%\\node_modules\\opencode-ai\\bin\\opencode.exe"   %*\r\n',
        encoding="utf-8",
    )
    assert _unwrap_windows_shim(str(shim)) == str(exe)
    # Missing target or non-batch path: keep original untouched.
    assert _unwrap_windows_shim(str(exe)) == str(exe)
    other = tmp_path / "missing.cmd"
    other.write_text('"%dp0%\\nope.exe" %*', encoding="utf-8")
    assert _unwrap_windows_shim(str(other)) == str(other)


def test_popup_preobs_cleans_old_screenshots_keeping_last_four(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    old_files = []
    for i in range(6):
        f = cache / f"preobs_old{i}.jpg"
        f.write_bytes(b"old")
        os.utime(f, (1000 + i, 1000 + i))
        old_files.append(f)
    unrelated = cache / "keep.jpg"
    unrelated.write_bytes(b"x")
    other = cache / "other.txt"
    other.write_bytes(b"y")

    desk = _RecordingDesktop(_obs())
    p, _captured = _make_popup(tmp_path, monkeypatch, desktop=desk)
    p._start_engine("opencode", "jogar")

    remaining = sorted(p.name for p in cache.glob("preobs_*.jpg"))
    # 6 old + 1 new = 7 -> 3 oldest removed; 3 newest old + the new screenshot kept
    assert len(remaining) == 4
    assert old_files[0].name not in remaining
    assert old_files[1].name not in remaining
    assert old_files[2].name not in remaining
    assert old_files[3].name in remaining and old_files[4].name in remaining and old_files[5].name in remaining
    new_files = [p for p in cache.glob("preobs_*.jpg") if p.name not in {f.name for f in old_files}]
    assert len(new_files) == 1 and new_files[0].read_bytes() == FAKE_JPEG
    assert unrelated.exists() and other.exists()
