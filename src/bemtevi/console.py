"""Tk Console: searchable run history + read-only replay with a schematic preview of each step.

Nothing here executes desktop actions: it only reads the JSONL journals under `runs_dir()`.
Entry point: `bemtevi console [run]` (CLI `--print`/`--json`/`--list` work headless).
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Any

from .config import Config
from .core.history import (
    STATE_ICONS,
    STATUS_LABELS,
    can_resume,
    filter_steps,
    list_run_history,
    map_to_canvas,
    resume_draft,
    run_matches,
    search_runs,
    step_capture,
)
from .ui import tr3 as T

BG = "#0D1119"
PANEL = "#141B27"
PANEL2 = "#1B2535"
BORDER = "#2a3142"
FG = "#F2F5FA"
DIM = "#A9B5C9"
ACCENT = "#FFBF36"
ACCENT_FG = "#15100a"
OK = "#5ad67d"
ERR = "#ff6b6b"
WARN = "#ffd166"
GREEN = "#38d66b"
GREEN_FG = "#06210f"


class ConsoleApp:
    def __init__(self, *, base_dir: Path | None = None, initial_run: str | None = None, initial_search: str = ""):
        import tkinter as tk

        from .core.winapi import enable_dpi_awareness

        enable_dpi_awareness()
        self.tk = tk
        self.base_dir = base_dir
        self._suppress = False
        self._playing = False
        self._play_job: str | None = None
        self._play_pos = 0
        self.current_run: dict[str, Any] | None = None
        self.current_steps: list[dict[str, Any]] = []
        self.selected_step: dict[str, Any] | None = None
        self.runs: list[dict[str, Any]] = []
        self._visible_runs: list[dict[str, Any]] = []

        from tkinter import ttk

        from PIL import ImageTk

        from .bar_ui import app_icon
        from .ui import apply_theme, create_root, set_language

        cfg = Config.load()
        set_language(str(cfg.get("ui.language", "pt")))
        pal = apply_theme(sys.modules[__name__], str(cfg.get("ui.theme", "midnight")))
        root = create_root()
        self.root = root
        root.title("bemtevi Console")
        width = max(820, min(1240, root.winfo_screenwidth() - 24))
        height = max(390, min(780, root.winfo_screenheight() - 100))
        root.geometry(f"{width}x{height}")
        root.minsize(820, 390)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self._close)

        # ---------------- header
        header = tk.Frame(root, bg=BG, padx=14, pady=10)
        header.pack(fill="x")
        self.brand_icon = ImageTk.PhotoImage(app_icon(root.winfo_pixels("26p"), pal), master=root)
        root.iconphoto(False, self.brand_icon)
        tk.Label(header, image=self.brand_icon, bg=BG).pack(side="left")
        tk.Label(header, text="bemtevi", bg=BG, fg=FG, font=("Segoe UI", 15, "bold")).pack(side="left", padx=8)
        tk.Label(header, text=T("Console", "Console", "Consola"), bg=BG, fg=DIM, font=("Segoe UI", 11)).pack(side="left")
        self.search_var = tk.StringVar(value=initial_search)
        right = tk.Frame(header, bg=BG)
        right.pack(side="right")
        tk.Label(right, text=T("Buscar   Ctrl+F", "Search   Ctrl+F", "Buscar   Ctrl+F"), bg=BG, fg=DIM, font=("Segoe UI", 11)).pack(side="left", padx=(0, 4))
        self.search_entry = tk.Entry(
            right, textvariable=self.search_var, bg=PANEL, fg=FG, insertbackground=ACCENT, relief="flat",
            font=("Segoe UI", 10), width=22, highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT,
        )
        self.search_entry.pack(side="left", ipady=4, padx=(0, 8))
        self.search_entry.bind("<KeyRelease>", lambda _e: self._apply_search())
        tk.Button(
            right, text=T("Atualizar", "Refresh", "Actualizar"), command=self.refresh, bg=PANEL2, fg=FG, relief="flat", bd=0,
            activebackground=BORDER, activeforeground=FG, font=("Segoe UI", 9), padx=10, pady=4, cursor="hand2",
        ).pack(side="left")

        # ---------------- body
        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        body.grid_rowconfigure(0, weight=1)
        for index, weight in enumerate((30, 31, 39)):
            body.grid_columnconfigure(index, weight=weight, uniform="columns")

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Treeview", fieldbackground=PANEL, background=PANEL, foreground=FG, borderwidth=1,
                        lightcolor=PANEL, darkcolor=PANEL, bordercolor=PANEL,
                        font=("Segoe UI", 10), rowheight=root.winfo_pixels("27p"))
        style.map("Treeview", background=[("selected", PANEL2)], foreground=[("selected", ACCENT)],
                  bordercolor=[("focus", ACCENT), ("!focus", PANEL)])
        style.configure("Vertical.TScrollbar", background=PANEL2, troughcolor=PANEL, arrowcolor=DIM,
                        bordercolor=PANEL, lightcolor=PANEL2, darkcolor=PANEL2, arrowsize=10)
        style.map("Vertical.TScrollbar", background=[("active", BORDER)])

        # ---- runs column
        left = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        head_l = tk.Frame(left, bg=PANEL, padx=10, pady=8)
        head_l.pack(fill="x")
        tk.Label(head_l, text=T("Histórico", "History", "Historial"), bg=PANEL, fg=FG, font=("Segoe UI", 10, "bold")).pack(side="left")
        self.count_lbl = tk.Label(head_l, text="", bg=PANEL, fg=DIM, font=("Segoe UI", 8))
        self.count_lbl.pack(side="right")
        self.interrupted_only = tk.BooleanVar(value=False)
        tk.Checkbutton(
            left, text=T("Só tarefas que posso retomar", "Only resumable tasks", "Solo tareas reanudables"), variable=self.interrupted_only, command=self._apply_search,
            bg=PANEL, fg=FG, selectcolor=PANEL2, activebackground=PANEL, activeforeground=ACCENT,
            anchor="w", font=("Segoe UI", 9),
        ).pack(fill="x", padx=6, pady=(0, 6))
        self.runs_lb = ttk.Treeview(
            left, columns=("stamp", "title"), show="", selectmode="browse", takefocus=True, height=1,
        )
        self.runs_lb.column("stamp", width=root.winfo_pixels("79p"), stretch=False, anchor="center")
        self.runs_lb.column("title", width=1, stretch=True)
        self.runs_lb.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=(0, 6))
        sb1 = ttk.Scrollbar(left, command=self.runs_lb.yview)
        sb1.pack(side="right", fill="y", pady=(0, 6))
        self.runs_lb.configure(yscrollcommand=sb1.set)
        self.runs_lb.bind("<<TreeviewSelect>>", self._on_run_select)

        # ---- steps column
        mid = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        mid.grid(row=0, column=1, sticky="nsew", padx=(0, 8))
        head_m = tk.Frame(mid, bg=PANEL, padx=10, pady=8)
        head_m.pack(fill="x")
        tk.Label(head_m, text=T("Passos", "Steps", "Pasos"), bg=PANEL, fg=FG, font=("Segoe UI", 10, "bold")).pack(side="left")
        self.steps_title = tk.Label(head_m, text="", bg=PANEL, fg=DIM, font=("Segoe UI", 8))
        self.steps_title.pack(side="right")
        self.run_meta = tk.Label(
            mid, text="", bg=PANEL, fg=DIM, font=("Segoe UI", 9), anchor="w", justify="left", padx=10,
        )
        self.run_meta.pack(fill="x")
        self.resume_btn = tk.Button(
            mid, text=T("Preparar retomada…", "Prepare to resume…", "Preparar reanudación…"), command=self._review_resume, bg=ACCENT, fg=ACCENT_FG,
            disabledforeground=DIM, pady=5,
            relief="flat", activebackground=BORDER, activeforeground=FG, font=("Segoe UI", 9, "bold"),
        )
        self.resume_btn.pack(fill="x", padx=10, pady=6)
        self.steps_lb = ttk.Treeview(
            mid, columns=("index", "title"), show="", selectmode="browse", takefocus=True, height=1,
        )
        self.steps_lb.column("index", width=root.winfo_pixels("40p"), stretch=False, anchor="center")
        self.steps_lb.column("title", width=1, stretch=True)
        self.steps_lb.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=(4, 6))
        sb2 = ttk.Scrollbar(mid, command=self.steps_lb.yview)
        sb2.pack(side="right", fill="y", pady=(4, 6))
        self.steps_lb.configure(yscrollcommand=sb2.set)
        self.steps_lb.bind("<<TreeviewSelect>>", self._on_step_select)

        # ---- preview column
        rightp = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        rightp.grid(row=0, column=2, sticky="nsew")
        head_r = tk.Frame(rightp, bg=PANEL, padx=10, pady=8)
        head_r.pack(fill="x")
        tk.Label(head_r, text=T("Prévia", "Preview", "Vista previa"), bg=PANEL, fg=FG, font=("Segoe UI", 10, "bold")).pack(side="left")
        self.step_meta = tk.Label(head_r, text="", bg=PANEL, fg=DIM, font=("Segoe UI", 8))
        self.step_meta.pack(side="right")
        self.canvas = tk.Canvas(rightp, bg=BG, highlightthickness=0, height=1, bd=0)
        self.canvas.pack(fill="both", expand=True, padx=8, pady=(0, 6))
        self.canvas.bind("<Configure>", lambda _e: self._draw_preview())
        self.detail = tk.Text(
            rightp, height=5 if height < 560 else 8, bg=PANEL, fg=FG, font=("Segoe UI", 9), spacing3=4, wrap="word", bd=0, highlightthickness=0,
            padx=10, pady=6, insertbackground=FG, selectbackground="#33415c",
        )
        self.detail.pack(fill="x", padx=8)
        self.detail.configure(state="disabled")
        ctrl = tk.Frame(rightp, bg=PANEL, padx=8, pady=8)
        ctrl.pack(fill="x", before=self.canvas, side="bottom")
        self.play_text = T("▶  Reproduzir", "▶  Play", "▶  Reproducir")
        btns = [
            ("◀", lambda: self._step_by(-1), "passo anterior"),
            (self.play_text, self._toggle_play, "replay visual (não executa nada)"),
            ("▶", lambda: self._step_by(1), "próximo passo"),
            ("■", self._stop_play, "parar replay"),
        ]
        self.play_btn = None
        for text, cmd, tip in btns:
            b = tk.Button(
                ctrl, text=text, command=cmd, bg=PANEL2, fg=FG, relief="flat", bd=0, activebackground=BORDER,
                activeforeground=ACCENT, font=("Segoe UI", 9, "bold"), padx=10, pady=4, cursor="hand2",
            )
            b.pack(side="left", padx=(0, 6))
            if text == self.play_text:
                self.play_btn = b
            _ = tip
        tools = tk.Frame(rightp, bg=PANEL, padx=8)
        tools.pack(fill="x", before=ctrl, side="bottom")
        for text, cmd in (
            (T("Abrir pasta", "Open folder", "Abrir carpeta"), self._open_folder),
            (T("Copiar JSONL", "Copy JSONL", "Copiar JSONL"), self._copy_jsonl),
            (T("Copiar log", "Copy log", "Copiar log"), self._copy_log),
        ):
            b = tk.Button(
                tools, text=text, command=cmd, bg=PANEL, fg=DIM, relief="flat", bd=0, activebackground=PANEL2,
                activeforeground=FG, font=("Segoe UI", 8), padx=8, pady=4, cursor="hand2",
            )
            b.pack(side="right", padx=(6, 0))
        self.empty = tk.Frame(body, bg=PANEL)
        center = tk.Frame(self.empty, bg=PANEL)
        center.place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(center, image=self.brand_icon, bg=PANEL).pack()
        self.empty_title = tk.Label(center, bg=PANEL, fg=FG, font=("Segoe UI", 15, "bold"))
        self.empty_title.pack(pady=(10, 6))
        self.empty_hint = tk.Label(center, bg=PANEL, fg=DIM, font=("Segoe UI", 10), wraplength=455)
        self.empty_hint.pack()
        self.empty_action = tk.Button(center, bg=PANEL2, fg=ACCENT, relief="flat", padx=14, pady=5,
                                      activeforeground=FG, activebackground=BORDER, command=self._reset_filters)
        self.empty_action.pack(pady=14)
        self._flash_job: str | None = None

        # ---------------- footer
        footer = tk.Frame(root, bg=BG, padx=14, pady=6)
        footer.pack(fill="x")
        self.status_lbl = tk.Label(
            footer, text="", bg=BG, fg=DIM, font=("Segoe UI", 8), anchor="w", justify="left",
        )
        self.status_lbl.pack(side="left", fill="x", expand=True)
        root.bind("<Control-f>", self._focus_search)
        root.bind("<F5>", lambda e: self.refresh())
        self.search_entry.bind("<Escape>", self._reset_filters)
        for target in (self.runs_lb, self.steps_lb):
            target.bind("<Left>", lambda e: self._step_by(-1) or "break")
            target.bind("<Right>", lambda e: self._step_by(1) or "break")
            target.bind("<space>", lambda e: self._toggle_play() or "break")
        self.refresh(select_id=initial_run)

    def _focus_search(self, event=None):
        self.search_entry.focus_set()
        self.search_entry.selection_range(0, "end")
        return "break"

    def _reset_filters(self, event=None):
        self.search_var.set("")
        self.interrupted_only.set(False)
        self.refresh()
        return "break"

    def _flash(self, text: str, *, ok: bool = True) -> None:
        try:
            self.status_lbl.configure(text=text, fg=OK if ok else ERR)
            if self._flash_job is not None:
                try:
                    self.root.after_cancel(self._flash_job)
                except Exception:
                    pass
            self._flash_job = self.root.after(2600, self._reset_status)
        except Exception:
            pass

    def _reset_status(self) -> None:
        if self._flash_job is not None:
            self.root.after_cancel(self._flash_job)
            self._flash_job = None
        self.status_lbl.configure(text=T(
            "Histórico local   ·   Replay somente leitura        ← →   Navegar       Espaço   Reproduzir       F5   Atualizar",
            "Local history   ·   Read-only replay        ← →   Navigate       Space   Play       F5   Refresh",
            "Historial local   ·   Solo lectura        ← →   Navegar       Espacio   Reproducir       F5   Actualizar",
        ), fg=DIM)

    def _copy_text(self, text: str, label: str) -> bool:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
            self._flash(label)
            return True
        except Exception as exc:
            self._flash(f"não consegui copiar: {exc}", ok=False)
            return False

    def _copy_log(self) -> None:
        run = self.current_run
        if not run:
            self._flash("nenhuma execução selecionada", ok=False)
            return
        from .core.history import format_run_text

        self._copy_text(format_run_text(run), "log copiado para a área de transferência")

    def _copy_jsonl(self) -> None:
        run = self.current_run
        if not run:
            self._flash("nenhuma execução selecionada", ok=False)
            return
        try:
            text = (Path(run["dir"]) / "events.jsonl").read_text(encoding="utf-8")
        except Exception as exc:
            self._flash(f"sem events.jsonl: {exc}", ok=False)
            return
        self._copy_text(text, "JSONL copiado para a área de transferência")

    def _open_folder(self) -> None:
        run = self.current_run
        if not run:
            self._flash("nenhuma execução selecionada", ok=False)
            return
        try:
            folder = str(Path(run["dir"]))
            if hasattr(os, "startfile"):
                os.startfile(folder)  # type: ignore[attr-defined]
            else:
                import subprocess

                subprocess.Popen(["xdg-open", folder])
            self._flash("pasta aberta")
        except Exception as exc:
            self._flash(f"não consegui abrir a pasta: {exc}", ok=False)

    def _close(self) -> None:
        self._stop_play()
        if self._flash_job is not None:
            try:
                self.root.after_cancel(self._flash_job)
            except Exception:
                pass
            self._flash_job = None
        try:
            self.root.destroy()
        except Exception:
            pass

    def refresh(self, select_id: str | None = None) -> None:
        self.runs = list_run_history(self.base_dir)
        self._apply_search(select_id=select_id)

    def _apply_search(self, select_id: str | None = None) -> None:
        q = self.search_var.get().strip()
        visible = search_runs(self.runs, q)
        if self.interrupted_only.get():
            visible = [r for r in visible if can_resume(r)]
        target_id = select_id or (self.current_run or {}).get("id")
        self._suppress = True
        try:
            self._visible_runs = visible
            self.runs_lb.delete(*self.runs_lb.get_children())
            for i, r in enumerate(visible):
                stamp = str(r.get("started_at") or "")
                when = f"{stamp[8:10]}/{stamp[5:7]} {stamp[11:16]}" if "T" in stamp else "—"
                icon = {"done": "✓", "stopped": "■", "failed": "✗"}.get(r["status"], "…")
                goal = " ".join(str(r.get("goal") or r["label"]).split())
                self.runs_lb.insert("", "end", iid=str(i), values=(f"{icon}  {when}", goal), tags=(r["status"],))
            for tag, color in (("failed", ERR), ("stopped", WARN), ("done", FG)):
                self.runs_lb.tag_configure(tag, foreground=color)
            idx = next((i for i, r in enumerate(visible) if r["id"] == target_id), 0 if visible else None)
            if idx is not None:
                self.runs_lb.selection_set(idx)
                self.runs_lb.focus(idx)
                self.runs_lb.see(idx)
            self.count_lbl.configure(text=f"{len(visible)} / {len(self.runs)}")
        finally:
            self._suppress = False
        if idx is None:
            self._select_run(None)
        else:
            self._select_run(visible[idx])

    def _on_run_select(self, _event=None) -> None:
        if self._suppress:
            return
        sel = self.runs_lb.selection()
        if not sel:
            return
        i = int(sel[0])
        if 0 <= i < len(self._visible_runs) and self._visible_runs[i] is not self.current_run:
            self._stop_play()
            self._select_run(self._visible_runs[i])

    def _select_run(self, run: dict[str, Any] | None) -> None:
        self._stop_play()
        self.current_run = run
        eligible = can_resume(run)
        self.resume_btn.configure(state="normal" if eligible else "disabled", bg=ACCENT if eligible else PANEL2)
        self._reset_status()
        self.empty.place_forget()
        q = self.search_var.get().strip()
        if run is None:
            self.current_steps = []
            self.selected_step = None
            self._suppress = True
            self.steps_lb.delete(*self.steps_lb.get_children())
            self._suppress = False
            self.steps_title.configure(text="")
            self.run_meta.configure(text="")
            self._set_detail("")
            self._draw_preview()
            if self.runs:
                title = T("Nenhum resultado", "No matches", "Sin resultados")
                hint = T("Tente outra busca ou limpe os filtros.", "Try another search or clear filters.", "Prueba otra búsqueda o borra los filtros.")
                action = T("Limpar filtros", "Clear filters", "Borrar filtros")
            else:
                title = T("Seu histórico começa aqui", "Your history starts here", "Tu historial empieza aquí")
                hint = T("Use Testar sem chave no primeiro uso e volte aqui para rever os passos da demonstração.",
                         "Try the offline demo in First run, then return here to review the steps.",
                         "Prueba la demo sin clave en Primer uso y vuelve aquí para revisar los pasos.")
                action = T("Atualizar", "Refresh", "Actualizar")
            self.empty_title.configure(text=title)
            self.empty_hint.configure(text=hint)
            self.empty_action.configure(text=action)
            self.empty.place(x=0, y=0, relwidth=1, relheight=1)
            return
        steps = filter_steps(run, q)
        self.current_steps = steps
        self._suppress = True
        try:
            self.steps_lb.delete(*self.steps_lb.get_children())
            for i, step in enumerate(steps):
                icon = STATE_ICONS.get(step["state"], "•")
                self.steps_lb.insert("", "end", iid=str(i), values=(f"{step['i']:02}   {icon}", step["title"]),
                                     tags=(step["state"],))
            for tag, color in (("falhou", ERR), ("negado", WARN), ("info", DIM)):
                self.steps_lb.tag_configure(tag, foreground=color)
            self.steps_title.configure(text=f"{len(steps)} / {len(run['steps'])}" if q else str(len(steps)))
            self.run_meta.configure(
                text=(
                    f"{STATUS_LABELS.get(str(run.get('status')), run.get('status'))} · {run.get('mode', '?')} · "
                    f"{run.get('planner', '?')}\n{run.get('goal', '')[:110]}"
                )
            )
            if steps:
                self.steps_lb.selection_set(0)
                self.steps_lb.focus(0)
        finally:
            self._suppress = False
        if steps:
            self._show_step(steps[0])
        else:
            self.selected_step = None
            self._set_detail(T("Nenhum passo nesta execução.", "No steps in this run.", "Esta ejecución no tiene pasos."))
            self._draw_preview()

    def _review_resume(self) -> None:
        run = self.current_run
        if not run or not (draft := resume_draft(run)):
            return
        self._stop_play()
        tk = self.tk
        dialog = tk.Toplevel(self.root, bg=PANEL, padx=16, pady=16)
        dialog.title(T("Retomar tarefa", "Resume task", "Reanudar tarea") + " · bemtevi")
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.transient(self.root)
        dialog.grab_set()
        tk.Label(dialog, text=T("Revise o rascunho", "Review your draft", "Revisa el borrador"),
                 bg=PANEL, fg=FG, font=("Segoe UI", 14, "bold")).pack(anchor="w")
        tk.Label(dialog, text=T(
            "Remova dados pessoais e confira o modo e o monitor. O envio é manual e inicia uma nova conversa.",
            "Remove personal data and check the mode and monitor. Sending manually starts a new conversation.",
            "Quita los datos personales y revisa el modo y el monitor. El envío manual inicia una conversación nueva.",
        ), bg=PANEL, fg=DIM, justify="left", font=("Segoe UI", 9), wraplength=490).pack(anchor="w", pady=(5, 12))
        editor = tk.Text(dialog, height=8, width=74, wrap="word", bg=PANEL2, fg=FG, insertbackground=ACCENT,
                         font=("Segoe UI", 10), padx=10, pady=8, relief="flat", undo=True,
                         highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT)
        editor.insert("1.0", draft)
        editor.pack(fill="both", expand=True)
        editor.focus_set()
        hint = tk.Label(dialog, bg=PANEL, fg=WARN, wraplength=520, justify="left")
        hint.pack(anchor="w", pady=6)

        def submit(copy: bool = False) -> None:
            text = editor.get("1.0", "end-1c").strip()
            if not text:
                hint.configure(text="Informe um objetivo antes de continuar.")
                return
            if copy:
                message = "Rascunho copiado. Cole em uma nova conversa e revise antes de enviar."
                hint.configure(text=message if self._copy_text(text, message) else "Falha ao copiar o rascunho.")
                return
            send.configure(state="disabled")
            editor.configure(state="disabled")
            hint.configure(text="Abrindo o rascunho local…")
            result: list[tuple[bool, str]] = []

            def work() -> None:
                try:
                    from .popup import stage_popup_draft

                    result.append(stage_popup_draft(text))
                except Exception:
                    result.append((False, "Não foi possível abrir o rascunho."))

            def poll() -> None:
                if not result:
                    dialog.after(100, poll)
                elif result[0][0]:
                    dialog.destroy()
                    self._flash(result[0][1])
                else:
                    editor.configure(state="normal")
                    send.configure(state="normal")
                    hint.configure(text=result[0][1] + " Você também pode copiar e colar em uma nova conversa.")

            threading.Thread(target=work, name="bemtevi-resume", daemon=True).start()
            dialog.after(100, poll)

        def button(label, command, primary=False):
            return tk.Button(dialog, text=label, command=command, bg=ACCENT if primary else PANEL2,
                             fg=ACCENT_FG if primary else FG, activebackground=BORDER, activeforeground=FG,
                             font=("Segoe UI", 9, "bold"), relief="flat", bd=0, padx=10, pady=6, cursor="hand2")

        send = button(T("Revisar no bemtevi", "Review in bemtevi", "Revisar en bemtevi"), submit, primary=True)
        send.pack(side="right")
        button(T("Copiar rascunho", "Copy draft", "Copiar borrador"), lambda: submit(True)).pack(side="right", padx=8)
        button(T("Fechar", "Close", "Cerrar"), dialog.destroy).pack(side="left")

    def _on_step_select(self, _event=None) -> None:
        if self._suppress:
            return
        sel = self.steps_lb.selection()
        if not sel:
            return
        i = int(sel[0])
        if 0 <= i < len(self.current_steps) and self.current_steps[i] is not self.selected_step:
            self._stop_play()
            self._show_step(self.current_steps[i])

    def _show_step(self, step: dict[str, Any]) -> None:
        self.selected_step = step
        try:
            idx = self.current_steps.index(step)
        except ValueError:
            idx = 0
        self._play_pos = idx
        self.step_meta.configure(text=f"{step.get('i')} / {len(self.current_run.get('steps') or []) if self.current_run else '?'}")
        icon = STATE_ICONS.get(str(step.get("state")), "•")
        lines = [f"{icon} {step.get('title', '')}"]
        if step.get("raw"):
            lines.append(T("Comando", "Command", "Comando") + "  ·  " + step["raw"])
        if step.get("verdict"):
            lines.append(f"política: {step.get('verdict')} ({step.get('risk', '?')})" + (f" — {step.get('reason')}" if step.get("reason") else ""))
        res = T("Resultado", "Result", "Resultado") + "  ·  " + str(step.get("state"))
        if step.get("detail"):
            res += f" — {step.get('detail')}"
        if step.get("ms"):
            res += f" ({step.get('ms')} ms)"
        lines.append(res)
        tgt = step.get("target") or {}
        if tgt:
            bits = []
            if tgt.get("label"):
                bits.append(str(tgt["label"]))
            if tgt.get("rect"):
                bits.append(f"rect={tgt.get('rect')}")
            elif "x" in tgt:
                bits.append(f"ponto=({tgt.get('x')},{tgt.get('y')})")
            if bits:
                lines.append(T("Alvo", "Target", "Objetivo") + "  ·  " + " · ".join(bits))
        if step.get("foreground"):
            lines.append(T("Janela", "Window", "Ventana") + "  ·  " + step["foreground"])
        self._set_detail("\n".join(lines))
        self._draw_preview()

    def _set_detail(self, text: str) -> None:
        try:
            self.detail.configure(state="normal")
            self.detail.delete("1.0", "end")
            self.detail.insert("1.0", text)
            self.detail.configure(state="disabled")
        except Exception:
            pass

    # ------------------------------------------------------------------ playback
    def _stop_play(self) -> None:
        self._playing = False
        if self._play_job is not None:
            try:
                self.root.after_cancel(self._play_job)
            except Exception:
                pass
            self._play_job = None
        if self.play_btn is not None:
            try:
                self.play_btn.configure(text=self.play_text)
            except Exception:
                pass

    def _toggle_play(self) -> None:
        if not self.current_steps:
            return
        if self._playing:
            self._stop_play()
            return
        if self._play_pos >= len(self.current_steps) - 1:
            self._play_pos = 0
        self._playing = True
        if self.play_btn is not None:
            self.play_btn.configure(text=T("Pausar", "Pause", "Pausar"))
        self._play_job = self.root.after(350, self._advance_play)

    def _advance_play(self) -> None:
        self._play_job = None
        if not self._playing or not self.current_steps:
            return
        nxt = self._play_pos + 1
        if nxt >= len(self.current_steps):
            self._stop_play()
            return
        self._play_pos = nxt
        self._suppress = True
        try:
            self.steps_lb.selection_set(nxt)
            self.steps_lb.focus(nxt)
            self.steps_lb.see(nxt)
        finally:
            self._suppress = False
        self._show_step(self.current_steps[nxt])
        step = self.current_steps[nxt]
        try:
            ms = int(step.get("ms") or 0)
        except Exception:
            ms = 0
        delay = max(850, min(2400, ms + 650 if step.get("type") == "command" else 1100))
        self._play_job = self.root.after(delay, self._advance_play)

    def _step_by(self, delta: int) -> None:
        if not self.current_steps:
            return
        self._stop_play()
        i = max(0, min(len(self.current_steps) - 1, self._play_pos + delta))
        self._play_pos = i
        self._suppress = True
        try:
            self.steps_lb.selection_set(i)
            self.steps_lb.focus(i)
            self.steps_lb.see(i)
        finally:
            self._suppress = False
        self._show_step(self.current_steps[i])

    # ------------------------------------------------------------------ preview drawing
    def _draw_preview(self) -> None:
        cv = self.canvas
        try:
            cv.delete("all")
            w = max(60, int(cv.winfo_width()))
            h = max(60, int(cv.winfo_height()))
        except Exception:
            return
        step = self.selected_step
        if step is None:
            cv.create_text(w // 2, h // 2, text=T("Selecione um passo", "Select a step", "Selecciona un paso"), fill=DIM, font=("Segoe UI", 10))
            return
        cap = step_capture(step)
        cl, ct, cw, ch = cap
        margin_x, top_pad, bottom_pad = 14, 14, 30
        avail_w, avail_h = w - margin_x * 2, h - top_pad - bottom_pad
        scale = min(avail_w / max(1, cw), avail_h / max(1, ch))
        bw, bh = max(20.0, cw * scale), max(20.0, ch * scale)
        bx, by = margin_x + (avail_w - bw) / 2, top_pad + (avail_h - bh) / 2
        box = (bx, by, bw, bh)
        drew_frame = False
        frame_rel = str(step.get("frame") or "")
        if frame_rel and self.current_run:
            try:
                from PIL import Image, ImageTk

                fp = Path(self.current_run.get("dir", "")) / frame_rel
                if fp.exists():
                    im = Image.open(fp).convert("RGB").resize(
                        (max(1, int(round(bw))), max(1, int(round(bh)))), Image.Resampling.LANCZOS
                    )
                    self._preview_photo = ImageTk.PhotoImage(im)
                    cv.create_image(bx, by, anchor="nw", image=self._preview_photo)
                    cv.create_rectangle(bx, by, bx + bw, by + bh, outline=BORDER, width=1)
                    drew_frame = True
            except Exception:
                drew_frame = False
        if not drew_frame:
            cv.create_rectangle(bx, by, bx + bw, by + bh, fill=PANEL, outline=BORDER, width=1)
            # faint thirds
            cv.create_line(bx + bw / 3, by, bx + bw / 3, by + bh, fill=BORDER, dash=(3, 6))
            cv.create_line(bx + 2 * bw / 3, by, bx + 2 * bw / 3, by + bh, fill=BORDER, dash=(3, 6))
            cv.create_line(bx, by + bh / 2, bx + bw, by + bh / 2, fill=BORDER, dash=(3, 6))
        cap_note = T("miniatura local", "local thumbnail", "miniatura local") if drew_frame else T(
            "prévia esquemática", "schematic preview", "vista esquemática",
        )
        cv.create_text(
            margin_x, h - 10, anchor="w", fill=DIM, font=("Segoe UI", 8),
            text=f"monitor {cw}×{ch} @ {cl},{ct} · {cap_note}",
        )
        fg_title = str(step.get("foreground") or "")
        if fg_title:
            cv.create_text(bx + 6, by + 5, anchor="nw", fill=DIM, font=("Segoe UI", 8), text=fg_title[:70])

        tgt = step.get("target") or {}
        state = str(step.get("state") or "ok")
        color = {"ok": ACCENT, "dry-run": DIM, "negado": ERR, "falhou": ERR}.get(state, ACCENT)
        kind = str(step.get("kind") or "")

        def C(sx: Any, sy: Any) -> tuple[float, float]:
            return map_to_canvas(float(sx), float(sy), cap, box)

        anchor: tuple[float, float] | None = None
        try:
            rect = tgt.get("rect")
            if isinstance(rect, (list, tuple)) and len(rect) == 4:
                x0, y0 = C(rect[0], rect[1])
                x1, y1 = C(rect[2], rect[3])
                cv.create_rectangle(x0, y0, x1, y1, outline=color, width=2)
                tick = 7
                for (ax, ay, dx, dy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
                    cv.create_line(ax, ay, ax + dx * tick, ay, fill=color, width=3)
                    cv.create_line(ax, ay, ax, ay + dy * tick, fill=color, width=3)
                lab = str(tgt.get("label") or "")
                if lab:
                    cv.create_text(x0, max(by + 4, y0 - 4), anchor="sw", fill=ACCENT, font=("Segoe UI", 8, "bold"), text=lab[:34])
                anchor = ((x0 + x1) / 2, (y0 + y1) / 2)
            if "x" in tgt and "y" in tgt and not isinstance(rect, (list, tuple)):
                px, py = C(tgt["x"], tgt["y"])
                anchor = (px, py)
                if kind == "drag" and "x2" in tgt:
                    qx, qy = C(tgt["x2"], tgt["y2"])
                    cv.create_line(px, py, qx, qy, fill=DIM, width=2, dash=(6, 4))
                    cv.create_line(px, py, qx, qy, fill=color, width=3)
                    for (zx, zy) in ((px, py), (qx, qy)):
                        cv.create_oval(zx - 6, zy - 6, zx + 6, zy + 6, outline=color, width=2)
                    px, py = qx, qy
                else:
                    cv.create_oval(px - 24, py - 24, px + 24, py + 24, outline=color, width=2)
                    cv.create_oval(px - 16, py - 16, px + 16, py + 16, outline=color, width=3)
                    cv.create_oval(px - 3, py - 3, px + 3, py + 3, fill=color, outline=color)
                    cv.create_line(px - 30, py, px - 18, py, fill=color, width=2)
                    cv.create_line(px + 18, py, px + 30, py, fill=color, width=2)
                    cv.create_line(px, py - 30, px, py - 18, fill=color, width=2)
                    cv.create_line(px, py + 18, px, py + 30, fill=color, width=2)
            if kind == "callout":
                tx, ty = tgt.get("tx", tgt.get("x")), tgt.get("ty", tgt.get("y"))
                text = str(tgt.get("text") or (step.get("args") or {}).get("text") or "")
                if tx is not None and ty is not None and text:
                    anchor = C(tx, ty)
                    self._draw_bubble(cv, anchor, f"{step.get('i')}. {text}", GREEN, GREEN_FG, max_w=min(230, max(120, int(bw * 0.55))), bounds=(bx, by, bx + bw, by + bh))
            elif kind == "say":
                txt = str((step.get("args") or {}).get("text") or step.get("detail") or "")
                self._draw_bubble(cv, (bx + bw / 2, by + bh * 0.45), f'“{txt[:140]}”', PANEL2, FG, max_w=min(320, max(140, int(bw * 0.7))), bounds=(bx, by, bx + bw, by + bh), anchor_target=None)
        except Exception:
            pass

        # State/description chip when there is no specific decoration.
        label = str(step.get("title") or "")
        if kind in ("type", "press", "scroll") and anchor is not None:
            if kind == "type":
                badge = '⌨ digitando: "' + str((step.get("args") or {}).get("text", ""))[:28] + '"'
                bcol, bfg = "#111318", "#d9ffe6"
            elif kind == "press":
                from .core.annotations import _pretty_keys

                badge = "⌨ " + _pretty_keys(str((step.get("args") or {}).get("keys", "")))
                bcol, bfg = "#f2f4f8", "#101318"
            else:
                a = step.get("args") or {}
                dy, dx = int(a.get("dy", 0) or 0), int(a.get("dx", 0) or 0)
                bits = []
                if dy:
                    bits.append(("↓ " if dy > 0 else "↑ ") + str(abs(dy)))
                if dx:
                    bits.append(("→ " if dx > 0 else "← ") + str(abs(dx)))
                badge, bcol, bfg = "🖱 " + (" ".join(bits) or "scroll"), "#111318", "#ffe08a"
            self._draw_badge(cv, anchor, badge, bcol, bfg, bounds=(bx, by + 16, bx + bw, by + bh))
        elif anchor is None and kind not in ("callout", "say"):
            cv.create_text(
                bx + bw / 2, by + bh / 2, text=label, fill=FG if state in ("ok", "info") else color,
                font=("Segoe UI", 11, "bold"), width=min(360, max(120, int(bw * 0.75))), justify="center",
            )
            if step.get("detail"):
                cv.create_text(
                    bx + bw / 2, by + bh / 2 + 30, text=str(step.get("detail"))[:120], fill=DIM,
                    font=("Segoe UI", 8), width=min(360, max(120, int(bw * 0.75))), justify="center",
                )
        if state in ("negado", "falhou") and anchor is not None:
            reason = str(step.get("reason") or step.get("detail") or state)
            self._draw_badge(cv, anchor, f"{'⊘' if state == 'negado' else '✗'} {reason[:60]}", "#3a1111", "#ffd6d6", bounds=(bx, by + 16, bx + bw, by + bh))

    def _draw_badge(
        self, cv: Any, anchor: tuple[float, float], text: str, bg: str, fg: str,
        bounds: tuple[float, float, float, float],
    ) -> None:
        tid = cv.create_text(0, 0, text=text, font=("Segoe UI", 9, "bold"), anchor="nw", fill=fg)
        x1, y1, x2, y2 = cv.bbox(tid)
        cv.delete(tid)
        tw, th = x2 - x1, y2 - y1
        bw, bh = tw + 16, th + 10
        bl, bt = anchor[0] + 18, anchor[1] + 16
        if bl + bw > bounds[2] - 4:
            bl = anchor[0] - 18 - bw
        if bt + bh > bounds[3] - 4:
            bt = anchor[1] - 16 - bh
        bl = max(bounds[0] + 4, bl)
        bt = max(bounds[1] + 4, bt)
        cv.create_rectangle(bl, bt, bl + bw, bt + bh, fill=bg, outline=ACCENT if bg == "#111318" else bg, width=2)
        cv.create_text(bl + 8, bt + 5, text=text, font=("Segoe UI", 9, "bold"), anchor="nw", fill=fg)

    def _draw_bubble(
        self, cv: Any, anchor: tuple[float, float] | None, text: str, fill: str, fg: str, *,
        max_w: int, bounds: tuple[float, float, float, float], anchor_target: bool = True,
    ) -> None:
        font = ("Segoe UI", 9, "bold")
        tid = cv.create_text(0, 0, text=text, font=font, width=max_w, anchor="nw", fill=fg)
        x1, y1, x2, y2 = cv.bbox(tid)
        cv.delete(tid)
        tw, th = x2 - x1, y2 - y1
        bw, bh = tw + 20, th + 14
        left, top, right, bottom = bounds
        if anchor is None:
            bl, bt = (left + right - bw) / 2, (top + bottom - bh) / 2
            tx = ty = None
        else:
            tx, ty = anchor
            bl = tx - bw / 2
            bt = ty - 34 - bh
            if bt < top + 4:
                bt = ty + 32
            bl = max(left + 4, min(bl, right - bw - 4))
            bt = max(top + 4, min(bt, bottom - bh - 4))
        pts = [bl + 12, bt, bl + bw - 12, bt, bl + bw, bt, bl + bw, bt + 12, bl + bw, bt + bh - 12, bl + bw, bt + bh,
               bl + bw - 12, bt + bh, bl + 12, bt + bh, bl, bt + bh, bl, bt + bh - 12, bl, bt + 12, bl, bt, bl + 12, bt]
        cv.create_polygon(pts, smooth=True, splinesteps=18, fill=fill, outline=fill)
        cv.create_text(bl + 10, bt + 7, text=text, font=font, width=max_w, anchor="nw", fill=fg)
        if anchor is not None and anchor_target:
            ax = max(bl + 16, min(tx, bl + bw - 16))
            base = bt + bh if bt + bh < ty else bt
            cv.create_polygon(ax - 8, base, ax + 8, base, tx, ty, fill=fill, outline=fill)
            cv.create_oval(tx - 7, ty - 7, tx + 7, ty + 7, outline=fill, width=2)

    def run(self) -> int:
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(400, lambda: self.root.attributes("-topmost", False))
            self.root.focus_force()
        except Exception:
            pass
        self.root.mainloop()
        return 0


def _cli_escape(text: str) -> str:  # pragma: no cover - tiny helper for callers
    return text.replace("\r", " ").replace("\n", " ")


__all__ = ["ConsoleApp", "list_run_history", "run_matches"]
