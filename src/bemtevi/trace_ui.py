"""Local, user-initiated PNG tracing. Only the Tk thread owns widgets and PhotoImages."""

from __future__ import annotations

import io
import threading
from concurrent.futures import Future
from functools import lru_cache
from pathlib import Path

from PIL import Image

from . import bar_ui, ui
from .trace_io import local_path, read_source
from .ui import tr3 as T


def _convert(path: Path, source: bytes | None, mode: str):
    from .trace import trace_image

    if source is None:
        source = read_source(path)
    result = trace_image(source, mode=mode)
    previews = []
    for data in (source, result.png):
        with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
            previews.append(image.convert("RGBA"))
    return source, result, previews


def _export(result, folder: Path, name: str):
    from .trace import save_trace

    destination = local_path(folder) / name
    save_trace(result, destination)
    return destination


def _worker(operation, *args):
    future = Future()

    def run():
        try:
            future.set_result(operation(*args))
        except Exception as exc:
            future.set_exception(exc)

    threading.Thread(target=run, name="bemtevi-trace", daemon=operation is not _export).start()
    return future


def _viewport(size, viewport, zoom, center):
    """Return a bounded source crop. Never allocate a full zoomed bitmap."""
    w, h = size
    width, height = viewport
    ratio = min(width / w, height / h) * zoom
    sw, sh = min(w, width / ratio), min(h, height / ratio)
    left = max(0, min(w - sw, center[0] * w - sw / 2))
    top = max(0, min(h - sh, center[1] * h - sh / 2))
    return (left, top, min(w, left + sw), min(h, top + sh)), ratio


@lru_cache(maxsize=4)
def _mat(size, tile):
    """Create the checkerboard once per viewport size, using a tiny tile grid."""
    width, height = size
    cols, rows = (width + tile - 1) // tile, (height + tile - 1) // tile
    grid = Image.new("RGB", (cols, rows))
    light, dark = (227, 231, 236), (248, 249, 251)
    grid.putdata([dark if (x + y) % 2 else light for y in range(rows) for x in range(cols)])
    return grid.resize((cols * tile, rows * tile), Image.Resampling.NEAREST).crop((0, 0, width, height))


def _preview(image, width, height, tile, zoom=1, center=(0.5, 0.5)):
    """Use identical neutral mats for light and dark artwork, in every theme."""
    box, ratio = _viewport(image.size, (width, height), zoom, center)
    size = max(1, round((box[2] - box[0]) * ratio)), max(1, round((box[3] - box[1]) * ratio))
    mat = _mat(size, tile).copy()
    resized = image.resize(size, Image.Resampling.LANCZOS if ratio < 1 else Image.Resampling.NEAREST, box=box)
    mat.paste(resized, mask=resized.getchannel("A"))
    return mat


def _render_previews(images, extent, tile, zoom, center):
    """Pillow-only worker. Both sides use one immutable viewport snapshot."""
    return tuple(_preview(image, *extent, tile, zoom, center) for image in images)


def _values(result):
    if result is None:
        return ("—",) * 4
    metrics = result.metrics
    iou = metrics.get("silhouette_iou")
    rgba = metrics.get("exact_rgba")
    mae = metrics.get("premultiplied_rgb_mae")
    return (
        str(result.paths),
        "—" if iou is None else f"{iou:.2%}",
        "—" if rgba is None else f"{rgba:.2%}",
        "—" if mae is None else f"{mae:.3f}",
    )


class TraceStudio:
    def __init__(self, window, *, theme="midnight", initial=None):
        import tkinter as tk

        from PIL import ImageTk

        self.window = window
        self.pal = p = ui.palette(theme)
        self.busy = False
        self.path = self.source = self.result = None
        self.previews = []
        self.photos = []
        self.render_job = self.render_timer = None
        self.rendered_key = None
        self.closed = False
        self.mode = "spline"
        self.zoom = 1
        self.center = (0.5, 0.5)
        self.anchor = None
        self.timer = self.resize_timer = None
        self.modes = {
            "spline": T("Curvas", "Curves", "Curvas"),
            "polygon": T("Polígonos", "Polygons", "Polígonos"),
            "exact": T("Cópia exata", "Exact copy", "Copia exacta"),
        }
        title = T("Decalque", "Trace", "Calco")
        window.title(f"{title} · bemtevi")
        window.configure(bg=p["BG"])
        scale = min(window.winfo_fpixels("1i") / 96, window.winfo_screenwidth() / 760,
                    max(.5, (window.winfo_screenheight() - 100) / 550))
        def px(n):
            return max(1, round(n * scale))

        window.geometry(f"{px(min(1000, (window.winfo_screenwidth()-40)/scale))}x"
                        f"{px(min(680, (window.winfo_screenheight()-100)/scale))}")
        window.minsize(px(700), px(475))
        self.tile = px(10)
        font = ("Segoe UI", -px(13))
        bold = (*font, "bold")
        pad = px(24)
        body = tk.Frame(window, bg=p["BG"])
        body.pack(fill="both", expand=True, padx=pad, pady=pad)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(2, weight=1)

        def row(index, background="BG"):
            frame = tk.Frame(body, bg=p[background])
            frame.grid(row=index, column=0, sticky="nsew", pady=(px(14) if index else 0, 0))
            return frame

        def label(parent, text, color="FG", face=font, **kwargs):
            return tk.Label(parent, text=text, bg=parent["bg"], fg=p[color], font=face, **kwargs)

        def button(parent, text, command, primary=False):
            btn = tk.Button(parent, text=text, command=command, font=bold, relief="flat",
                            borderwidth=0, highlightthickness=px(1), highlightcolor=p["ACCENT"],
                            highlightbackground=parent["bg"], bg=p["ACCENT" if primary else "PANEL2"],
                            fg=p["ACCENT_FG" if primary else "FG"],
                            activebackground=bar_ui.mix(p["ACCENT"], p["BG"], .12) if primary else p["BAR_HOVER"],
                            activeforeground=p["ACCENT_FG" if primary else "FG"],
                            disabledforeground=p["DIM"], takefocus=1, cursor="hand2", padx=px(14), pady=px(8))
            btn.bind("<Return>", lambda _event: btn.invoke() or "break")
            return btn

        header = row(0)
        self.icon = ImageTk.PhotoImage(bar_ui.app_icon(px(42), p), master=window)
        window.iconphoto(False, self.icon)
        label(header, "", image=self.icon).pack(side="left", padx=(0, px(12)))
        heading = tk.Frame(header, bg=p["BG"])
        heading.pack(side="left")
        label(heading, title, face=("Segoe UI", -px(25), "bold")).pack(anchor="w")
        label(heading, T("Imagem → vetor", "Image to vector", "Imagen a vector"), "DIM").pack(anchor="w")
        self.open_button = button(header, T("Abrir PNG", "Open PNG", "Abrir PNG") + "   Ctrl+O", self.choose, primary=True)
        self.open_button.pack(side="right")

        toolbar = row(1)
        mode_group = tk.Frame(toolbar, bg=p["PANEL"])
        mode_group.pack(side="left")
        self.buttons = {}
        for mode, name in self.modes.items():
            btn = button(mode_group, name, lambda m=mode: self.select(m))
            btn.pack(side="left", padx=px(3), pady=px(3))
            self.buttons[mode] = btn
        self.zoom_in = button(toolbar, "+", lambda: self._zoom(2))
        self.fit = button(toolbar, "1×", lambda: self._zoom(0))
        self.zoom_out = button(toolbar, "−", lambda: self._zoom(.5))
        for ctrl in (self.zoom_in, self.fit, self.zoom_out):
            ctrl.pack(side="right", padx=(px(3), 0))
        label(toolbar, T("Zoom", "Zoom", "Zoom"), "DIM").pack(side="right", padx=px(6))

        panels = row(2)
        panels.rowconfigure(0, weight=1)
        self.canvases = []
        self.canvas_items = []
        self.details = []
        for i, name in enumerate((T("Original", "Original", "Original"), T("Resultado", "Result", "Resultado"))):
            panels.columnconfigure(i, weight=1, uniform="preview")
            card = tk.Frame(panels, bg=p["PANEL"], highlightthickness=1, highlightbackground=p["BORDER"])
            card.grid(row=0, column=i, sticky="nsew", padx=(px(6)*i, px(6)*(1-i)))
            line = tk.Frame(card, bg=p["PANEL"])
            line.pack(fill="x", padx=px(12), pady=px(10))
            label(line, name, "ACCENT" if i else "FG", bold).pack(side="left")
            detail = label(line, "", "DIM", anchor="e", width=1)
            detail.pack(side="right", fill="x", expand=True)
            self.details.append(detail)
            canvas = tk.Canvas(card, bg=p["BG"], highlightthickness=0, width=1, height=1)
            canvas.pack(fill="both", expand=True, padx=px(12), pady=(0, px(12)))
            picture = canvas.create_image(0, 0, state="hidden")
            placeholder = canvas.create_text(0, 0, text="", font=font, fill=p["DIM"])
            self.canvas_items.append((picture, placeholder))
            canvas.bind("<Configure>", self._resize)
            canvas.bind("<MouseWheel>", lambda e: self._zoom(2 if e.delta > 0 else .5, e))
            canvas.bind("<Button-4>", lambda e: self._zoom(2, e))
            canvas.bind("<Button-5>", lambda e: self._zoom(.5, e))
            canvas.bind("<ButtonPress-1>", self._start_pan)
            canvas.bind("<B1-Motion>", self._pan)
            canvas.bind("<Double-1>", lambda _: self._zoom(0))
            self.canvases.append(canvas)

        metrics = row(3)
        self.numbers = []
        for i, name in enumerate((T("Caminhos", "Paths", "Trazados"), T("Silhueta", "Silhouette", "Silueta"),
                                  T("Pixels iguais · PNG", "Equal pixels · PNG", "Píxeles iguales · PNG"),
                                  T("Erro de cor", "Color error", "Error de color"))):
            metrics.columnconfigure(i, weight=1, uniform="metric")
            stat = tk.Frame(metrics, bg=p["PANEL"], highlightthickness=1, highlightbackground=p["BORDER"])
            stat.grid(row=0, column=i, sticky="ew", padx=(0, px(8) if i < 3 else 0))
            label(stat, name, "DIM").pack(anchor="w", padx=px(10), pady=(px(8), 0))
            value = label(stat, "—", face=("Segoe UI", -px(21), "bold"))
            value.pack(anchor="w", padx=px(10), pady=(0, px(8)))
            self.numbers.append(value)

        footer = row(4)
        self.save_button = button(footer, T("Salvar", "Save", "Guardar") + "   Ctrl+S", self.save, primary=True)
        self.save_button.pack(side="right")
        self.status = label(footer, "", "DIM", anchor="w", justify="left", width=1, height=2)
        self.status.pack(side="left", fill="x", expand=True, padx=(0, px(10)))
        self.status.bind("<Configure>", lambda event: self.status.configure(wraplength=max(1, event.width-8)))
        window.bind("<Control-o>", lambda _: self.choose())
        window.bind("<Control-s>", lambda _: self.save())
        for key, factor in (("plus", 2), ("equal", 2), ("minus", .5), ("0", 0)):
            window.bind(f"<Control-Key-{key}>", lambda _, f=factor: self._zoom(f))
        for key, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            window.bind(f"<Control-{key}>", lambda _, x=dx, y=dy: self._shift(x, y))
        for index, mode in enumerate(self.modes, start=1):
            window.bind(f"<Control-Key-{index}>", lambda _, m=mode: self.select(m))
        window.bind("<Escape>", lambda _: self.close())
        window.protocol("WM_DELETE_WINDOW", self.close)
        window.bind("<Destroy>", self._destroyed, add="+")
        self._refresh()
        self._hint()
        ui.rounded_window(window, dark_titlebar=theme != "daylight")
        if initial is not None:
            self.load(Path(initial))

    def _destroyed(self, event):
        if event.widget is self.window:
            self._cleanup()

    def _cleanup(self):
        from tkinter import TclError

        if self.closed:
            return
        self.closed = True
        for name in ("timer", "resize_timer", "render_timer"):
            timer = getattr(self, name)
            if timer:
                try:
                    self.window.after_cancel(timer)
                except TclError:
                    pass
            setattr(self, name, None)
        self.photos.clear()
        self.render_job = None

    def close(self):
        if self.closed:
            return
        self._cleanup()
        self.window.destroy()

    def _extent(self):
        return tuple(max(1, min(getattr(c, attr)() for c in self.canvases))
                     for attr in ("winfo_width", "winfo_height"))

    def _position(self, center):
        w, h = self.previews[0].size
        box, _ = _viewport((w, h), self._extent(), self.zoom, center)
        center = ((box[0] + box[2]) / (2*w), (box[1] + box[3]) / (2*h))
        self.center = center
        self._schedule_paint()

    def _zoom(self, factor, event=None):
        if not self.previews or self.busy:
            return
        old = self.zoom
        self.zoom = max(1, min(16, old * factor))
        if self.zoom == old and factor:
            return
        self.anchor = None
        x, y = self.center
        if event and self.zoom > 1:
            width, height = self._extent()
            w, h = self.previews[0].size
            delta = (1/old - 1/self.zoom) / min(width/w, height/h)
            x += (event.x - width/2) * delta/w
            y += (event.y - height/2) * delta/h
        self._position((x, y))
        self._zoom_controls()

    def _shift(self, dx, dy):
        if self.previews and self.zoom > 1:
            self._position((self.center[0] + dx / (4*self.zoom), self.center[1] + dy / (4*self.zoom)))

    def _start_pan(self, event):
        self.anchor = (event.x, event.y, self.center)

    def _pan(self, event):
        if self.anchor and self.previews and self.zoom > 1:
            x, y, center = self.anchor
            w, h = self.previews[0].size
            _, ratio = _viewport((w, h), self._extent(), self.zoom, center)
            self._position((center[0] + (x-event.x)/(w*ratio), center[1] + (y-event.y)/(h*ratio)))

    def _zoom_controls(self):
        enabled = self.result is not None and not self.busy
        self.zoom_in.configure(state="normal" if enabled and self.zoom < 16 else "disabled")
        self.zoom_out.configure(state="normal" if enabled and self.zoom > 1 else "disabled")
        self.fit.configure(text=f"{self.zoom:g}×", state="normal" if enabled else "disabled")
        for canvas in self.canvases:
            canvas.configure(cursor="fleur" if enabled and self.zoom > 1 else "")

    def _resize(self, _event):
        self._schedule_paint()

    def _schedule_paint(self):
        if not self.closed and self.resize_timer is None:
            self.resize_timer = self.window.after(16, self._paint)

    def _render_key(self):
        return tuple(map(id, self.previews)), self._extent(), self.zoom, self.center

    def _layout_pictures(self):
        for canvas, (picture, placeholder) in zip(self.canvases, self.canvas_items, strict=True):
            center = canvas.winfo_width() // 2, canvas.winfo_height() // 2
            canvas.coords(picture, *center)
            canvas.coords(placeholder, *center)

    def _paint(self):
        self.resize_timer = None
        if self.closed:
            return
        self._layout_pictures()
        if not self.previews:
            self.rendered_key = None
            self.photos.clear()
            for i, (canvas, (picture, placeholder)) in enumerate(zip(self.canvases, self.canvas_items, strict=True)):
                message = self.modes[self.mode] if i else T("Abra um PNG", "Open a PNG", "Abre un PNG")
                canvas.itemconfigure(picture, image="", state="hidden")
                canvas.itemconfigure(placeholder, text=message, state="normal")
            return
        key = self._render_key()
        if key == self.rendered_key or self.render_job is not None:
            return
        # Keep the current pair visible while preparing the next frame. One job
        # can be in flight; a fast resize/pan simply updates the desired key.
        self.render_job = (key, _worker(_render_previews, tuple(self.previews), key[1], self.tile, self.zoom, self.center))
        self.render_timer = self.window.after(16, self._poll_render)

    def _poll_render(self):
        from PIL import ImageTk

        self.render_timer = None
        if self.closed or self.render_job is None:
            return
        key, job = self.render_job
        if not job.done():
            self.render_timer = self.window.after(16, self._poll_render)
            return
        self.render_job = None
        if self.previews and key == self._render_key():
            try:
                photos = [ImageTk.PhotoImage(image, master=self.window) for image in job.result()]
            except Exception:
                self.status.configure(text=T("Falha na prévia.", "Preview failed.", "Error en la vista previa."),
                                      fg=self.pal["ERR"])
                return
            for canvas, (picture, placeholder), photo in zip(self.canvases, self.canvas_items, photos, strict=True):
                canvas.itemconfigure(picture, image=photo, state="normal")
                canvas.itemconfigure(placeholder, state="hidden")
            self.photos = photos
            self.rendered_key = key
            self._layout_pictures()
        elif self.previews:
            self._schedule_paint()

    def _hint(self):
        self.status.configure(fg=self.pal["DIM"], text=T(
            "PNG estático até 8 MiB e 1 MP · Ctrl+1/2/3 troca o modo.",
            "Static PNG up to 8 MiB and 1 MP · Ctrl+1/2/3 switches mode.",
            "PNG estático hasta 8 MiB y 1 MP · Ctrl+1/2/3 cambia el modo."))

    def _refresh(self):
        p = self.pal
        self._zoom_controls()
        state = "disabled" if self.busy else "normal"
        # Keep the current source and export state explicit while a conversion runs.
        self.open_button.configure(state=state)
        for mode, btn in self.buttons.items():
            selected = mode == self.mode
            btn.configure(state=state, bg=p["USER_BG" if selected else "PANEL2"],
                          fg=p["ACCENT" if selected else "FG"],
                          activebackground=p["USER_BG" if selected else "BAR_HOVER"],
                          activeforeground=p["ACCENT" if selected else "FG"],
                          highlightbackground=p["ACCENT" if selected else "PANEL"])
        enabled = self.result is not None and not self.busy
        self.save_button.configure(state="normal" if enabled else "disabled",
                                   bg=p["ACCENT" if enabled else "PANEL2"], fg=p["ACCENT_FG"])
        for label, value in zip(self.numbers, _values(self.result), strict=True):
            label.configure(text=value.replace(".", T(",", ".", ",")))
        self.details[0].configure(text=self.path.name if self.path else "")
        self.details[1].configure(text=f"{self.result.width} × {self.result.height} px" if self.result else "")
        self._resize(None)

    def choose(self):
        from tkinter import filedialog

        if not self.busy:
            path = filedialog.askopenfilename(parent=self.window, filetypes=[("PNG", "*.png")])
            if path:
                self.load(Path(path))

    def select(self, mode):
        if self.busy or (mode == self.mode and self.result is not None):
            return
        self.mode = mode
        if self.path:
            self._trace()
        else:
            self._refresh()

    def load(self, path):
        if self.busy:
            return
        self.path = path
        self.source = None
        self.zoom, self.center, self.anchor = 1, (0.5, 0.5), None
        self._trace()

    def _trace(self):
        self.result = None
        self.previews = []
        self._start(T("Convertendo…", "Tracing…", "Convirtiendo…"), _convert, self.path, self.source, self.mode)

    def save(self):
        from tkinter import filedialog

        if self.busy or self.result is None:
            return
        name = self.path.stem + "-trace"
        title = T("Escolha onde criar", "Choose where to create", "Elige dónde crear")
        folder = filedialog.askdirectory(parent=self.window, mustexist=True, title=f"{title} {name}")
        if folder:
            self._start(T("Salvando…", "Saving…", "Guardando…"), _export, self.result, Path(folder), name)

    def _start(self, message, operation, *args):
        self.busy = True
        self._refresh()
        self.status.configure(text=message, fg=self.pal["ACCENT"])
        future = _worker(operation, *args)

        def poll():
            if self.closed:
                return
            if not future.done():
                self.timer = self.window.after(30, poll)
                return
            self.timer = None
            self.busy = False
            try:
                data = future.result()
            except FileExistsError:
                message = T("A pasta já existe. Escolha outro local.", "Folder exists. Choose another location.",
                            "La carpeta ya existe. Elige otra ubicación.")
                color = "ERR"
            except Exception as exc:
                color = "ERR"
                if isinstance(exc, ValueError):
                    message = str(exc)
                elif operation is _export:
                    message = T("Falha ao salvar. Verifique as permissões.", "Save failed. Check permissions.",
                                "Error al guardar. Comprueba los permisos.")
                else:
                    message = T("Falha ao converter. Verifique o PNG e o modo.", "Trace failed. Check PNG and mode.",
                                "Error al convertir. Comprueba el PNG y el modo.")
            else:
                color = "OK"
                if operation is _convert:
                    self.source, self.result, self.previews = data
                    if self.mode == "exact":
                        message = T("O PNG preserva os pixels visíveis. A transparência no SVG varia conforme o leitor.",
                                    "PNG preserves visible pixels. SVG transparency can vary between viewers.",
                                    "El PNG conserva los píxeles visibles. La transparencia del SVG depende del visor.")
                    else:
                        message = T("Local · Role para ampliar, arraste para comparar. Salve SVG, PNG e métricas.",
                                    "Local · Scroll to zoom, drag to compare. Save SVG, PNG and metrics.",
                                    "Local · Usa la rueda para ampliar y arrastra para comparar. Guarda SVG, PNG y métricas.")
                else:
                    message = T("Salvo em", "Saved to", "Guardado en") + f" {data}"
            self._refresh()
            self.status.configure(text=message, fg=self.pal[color])

        self.timer = self.window.after(30, poll)


def open_trace_window(parent=None, *, initial: Path | None = None):
    import tkinter as tk

    from .config import Config

    if parent is None:
        from .core.winapi import enable_dpi_awareness

        enable_dpi_awareness()
    config = Config.load()
    if parent is None:
        ui.set_language(config.get("ui.language", "pt"))
    window = ui.create_root() if parent is None else tk.Toplevel(parent)
    window.studio = TraceStudio(window, theme=config.get("ui.theme", "midnight"), initial=initial)
    if parent is None:
        window.mainloop()
    return window
