"""External coding-agent CLIs that bemtevi can drive (voice routing and shared setup helpers)."""

from __future__ import annotations

import shutil

AGENT_TARGETS = ("claude-code", "codex", "cursor")
AGENT_ALIASES = {
    "claude": "claude-code",
    "claude_code": "claude-code",
    "claude-code": "claude-code",
    "codex": "codex",
    "codex-cli": "codex",
    "cursor": "cursor",
    "cursor-agent": "cursor",
    "agent": "cursor",
}
AGENT_LABELS = {"claude-code": "Claude Code", "codex": "Codex", "cursor": "Cursor"}
AGENT_BINARIES = {
    "claude-code": ("claude",),
    "codex": ("codex",),
    "cursor": ("cursor-agent", "agent"),
}


def normalize_target(name: str | None) -> str | None:
    """Map aliases (claude, claude_code, cursor-agent...) to the canonical target name."""
    raw = str(name or "").strip().lower()
    if not raw:
        return None
    return AGENT_ALIASES.get(raw, raw)


def find_agent_exe(target: str, which=shutil.which) -> tuple[str | None, str]:
    """Return (executable path or None, human label) for a coding-agent CLI."""
    t = normalize_target(target) or str(target)
    label = AGENT_LABELS.get(t, t)
    for name in AGENT_BINARIES.get(t, ()):
        exe = which(name)
        if exe:
            return exe, label
    return None, label


def build_agent_command(
    target: str, exe: str, text: str, *, continue_latest: bool = True
) -> tuple[list[str], list[str] | None]:
    """Build the headless one-shot prompt command for a coding agent.

    Returns (primary_argv, fallback_argv). The fallback retries as a fresh session when continuing the
    latest conversation fails (e.g. first run in this directory).
    """
    t = normalize_target(target) or str(target)
    if t == "claude-code":
        # Claude Code headless: `claude -p [--continue] "<prompt>"`
        base = [exe, "-p"]
        fresh = base + [text]
        primary = base + (["--continue"] if continue_latest else []) + [text]
        return primary, (fresh if continue_latest else None)
    if t == "codex":
        # Codex CLI: `codex exec "<prompt>"`, resuming with `codex exec resume --last "<prompt>"`.
        fresh = [exe, "exec", text]
        primary = [exe, "exec", "resume", "--last", text] if continue_latest else fresh
        return primary, (fresh if continue_latest else None)
    if t == "cursor":
        # Cursor CLI headless: `cursor-agent -p [--continue] "<prompt>"`.
        base = [exe, "-p"]
        fresh = base + [text]
        primary = base + (["--continue"] if continue_latest else []) + [text]
        return primary, (fresh if continue_latest else None)
    raise ValueError(f"agente desconhecido: {target!r} (use claude-code, codex ou cursor)")


__all__ = [
    "AGENT_TARGETS", "AGENT_LABELS", "normalize_target", "find_agent_exe", "build_agent_command",
]
