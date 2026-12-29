"""The non-activating command panel, activity timeline and keyboard controls."""

from __future__ import annotations

import re
import time
from collections import deque

from . import bar_ui
from .core.types import Mode
from .ui import language
from .ui import tr3 as T


def starters() -> tuple[tuple[str, str, str], ...]:
    """Prepare an editable draft. Activation never sends a request."""
    return (
        ("screen", T("Explicar a tela", "Explain this screen", "Explicar la pantalla"),
         T("Explique o que está aberto nesta tela, sem clicar nem digitar.",
           "Explain this screen without clicking or typing.",
           "Explícame esta pantalla sin hacer clic ni escribir.")),
        ("guide", T("Mostrar onde clicar", "Show me where to click", "Mostrar dónde hacer clic"),
         T("Mostre onde clicar, sem fazer por mim. Quero ",
           "Show me where to click without doing it for me. I want to ",
           "Muéstrame dónde hacer clic sin hacerlo por mí. Quiero ")),
        ("edit", T("Conferir uma planilha", "Check a spreadsheet", "Comprobar una hoja"),
         T("Confira os totais da planilha aberta e mostre onde há diferenças.",
           "Check the totals in this sheet and point out any differences.",
           "Comprueba los totales de la hoja abierta y señala las diferencias.")),
    )


class ConversationView:
    """Keep the transcript available behind the agent's current task."""

    def __init__(self, app, drawer):
        self.app = a = app
        self.tk = tk = a._tk
        self.pal = p = a._pal
        self.bg = bg = p["BAR"]
        self.scale = min(1.5, max(1.0, float(a.root.tk.call("tk", "scaling")) * 0.75))
        self.idle = True
        self._hint_before = None
        self.detail = False
        self._follow_details = True
        self.steps = deque(maxlen=64)
        self.goal = self.reply = ""
        self.start = self.elapsed = 0.0
        self._redraw = self._clock_job = None
        self._font_cache = {}
        self._widget_values = {}
        self._draw_key = None
        self._timer_item = None
        self._timer_text = None
        self._stream_item = self._stream_text = None
        self._shown_panel = None

        rail = tk.Frame(a._composer, bg=p["BAR_INPUT"])
        rail.pack(fill="x", padx=8, pady=(0, 2))
        self.modes = {}
        for col, value in enumerate((Mode.DRY_RUN, Mode.GUIDE, Mode.REVIEW)):
            rail.grid_columnconfigure(col, weight=1, uniform="tab")
            item = tk.Label(rail, font=self.font(13, "bold"), cursor="hand2", bd=0, pady=5,
                            highlightthickness=1, highlightcolor=p["ACCENT"])
            item.grid(row=0, column=col, sticky="ew", padx=3, pady=3)
            self.modes[value] = item
            self._accessible(item, lambda m=value: self._select_mode(m))
            item.bind("<Button-1>", lambda _, m=value: self._select_mode(m))
        self.mode = tk.Label(a._composer, bg=bg, fg=p["DIM"], font=self.font(12), bd=0, anchor="w")
        self.mode.pack(fill="x", padx=12, pady=(3, 6))
        # Put the action scope before the editor, where the operator chooses
        # the destination and engine before composing a request.
        a._route.pack(fill="x", before=a._input_row, padx=8, pady=(0, 8))
        self.target = self._button(a._route, "screen", a._show_workspace_menu, color=p["ACCENT"])
        self.target.configure(anchor="w", padx=8, pady=4, font=self.font(12, "bold"))
        self.target.pack(side="left", fill="x", expand=True)
        # The legacy header is written by engine adapters. Keep the full
        # context available to those adapters, out of the visible command bar.
        a._drawer_title = tk.Label(drawer)
        tk.Frame(drawer, bg=p["BORDER"], height=1).pack(fill="x", padx=3)
        tools = tk.Frame(drawer, bg=bg)
        tools.pack(fill="x", padx=12, pady=(7, 4))
        self.headline = tk.Label(tools, bg=bg, fg=p["DIM"], font=self.font(12, "bold"), bd=0)
        self.headline.pack(side="left")
        self.history = self._button(tools, "history", lambda: a._spawn_cli("console"))
        self.history.pack(side="right")
        self.sound = a.btn_speak = self._button(tools, "mute", a._toggle_speak)
        self.sound.pack(side="right")
        self.new = a.btn_new = self._button(tools, "plus", a._new_chat, color=p["ACCENT"])
        self.stop = a.btn_stop = self._button(tools, "stop", self._stop, color=p["ERR"])
        self.pause = self._button(tools, "pause", self._toggle_pause)
        self.toggle = self._button(tools, "log", self._toggle_detail)
        self.toggle.configure(font=self.font(12), padx=3, pady=2)
        self.end = a.btn_expand
        self.body = a._text_frame = tk.Frame(drawer, bg=bg)
        self.body.pack(fill="both", expand=True, padx=8, pady=(1, 12))
        a.text = tk.Text(self.body, width=1, height=1, bg=p["BAR_INPUT"], fg=p["FG"], bd=0, padx=10,
                         pady=8, wrap="word", font=self.font(14), cursor="arrow", insertwidth=0,
                         state="disabled", highlightthickness=0, selectbackground=p["USER_BG"],
                         selectforeground=p["FG"])
        a.text.bind("<MouseWheel>", a._on_text_wheel)
        a.text.bind("<Map>", self._restore_follow)
        a.text.bind("<Unmap>", self._remember_follow)
        self.canvas = tk.Canvas(self.body, bd=0, highlightthickness=0, bg=p["BAR_INPUT"])
        self.canvas.bind("<Configure>", lambda _: self._queue_draw())
        self.welcome = tk.Frame(self.body, bg=bg)
        self.rows = tk.Frame(self.welcome, bg=p["BAR_INPUT"])
        self.rows.pack(fill="x", expand=False)
        self.suggestions = []
        for i, (icon, _, _) in enumerate(starters()):
            row = tk.Frame(self.rows, bg=p["BAR_INPUT"])
            row.pack(fill="x")
            widget = self._button(row, icon, lambda i=i: self._suggest(i), color=p["ACCENT"], filled=True)
            widget.configure(anchor="w", font=self.font(14), pady=round(10*self.scale))
            arrow = tk.Label(row, bg=p["BAR_INPUT"], image=self.icon("arrow", p["DIM"]), bd=0, cursor="hand2")
            arrow.pack(side="right", padx=(0, 12))
            arrow.bind("<Button-1>", lambda _, i=i: self._suggest(i))
            widget.pack(side="left", fill="x", expand=True)
            self.suggestions.append(widget)
            if i < 2:
                tk.Frame(self.rows, bg=p["BORDER"], height=1).pack(fill="x", padx=12)
        self.subtitle = tk.Label(self.welcome, bg=bg, fg=p["MUTED"], font=self.font(12), bd=0)
        self.subtitle.pack(pady=(6, 0))
        self._round_edges(self.rows, bg)
        self._round_edges(rail, bg, 4)
        self._round_edges(self.canvas, bg)
        self._wire_keyboard()
        self.set_idle(True)
        self.translate()

    def _round_edges(self, frame, color, radius=12):
        """Mask just the outer corners, leaving the control and its focus ring usable."""
        from PIL import Image, ImageDraw

        r = round(self.scale * radius)
        for right, bottom in ((False, False), (True, False), (False, True), (True, True)):
            def corner(x=right, y=bottom):
                image = Image.new("RGBA", (r*8, r*8), color)
                ImageDraw.Draw(image).ellipse((0, 0, r*8-1, r*8-1), fill=(0, 0, 0, 0))
                return image.resize((r*2, r*2), Image.Resampling.LANCZOS).crop(
                    (r*x, r*y, r*x+r, r*y+r)
                )

            mask = self.app._photo(f"corner-{color}-{r}-{right}-{bottom}", corner)
            tile = self.tk.Label(frame, image=mask, bd=0, bg=self.pal["BAR_INPUT"], highlightthickness=0)
            tile.place(relx=int(right), rely=int(bottom), anchor=("s" if bottom else "n")+("e" if right else "w"))

    def font(self, size: int, weight: str = "normal"):
        return ("Segoe UI", -round(size * self.scale), weight)

    def _configure(self, widget, **options):
        """Keep Tk's layout invalidation proportional to actual visible changes."""
        previous = self._widget_values.setdefault(widget, {})
        changes = {key: val for key, val in options.items() if previous.get(key) != val}
        if changes:
            widget.configure(**changes)
            previous.update(changes)

    def icon(self, name, color):
        return self.app._photo(
            f"action:{name}:{color}", lambda: bar_ui.line_icon(name, color, round(18 * self.scale)),
        )

    def _button(self, parent, icon, command, *, color=None, filled=False):
        p = self.pal
        bg = p["BAR_INPUT"] if filled else self.bg
        widget = self.tk.Label(
            parent, image=self.icon(icon, color or p["DIM"]), compound="left", takefocus=1,
            fg=p["FG"], bg=bg, bd=0, padx=11 if filled else 7, pady=10 if filled else 7,
            font=self.font(13, "bold" if filled else "normal"), cursor="hand2",
            highlightthickness=1, highlightbackground=bg, highlightcolor=p["ACCENT"],
        )
        if icon in ("close", "mute", "history"):
            widget.configure(width=round(32 * self.scale), height=round(32 * self.scale))
        widget.bind("<Button-1>", lambda _: command())
        widget.bind("<Enter>", lambda _: widget.configure(bg=p["BAR_HOVER"], highlightbackground=p["BORDER"]))
        widget.bind("<Leave>", lambda _: widget.configure(bg=bg, highlightbackground=bg))
        self._accessible(widget, command)
        return widget

    def _accessible(self, widget, command):
        def invoke(_event):
            if not self.app.confirm_pending():
                command()
            return "break"

        widget.configure(takefocus=1)
        widget.bind("<Return>", invoke)
        widget.bind("<space>", invoke)
        widget.bind("<FocusIn>", lambda _: self._hint(widget), add="+")
        widget.bind("<FocusOut>", lambda _: self._hint(None), add="+")
        widget.bind("<Enter>", lambda _: self._hint(widget), add="+")
        widget.bind("<Leave>", lambda _: self._hint(None), add="+")

    def _hint(self, widget):
        app = self.app
        if widget is None:
            if self._hint_before:
                seq, text = self._hint_before
                if seq == getattr(app, "_status_seq", -1):
                    self._configure(self.mode, text=text)
            self._hint_before = None
        elif not app.busy and not app.confirm_pending() and getattr(widget, "_hint", ""):
            if not self._hint_before:
                self._hint_before = (getattr(app, "_status_seq", -1), self.mode.cget("text"))
            self._configure(self.mode, text=widget._hint)

    def _wire_keyboard(self):
        a = self.app
        for widget, action in (
            (a.engine_btn, a._show_engine_menu), (a.btn_speed, a._cycle_speed), (a.btn_settings, a._open_settings),
            (a.btn_expand, lambda: a._set_expanded(not a.expanded)), (a._menu_btn, a._show_main_menu),
            (a.btn_mic, a._toggle_listen), (a.btn_send, a._on_send_click),
        ):
            self._accessible(widget, action)
            # Reserve the focus border at all times so keyboard navigation
            # and mouse movement cannot shift the adjacent hit targets.
            widget.configure(highlightthickness=1, highlightcolor=self.pal["ACCENT"],
                             highlightbackground=widget.cget("bg"))

        def shortcut(action):
            def run(_event):
                if a.expanded and not a._settings_open and not a.confirm_pending():
                    action()
                    return "break"
            return run

        a.root.bind("<Control-l>", shortcut(a._focus_entry))
        a.root.bind("<Control-n>", shortcut(a._new_chat))
        a.root.bind("<Control-comma>", shortcut(a._open_settings))
        a.entry.bind("<Tab>", lambda _: (a.btn_send.focus_set(), "break")[1])

    def _suggest(self, index):
        app = self.app
        if app.busy or app.confirm_pending() or app._listening or app._transcribing:
            return
        if app.entry.get("1.0", "end-1c"):
            app._set_status(T("Seu rascunho foi mantido", "Your draft was kept", "Conservamos tu borrador"))
        else:
            app.entry.insert("1.0", starters()[index][2])
            app._sync_composer()
        app._focus_entry()

    def _select_mode(self, mode):
        a = self.app
        if a.busy or a.confirm_pending() or a._listening or a._transcribing or a._panel_phase() == "running":
            return
        if mode == Mode.REVIEW:
            if a.cfg.get("safety.mode", "review") in ("guide", "dry-run"):
                a._set_status(T("Confira o modo nas configurações", "Check mode in settings",
                                "Comprueba el modo en ajustes"), "error")
                return
            if a.mode == Mode.AUTO:
                return
        a.mode = mode
        a._set_status(a._idle_hint())
        self.sync()

    def _remember_follow(self, _event):
        if not self.idle:
            self._follow_details = self.app.text.yview()[1] >= 0.9999

    def _restore_follow(self, _event):
        if self.detail and self._follow_details:
            self.app.text.see("end")

    def _toggle_detail(self):
        if self.idle:
            return
        self.detail = not self.detail
        self._show_body()
        self.sync()

    def _toggle_pause(self):
        rt = getattr(self.app, "rt", None)
        if rt and not self.app.confirm_pending():
            if rt.human_paused.is_set():
                rt.resume()
            else:
                rt.request_takeover("panel")
        self.sync()

    def _stop(self):
        a = self.app
        if a._listening:
            a._cancel_record()
        a._stop_current()
        if not a.busy:
            a._set_status(T("Parada solicitada", "Stop requested", "Parada solicitada"), "info")
        self.sync()

    def _show_body(self):
        current = self.welcome if self.idle else self.app.text if self.detail else self.canvas
        if self._shown_panel is not current:
            if self._shown_panel is not None:
                self._shown_panel.place_forget()
            self._shown_panel = current
            current.place(x=0, y=0, relwidth=1, relheight=1)
            if current is not self.canvas:
                current.lift()
        self._queue_draw()

    def set_idle(self, idle):
        self.idle = idle
        if idle:
            self._follow_details = True
            self.detail = False
            self.goal = self.reply = ""
            self.steps.clear()
            self.start = self.elapsed = 0.
        self._show_body()

    def append(self, text, tag):
        clean = " ".join(text.split())
        if not clean and (tag != "assistant" or self.idle):
            return
        already_active = not self.idle
        if self.idle:
            self.set_idle(False)
        if tag == "user":
            self.goal, self.reply, self.start, self.elapsed = clean, "", time.monotonic(), 0.
            self.steps.clear()
            self._follow_details = True
            self.detail = False
            self._show_body()
        elif tag == "assistant":
            self.reply = (self.reply + text)[-3000:]
            if already_active:
                self._queue_draw()
                return
        else:
            if not self.start:
                self.start = time.monotonic()
            clean = re.sub(r"^[›✓•→▶⚠■✋ ]+", "", clean)
            if clean:
                self.steps.append((tag, clean, max(0., time.monotonic()-self.start)))
        self.sync()

    def _queue_draw(self):
        if self._redraw is None and not self.idle and not self.detail:
            self._redraw = self.app.root.after_idle(self._draw)

    def _tick(self):
        self._clock_job = None
        if self.app._closed:
            return
        if self.app._panel_phase() in ("running", "paused", "confirming", "listening", "transcribing"):
            self._queue_draw()
            self._clock_job = self.app.root.after(1000, self._tick)

    def _draw(self):
        self._redraw = None
        c, p = self.canvas, self.pal
        w, h = c.winfo_width(), c.winfo_height()
        if w < 60 or h < 34 or self.idle or self.detail:
            return
        from tkinter.font import Font

        def fit(text, face, width, *, tail=False):
            t = " ".join(text.split())
            f = self._font_cache.get(face)
            if f is None:
                f = self._font_cache[face] = Font(root=self.app.root, font=face)
            if f.measure(t) <= width:
                return t
            lo, hi = 0, len(t)
            while lo < hi:
                mid = (lo + hi + 1)//2
                candidate = "…" + t[-mid:] if tail else t[:mid] + "…"
                if f.measure(candidate) <= width:
                    lo = mid
                else:
                    hi = mid-1
            return "…" + t[len(t)-lo:] if tail else t[:lo] + "…"

        phase = self.app._panel_phase()
        if not self.start:
            self.start = time.monotonic()
        running = phase in ("running", "listening", "transcribing", "confirming", "paused")
        if running or not self.elapsed:
            self.elapsed = max(0., time.monotonic() - self.start)
        seconds = int(self.elapsed)
        head = self.goal or T("Ações no computador", "Desktop activity", "Acciones en el equipo")
        size = self.scale
        title_font = self.font(15, "bold")
        y0 = round(23 * size)
        step = round(29*size)
        rows = list(self.steps)
        latest = self.app._status_text
        stream = ""
        if phase in ("paused", "confirming", "failed", "stopping"):
            rows.append(("chip_err" if phase=="failed" else "chip_warn", latest or self.phase_label(), None))
        elif running:
            if phase == "running" and self.reply.strip():
                # Reserve a stable row for live text. Its contents change
                # independently of the activity markers and current status.
                stream = self.reply.rstrip()[-256:]
                rows.append(("stream", "", None))
            rows.append(("active", latest or self.phase_label(), None))
        if self.reply.strip() and not running:
            rows.append(("reply", self.reply.strip(), None))
        if not rows:
            rows.append(("chip", self.phase_label(), None))
        # Include the marker's radius and bottom inset when fitting rows.
        limit = max(1, int((h-y0-round(13*size))//step))
        rows = rows[-limit:]
        key = (w, h, head, tuple(rows), self.scale)
        timer = f"{seconds // 60}:{seconds % 60:02d}"
        stream_width = w - round(22*size) - round(7*size) - 25
        if self._draw_key == key and self._timer_item is not None:
            if self._stream_item is not None and stream != self._stream_text:
                c.itemconfigure(self._stream_item, text=fit(stream, self.font(13), stream_width, tail=True))
                self._stream_text = stream
            if timer != self._timer_text:
                c.itemconfigure(self._timer_item, text=timer)
                self._timer_text = timer
            if running and self._clock_job is None:
                self._clock_job = self.app.root.after(1000, self._tick)
            return
        c.delete("all")
        self._stream_item = None
        self._stream_text = stream
        self._draw_key = key
        c.create_text(15, y0, text=fit(head, title_font, w-100), anchor="w", fill=p["FG"], font=title_font)
        self._timer_item = c.create_text(w-14, y0, text=timer, anchor="e",
                                        fill=p["DIM"], font=("Consolas", -round(12*size)))
        self._timer_text = timer
        c.create_line(14, y0+round(17*size), w-14, y0+round(17*size), fill=p["BORDER"], width=1)
        x = round(22*size)
        y = y0 + step + round(6*size)
        if len(rows)>1:
            c.create_line(x, y, x, y+(len(rows)-1)*step, fill=p["BORDER"], width=1)
        for tag, text, elapsed in rows:
            color = {"active":p["ACCENT"],"chip_ok":p["OK"],"chip_err":p["ERR"],
                     "error":p["ERR"],"chip_warn":p["WARN"],"reply":p["FG"]}.get(tag,p["DIM"])
            r = round(7*size)
            c.create_oval(x-r,y-r,x+r,y+r,outline=color,width=2 if tag=="active" else 1,
                          fill=bar_ui.mix(p["BAR_INPUT"],color,.13))
            if tag=="chip_ok":
                c.create_line(x-3,y,x-1,y+3,x+4,y-3,fill=color,width=2)
            elif tag in ("error","chip_err","chip_warn"):
                c.create_text(x,y,text="!",fill=color,font=self.font(11,"bold"))
            elif tag=="active":
                c.create_oval(x-2,y-2,x+2,y+2,fill=color,outline="")
            face = self.font(13, "bold" if tag=="active" else "normal")
            caption = fit(stream, face, stream_width, tail=True) if tag == "stream" else fit(
                text, face, w-x-r-(83 if elapsed is not None else 25)
            )
            item = c.create_text(x+r+10,y,anchor="w",text=caption,
                                 fill=color if tag in ("chip_warn","chip_err","error") else p["FG"],font=face)
            if tag == "stream":
                self._stream_item = item
            if elapsed is not None:
                c.create_text(w-14,y,text=f"{elapsed:.1f} s",font=self.font(11),fill=p["DIM"],anchor="e")
            y += step
        if running and self._clock_job is None:
            self._clock_job = self.app.root.after(1000, self._tick)

    def phase_label(self):
        return {
            "idle": T("Pronto", "Ready", "Listo"),
            "running": T("Em ação", "Working", "En curso"),
            "listening": T("Ouvindo", "Listening", "Escuchando"),
            "transcribing": T("Transcrevendo", "Transcribing", "Transcribiendo"),
            "confirming": T("Confirme", "Confirm", "Confirma"),
            "stopping": T("Parando", "Stopping", "Deteniendo"),
            "paused": T("Pausado", "Paused", "Pausado"),
            "failed": T("Interrompido", "Interrupted", "Interrumpido"),
            "done": T("Concluído", "Done", "Listo"),
        }[self.app._panel_phase()]

    def translate(self):
        a = self.app
        for widget, (_, label, _) in zip(self.suggestions, starters(), strict=True):
            widget.configure(text="  " + label)
        self.new._hint = T("Nova tarefa", "New task", "Nueva tarea") + " · Ctrl+N"
        self.stop.configure(text=" " + T("Parar", "Stop", "Detener"), fg=self.pal["ERR"], padx=3)
        self.history._hint = T("Histórico de tarefas", "Task history", "Historial de tareas")
        self.end._hint = T("Recolher painel", "Collapse panel", "Contraer panel")
        self.target._hint = T("Escolher janela", "Choose window", "Elegir ventana") + " · Alt+2"
        a.btn_settings._hint = T("Configurações", "Settings", "Configuración") + " · Ctrl+,"
        a.engine_btn._hint = T("Escolher agente", "Choose agent", "Elegir agente")
        a.btn_speed._hint = T("Alterar velocidade", "Change speed", "Cambiar velocidad")
        a.btn_send._hint = T("Executar tarefa", "Run task", "Ejecutar tarea") + " · Enter"
        a._menu_btn._hint = T("Mais opções", "More options", "Más opciones")
        self.subtitle.configure(text=T("Escolha um rascunho e edite antes de enviar", "Choose a draft and edit before sending",
                                       "Elige un borrador y edítalo antes de enviarlo"))
        self.sync()

    def sync(self):
        a, p = self.app, self.pal
        phase = a._panel_phase()
        active = phase not in ("idle","done","failed") or a.busy
        if active and self.idle:
            self.set_idle(False)
        if phase == "failed" and self.idle:
            self.set_idle(False)
        rt = getattr(a, "rt", None)
        bind = getattr(getattr(rt, "desktop", None), "bind", None)
        scope = a._panel_target()
        if bind and scope == "secondary":
            target = bind.process[:23]
        elif scope == "window":
            target = T("Janela atual", "Current window", "Ventana actual")
        else:
            target = T("Desktop · vincular janela", "Desktop · choose window", "Escritorio · elegir ventana")
        physical_warning = (
            a.mode == Mode.REVIEW and not getattr(rt,"isolated",False) and (
                not a.cfg.get("desktop.own_cursor",True) or a.cfg.get("desktop.own_cursor_fallback")=="always"
                or a.background_override is False
            )
        )
        key = (
            phase, active, self.idle, self.detail, bool(rt and a._active_runner),
            a._voice_unavailable, bool(a.continuous and a.listen_enabled), a.speak_enabled,
            a.mode, target, physical_warning, language(),
            a._status_seq if self._hint_before else None,
        )
        if key == getattr(self, "_sync_key", None):
            self._queue_draw()
            return
        self._sync_key = key
        self._configure(self.headline, text=T("Ações rápidas","Quick actions","Acciones rápidas") if self.idle else
                        T("Atividade", "Activity", "Actividad"))
        show, hide = (self.stop, self.new) if active else (self.new, self.stop)
        if not show.winfo_manager():
            hide.pack_forget()
            show.pack(side="right", padx=1)
        if not self.idle and not self.toggle.winfo_manager():
            self.toggle.pack(side="right",padx=2)
        elif self.idle and self.toggle.winfo_manager():
            self.toggle.pack_forget()
        self._configure(self.toggle, text=" " + (T("Etapas","Steps","Pasos") if self.detail else T("Detalhes","Details","Detalles")))
        if rt and (phase=="paused" or (phase=="running" and a._active_runner)):
            self._configure(self.pause, image=self.icon("play" if phase=="paused" else "pause", p["ACCENT"]))
            self.pause._hint = T("Continuar","Resume","Continuar") if phase=="paused" else T("Pausar","Pause","Pausar")
            if not self.pause.winfo_manager():
                self.pause.pack(side="right")
        elif self.pause.winfo_manager():
            self.pause.pack_forget()
        if a._voice_unavailable:
            a.btn_mic._hint = T("Conferir microfone e [voice]", "Check mic and [voice]", "Revisar micro y [voice]")
        elif a.continuous and a.listen_enabled:
            a.btn_mic._hint = T("Pausar escuta contínua", "Pause hands-free listening", "Pausar escucha continua")
        else:
            a.btn_mic._hint = T("Ativar escuta contínua", "Enable hands-free listening", "Activar escucha continua")
        self._configure(self.sound, image=self.icon("sound" if a.speak_enabled else "mute",
                                                   p["ACCENT"] if a.speak_enabled else p["DIM"]))
        self.sound._hint = T("Silenciar respostas","Mute replies","Silenciar respuestas") if a.speak_enabled else T(
            "Ouvir respostas","Read replies aloud","Escuchar respuestas")
        labels = [T("Simular","Dry run","Simular"), T("Guiar","Guide","Guiar"),
                  T("Automático","Auto","Automático") if a.mode==Mode.AUTO else T("Executar","Run","Ejecutar")]
        for (mode, control),label in zip(self.modes.items(),labels,strict=True):
            selected = mode == a.mode or (mode==Mode.REVIEW and a.mode==Mode.AUTO)
            bg = p["BAR_HOVER"] if selected else p["BAR_INPUT"]
            self._configure(control, text=label, fg=p["ACCENT"] if selected else p["DIM"], bg=bg,
                            highlightbackground=p["BAR_INPUT"], cursor="arrow" if active else "hand2")
            for corner in control.winfo_children():
                self._configure(corner, bg=bg)
        info = {
            Mode.GUIDE:T("Indica onde clicar. Você mantém o controle.","Points to controls. You stay in control.","Tú decides dónde hacer clic."),
            Mode.DRY_RUN:T("Mostra o plano sem executar ações.","Shows the plan without taking action.","Muestra el plan sin ejecutar acciones."),
            Mode.REVIEW:T("Usa o próprio cursor e pede confirmação.", "Uses its own cursor and asks for approval.", "Usa su cursor y solicita confirmación."),
            Mode.AUTO:T("Execução automática com limites de segurança.","Automatic operation with safety checks.","Ejecución automática con límites de seguridad."),
        }[a.mode]
        if physical_warning:
            info = T("O mouse físico pode ser usado.", "The physical mouse may be used.", "Puede usar el ratón físico.")
        if not self._hint_before or self._hint_before[0] != a._status_seq:
            self._configure(self.mode, text=info)
        self._configure(self.target, text="  " + target + "  ▾")
        if not self._hint_before and a.pill_lbl.cget("text") != self.phase_label():
            a.pill_lbl.configure(text=self.phase_label())
        self._queue_draw()
