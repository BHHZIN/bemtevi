"""Short spoken replies using Windows SAPI (offline, no key). Off by default (voice.speak_replies)."""

from __future__ import annotations

import re
import threading


def _clean(text: str) -> str:
    t = re.sub(r"[*_`#>\[\]]", "", text or "")
    t = re.sub(r"https?://\S+", "link", t)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > 280:
        t = t[:277].rsplit(" ", 1)[0] + "…"
    return t


def _speak_worker(text: str, voice: str = "") -> None:
    try:
        import pythoncom  # type: ignore[import-not-found]
        import win32com.client  # type: ignore[import-not-found]

        pythoncom.CoInitialize()
        sapi = win32com.client.Dispatch("SAPI.SpVoice")
        if voice:
            for token in sapi.GetVoices():
                if voice.lower() in str(token.GetDescription()).lower():
                    sapi.Voice = token
                    break
        sapi.Speak(text, 1)  # async
    except Exception:
        try:
            import subprocess

            safe = text.replace("'", "''")
            ps = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Speak('{safe}')"
            )
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps])
        except Exception:
            pass


def speak(text: str, voice: str = "") -> None:
    """Speak text asynchronously (non-blocking)."""
    t = _clean(text)
    if not t:
        return
    threading.Thread(target=_speak_worker, args=(t, voice), name="bemtevi-tts", daemon=True).start()
