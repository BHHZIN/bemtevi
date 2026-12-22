"""User-selectable speed profiles (fast / normal / slow) for desktop actions and captions.

``speed.profile`` in config.toml selects the preset. Action modules (``core.act``, ``core.executor``)
resolve it live on every action, and the MCP bridge syncs the profile from config.toml on each tool
call, so changing the speed in the popup UI takes effect on the very next command.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

ORDER = ("fast", "normal", "slow")

_ALIASES = {
    "fast": "fast", "rapido": "fast", "rápido": "fast", "rapida": "fast", "rápida": "fast",
    "turbo": "fast", "max": "fast", "maximum": "fast", "1": "fast",
    "normal": "normal", "medio": "normal", "médio": "normal", "medium": "normal", "default": "normal", "2": "normal",
    "slow": "slow", "lento": "slow", "lenta": "slow", "devagar": "slow", "cuidadoso": "slow", "3": "slow",
}

_DISPLAY = {"fast": "Fast", "normal": "Normal", "slow": "Slow"}
_PILL = {"fast": "Fast", "normal": "Normal", "slow": "Slow"}


@dataclass(frozen=True)
class SpeedProfile:
    name: str
    move_pace: float = 1.0        # pointer glide / cursor overlay / drag speed
    type_scale: float = 1.0       # multiplier over safety.type_interval_ms
    click_hold_ms: float = 12.0
    click_gap_ms: float = 45.0    # pause between the clicks of a double click
    drag_pace: float = 1.0
    drag_pause_ms: float = 20.0
    scroll_start_ms: float = 12.0
    scroll_step_ms: float = 16.0
    key_hold_ms: float = 18.0
    key_gap_ms: float = 4.0
    caption_scale: float = 1.0    # typewriter chars/s multiplier
    catchup_scale: float = 1.0    # catch-up chars/s multiplier
    dwell_scale: float = 1.0      # caption duration multiplier after finish


PROFILES: dict[str, SpeedProfile] = {
    # The tuned Skydive-fast values: identical to the previous hard-coded timings.
    "fast": SpeedProfile(name="fast"),
    # Human-like, still fluid: ~1.45x cursor/drag, 22 ms/char typing, calmer captions.
    "normal": SpeedProfile(
        name="normal",
        move_pace=1.45,
        type_scale=1.8,
        click_hold_ms=18.0,
        click_gap_ms=65.0,
        drag_pace=1.45,
        drag_pause_ms=30.0,
        scroll_start_ms=20.0,
        scroll_step_ms=26.0,
        key_hold_ms=26.0,
        key_gap_ms=6.0,
        caption_scale=0.82,
        catchup_scale=0.65,
        dwell_scale=1.0,
    ),
    # Deliberate demonstration pace: ~2x cursor/drag, 36 ms/char typing, slower scroll/keys/captions.
    "slow": SpeedProfile(
        name="slow",
        move_pace=2.0,
        type_scale=3.0,
        click_hold_ms=30.0,
        click_gap_ms=90.0,
        drag_pace=2.0,
        drag_pause_ms=45.0,
        scroll_start_ms=30.0,
        scroll_step_ms=42.0,
        key_hold_ms=38.0,
        key_gap_ms=10.0,
        caption_scale=0.62,
        catchup_scale=0.45,
        dwell_scale=1.15,
    ),
}

_active: SpeedProfile = PROFILES["fast"]
_disk_cache: tuple[Any, str] | None = None


def normalize(name: Any) -> str:
    """Map user input/aliases ('rápido', 'medium', 'lento', ...) to 'fast' | 'normal' | 'slow'."""
    key = str(name or "").strip().lower()
    return _ALIASES.get(key, "fast")


def get(name: Any) -> SpeedProfile:
    return PROFILES[normalize(name)]


def display_name(name: Any) -> str:
    return _DISPLAY[normalize(name)]


def short_label(name: Any) -> str:
    return _PILL[normalize(name)]


def resolve(cfg: Any = None) -> SpeedProfile:
    """Profile selected by ``speed.profile`` in a Config (defaults to fast)."""
    name = "fast"
    if cfg is not None:
        try:
            name = cfg.get("speed.profile", "fast")
        except Exception:
            name = "fast"
    return get(name)


def set_active(profile: SpeedProfile | str) -> SpeedProfile:
    """Set the process-wide profile consulted by the low-level act primitives."""
    global _active
    _active = profile if isinstance(profile, SpeedProfile) else get(profile)
    return _active


def active() -> SpeedProfile:
    return _active


def sync_from_disk(cfg: Any, *, path: Any = None) -> str:
    """Refresh ``cfg``'s speed.profile from config.toml when the file changed (cheap stat cache).

    Long-lived helper processes (the MCP bridge of an OpenCode/Hermes turn) keep their Config in
    memory; this lets a speed change made in the popup apply to the very next tool call.
    """
    global _disk_cache
    try:
        if path is None:
            from ..config import config_path

            path = config_path()
        st = path.stat()
        key = (str(path), int(st.st_mtime_ns), int(st.st_size))
        if _disk_cache is None or _disk_cache[0] != key:
            import tomllib

            data = tomllib.loads(path.read_text(encoding="utf-8"))
            sp = data.get("speed") if isinstance(data, dict) else None
            prof = normalize((sp or {}).get("profile") if isinstance(sp, dict) else "fast")
            _disk_cache = (key, prof)
        prof = _disk_cache[1]
    except Exception:
        return normalize(cfg.get("speed.profile", "fast") if cfg is not None else "fast")
    try:
        if cfg is not None and normalize(cfg.get("speed.profile", "fast")) != prof:
            cfg.set("speed.profile", prof)
    except Exception:
        pass
    return prof
