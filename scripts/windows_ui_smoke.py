"""Open each installed Tk entry point without showing a window or enabling input."""

import os
import sys
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

from bemtevi.config import Config
from bemtevi.console import ConsoleApp
from bemtevi.integrations import bundled_launcher
from bemtevi.onboard import SetupApp
from bemtevi.popup import PopupChat


class HiddenRoot(tk.Tk):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.withdraw()


def close(root):
    for job in root.tk.call("after", "info"):
        root.after_cancel(job)
    root.destroy()


def main():
    if not bundled_launcher(gui=True) or not sys.flags.isolated or not os.environ.get("BEMTEVI_HOME"):
        raise RuntimeError("only run from verify_windows.py in a temporary installation")
    assert Path(sys.executable).parent == bundled_launcher().parent
    # A UI-only smoke test must not start a signed-in CLI or leave a
    # background model catalog process holding the temporary profile open.
    with patch.object(tk, "Tk", HiddenRoot), patch("bemtevi.onboard.catalog_ids", return_value=[]):
        setup = SetupApp(config=Config())
        try:
            for index, _ in enumerate(setup.steps):
                setup._show_step(index)
                setup.root.update_idletasks()
            assert len(setup._step_frames) == 5
            setup._show_step(setup.steps.index("model"))
            for provider in ("openai", "anthropic", "codex", "claude-code"):
                setup._select_preset(provider)
                setup.root.update_idletasks()
                assert setup._chosen_planner().startswith(provider + ":")
                assert bool(setup.key_box.winfo_manager()) == (provider in ("openai", "anthropic"))
                assert bool(setup.login_button.winfo_manager()) == (provider in ("codex", "claude-code"))
                assert setup.key_entry.cget("show")
        finally:
            close(setup.root)
        history = ConsoleApp()
        try:
            history.root.update_idletasks()
            assert history.runs_lb.winfo_exists()
        finally:
            close(history.root)
        chat = PopupChat(Config(), engine="hermes", fake=True, no_hooks=True, no_listen=True,
                         no_activate=True, expanded=True, mute=True)
        chat._setup_tk()
        try:
            chat.root.update_idletasks()
            assert chat._conversation.idle and len(chat._conversation.suggestions) == 3
            assert not chat.entry.get("1.0", "end-1c") and chat._composer.winfo_manager()
            assert chat._ensure_confirm_win().state() == "withdrawn"
        finally:
            chat._closed = True
            close(chat.root)
    print("Installed GUI OK | onboarding | history | popup | confirmation")


if __name__ == "__main__":
    main()
