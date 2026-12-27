"""The conversation header, empty state and keyboard affordances of the floating app."""

from __future__ import annotations

from . import bar_ui
from .ui import tr3 as T


def starters() -> tuple[tuple[str, str, str], ...]:
    """Suggestions are drafts. Selecting one must never call a provider or take action."""
    return (
        ("screen", T("Explicar a tela", "Explain this screen", "Explicar la pantalla"),
         T("Explique o que está aberto nesta tela, sem clicar nem digitar.",
           "Explain this screen without clicking or typing.",
           "Explícame esta pantalla sin hacer clic ni escribir.")),
        ("guide", T("Guiar passo a passo", "Guide me", "Guiarme paso a paso"),
         T("Mostre onde clicar, sem fazer por mim. Quero ",
           "Show me where to click without doing it for me. I want to ",
           "Muéstrame dónde hacer clic sin hacerlo por mí. Quiero ")),
        ("edit", T("Revisar um texto", "Review text", "Revisar un texto"),
         T("Revise o texto visível e sugira melhorias sem alterar o documento.",
           "Review the visible text and suggest improvements without editing the document.",
           "Revisa el texto visible y sugiere mejoras sin editar el documento.")),
    )


class ConversationView:
    """Small presentation layer. The popup still owns sessions, actions and the transcript."""

    def __init__(self, app, drawer):
        self.app = app
        self.tk = tk = app._tk
        self.pal = p = app._pal
        self.bg = bg = p["BAR"]
        self.scale = min(1.28, max(1.0, float(app.root.tk.call("tk", "scaling")) * 0.75))
        self.idle = True
        self._hint_before = None
        head = tk.Frame(drawer, bg=bg)
        head.pack(fill="x", padx=16, pady=(10, 13))
        brand = tk.Label(head, bg=bg, bd=0, image=app._photo(
            "workspace-logo", lambda: bar_ui.app_icon(round(40 * self.scale), p)))
        brand.pack(side="left", padx=(0, 10))
        actions = tk.Frame(head, bg=bg)
        actions.pack(side="right")
        self.end = self._button(actions, "close", app._hide)
        self.end.pack(side="right", padx=(4, 0))
        self.sound = app.btn_speak = self._button(actions, "mute", app._toggle_speak)
        self.sound.pack(side="right")
        self.history = self._button(actions, "history", lambda: app._spawn_cli("console"))
        self.history.pack(side="right", padx=(4, 0))
        self.stop = app.btn_stop = self._button(actions, "stop", app._stop_current, color=p["ERR"])
        self.new = app.btn_new = self._button(actions, "plus", app._new_chat, color=p["ACCENT"])

        labels = tk.Frame(head, bg=bg)
        labels.pack(side="left", expand=True, fill="x")
        first = tk.Frame(labels, bg=bg)
        first.pack(fill="x")
        title = tk.Label(first, text="bemtevi", bg=bg, fg=p["FG"], font=self.font(17, "bold"), bd=0)
        title.pack(side="left")
        self.mode = tk.Label(first, bg=bg, fg=p["DIM"], compound="left", font=self.font(12), bd=0)
        self.mode.pack(side="left", padx=(13, 0))
        app._drawer_title = tk.Label(labels, bg=bg, fg=p["DIM"], anchor="w", font=self.font(12), bd=0)
        app._drawer_title.pack(fill="x", pady=(1, 0))
        for widget in (head, brand, title, self.mode, labels, app._drawer_title):
            widget.configure(cursor="fleur")
            widget.bind("<ButtonPress-1>", app._drag_start)
            widget.bind("<B1-Motion>", app._drag_move)
            widget.bind("<ButtonRelease-1>", app._drag_end)

        tk.Frame(drawer, bg=p["BORDER"], height=1).pack(fill="x", padx=15)
        body = app._text_frame = tk.Frame(drawer, bg=bg)
        body.pack(fill="both", expand=True, padx=15, pady=(5, 4))
        app.text = tk.Text(body, width=1, height=1, bg=bg, fg=p["FG"], bd=0, padx=12, pady=12, wrap="word",
                           font=self.font(15), cursor="arrow", insertwidth=0, state="disabled",
                           highlightthickness=0, selectbackground=p["USER_BG"], selectforeground=p["FG"])
        app.text.pack(fill="both", expand=True)
        app.text.bind("<MouseWheel>", app._on_text_wheel)
        self.welcome = tk.Frame(body, bg=bg)
        self.welcome.bind("<Configure>", self._fit)
        self.center = tk.Frame(self.welcome, bg=bg)
        self.center.place(relx=0.5, rely=0.48, anchor="center")
        self.art = tk.Label(self.center, bg=bg, bd=0, image=app._photo(
            "welcome-art", lambda: bar_ui.welcome_art(p, round(100 * self.scale))))
        self.art.pack()
        self.headline = tk.Label(self.center, bg=bg, fg=p["FG"], font=self.font(25, "bold"))
        self.headline.pack(pady=(6, 4))
        self.subtitle = tk.Label(self.center, bg=bg, fg=p["DIM"], font=self.font(14))
        self.subtitle.pack()
        self.rows = tk.Frame(self.center, bg=bg)
        self.rows.pack(pady=(22, 0))
        self.suggestions = []
        for i, (icon, _, _) in enumerate(starters()):
            choice = self._button(self.rows, icon, lambda i=i: self._suggest(i), color=p["ACCENT"], filled=True)
            choice.pack(side="left", padx=4)
            self.suggestions.append(choice)
        self.set_idle(True)
        self.translate()
        self._wire_keyboard()

    def font(self, size: int, weight: str = "normal"):
        return ("Segoe UI", -round(size * self.scale), weight)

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
                    app.pill_lbl.configure(text=text)
            self._hint_before = None
        elif not app.busy and not app.confirm_pending() and getattr(widget, "_hint", ""):
            if not self._hint_before:
                self._hint_before = (getattr(app, "_status_seq", -1), app.pill_lbl.cget("text"))
            app.pill_lbl.configure(text=widget._hint)

    def _wire_keyboard(self):
        a = self.app
        for widget, action in (
            (a.engine_btn, a._show_engine_menu), (a.btn_speed, a._cycle_speed), (a.btn_settings, a._open_settings),
            (a.btn_expand, lambda: a._set_expanded(not a.expanded)), (a._menu_btn, a._show_main_menu),
            (a.btn_mic, a._toggle_listen), (a.btn_send, a._on_send_click),
        ):
            self._accessible(widget, action)
            widget.bind("<FocusIn>", lambda e: e.widget.configure(
                highlightthickness=1, highlightcolor=self.pal["ACCENT"]), add="+")
            widget.bind("<FocusOut>", lambda e: e.widget.configure(highlightthickness=0), add="+")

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

    def _fit(self, event):
        if event.height < 250 * self.scale:
            self.art.pack_forget()
        elif not self.art.winfo_manager():
            self.art.pack(before=self.headline)
        if event.height < 145 * self.scale or event.width < self.rows.winfo_reqwidth() + 12:
            self.rows.pack_forget()
        elif not self.rows.winfo_manager():
            self.rows.pack(pady=(22, 0))
        self.subtitle.configure(wraplength=max(200, event.width - 24))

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

    def set_idle(self, idle):
        self.idle = idle
        if idle:
            self.welcome.place(x=0, y=0, relwidth=1, relheight=1)
            self.welcome.lift()
        else:
            self.welcome.place_forget()

    def translate(self):
        a = self.app
        self.headline.configure(text=T("O que vamos fazer?", "What shall we do?", "¿Qué vamos a hacer?"))
        self.subtitle.configure(text=T(
            "Escolha uma sugestão para editar ou escreva sua tarefa.",
            "Choose a suggestion to edit or type your own task.",
            "Elige una sugerencia para editar o escribe tu tarea.",
        ))
        for widget, (_, label, _) in zip(self.suggestions, starters(), strict=True):
            widget.configure(text="  " + label)
        self.new.configure(text="  " + T("Nova conversa", "New chat", "Nueva charla"))
        self.stop.configure(text="  " + T("Parar", "Stop", "Detener"), fg=self.pal["ERR"])
        self.new._hint = T("Nova conversa", "New chat", "Nueva charla") + "  ·  Ctrl+N"
        self.history._hint = T("Histórico de tarefas", "Task history", "Historial de tareas")
        self.end._hint = T("Ocultar a barra", "Hide bar", "Ocultar barra")
        a.btn_settings._hint = T("Configurações", "Settings", "Configuración") + "  ·  Ctrl+,"
        a.engine_btn._hint = T("Escolher agente", "Choose agent", "Elegir agente")
        a.btn_speed._hint = T("Alterar velocidade", "Change speed", "Cambiar velocidad")
        a.btn_send._hint = T("Enviar", "Send", "Enviar") + "  ·  Enter"
        a._menu_btn._hint = T("Mais opções", "More options", "Más opciones")
        self.sync()

    def sync(self):
        app = self.app
        if app.engine == "live" and app._live is None:
            app.btn_mic._hint = T("Iniciar sessão Live", "Start Live session", "Iniciar sesión Live")
        elif app._voice_unavailable:
            app.btn_mic._hint = T("Conferir microfone e [voice]", "Check mic and [voice]", "Revisar micro y [voice]")
        elif app.continuous and app.listen_enabled:
            app.btn_mic._hint = T("Pausar escuta contínua", "Pause hands-free listening", "Pausar escucha continua")
        else:
            app.btn_mic._hint = T("Ativar escuta contínua", "Enable hands-free listening", "Activar escucha continua")
        active = app.busy or app._listening or app._transcribing or app.confirm_pending()
        show, hide = (self.stop, self.new) if active else (self.new, self.stop)
        if not show.winfo_manager():
            hide.pack_forget()
            show.pack(side="right", padx=(0, 6))
        if app.speak_enabled:
            self.sound.configure(image=self.icon("sound", self.pal["ACCENT"]))
            self.sound._hint = T("Silenciar respostas", "Mute replies", "Silenciar respuestas")
        else:
            self.sound.configure(image=self.icon("mute", self.pal["DIM"]))
            self.sound._hint = T("Ouvir respostas", "Read replies aloud", "Escuchar respuestas")
        modes = {
            "guide": T("Guia", "Guide", "Guía"),
            "review": T("Revisão", "Review", "Revisión"),
            "dry-run": T("Simulação", "Dry run", "Simulación"),
            "auto": T("Automático", "Automatic", "Automático"),
        }
        name = app.mode.value
        color = self.pal["WARN"] if name == "auto" else self.pal["DIM"]
        self.mode.configure(text=" " + modes[name], fg=color, image=self.icon("shield", color))
