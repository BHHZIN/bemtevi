"""Operator-owned task coordination and local pointer demonstrations."""
from __future__ import annotations

import threading
import time
from concurrent.futures import Future
from pathlib import Path, PureWindowsPath

from . import bar_ui, ui
from .ui import tr3 as T


def _worker(operation, *args, **kwargs):
    job = Future()

    def run():
        try:
            job.set_result(operation(*args, **kwargs))
        except Exception as exc:
            job.set_exception(exc)

    threading.Thread(target=run, daemon=False, name="bemtevi-agents-ui").start()
    return job


def _workspace_targets():
    from .core.winapi import window_pid
    from .core.workspace import workspace_windows

    targets = {}
    for win in workspace_windows():
        pid = window_pid(win.hwnd)
        if pid:
            targets[f"{win.hwnd}:{pid}"] = (win.hwnd, pid, PureWindowsPath(win.process).name, win.class_name)
    return targets


def _verify_target(target):
    hwnd, pid, _, _ = target
    if _workspace_targets().get(f"{hwnd}:{pid}") != target:
        raise ValueError("A janela foi fechada, substituída ou deixou a tela secundária.")
    return hwnd


def _replay(routine, target, stop, config):
    from .demonstrations import replay_routine

    hwnd = _verify_target(target)
    if stop.is_set():
        return 0
    return replay_routine(routine, hwnd, approved=True, stop=stop, config=config)


def _start_record(target, visible):
    from .demonstrations import DemonstrationRecorder

    hwnd = _verify_target(target)
    if not visible.is_set():
        return None
    recorder = DemonstrationRecorder(hwnd, indicator=visible.is_set)
    try:
        recorder.start()
        if visible.is_set():
            return recorder
    except Exception:
        recorder.cancel()
        raise
    recorder.cancel()
    return None


def _stop_record(recorder):
    return _routine_preview(recorder.stop())


def _routine_preview(routine):
    from .demonstrations import preview_routine

    return routine, preview_routine(routine)


def _load_routine(path):
    from .demonstrations import load_routine

    return _routine_preview(load_routine(path))


def _save_routine(routine, path):
    from .demonstrations import save_routine

    save_routine(routine, path)


def _agent_values(agent):
    states = {
        "idle": T("Disponível", "Idle"), "waiting": T("Em fila", "Queued"),
        "running": T("Executando", "Running"), "cancelling": T("Parando", "Stopping"),
        "cancelled": T("Cancelado", "Cancelled"), "failed": T("Falhou", "Failed"),
        "completed": T("Concluído", "Completed"), "stale": T("Observar de novo", "Observe again"),
    }
    position, size = agent.get("queue_position"), agent.get("queue_size")
    queue = f"{position}/{size}" if position and size else "—"
    window = f"{agent['hwnd']} · {agent['pid']}" if agent.get("hwnd") and agent.get("pid") else "—"
    total, done = agent.get("action_count", 0), agent.get("completed_actions", 0)
    progress = f"{done}/{total}" if total else "—"
    return agent["host"], window, states.get(agent["state"], "—"), queue, progress


def _configure(widget, **options):
    """Skip identical Tk updates during polling, including native button state changes."""
    changes = {k: v for k, v in options.items() if str(widget.cget(k)) != str(v)}
    if changes:
        widget.configure(**changes)


def _sync_rows(tree, rows):
    """Keep stable row IDs, selection, scroll and keyboard focus across refreshes."""
    current = list(tree.get_children())
    for iid in current[:]:
        if iid not in rows:
            tree.delete(iid)
            current.remove(iid)
    for index, (iid, values) in enumerate(rows.items()):
        if iid in current:
            if tuple(map(str, tree.item(iid, "values"))) != tuple(map(str, values)):
                tree.item(iid, values=values)
            old = current.index(iid)
            if old != index:
                tree.move(iid, "", index)
                current.insert(index, current.pop(old))
        else:
            tree.insert("", index, iid=iid, values=values)
            current.insert(index, iid)


class AgentsStudio:
    """Tk owns widgets and visibility; workers own DB operations and routine replay."""

    def __init__(self, window, *, theme="midnight", tab="agents", config=None):
        import tkinter as tk
        from tkinter import ttk

        self.window, self.config = window, config
        self.pal = p = ui.palette(theme)
        self.tk, self.ttk = tk, ttk
        self.hub = None
        self.agents, self.targets = {}, {}
        self.routine = self.preview = self.recorder = None
        self.indicator_window = None
        self.indicator_visible = threading.Event()
        self.replay_stop = threading.Event()
        self.jobs = {}
        self.last_refresh = 0.0
        self.manual_refresh = self.refresh_again = False
        self.timer = self.preview_timer = None
        self._preview_key = None
        self.closed = False
        self.tab = ""
        self.scale = min(window.winfo_fpixels("1i") / 96, window.winfo_screenwidth() / 820,
                         max(.5, (window.winfo_screenheight() - 105) / 610))
        px = self.px
        self.font = ("Segoe UI", -px(13))
        self.bold = (*self.font, "bold")
        window.title(T("Central · bemtevi", "Control center · bemtevi"))
        window.configure(bg=p["BG"])
        window.geometry(f"{px(880)}x{px(600)}")
        window.minsize(px(740), px(515))
        body = self.frame(window)
        body.pack(fill="both", expand=True, padx=px(24), pady=px(20))

        from PIL import ImageTk

        title_row = self.frame(body)
        title_row.pack(fill="x", pady=(0, px(18)))
        self.brand_icon = ImageTk.PhotoImage(bar_ui.app_icon(px(42), p), master=window)
        window.iconphoto(False, self.brand_icon)
        self.label(title_row, image=self.brand_icon).pack(side="left", padx=(0, px(12)))
        heading = self.frame(title_row)
        heading.pack(side="left", fill="x", expand=True)
        self.label(heading, T("Central de agentes", "Agent center", "Centro de agentes"),
                   font=("Segoe UI", -px(25), "bold")).pack(anchor="w")
        self.label(heading, T("Acompanhe tarefas e ensine rotinas locais.",
                              "Monitor tasks and teach local routines.",
                              "Supervisa tareas y enseña rutinas locales."), "DIM").pack(anchor="w")
        nav = self.frame(body, "PANEL")
        nav.pack(anchor="w", pady=(0, px(14)))
        self.tab_buttons = {}
        for key, name in (("agents", T("Agentes", "Agents", "Agentes")),
                          ("demonstrations", T("Demonstrações", "Demonstrations", "Demostraciones"))):
            b = self.button(nav, name, lambda key=key: self.select_tab(key))
            b.pack(side="left", padx=px(3), pady=px(3))
            self.tab_buttons[key] = b
        self.page_area = self.frame(body)
        self.page_area.pack(fill="both", expand=True)
        self.pages = {key: self.frame(self.page_area) for key in self.tab_buttons}
        self._build_agents(self.pages["agents"])
        self._build_demonstrations(self.pages["demonstrations"])
        window.protocol("WM_DELETE_WINDOW", self.close)
        window.bind("<Control-Key-1>", lambda _: self.select_tab("agents"))
        window.bind("<Control-Key-2>", lambda _: self.select_tab("demonstrations"))
        window.bind("<Destroy>", self._on_destroy, add="+")
        ui.rounded_window(window, dark_titlebar=theme != "daylight")
        self.select_tab(tab)
        if self.timer is None:
            self._tick()

    def px(self, n):
        return max(1, round(n * self.scale))

    def frame(self, parent, color="BG", card=False):
        p = self.pal
        return self.tk.Frame(parent, bg=p[color], highlightthickness=1 if card else 0,
                             highlightbackground=p["BORDER"])

    def label(self, parent, text="", color="FG", **kwargs):
        kwargs.setdefault("font", self.font)
        return self.tk.Label(parent, text=text, bg=parent["bg"], fg=self.pal[color], **kwargs)

    def button(self, parent, text, command, *, primary=False):
        p = self.pal
        button = self.tk.Button(parent, text=text, command=command, font=self.bold,
                                bg=p["ACCENT" if primary else "PANEL2"], fg=p["ACCENT_FG" if primary else "FG"],
                                activebackground=bar_ui.mix(p["ACCENT"], p["BG"], .12) if primary else p["BAR_HOVER"],
                                activeforeground=p["ACCENT_FG" if primary else "FG"],
                                disabledforeground=p["DIM"], relief="flat", borderwidth=0,
                                highlightthickness=self.px(1), highlightbackground=parent["bg"], highlightcolor=p["ACCENT"],
                                padx=self.px(12), pady=self.px(8), cursor="hand2", takefocus=1)
        button.bind("<Return>", lambda _: button.invoke() or "break")
        return button

    def tree(self, parent, columns):
        p, px = self.pal, self.px
        style_name = f"AgentHub{str(self.window).replace('.', '_')}.Treeview"
        style = self.ttk.Style(parent)
        # Windows native tree fields ignore custom dark palette colors. Borrow
        # just these elements, without changing the theme of the whole popup.
        if "clam" in style.theme_names():
            field = "BemteviHub.Treeview.field"
            heading = "BemteviHub.Treeheading.cell"
            if field not in style.element_names():
                style.element_create(field, "from", "clam", "Treeview.field")
            if heading not in style.element_names():
                style.element_create(heading, "from", "clam", "Treeheading.cell")
            style.layout(style_name, [(field, {"sticky": "nswe", "children": [
                ("Treeview.treearea", {"sticky": "nswe"})]})])
            style.layout(style_name + ".Heading", [(heading, {"sticky": "nswe", "children": [
                ("Treeheading.padding", {"sticky": "nswe", "children": [
                    ("Treeheading.text", {"sticky": "w"})]})]})])
        style.configure(style_name, background=p["PANEL"], fieldbackground=p["PANEL"],
                        foreground=p["FG"], rowheight=px(38), borderwidth=1, font=self.font,
                        bordercolor=p["BORDER"], lightcolor=p["BORDER"], darkcolor=p["BORDER"], relief="flat")
        style.configure(style_name + ".Heading", font=self.bold, background=p["PANEL2"], foreground=p["DIM"],
                        padding=(px(8), px(8)), bordercolor=p["PANEL2"], lightcolor=p["PANEL2"], darkcolor=p["PANEL2"])
        style.map(style_name, background=[("selected", p["USER_BG"])], foreground=[("selected", p["FG"])],
                  bordercolor=[("focus", p["ACCENT"]), ("!focus", p["BORDER"])])
        tree = self.ttk.Treeview(parent, columns=[col[0] for col in columns], show="headings", selectmode="browse",
                                 style=style_name, takefocus=True, height=3)
        for name, title, width in columns:
            tree.heading(name, text=title, anchor="w")
            tree.column(name, width=px(width), minwidth=px(43), anchor="w")
        # Borrow simple themed scrollbar elements without switching the parent's theme.
        scroll_style = style_name.removesuffix(".Treeview") + ".Vertical.TScrollbar"
        if "clam" in style.theme_names():
            trough, thumb = "BemteviHub.Scrollbar.trough", "BemteviHub.Scrollbar.thumb"
            if trough not in style.element_names():
                style.element_create(trough, "from", "clam", "Vertical.Scrollbar.trough")
            if thumb not in style.element_names():
                style.element_create(thumb, "from", "clam", "Vertical.Scrollbar.thumb")
            style.layout(scroll_style, [(trough, {"sticky": "nswe", "children": [
                (thumb, {"expand": "1", "sticky": "nswe"})]})])
        style.configure(scroll_style, background=p["BORDER"], troughcolor=p["PANEL"], bordercolor=p["PANEL"],
                        lightcolor=p["BORDER"], darkcolor=p["BORDER"], arrowsize=px(9))
        style.map(scroll_style, background=[("active", p["BAR_HOVER"])])
        scroll = self.ttk.Scrollbar(parent, orient="vertical", style=scroll_style, command=tree.yview)

        def set_scroll(first, last):
            scroll.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                if scroll.winfo_manager():
                    scroll.pack_forget()
            elif not scroll.winfo_manager():
                scroll.pack(side="right", fill="y", before=tree)

        tree.configure(yscrollcommand=set_scroll)
        tree.pack(side="left", fill="both", expand=True)
        return tree

    def _build_agents(self, page):
        overview = self.frame(page)
        overview.pack(fill="x", pady=(0, self.px(12)))
        self.agent_counts = {}
        for index, (key, caption, color) in enumerate((
            ("connected", T("Conectados", "Connected", "Conectados"), "FG"),
            ("running", T("Executando", "Running", "En ejecución"), "OK"),
            ("queued", T("Na fila", "Queued", "En cola"), "WARN"),
        )):
            overview.grid_columnconfigure(index, weight=1, uniform="stats")
            stat = self.frame(overview, "PANEL", card=True)
            stat.grid(row=0, column=index, sticky="ew", padx=(0, self.px(8) if index < 2 else 0))
            self.label(stat, caption, "DIM").pack(anchor="w", padx=self.px(14), pady=(self.px(9), 0))
            number = self.label(stat, "—", color, font=("Segoe UI", -self.px(23), "bold"))
            number.pack(anchor="w", padx=self.px(14), pady=(0, self.px(9)))
            self.agent_counts[key] = number
        header = self.frame(page)
        header.pack(fill="x", pady=(0, self.px(7)))
        self.agent_summary = self.label(header, T("Consultando agentes…", "Checking agents…", "Consultando agentes…"),
                                        "DIM", font=self.bold)
        self.agent_summary.pack(side="left")
        self.refresh_button = self.button(header, T("Atualizar", "Refresh", "Actualizar"), self.refresh_agents)
        self.refresh_button.pack(side="right")
        card = self.frame(page, "PANEL", card=True)
        card.pack(fill="both", expand=True)
        self.agent_tree = self.tree(card, [("host", T("Cliente", "Client", "Cliente"), 116),
            ("target", "HWND · PID", 158), ("state", T("Estado", "State", "Estado"), 160),
            ("queue", T("Fila da janela", "Window queue", "Cola de ventana"), 132),
            ("progress", T("Ações", "Actions", "Acciones"), 92)])
        self.agent_tree.bind("<<TreeviewSelect>>", self._agent_selected)
        self.agent_empty = self.label(card, T("Nenhuma sessão ativa", "No active sessions", "No hay sesiones activas"),
                                      "DIM", font=self.bold)
        action = self.frame(page)
        action.pack(fill="x", pady=(self.px(12), 0))
        details = self.frame(action)
        details.pack(side="left", fill="x", expand=True)
        self.agent_selection = self.label(details, T("Nenhum agente selecionado", "No agent selected",
                                                     "Ningún agente seleccionado"), font=self.bold, anchor="w")
        self.agent_selection.pack(fill="x")
        self.agent_status = self.label(details, T("Selecione um agente para interromper suas ações.",
                                                   "Select an agent to stop its actions.",
                                                   "Selecciona un agente para detener sus acciones."),
                                       "DIM", anchor="w")
        self.agent_status.pack(fill="x")
        self.stop_agent_button = self.button(action, T("Parar agente", "Stop agent", "Detener agente"), self.stop_agent)
        self.stop_agent_button.pack(side="right")

    def _build_demonstrations(self, page):
        page.columnconfigure(0, weight=2, uniform="demo")
        page.columnconfigure(1, weight=3, uniform="demo")
        page.rowconfigure(1, weight=1)
        target_header = self.frame(page)
        target_header.grid(row=0, column=0, sticky="ew", padx=(0, self.px(6)), pady=(0, self.px(6)))
        self.label(target_header, T("Janela de destino", "Target window"), font=self.bold).pack(side="left")
        self.windows_button = self.button(target_header, T("Atualizar", "Refresh"), self.refresh_windows)
        self.windows_button.pack(side="right")
        routine_header = self.frame(page)
        routine_header.grid(row=0, column=1, sticky="ew", padx=(self.px(6), 0), pady=(0, self.px(6)))
        self.label(routine_header, T("Prévia da rotina", "Routine preview"), font=self.bold).pack(side="left")
        target_card = self.frame(page, "PANEL", card=True)
        target_card.grid(row=1, column=0, sticky="nsew", padx=(0, self.px(6)))
        self.target_tree = self.tree(target_card, [("app", T("Aplicativo", "Application"), 139),
                                               ("ids", "HWND · PID", 150)])
        self.target_tree.bind("<<TreeviewSelect>>", lambda _: self._controls())
        preview_card = self.frame(page, "PANEL", card=True)
        preview_card.grid(row=1, column=1, sticky="nsew", padx=(self.px(6), 0))
        self.preview_summary = self.label(preview_card, T("Nenhuma rotina", "No routine"), "DIM", anchor="w")
        self.preview_summary.pack(fill="x", padx=self.px(10), pady=self.px(8))
        self.preview_canvas = self.tk.Canvas(preview_card, bg=self.pal["PANEL2"], highlightthickness=0, height=self.px(90))
        self.preview_canvas.pack(fill="both", expand=True, padx=self.px(12), pady=(0, self.px(10)))
        self.preview_canvas.bind("<Configure>", self._schedule_preview)
        preview_list = self.frame(preview_card, "PANEL")
        preview_list.pack(fill="x", side="bottom", padx=self.px(1), pady=self.px(1))
        self.preview_actions = self.tree(preview_list, [("step", "#", 46), ("kind", T("Ação", "Action", "Acción"), 125),
                                                       ("point", T("Posição", "Position", "Posición"), 100)])
        toolbar = self.frame(page)
        toolbar.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(self.px(10), 0))
        self.record_button = self.button(toolbar, T("Gravar", "Record"), self.start_recording, primary=True)
        self.record_button.pack(side="left")
        self.open_button = self.button(toolbar, T("Abrir…", "Open…"), self.open_routine)
        self.open_button.pack(side="left", padx=self.px(5))
        self.save_button = self.button(toolbar, T("Salvar…", "Save…"), self.save_routine)
        self.save_button.pack(side="left")
        self.replay_button = self.button(toolbar, T("Reexecutar…", "Replay…"), self.start_replay, primary=True)
        self.replay_button.pack(side="right")
        self.stop_replay_button = self.button(toolbar, T("Parar execução", "Stop replay"), self.stop_replay)
        self.stop_replay_button.pack(side="right", padx=self.px(5))
        self.demo_status = self.label(page, T("Escolha uma janela na tela secundária.",
                                             "Choose a window on the secondary monitor."), "DIM", anchor="w", justify="left")
        self.demo_status.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(self.px(8), 0))
        self.demo_status.bind("<Configure>", lambda event: self.demo_status.configure(wraplength=max(1, event.width)))

    def select_tab(self, tab):
        if tab not in self.pages:
            raise ValueError("Seção inválida.")
        if tab == self.tab:
            return
        if self.tab:
            self.pages[self.tab].pack_forget()
        self.tab = tab
        self.pages[tab].pack(fill="both", expand=True)
        for key, button in self.tab_buttons.items():
            selected = key == tab
            _configure(button, bg=self.pal["USER_BG" if selected else "PANEL"],
                       fg=self.pal["ACCENT" if selected else "DIM"],
                       activebackground=self.pal["USER_BG" if selected else "BAR_HOVER"],
                       activeforeground=self.pal["ACCENT" if selected else "FG"])
        if tab == "agents":
            self.refresh_agents(automatic=True)
        elif not self.targets:
            self.refresh_windows()
        self._controls()

    def _list_agents(self):
        if self.hub is None:
            from .agent_hub import AgentHub

            self.hub = AgentHub()
        return self.hub.list_agents()

    def refresh_agents(self, *, automatic=False):
        if self.closed:
            return
        if not automatic:
            self.manual_refresh = True
            if "agents" in self.jobs:
                # A click during automatic polling requests one fresh read after
                # the pending result, rather than silently discarding the click.
                self.refresh_again = True
        if "agents" not in self.jobs:
            self.last_refresh = time.monotonic()
            self.jobs["agents"] = (_worker(self._list_agents), self._show_agents, self.agent_status)
        self._controls()
        self._wake()

    def _show_agents(self, rows):
        self.agents = {row["id"]: row for row in rows}
        symbols = {"running": "●", "waiting": "◷", "cancelling": "…", "completed": "✓",
                   "cancelled": "■", "failed": "!", "stale": "!", "idle": "○"}

        def values(row):
            host, window, state, queue, progress = _agent_values(row)
            return host, window, f"{symbols.get(row['state'], '·')}  {state}", queue, progress

        _sync_rows(self.agent_tree, {iid: values(row) for iid, row in self.agents.items()})
        if rows:
            self.agent_empty.place_forget()
        else:
            _configure(self.agent_empty, text=T("Nenhuma sessão ativa", "No active sessions", "No hay sesiones activas"))
            self.agent_empty.place(relx=.5, rely=.55, anchor="center")
        waiting = sum(row["state"] == "waiting" for row in rows)
        running = sum(row["state"] == "running" for row in rows)
        for name, count in (("connected", len(rows)), ("running", running), ("queued", waiting)):
            _configure(self.agent_counts[name], text=str(count))
        _configure(self.agent_summary, text=T("Sessões MCP", "MCP sessions", "Sesiones MCP") if rows else T(
            "Nenhum agente conectado", "No connected agents", "Ningún agente conectado"),
            fg=self.pal["FG"] if rows else self.pal["DIM"])
        self._update_agent_selection()

    def _update_agent_selection(self):
        selected = self.agent_tree.selection()
        row = self.agents.get(selected[0]) if selected else None
        if row:
            host, _, state, _, progress = _agent_values(row)
            title = f"{host}  ·  {state}  ·  {progress}"
            color = "FG"
        else:
            title = T("Nenhum agente selecionado", "No agent selected", "Ningún agente seleccionado")
            color = "DIM"
        _configure(self.agent_selection, text=title, fg=self.pal[color])

    def _agent_selected(self, _event=None):
        selected = self.agent_tree.selection()
        if selected and selected[0] in self.agents:
            message = T("A parada cancela ações pendentes.", "Stop cancels pending actions.",
                        "Detener cancela acciones pendientes.")
        else:
            message = T("Selecione um agente para interromper suas ações.", "Select an agent to stop its actions.",
                        "Selecciona un agente para detener sus acciones.")
        _configure(self.agent_status, text=message, fg=self.pal["DIM"])
        self._update_agent_selection()
        self._controls()

    def stop_agent(self):
        selected = self.agent_tree.selection()
        if not selected or "cancel_agent" in self.jobs:
            return
        iid = selected[0]
        if (iid not in self.agents or self.hub is None
                or self.agents[iid]["state"] not in {"idle", "waiting", "running"}):
            return
        self._cancel_agent_id = iid
        self.jobs["cancel_agent"] = (_worker(self.hub.cancel, iid), self._agent_stopped, self.agent_status)
        self._controls()
        self._wake()

    def _agent_stopped(self, found):
        iid = getattr(self, "_cancel_agent_id", None)
        if iid in self.agents:
            if found:
                self.agents[iid] = {**self.agents[iid], "state": "cancelling"}
            else:
                self.agents.pop(iid)
            self._show_agents(list(self.agents.values()))
        if "agents" in self.jobs:
            # This read may have started before cancellation was acknowledged.
            self._discard_agents_read = True
            self.refresh_again = True
        self.agent_status.configure(text=T("Parada solicitada.", "Stop requested.") if found else T(
            "O agente já saiu.", "The agent has left."), fg=self.pal["DIM"])
        self.refresh_agents(automatic=True)

    def refresh_windows(self):
        if self._demo_busy():
            return
        self.jobs["windows"] = (_worker(_workspace_targets), self._show_targets, self.demo_status)
        self._controls()
        self._wake()

    def _show_targets(self, targets):
        self.targets = targets
        _sync_rows(self.target_tree, {
            iid: (app, f"{hwnd} · {pid}") for iid, (hwnd, pid, app, _) in targets.items()
        })
        self._demo_message(T("Selecione a janela para gravar ou reexecutar.", "Select the window to record or replay.")
                           if targets else T("Nenhuma janela disponível na tela secundária.",
                                             "No windows available on the secondary monitor."))

    def _demo_message(self, message, color="DIM"):
        self.demo_status.configure(text=message, fg=self.pal[color])

    def _selected_target(self):
        selected = self.target_tree.selection()
        return self.targets.get(selected[0]) if selected else None

    def _demo_busy(self):
        return self.indicator_window is not None or bool(self.jobs.keys() & {"windows", "routine", "replay", "record"})

    def _controls(self):
        selected = self.agent_tree.selection()
        row = self.agents.get(selected[0]) if selected else None
        can_stop = row and row["state"] in {"idle", "waiting", "running"} and "cancel_agent" not in self.jobs
        _configure(self.stop_agent_button, state="normal" if can_stop else "disabled")
        _configure(self.refresh_button, state="disabled" if self.manual_refresh and "agents" in self.jobs else "normal")
        free = not self._demo_busy()
        target = self._selected_target()
        for widget in (self.windows_button, self.open_button):
            _configure(widget, state="normal" if free else "disabled")
        _configure(self.record_button, state="normal" if free and target else "disabled",
                   bg=self.pal["ACCENT" if free and target else "PANEL2"])
        _configure(self.save_button, state="normal" if free and self.routine is not None else "disabled")
        can_replay = free and target and self.routine is not None
        _configure(self.replay_button, state="normal" if can_replay else "disabled",
                   bg=self.pal["ACCENT" if can_replay else "PANEL2"])
        _configure(self.stop_replay_button, state="normal" if "replay" in self.jobs and not self.replay_stop.is_set() else "disabled")

    def _show_indicator(self):
        win = self.tk.Toplevel(self.window)
        self.indicator_window = win
        win.title(T("Demonstração · bemtevi", "Demonstration · bemtevi"))
        win.attributes("-topmost", True)
        win.resizable(False, False)
        win.configure(bg=self.pal["PANEL"])
        win.geometry(f"+{max(0, win.winfo_screenwidth() - self.px(410))}+{self.px(25)}")
        pad = self.px(12)
        self.indicator_status = self.label(win, T("● Preparando gravação", "● Preparing recording"), "ERR", font=self.bold)
        self.indicator_status.pack(fill="x", padx=pad, pady=(pad, 0))
        self.label(win, T("Mantenha este indicador visível.", "Keep this indicator visible."), "DIM").pack(padx=pad)
        controls = self.frame(win, "PANEL")
        controls.pack(fill="x", padx=pad, pady=pad)
        self.pause_button = self.button(controls, T("Pausar", "Pause"), self.pause_recording)
        self.pause_button.pack(side="left")
        self.stop_record_button = self.button(controls, T("Parar", "Stop"), self.stop_recording)
        self.stop_record_button.pack(side="left", padx=self.px(5))
        self.button(controls, T("Cancelar", "Cancel"), self.cancel_recording).pack(side="left")
        win.protocol("WM_DELETE_WINDOW", self.cancel_recording)
        win.bind("<Unmap>", self._indicator_hidden, add="+")
        win.bind("<Destroy>", self._indicator_hidden, add="+")
        win.bind("<Visibility>", self._indicator_visibility, add="+")
        win.update_idletasks()
        win.lift()
        return win

    def _indicator_hidden(self, event):
        if event.widget is self.indicator_window:
            self.indicator_visible.clear()
            self.cancel_recording()

    def _indicator_visibility(self, event):
        if event.widget is self.indicator_window and event.state == "VisibilityFullyObscured":
            self.indicator_visible.clear()
            self.cancel_recording()

    def start_recording(self):
        if self._demo_busy() or not self._selected_target():
            return
        try:
            win = self._show_indicator()
            if not win.winfo_viewable() or win.state() != "normal":
                raise RuntimeError("Indicador invisível.")
            self.indicator_visible = threading.Event()
            self.indicator_visible.set()
            self._record_job(_start_record, self._record_started, self._selected_target(), self.indicator_visible)
            self._demo_message(T("Iniciando gravação…", "Starting recording…"), "ERR")
        except Exception:
            self.cancel_recording()
            self._demo_message(T("Não foi possível iniciar a gravação.", "Could not start recording."), "ERR")
        self._controls()

    def _record_job(self, operation, callback, *args):
        self.pause_button.configure(state="disabled")
        self.stop_record_button.configure(state="disabled")
        self.jobs["record"] = (_worker(operation, *args), callback, self.demo_status)
        self._wake()

    def _record_started(self, recorder):
        if self.indicator_visible.is_set() and self.indicator_window is not None:
            self.recorder = recorder
            self._demo_message(T("Gravação ativa · até 120 s", "Recording active · up to 120 s"), "ERR")
            self._record_status()

    def pause_recording(self):
        if self.recorder is None or not self.indicator_visible.is_set() or "record" in self.jobs:
            return
        operation = self.recorder.resume if self.recorder.state == "paused" else self.recorder.pause
        self._record_job(operation, lambda _: self._record_status())

    def _dismiss_indicator(self):
        self.indicator_visible.clear()
        win, self.indicator_window = self.indicator_window, None
        if win is not None and win.winfo_exists():
            win.destroy()

    def stop_recording(self):
        if self.recorder is None or not self.indicator_visible.is_set() or "record" in self.jobs:
            return
        self._record_job(_stop_record, self._record_completed, self.recorder)

    def _record_completed(self, data):
        if not self.indicator_visible.is_set():
            return
        self._show_routine(data)
        self._demo_message(T("Gravação concluída. Confira a prévia.", "Recording complete. Review the preview."), "OK")
        self.recorder = None
        self._dismiss_indicator()
        self._controls()

    def cancel_recording(self):
        self._dismiss_indicator()
        recorder, self.recorder = self.recorder, None
        pending = self.jobs.get("record")
        if pending:
            def cancel_after(job):
                instance = recorder
                if instance is None and pending[1] == self._record_started and not job.exception():
                    instance = job.result()
                if instance is not None:
                    _worker(instance.cancel)

            pending[0].add_done_callback(cancel_after)
        elif recorder is not None:
            _worker(recorder.cancel)
        if not self.closed:
            self._demo_message(T("Gravação cancelada.", "Recording cancelled."), "WARN")
            self._controls()

    def _record_status(self):
        if self.indicator_window is None:
            return
        if not self.indicator_window.winfo_viewable() or self.indicator_window.state() != "normal":
            self.cancel_recording()
            return
        if self.recorder is None or "record" in self.jobs:
            return
        state = self.recorder.state
        if state == "stopped":
            self.stop_recording()
        elif state in {"failed", "cancelled"}:
            self.cancel_recording()
            self._demo_message(T("Gravação interrompida.", "Recording interrupted."), "ERR")
        else:
            paused = state == "paused"
            _configure(self.indicator_status, text=(T("Ⅱ Pausada", "Ⅱ Paused", "Ⅱ En pausa") if paused else
                T("● Gravando", "● Recording", "● Grabando")) + f"  ·  {self.recorder.action_count}",
                       fg=self.pal["WARN" if paused else "ERR"])
            _configure(self.pause_button, text=T("Retomar", "Resume", "Reanudar") if paused else
                       T("Pausar", "Pause", "Pausar"), state="normal")
            _configure(self.stop_record_button, state="normal")

    def _show_routine(self, data):
        self.routine, self.preview = data
        preview = self.preview
        app = PureWindowsPath(preview["application"]).name
        width, height = preview["size"]
        self.preview_summary.configure(text=f"{app} · {width} × {height} · {preview['action_count']} " + T("ações", "actions"),
                                       fg=self.pal["FG"])
        self.preview_actions.delete(*self.preview_actions.get_children())
        kinds = {"click": T("Clique", "Click"), "stroke": T("Traço", "Stroke"), "drag": T("Arrasto", "Drag"),
                 "scroll": T("Rolagem", "Scroll")}
        for i, action in enumerate(preview["actions"], 1):
            points = action.get("points", [])
            point = ", ".join(map(str, points[0])) if points else "—"
            self.preview_actions.insert("", "end", values=(i, kinds.get(action["kind"], action["kind"]), point))
        self._schedule_preview()

    def _routine_loaded(self, data):
        self._show_routine(data)
        self._demo_message(T("Rotina aberta. Selecione o destino e confira a prévia.",
                             "Routine opened. Select a target and review the preview."), "OK")

    def _schedule_preview(self, _event=None):
        if self.preview_timer is None and not self.closed:
            self.preview_timer = self.window.after(20, self._paint_preview)

    def _paint_preview(self):
        self.preview_timer = None
        cv, p = self.preview_canvas, self.pal
        width, height = cv.winfo_width(), cv.winfo_height()
        key = (id(self.preview), width, height)
        if key == self._preview_key:
            return
        self._preview_key = key
        cv.delete("all")
        if not self.preview:
            cv.create_text(width / 2, height / 2, text=T("Prévia de gestos", "Gesture preview"), fill=p["DIM"], font=self.font)
            return
        w, h = self.preview["size"]
        scale = min(max(1, width - 18) / w, max(1, height - 18) / h)
        x, y = (width - w * scale) / 2, (height - h * scale) / 2
        cv.create_rectangle(x, y, x+w*scale, y+h*scale, outline=p["BORDER"], fill=p["PANEL"])
        for action in self.preview["actions"]:
            points = [(x + a*scale, y + b*scale) for a, b in action.get("points", [])]
            if len(points) > 1:
                cv.create_line(*points, fill=p["ACCENT"], width=2)
            elif points:
                a, b = points[0]
                cv.create_oval(a-3, b-3, a+3, b+3, fill=p["ACCENT"], outline="")

    def open_routine(self):
        from tkinter import filedialog

        if self._demo_busy():
            return
        path = filedialog.askopenfilename(parent=self.window, filetypes=[("JSON", "*.json")])
        if path:
            self.routine = self.preview = None
            self.preview_summary.configure(text=T("Nenhuma rotina", "No routine"), fg=self.pal["DIM"])
            self.preview_actions.delete(*self.preview_actions.get_children())
            self._schedule_preview()
            self.jobs["routine"] = (_worker(_load_routine, Path(path)), self._routine_loaded, self.demo_status)
            self._demo_message(T("Abrindo…", "Opening…"))
            self._controls()
            self._wake()

    def save_routine(self):
        from tkinter import filedialog

        if self._demo_busy() or self.routine is None:
            return
        path = filedialog.asksaveasfilename(parent=self.window, defaultextension=".json", filetypes=[("JSON", "*.json")])
        if path:
            self.jobs["routine"] = (_worker(_save_routine, self.routine, Path(path)), self._routine_saved, self.demo_status)
            self._demo_message(T("Salvando…", "Saving…"))
            self._controls()
            self._wake()

    def _routine_saved(self, _):
        self._demo_message(T("Rotina salva.", "Routine saved."), "OK")

    def start_replay(self):
        from tkinter import messagebox

        target = self._selected_target()
        if self._demo_busy() or target is None or self.routine is None:
            return
        hwnd, pid, app, _ = target
        approved = messagebox.askyesno(T("Confirmar execução", "Confirm replay"),
            T(f"Reexecutar {self.preview['action_count']} ações em {app} (HWND {hwnd}, PID {pid})?\nConfira o conteúdo da janela antes de continuar.",
              f"Replay {self.preview['action_count']} actions in {app} (HWND {hwnd}, PID {pid})?\nCheck the window content before continuing."),
            parent=self.window, default="no", icon="warning")
        if not approved or self.closed:
            return
        self.replay_stop.clear()
        self.jobs["replay"] = (_worker(_replay, self.routine, target, self.replay_stop, self.config), self._replay_done, self.demo_status)
        self._demo_message(T("Executando rotina…", "Replaying routine…"), "ACCENT")
        self._controls()
        self._wake()

    def stop_replay(self):
        self.replay_stop.set()
        self._demo_message(T("Parando execução…", "Stopping replay…"), "WARN")
        self._controls()

    def _replay_done(self, count):
        stopped = self.replay_stop.is_set()
        self._demo_message(T(f"{count} ações realizadas" + (" · interrompido" if stopped else " · concluído"),
                             f"{count} actions performed" + (" · stopped" if stopped else " · complete")),
                           "WARN" if stopped else "OK")

    def _wake(self):
        if self.closed:
            return
        if getattr(self, "timer", None) is not None:
            self.window.after_cancel(self.timer)
        self.timer = self.window.after(30, self._tick)

    def _tick(self):
        self.timer = None
        if self.closed:
            return
        for name, (job, callback, status) in list(self.jobs.items()):
            if not job.done():
                continue
            self.jobs.pop(name)
            if name == "agents":
                self.last_refresh = time.monotonic()
                self.manual_refresh = False
            try:
                if name == "agents" and getattr(self, "_discard_agents_read", False):
                    self._discard_agents_read = False
                else:
                    callback(job.result())
            except Exception:
                if name == "agents":
                    self._show_agents([])
                    self.agent_summary.configure(text=T("Central indisponível", "Center unavailable",
                                                        "Centro no disponible"), fg=self.pal["ERR"])
                    self.agent_empty.configure(text=T("Não foi possível consultar as sessões.",
                                                      "Could not read sessions.", "No se pudieron consultar las sesiones."))
                    for number in self.agent_counts.values():
                        _configure(number, text="—")
                if name == "record":
                    self.cancel_recording()
                status.configure(text=T("Não foi possível completar a operação. Tente novamente.",
                                        "Operation failed. Try again."), fg=self.pal["ERR"])
            self._controls()
            if name == "agents" and self.refresh_again:
                self.refresh_again = False
                self.refresh_agents()
        if self.tab == "agents" and self.window.winfo_viewable() and time.monotonic() - self.last_refresh >= 1.5:
            self.refresh_agents(automatic=True)
        self._record_status()
        # UI input and worker receipts get a short scheduling interval. Idle pages
        # need neither constant button updates nor frequent database polls.
        if self.timer is None:
            delay = 40 if self.jobs else 125 if self.indicator_window is not None else 250
            self.timer = self.window.after(delay, self._tick)

    def _on_destroy(self, event):
        if event.widget is self.window:
            self._cleanup()

    def _cleanup(self):
        if self.closed:
            return
        self.closed = True
        self.replay_stop.set()
        self.cancel_recording()
        for timer in (self.timer, self.preview_timer):
            if timer is not None:
                self.window.after_cancel(timer)
        self.timer = self.preview_timer = None

    def close(self):
        self._cleanup()
        self.window.destroy()


def open_agents_window(parent=None, *, tab="agents"):
    import tkinter as tk

    from .config import Config

    if parent is None:
        from .core.winapi import enable_dpi_awareness

        enable_dpi_awareness()
    config = Config.load()
    if parent is None:
        ui.set_language(config.get("ui.language", "pt"))
    window = ui.create_root() if parent is None else tk.Toplevel(parent)
    window.studio = AgentsStudio(window, theme=config.get("ui.theme", "midnight"), tab=tab, config=config)
    if parent is None:
        window.mainloop()
    return window
