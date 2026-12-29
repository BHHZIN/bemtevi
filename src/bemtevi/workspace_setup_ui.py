"""Local selection of an exact independent agent window and fast snapshots."""
from __future__ import annotations

import os
import queue
import tempfile
import threading
from pathlib import Path

from . import ui
from .config import Config, dumps_toml
from .core.winapi import window_pid
from .core.workspace import workspace_windows
from .ui import tr3 as T


def available_windows():
    from .core.background import _winui_content_window

    choices = []
    for window in workspace_windows():
        pid = window_pid(window.hwnd)
        if pid:
            selector = f"hwnd:{window.hwnd}:pid:{pid}"
            limited_drag = _winui_content_window(window.hwnd)
            choices.append((f"{window.title} · {window.process}", selector, limited_drag))
    return choices


def apply_workspace_setup(selector: str, *, authorized: bool, blender_executable: Path | None = None) -> Config:
    if not authorized:
        raise ValueError(T("Autorize o controle da janela.", "Authorize control of the window.", "Autoriza el control de la ventana."))
    choice = next((row for row in available_windows() if row[1] == selector), None)
    if choice is None:
        raise ValueError(T("A janela mudou. Atualize a lista.", "The window changed. Refresh the list.", "La ventana cambió. Actualiza la lista."))
    config = Config.load()
    config.set("desktop.workspace", selector)
    config.set("desktop.workspace_input", "auto")
    if blender_executable is not None:
        config.set("desktop.blender_executable", str(blender_executable))
    config.set("desktop.allow_legacy_global_touch", False)
    config.set("stream.mcp_continuous", True)
    config.path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=config.path.parent, delete=False) as file:
        staging = Path(file.name)
        file.write(dumps_toml(config.data).encode("utf-8"))
    try:
        os.replace(staging, config.path)
    finally:
        staging.unlink(missing_ok=True)
    return config


def preferred_managed_rect():
    """Prefer an available secondary monitor for explicitly opened agent apps."""
    if os.name != "nt":
        return None
    try:
        import win32api

        for monitor, _, _ in win32api.EnumDisplayMonitors():
            info = win32api.GetMonitorInfo(monitor)
            if info["Flags"] & 1:
                continue
            l, t, r, b = info["Work"]
            w, h = min(1160, r-l-40), min(940, b-t-40)
            if w < 480 or h < 360:
                continue
            x, y = l + (r-l-w)//2, t + (b-t-h)//2
            return x, y, x+w, y+h
    except (OSError, RuntimeError):
        pass
    return None


class WorkspaceSetup:
    def __init__(self, root, *, on_saved=None):
        import tkinter as tk

        self.root = root
        self.on_saved = on_saved
        self.rows = []
        self.selected = ""
        self.authorized = tk.BooleanVar(value=False)
        self.c = ui.palette(Config.load().get("ui.theme", "midnight"))
        c = self.c
        root.title(T("Janela do agente", "Agent window", "Ventana del agente"))
        root.configure(bg=c["BG"])
        root.minsize(470, 345)
        panel = tk.Frame(root, bg=c["PANEL"], padx=20, pady=16)
        panel.pack(fill="both", expand=True, padx=14, pady=14)
        tk.Label(panel, text=T("Cursor independente", "Independent cursor", "Cursor independiente"),
                 bg=c["PANEL"], fg=c["FG"], font=("Segoe UI", 12, "bold")).pack(anchor="w")
        self._note(panel, T("Escolha uma janela. O Bemtevi seleciona a entrada independente disponível.",
                            "Choose a window. Bemtevi selects the available independent input.",
                            "Elige una ventana. Bemtevi selecciona la entrada independiente disponible.")).pack(fill="x", pady=(4, 8))
        self.listbox = tk.Listbox(panel, height=5, bg=c["PANEL2"], fg=c["FG"], exportselection=False,
                                 selectbackground=c["ACCENT"], selectforeground=c["ACCENT_FG"], relief="flat",
                                 highlightthickness=1, highlightbackground=c["BORDER"], highlightcolor=c["ACCENT"])
        self.listbox.pack(fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", self._selection_changed)
        self.status = self._note(panel, "")
        self.status.configure(height=3)
        self.status.pack(fill="x", pady=(4, 5))
        tk.Checkbutton(panel, text=T("Autorizo o controle independente da janela escolhida.",
                                     "I authorize independent control of the selected window.",
                                     "Autorizo el control independiente de la ventana seleccionada."),
                       variable=self.authorized, bg=c["PANEL"], fg=c["FG"], selectcolor=c["PANEL2"],
                       activebackground=c["PANEL"], activeforeground=c["FG"], anchor="w", wraplength=410,
                       justify="left", takefocus=True).pack(fill="x", pady=(3, 5))
        buttons = tk.Frame(panel, bg=c["PANEL"])
        buttons.pack(fill="x", pady=(7, 0))
        self._button(buttons, T("Atualizar", "Refresh", "Actualizar"), self.refresh).pack(side="left")
        self.browser_button = self._button(buttons, T("Novo navegador", "New browser", "Nuevo navegador"), self.open_browser)
        self.browser_button.pack(side="left", padx=(8, 0))
        self.blender_button = self._button(buttons, T("Blender…", "Blender…", "Blender…"), self.blender_menu)
        self.blender_button.pack(side="left", padx=(8, 0))
        self._button(buttons, T("Fechar", "Close", "Cerrar"), root.destroy).pack(side="left", padx=8)
        self._button(buttons, T("Vincular janela", "Bind window", "Vincular ventana"), self.save, primary=True).pack(side="right")
        root.bind("<Escape>", lambda _event: root.destroy())
        self.refresh()
        root.update_idletasks()
        root.minsize(max(470, root.winfo_reqwidth()), max(345, root.winfo_reqheight()))

    def _note(self, parent, text):
        import tkinter as tk

        return tk.Label(parent, text=text, bg=self.c["PANEL"], fg=self.c["DIM"], anchor="w", justify="left",
                        wraplength=410, font=("Segoe UI", 10))

    def _button(self, parent, text, command, *, primary=False):
        import tkinter as tk

        return tk.Button(parent, text=text, command=command, relief="flat", padx=10, pady=6, takefocus=True,
                         bg=self.c["ACCENT"] if primary else self.c["PANEL2"],
                         fg=self.c["ACCENT_FG"] if primary else self.c["FG"])

    def row(self):
        indices = self.listbox.curselection()
        return self.rows[indices[0]] if indices else None

    def refresh(self):
        previous = self.selected or Config.load().get("desktop.workspace", "")
        self.rows = available_windows()
        self.listbox.delete(0, "end")
        for i, row in enumerate(self.rows):
            self.listbox.insert("end", row[0])
            if row[1] == previous or len(self.rows) == 1:
                self.listbox.selection_set(i)
        self._selection_changed()

    def _selection_changed(self, *_):
        row = self.row()
        selector = row[1] if row else ""
        if selector != self.selected:
            self.authorized.set(False)
            self.selected = selector
        note = T("Selecione uma janela.", "Select a window.", "Selecciona una ventana.")
        if row and row[2]:
            note = T("Entrada independente. Esta superfície WinUI pode recusar arrastos por mensagens. O toque global está desativado.",
                     "Independent input. This WinUI surface may reject message-based drags. Global touch is disabled.",
                     "Entrada independiente. Esta superficie WinUI puede rechazar arrastres por mensajes. El toque global está desactivado.")
        elif row:
            note = T("Transporte independente automático para a janela selecionada.",
                     "Automatic independent transport for the selected window.",
                     "Transporte independiente automático para la ventana seleccionada.")
        self.status.config(text=note, fg=self.c["DIM"])

    def open_browser(self):
        from tkinter import simpledialog

        from .config import data_dir
        from .core.browser_cdp import launch_managed_browser

        url = simpledialog.askstring(T("Navegador do agente", "Agent browser", "Navegador del agente"),
                                     T("Página inicial (HTTP ou HTTPS)", "Initial page (HTTP or HTTPS)",
                                       "Página inicial (HTTP o HTTPS)"), parent=self.root)
        if not url or not url.strip():
            return
        self._launch_managed(lambda: launch_managed_browser(data_dir() / "managed-browsers", url.strip(),
                                                          window_rect=preferred_managed_rect()),
                             T("Abrindo navegador…", "Opening browser…", "Abriendo navegador…"))

    def blender_menu(self):
        import tkinter as tk

        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label=T("Novo projeto", "New project", "Nuevo proyecto"), command=self.open_blender)
        menu.add_command(label=T("Abrir projeto .blend…", "Open .blend project…", "Abrir proyecto .blend…"),
                         command=lambda: self.open_blender(existing=True))
        try:
            menu.tk_popup(self.blender_button.winfo_rootx(),
                          self.blender_button.winfo_rooty() + self.blender_button.winfo_height())
        finally:
            menu.grab_release()

    def open_blender(self, *, existing=False):
        from tkinter import filedialog

        from .config import data_dir
        from .core.blender_events import find_blender, launch_managed_blender

        configured = Config.load().get("desktop.blender_executable")
        try:
            exe = find_blender(Path(configured) if configured else None)
        except (RuntimeError, OSError, ValueError):
            selected = filedialog.askopenfilename(parent=self.root, title=T("Selecionar Blender", "Select Blender", "Seleccionar Blender"),
                                                  filetypes=[("Blender", "blender.exe")])
            if not selected:
                return
            try:
                exe = find_blender(Path(selected))
            except (RuntimeError, OSError, ValueError) as exc:
                self.status.config(text=str(exc), fg=self.c["ERR"])
                return
        project = None
        if existing:
            selected = filedialog.askopenfilename(parent=self.root,
                title=T("Abrir projeto Blender", "Open Blender project", "Abrir proyecto Blender"),
                filetypes=[("Blender", "*.blend")])
            if not selected:
                return
            project = Path(selected)
        self._launch_managed(lambda: launch_managed_blender(data_dir() / "managed-blenders", blender=exe,
                                                           project=project, window_rect=preferred_managed_rect()),
                             T("Abrindo Blender…", "Opening Blender…", "Abriendo Blender…"), blender_executable=exe)

    def _launch_managed(self, launch, status, *, blender_executable=None):
        self.browser_button.configure(state="disabled")
        self.blender_button.configure(state="disabled")
        self.status.config(text=status, fg=self.c["DIM"])
        results = queue.Queue(maxsize=1)

        def open_local():
            try:
                results.put((launch(), None))
            except (RuntimeError, ValueError, OSError) as exc:
                results.put((None, str(exc)))

        def finish():
            try:
                binding, error = results.get_nowait()
            except queue.Empty:
                self.root.after(80, finish)
                return
            self.browser_button.configure(state="normal")
            self.blender_button.configure(state="normal")
            if error:
                self.status.config(text=error, fg=self.c["ERR"])
                return
            self.selected = f"hwnd:{binding.hwnd}:pid:{binding.pid}"
            self.refresh()
            self.authorized.set(True)  # The local operator explicitly opened this managed browser.
            self.save(blender_executable=blender_executable)

        threading.Thread(target=open_local, daemon=True, name="bemtevi-managed-app").start()
        self.root.after(80, finish)

    def save(self, *, blender_executable=None):
        try:
            config = apply_workspace_setup(self.selected, authorized=self.authorized.get(), blender_executable=blender_executable)
        except (ValueError, OSError) as exc:
            self.status.config(text=str(exc), fg=self.c["ERR"])
            return
        if self.on_saved:
            self.on_saved(config)
        self.status.config(text=T("Janela vinculada. Reconecte um cliente MCP existente para usar a nova janela.",
                                  "Window bound. Reconnect an existing MCP client to use the new window.",
                                  "Ventana vinculada. Reconecta un cliente MCP existente para usar la nueva ventana."),
                           fg=self.c["OK"])


def open_workspace_setup_window(parent=None, *, on_saved=None):
    import tkinter as tk

    if parent is None:
        from .core.winapi import enable_dpi_awareness

        enable_dpi_awareness()
        ui.set_language(Config.load().get("ui.language", "pt"))
    window = ui.create_root() if parent is None else tk.Toplevel(parent)
    window.workspace_setup = WorkspaceSetup(window, on_saved=on_saved)
    if parent is None:
        window.mainloop()
    return window
