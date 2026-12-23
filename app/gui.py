"""Ventana de Jarvis: estado, streams favoritos y ajustes de CLAVES.env.

Todo lo de tkinter ocurre en el hilo principal. Los demás hilos (micrófono, bandeja, WebSocket)
piden cosas con App.post(), que las ejecuta en ese hilo.
"""
from __future__ import annotations

import math
import os
import queue
import subprocess
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

import jarvis as J

BG, PANEL, FIELD, LINE = "#15171c", "#1e2129", "#262a34", "#323744"
TEXT, MUTED, ACCENT, ACCENT_DARK = "#e8e9ec", "#9aa0ab", "#f8b3b5", "#e0868b"
OK, WARN, BAD = "#2ecc71", "#f1c40f", "#e74c3c"
FONT = ("Segoe UI", 10)

STATE_LABEL = {
    "loading": "Cargando…", "idle": "Escuchando: di «Jarvis»", "paused": "En pausa", "followup": "Sigo escuchando, dime otra orden",
    "listening": "Te escucho…", "thinking": "Procesando…", "error": "Error con el micrófono (mira el registro)",
}
# Cambios que necesitan reiniciar Jarvis para aplicarse.
RESTART_KEYS = {"MIC_DEVICE", "WAKE_WORD", "WS_PORT"}
PLATFORMS = ["kick", "twitch", "youtube"]
PLATFORM_NAME = {"kick": "Kick", "twitch": "Twitch", "youtube": "YouTube"}


def hex_color(rgb) -> str:
    return "#%02x%02x%02x" % tuple(rgb)


class App:
    def __init__(self, root: tk.Tk, hub=None, listener=None, speaker=None, state=None):
        self.root, self.hub, self.listener, self.speaker = root, hub, listener, speaker
        self.state = state if state is not None else {"s": "loading"}
        self.jobs: queue.Queue = queue.Queue()
        self.win: tk.Toplevel | None = None
        self.on_quit = lambda: root.destroy()
        self.on_toggle = lambda: None
        self.results: list[str] = []
        self.vars: dict[str, tk.Variable] = {}
        self.saved: dict[str, str] = {}
        self._log_seen = -1
        self._streams_mtime = None
        self.root.after(100, self._pump)

    # ---------------------------------------------------------------- hilos

    def post(self, fn) -> None:
        """Ejecuta fn en el hilo de la ventana (se puede llamar desde cualquier hilo)."""
        self.jobs.put(fn)

    def _pump(self):
        try:
            while True:
                self.jobs.get_nowait()()
        except queue.Empty:
            pass
        except Exception:
            J.log.exception("Error en la ventana")
        self.root.after(80, self._pump)

    def on_result(self, msg: dict):
        line = f"{time.strftime('%H:%M:%S')}  {msg.get('text') or msg.get('kind')}"
        self.post(lambda: self._add_result(line, msg.get("kind")))

    # ---------------------------------------------------------------- ventana

    def show(self):
        if self.win is None or not self.win.winfo_exists():
            self._build()
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def hide(self):
        if self.win is not None:
            self.win.withdraw()

    def _style(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure(".", background=BG, foreground=TEXT, fieldbackground=FIELD, bordercolor=LINE, lightcolor=LINE,
                     darkcolor=LINE, troughcolor=FIELD, font=FONT, insertcolor=TEXT, selectbackground=ACCENT_DARK,
                     selectforeground=BG)
        st.configure("TFrame", background=BG)
        st.configure("Panel.TFrame", background=PANEL)
        st.configure("TLabel", background=BG)
        st.configure("Panel.TLabel", background=PANEL)
        st.configure("Muted.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 9))
        st.configure("Title.TLabel", background=BG, font=("Segoe UI Semibold", 18))
        st.configure("Section.TLabel", background=PANEL, foreground=ACCENT, font=("Segoe UI Semibold", 11))
        st.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(12, 6, 12, 0))
        st.configure("TNotebook.Tab", background=BG, foreground=MUTED, padding=(14, 7), borderwidth=0)
        st.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", TEXT)])
        st.configure("TButton", background=FIELD, foreground=TEXT, padding=(12, 6), borderwidth=0, focuscolor=FIELD)
        st.map("TButton", background=[("active", LINE), ("disabled", PANEL)], foreground=[("disabled", MUTED)])
        st.configure("Accent.TButton", background=ACCENT, foreground="#2a1416", font=("Segoe UI Semibold", 10))
        st.map("Accent.TButton", background=[("active", ACCENT_DARK), ("disabled", LINE)])
        st.configure("TEntry", padding=6, borderwidth=0)
        st.configure("TCombobox", padding=5, arrowcolor=TEXT, background=FIELD, borderwidth=0)
        st.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)])
        for w in ("TCheckbutton", "TRadiobutton"):
            st.configure(w, background=PANEL, indicatorbackground=FIELD, indicatorforeground=ACCENT, focuscolor=PANEL)
            st.map(w, background=[("active", PANEL)], indicatorbackground=[("selected", FIELD)])
        st.configure("Horizontal.TScale", background=ACCENT, troughcolor=FIELD, borderwidth=0, sliderthickness=14)
        st.configure("Treeview", background=FIELD, fieldbackground=FIELD, foreground=TEXT, rowheight=28, borderwidth=0)
        st.configure("Treeview.Heading", background=PANEL, foreground=MUTED, borderwidth=0, padding=6)
        st.map("Treeview", background=[("selected", ACCENT_DARK)], foreground=[("selected", BG)])
        st.configure("Vertical.TScrollbar", background=FIELD, troughcolor=PANEL, arrowcolor=MUTED, borderwidth=0)
        self.root.option_add("*TCombobox*Listbox.background", FIELD)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT_DARK)

    def _build(self):
        self._style()
        w = self.win = tk.Toplevel(self.root)
        w.title("Jarvis")
        w.configure(bg=BG)
        w.geometry("820x640")
        w.minsize(720, 560)
        w.protocol("WM_DELETE_WINDOW", self.hide)  # cerrar = seguir en la bandeja
        ico = J.ROOT / "_internal" / "jarvis.ico" if J.FROZEN else J.APP_DIR / "jarvis.ico"
        if ico.exists():
            try:
                w.iconbitmap(str(ico))
            except tk.TclError:
                pass

        head = ttk.Frame(w, padding=(20, 16, 20, 8))
        head.pack(fill="x")
        ttk.Label(head, text="Jarvis", style="Title.TLabel").pack(side="left")
        self.dot = tk.Canvas(head, width=14, height=14, bg=BG, highlightthickness=0)
        self.dot.pack(side="left", padx=(16, 6), pady=(6, 0))
        self.status = ttk.Label(head, text="", foreground=MUTED)
        self.status.pack(side="left", pady=(6, 0))
        self.pause_btn = ttk.Button(head, text="Pausar", command=self._toggle)
        self.pause_btn.pack(side="right")

        foot = ttk.Frame(w, padding=(20, 10, 20, 14))
        foot.pack(fill="x", side="bottom")
        nb = ttk.Notebook(w)
        nb.pack(fill="both", expand=True, padx=12)
        self._load_values()
        for title, build in [("Inicio", self._tab_home), ("Streams", self._tab_streams), ("Escucha", self._tab_listen),
                             ("Respuestas", self._tab_voice), ("Música y ranked", self._tab_music),
                             ("IA y claves", self._tab_ai), ("Sistema", self._tab_system)]:
            frame = ttk.Frame(nb, style="Panel.TFrame", padding=18)
            nb.add(frame, text=title)
            build(frame)
        self._load_values()  # ahora que existen todos los campos
        self.save_msg = ttk.Label(foot, text="", foreground=MUTED)
        self.save_msg.pack(side="left")
        self.restart_btn = ttk.Button(foot, text="Reiniciar Jarvis", command=self._restart)
        self.save_btn = ttk.Button(foot, text="Guardar cambios", style="Accent.TButton", command=self._save)
        self.save_btn.pack(side="right")
        self.discard_btn = ttk.Button(foot, text="Descartar", command=self._discard)
        self.discard_btn.pack(side="right", padx=8)
        self._dirty_check()
        self._tick()

    # ---------------------------------------------------------------- ayudas de diseño

    def _section(self, parent, title, note=None):
        ttk.Label(parent, text=title, style="Section.TLabel").pack(anchor="w", pady=(4, 2))
        if note:
            ttk.Label(parent, text=note, style="Muted.TLabel", wraplength=700, justify="left").pack(anchor="w", pady=(0, 6))
        box = ttk.Frame(parent, style="Panel.TFrame")
        box.pack(fill="x", pady=(2, 14))
        box.columnconfigure(1, weight=1)
        return box

    def _row(self, box, label, widget_fn, help_text=None):
        r = box.grid_size()[1]
        ttk.Label(box, text=label, style="Panel.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 18), pady=5)
        wdg = widget_fn(box)
        wdg.grid(row=r, column=1, sticky="ew", pady=5)
        if help_text:
            ttk.Label(box, text=help_text, style="Muted.TLabel").grid(row=r + 1, column=1, sticky="w", pady=(0, 4))
        return wdg

    def _var(self, key, kind="str"):
        if key not in self.vars:
            self.vars[key] = tk.BooleanVar() if kind == "bool" else tk.StringVar()
            self.vars[key].trace_add("write", lambda *_: self._dirty_check())
        return self.vars[key]

    def _slider(self, key, low, high, fmt="{:.0f}", resolution=1.0):
        var = self._var(key)

        def make(parent):
            f = ttk.Frame(parent, style="Panel.TFrame")
            val = ttk.Label(f, width=6, style="Panel.TLabel", anchor="e")
            num = tk.DoubleVar()

            def from_var(*_):
                try:
                    num.set(float(var.get()))
                except (ValueError, tk.TclError):
                    num.set(low)
                val.configure(text=fmt.format(num.get()))

            def moved(v):
                x = round(float(v) / resolution) * resolution
                text = fmt.format(x)
                val.configure(text=text)
                if var.get() != text.replace(" s", "").replace(" %", "").replace("x", ""):
                    var.set(text.replace(" s", "").replace(" %", "").replace("x", ""))

            sc = tk.Scale(f, from_=low, to=high, variable=num, command=moved, orient="horizontal", showvalue=False,
                          resolution=resolution, bg=ACCENT, activebackground=ACCENT_DARK, troughcolor=FIELD,
                          highlightthickness=0, bd=0, sliderrelief="flat", width=10, sliderlength=18)
            sc.pack(side="left", fill="x", expand=True)
            val.pack(side="left", padx=(10, 0))
            var.trace_add("write", from_var)
            from_var()
            return f
        return make

    def _check(self, key, text):
        var = self._var(key, "bool")
        return lambda p: ttk.Checkbutton(p, text=text, variable=var)

    def _combo(self, key, values, display=None):
        """display: {valor_guardado: texto_visible}."""
        var = self._var(key)
        display = display or {}
        back = {v: k for k, v in display.items()}

        def make(parent):
            shown = tk.StringVar()
            cb = ttk.Combobox(parent, textvariable=shown, state="readonly", values=[display.get(v, v) for v in values])
            sync = {"busy": False}

            def to_shown(*_):
                sync["busy"] = True
                shown.set(display.get(var.get(), var.get()))
                sync["busy"] = False

            def to_var(*_):
                if not sync["busy"]:
                    var.set(back.get(shown.get(), shown.get()))
            var.trace_add("write", to_shown)
            shown.trace_add("write", to_var)
            to_shown()
            return cb
        return make

    def _entry(self, key, secret=False, width=None):
        var = self._var(key)

        def make(parent):
            if not secret:
                return ttk.Entry(parent, textvariable=var, width=width)
            f = ttk.Frame(parent, style="Panel.TFrame")
            e = ttk.Entry(f, textvariable=var, show="•")
            e.pack(side="left", fill="x", expand=True)
            b = ttk.Button(f, text="Ver", width=6)
            b.configure(command=lambda: (e.configure(show="" if e.cget("show") else "•"),
                                         b.configure(text="Ocultar" if not e.cget("show") else "Ver")))
            b.pack(side="left", padx=(6, 0))
            return f
        return make

    # ---------------------------------------------------------------- valores de CLAVES.env

    def _load_values(self):
        J.load_config()
        self.saved = {k: str(v) for k, v in J.CFG.items()}
        for key, var in self.vars.items():
            self._set_var(key, var)

    def _set_var(self, key, var):
        v = self.saved.get(key, "")
        if isinstance(var, tk.BooleanVar):
            var.set(v.strip() not in ("0", "", "no", "false"))
        else:
            var.set(v)

    def _current(self) -> dict:
        out = {}
        for key, var in self.vars.items():
            out[key] = ("1" if var.get() else "0") if isinstance(var, tk.BooleanVar) else str(var.get()).strip()
        return out

    def _changes(self) -> dict:
        cur = self._current()
        norm = lambda k, v: ("1" if v.strip() not in ("0", "", "no", "false") else "0") if isinstance(self.vars[k], tk.BooleanVar) else v.strip()
        return {k: v for k, v in cur.items() if norm(k, self.saved.get(k, "")) != v}

    def _dirty_check(self):
        if not hasattr(self, "save_btn"):
            return
        n = len(self._changes())
        self.save_btn.configure(state="normal" if n else "disabled")
        self.discard_btn.configure(state="normal" if n else "disabled")
        if n:
            self.save_msg.configure(text=f"{n} cambio{'s' if n > 1 else ''} sin guardar", foreground=WARN)
            self.restart_btn.pack_forget()

    def _save(self):
        changes = self._changes()
        port = changes.get("WS_PORT")
        if port is not None and not (port.isdigit() and 1024 <= int(port) <= 65535):
            messagebox.showerror("Jarvis", "El puerto tiene que ser un número entre 1024 y 65535.", parent=self.win)
            return
        try:
            J.save_env(changes)
        except OSError as e:
            messagebox.showerror("Jarvis", f"No pude guardar CLAVES.env:\n{e}", parent=self.win)
            return
        self._load_values()
        if self.hub:
            self.hub.push_config()
        J.log.info("Ajustes guardados desde la ventana: %s", ", ".join(sorted(changes)))
        self._dirty_check()
        if RESTART_KEYS & set(changes):
            self.save_msg.configure(text="Guardado. Algunos cambios se aplican al reiniciar.", foreground=WARN)
            self.restart_btn.pack(side="right", padx=8)
        else:
            self.save_msg.configure(text="Guardado y aplicado.", foreground=OK)

    def _discard(self):
        for key, var in self.vars.items():
            self._set_var(key, var)
        self.save_msg.configure(text="Cambios descartados.", foreground=MUTED)

    def _restart(self):
        if self._changes() and not messagebox.askyesno("Jarvis", "Hay cambios sin guardar. ¿Reiniciar igualmente?", parent=self.win):
            return
        subprocess.Popen(J.restart_args(), creationflags=getattr(subprocess, "DETACHED_PROCESS", 0), close_fds=True)
        self.on_quit()

    def _toggle(self):
        self.on_toggle()

    # ---------------------------------------------------------------- pestañas

    def _tab_home(self, f):
        box = self._section(f, "Micrófono", "Habla para ver el nivel. La línea rosa marca desde dónde Jarvis lo considera voz.")
        self.meter = tk.Canvas(box, height=22, bg=FIELD, highlightthickness=0)
        self.meter.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.meter_label = ttk.Label(box, text="", style="Muted.TLabel")
        self.meter_label.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        box = self._section(f, "Probar una orden", "Se ejecuta como si la dijeras, sin gastar transcripciones.")
        self.cmd = tk.StringVar()
        e = ttk.Entry(box, textvariable=self.cmd)
        e.grid(row=0, column=0, columnspan=2, sticky="ew")
        e.bind("<Return>", lambda _e: self._send())
        ttk.Button(box, text="Enviar", command=self._send).grid(row=0, column=2, padx=(8, 0))
        box.columnconfigure(0, weight=1)

        ttk.Label(f, text="Últimas respuestas y registro", style="Section.TLabel").pack(anchor="w", pady=(4, 6))
        wrap = ttk.Frame(f, style="Panel.TFrame")
        wrap.pack(fill="both", expand=True)
        self.logbox = tk.Text(wrap, height=8, bg=FIELD, fg=MUTED, relief="flat", font=("Consolas", 9), wrap="none",
                              padx=8, pady=6, insertbackground=TEXT, state="disabled")
        sb = ttk.Scrollbar(wrap, command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.logbox.pack(side="left", fill="both", expand=True)
        self.logbox.tag_configure("warn", foreground=WARN)
        self.logbox.tag_configure("bad", foreground=BAD)
        self.logbox.tag_configure("res", foreground=TEXT)

    def _tab_streams(self, f):
        ttk.Label(f, text="Tus favoritos, en orden de preferencia. «Pon un stream» abre el primero que esté en directo.",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        body = ttk.Frame(f, style="Panel.TFrame")
        body.pack(fill="both", expand=True)
        cols = ("n", "plat", "canal", "apodos")
        self.tree = ttk.Treeview(body, columns=cols, show="headings", selectmode="browse", height=8)
        for c, t, wd in zip(cols, ("#", "Plataforma", "Canal", "Apodos (cómo lo nombras)"), (40, 100, 170, 330)):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=wd, anchor="w", stretch=c == "apodos")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._stream_pick())
        side = ttk.Frame(body, style="Panel.TFrame", padding=(10, 0, 0, 0))
        side.pack(side="left", fill="y")
        for text, cmd in [("▲  Subir", lambda: self._stream_move(-1)), ("▼  Bajar", lambda: self._stream_move(1)),
                          ("Quitar", self._stream_delete), ("Editar texto", self._stream_text)]:
            ttk.Button(side, text=text, command=cmd, width=13).pack(fill="x", pady=3)

        form = self._section(f, "Agregar o editar", "Elige uno de la lista para editarlo, o rellena para agregar uno nuevo. "
                                                     "Separa los apodos con comas.")
        self.s_plat, self.s_id, self.s_names = tk.StringVar(value="kick"), tk.StringVar(), tk.StringVar()
        ttk.Label(form, text="Plataforma", style="Panel.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(form, text="Canal", style="Panel.TLabel").grid(row=0, column=1, sticky="w", padx=8)
        ttk.Label(form, text="Apodos", style="Panel.TLabel").grid(row=0, column=2, sticky="w")
        ttk.Combobox(form, textvariable=self.s_plat, values=PLATFORMS, state="readonly", width=10).grid(row=1, column=0)
        ttk.Entry(form, textvariable=self.s_id, width=22).grid(row=1, column=1, padx=8, sticky="ew")
        ttk.Entry(form, textvariable=self.s_names).grid(row=1, column=2, sticky="ew")
        form.columnconfigure(1, weight=0)
        form.columnconfigure(2, weight=1)
        btns = ttk.Frame(form, style="Panel.TFrame")
        btns.grid(row=2, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(btns, text="Nuevo", command=self._stream_clear).pack(side="left", padx=4)
        self.s_save = ttk.Button(btns, text="Agregar", style="Accent.TButton", command=self._stream_save)
        self.s_save.pack(side="left")
        self._streams_refresh()

    def _tab_listen(self, f):
        box = self._section(f, "Micrófono y palabra clave")
        mics = []
        try:
            mics = J.list_mics()
        except Exception as e:
            J.log.warning("No pude listar los micrófonos: %s", e)
        self._row(box, "Micrófono", self._combo("MIC_DEVICE", [""] + mics, {"": "Predeterminado de Windows"}), "Se aplica al reiniciar.")
        self._row(box, "Ganancia", self._slider("MIC_GAIN", 0.5, 10, "{:.1f}", 0.1),
                  "Súbela si el medidor de Inicio apenas se mueve al hablar.")
        self._row(box, "Palabra clave", self._entry("WAKE_WORD", width=20), "Una palabra que exista en español. Se aplica al reiniciar.")
        box = self._section(f, "Después de cada orden")
        self._row(box, "Seguir escuchando", self._slider("FOLLOWUP_SECONDS", 0, 20, "{:.0f}"),
                  "Segundos para dar otra orden sin decir «Jarvis». 0 = desactivado.")
        self._row(box, "Pitidos", self._check("SOUNDS", "Pitido al escuchar «Jarvis» y al terminar cada orden"))

    def _tab_voice(self, f):
        box = self._section(f, "Respuestas habladas", "Voz de Windows: no usa internet ni cuota.")
        modes = self._var("VOICE_MODE")

        def radios(parent):
            fr = ttk.Frame(parent, style="Panel.TFrame")
            for val, txt in [("importante", "Solo errores y avisos"), ("todo", "Todo, también cada acción"),
                             ("no", "Nada (solo confirmaciones de chat)")]:
                ttk.Radiobutton(fr, text=txt, value=val, variable=modes).pack(anchor="w")
            return fr
        self._row(box, "Qué dice en voz alta", radios)
        voices = (self.speaker.voices if self.speaker else []) or []
        self._row(box, "Voz", self._combo("VOICE_NAME", [""] + voices, {"": "Automática (primera en español)"}))
        self._row(box, "Velocidad", self._slider("VOICE_RATE", -10, 10, "{:.0f}"))
        self._row(box, "Volumen", self._slider("VOICE_VOLUME", 0, 100, "{:.0f}"))
        self._row(box, "", lambda p: ttk.Button(p, text="Probar voz", command=self._test_voice))
        box = self._section(f, "Mensajes de chat")
        self._row(box, "Confirmar", self._check("CONFIRM_SEND", "Leer el mensaje y esperar un «sí» antes de enviarlo"))

    def _tab_music(self, f):
        box = self._section(f, "Mientras te escucha o habla", "Solo afecta a lo que suena en el navegador, no al juego ni a Discord.")
        self._row(box, "Bajar la música", self._check("DUCK", "Bajar el volumen mientras Jarvis escucha o habla"))
        self._row(box, "Bajarla al", self._slider("DUCK_LEVEL", 0, 100, "{:.0f}"), "Porcentaje de su volumen normal.")
        box = self._section(f, "Modo ranked", "Di «modo ranked» al empezar una partida y «modo normal» al terminar.")
        self._row(box, "Volumen en ranked", self._slider("RANKED_VOLUME", 0, 100, "{:.0f}"),
                  "Nunca lo sube: si ya estaba más bajo, lo deja igual.")

    def _tab_ai(self, f):
        box = self._section(f, "Claves", "Se guardan solo en CLAVES.env, en tu PC.")
        for key, name, url in [("GROQ_API_KEY", "Groq (voz a texto)", "https://console.groq.com/keys"),
                               ("GEMINI_API_KEY", "Gemini (IA)", "https://aistudio.google.com/apikey"),
                               ("OPENROUTER_API_KEY", "OpenRouter (respaldo)", "https://openrouter.ai/keys")]:
            r = box.grid_size()[1]
            self._row(box, name, self._entry(key, secret=True))
            link = ttk.Label(box, text="conseguir clave", foreground=ACCENT, background=PANEL, cursor="hand2", font=("Segoe UI", 9))
            link.grid(row=r, column=2, padx=(10, 0))
            link.bind("<Button-1>", lambda _e, u=url: webbrowser.open(u))
        box = self._section(f, "Modelos", "Si un proveedor falla o se queda sin cupo, se prueban los demás automáticamente.")
        self._row(box, "IA principal", self._combo("LLM_PROVIDER", ["gemini", "groq", "openrouter"]))
        self._row(box, "Modelo de Gemini", self._entry("GEMINI_MODEL"))
        self._row(box, "Modelo de Groq", self._entry("GROQ_MODEL"))
        self._row(box, "Modelo de OpenRouter", self._entry("OPENROUTER_MODEL"))
        self._row(box, "Voz a texto", self._combo("STT_PROVIDER", ["groq", "gemini"], {"groq": "Groq Whisper (recomendado)", "gemini": "Gemini"}))

    def _tab_system(self, f):
        box = self._section(f, "Inicio")
        self.auto = tk.BooleanVar(value=self._autostart_get())
        ttk.Checkbutton(box, text="Iniciar Jarvis con Windows (en la bandeja, sin abrir la ventana)", variable=self.auto,
                        command=self._autostart_set).grid(row=0, column=0, columnspan=2, sticky="w")
        box = self._section(f, "Conexión con la extensión", "Cámbialo solo si sabes lo que haces. Se aplica al reiniciar.")
        self._row(box, "Puerto", self._entry("WS_PORT", width=10))
        self._row(box, "ID de la extensión", self._entry("EXTENSION_ID"), "Vacío = aceptar cualquier extensión del navegador.")
        box = self._section(f, "Archivos")
        row = ttk.Frame(box, style="Panel.TFrame")
        row.grid(row=0, column=0, columnspan=2, sticky="w")
        for text, path in [("Abrir carpeta de Jarvis", J.ROOT), ("Abrir registro", J.LOG_FILE), ("Abrir CLAVES.env", J.ENV_FILE)]:
            ttk.Button(row, text=text, command=lambda p=path: os.startfile(p)).pack(side="left", padx=(0, 8))
        bottom = ttk.Frame(f, style="Panel.TFrame")
        bottom.pack(fill="x", side="bottom")
        ttk.Button(bottom, text="Salir de Jarvis", command=self.on_quit).pack(side="right")
        ttk.Button(bottom, text="Reiniciar Jarvis", command=self._restart).pack(side="right", padx=8)

    # ---------------------------------------------------------------- acciones

    def _send(self):
        text = self.cmd.get().strip()
        if not text:
            return
        if not (self.hub and self.hub.send_command(text)):
            self._add_result("La extensión no está conectada: abre el navegador.", "error")
            return
        self.cmd.set("")
        self._add_result(f"> {text}", "cmd")

    def _add_result(self, line, kind=None):
        self.results.append((line, kind))
        self.results = self.results[-50:]
        self._log_seen = -1  # redibujar

    def _test_voice(self):
        if not self.speaker:
            return
        cur = self._current()
        self.speaker.say("Hola, soy Jarvis. Así sueno.",
                         opts={k: cur[k] for k in ("VOICE_NAME", "VOICE_RATE", "VOICE_VOLUME") if k in cur})

    def _autostart_get(self):
        try:
            return J.autostart_enabled()
        except Exception:
            return False

    def _autostart_set(self):
        try:
            J.set_autostart(self.auto.get())
            self.save_msg.configure(text="Jarvis se iniciará con Windows." if self.auto.get() else "Ya no se iniciará con Windows.",
                                    foreground=OK)
        except Exception as e:
            self.auto.set(not self.auto.get())
            messagebox.showerror("Jarvis", f"No pude cambiar el inicio automático:\n{e}", parent=self.win)

    # ---------------------------------------------------------------- streams

    def _streams_refresh(self, select=None):
        self.streams = J.load_streams()
        try:
            self._streams_mtime = J.STREAMS_FILE.stat().st_mtime
        except OSError:
            self._streams_mtime = None
        self.tree.delete(*self.tree.get_children())
        for i, s in enumerate(self.streams):
            self.tree.insert("", "end", iid=str(i), values=(i + 1, PLATFORM_NAME[s["platform"]], s["id"], ", ".join(s["names"])))
        if select is not None and 0 <= select < len(self.streams):
            self.tree.selection_set(str(select))
            self.tree.see(str(select))

    def _stream_sel(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _stream_pick(self):
        i = self._stream_sel()
        if i is None:
            return
        s = self.streams[i]
        self.s_plat.set(s["platform"])
        self.s_id.set(s["id"])
        self.s_names.set(", ".join(s["names"]))
        self.s_save.configure(text="Guardar")

    def _stream_clear(self):
        self.tree.selection_remove(*self.tree.selection())
        self.s_id.set("")
        self.s_names.set("")
        self.s_save.configure(text="Agregar")

    def _stream_write(self, items, select=None):
        try:
            J.save_streams(items)
        except (ValueError, OSError) as e:
            messagebox.showerror("Jarvis", str(e), parent=self.win)
            return False
        self._streams_refresh(select)
        return True

    def _stream_save(self):
        raw = self.s_id.get().strip()
        ch = J.parse_channel(raw) if "/" in raw else None  # también acepta pegar la dirección completa
        plat, cid = ch if ch else (self.s_plat.get(), raw.lstrip("@").lower())
        if not J.parse_channel(J._HOSTS[plat] + cid):
            messagebox.showerror("Jarvis", "Escribe el nombre del canal tal como aparece en su dirección (sin espacios).", parent=self.win)
            return
        item = {"platform": plat, "id": cid, "names": [n.strip() for n in self.s_names.get().split(",") if n.strip()]}
        items = list(self.streams)
        i = self._stream_sel()
        dup = next((k for k, s in enumerate(items) if (s["platform"], s["id"]) == (plat, cid) and k != i), None)
        if dup is not None:
            messagebox.showinfo("Jarvis", f"{cid} ya está en la lista (puesto {dup + 1}).", parent=self.win)
            return
        if i is None:
            items.append(item)
            i = len(items) - 1
        else:
            items[i] = item
        if self._stream_write(items, i):
            self._stream_clear()

    def _stream_move(self, d):
        i = self._stream_sel()
        if i is None or not 0 <= i + d < len(self.streams):
            return
        items = list(self.streams)
        items[i], items[i + d] = items[i + d], items[i]
        self._stream_write(items, i + d)

    def _stream_delete(self):
        i = self._stream_sel()
        if i is None:
            return
        if messagebox.askyesno("Jarvis", f"¿Quitar a {self.streams[i]['id']} de favoritos?", parent=self.win):
            items = list(self.streams)
            del items[i]
            self._stream_write(items)
            self._stream_clear()

    def _stream_text(self):
        top = tk.Toplevel(self.win)
        top.title("STREAMS.txt")
        top.configure(bg=BG)
        top.geometry("640x460")
        top.transient(self.win)
        txt = tk.Text(top, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat", font=("Consolas", 10), padx=10, pady=8, undo=True)
        txt.pack(fill="both", expand=True, padx=12, pady=(12, 0))
        try:
            txt.insert("1.0", J.STREAMS_FILE.read_text(encoding="utf-8-sig"))
        except OSError:
            txt.insert("1.0", J.STREAMS_HEADER)
        bar = ttk.Frame(top, padding=12)
        bar.pack(fill="x")

        def save():
            content = txt.get("1.0", "end-1c")
            bad = [l for l in content.splitlines() if l.strip() and not l.lstrip().startswith("#")
                   and not J.parse_channel(l.partition("=")[0])]
            if bad and not messagebox.askyesno("Jarvis", "No entiendo estas líneas y se ignorarán:\n\n" + "\n".join(bad[:6]) +
                                               "\n\n¿Guardar igualmente?", parent=top):
                return
            J.STREAMS_FILE.write_text(content.rstrip("\n") + "\n", encoding="utf-8")
            self._streams_refresh()
            top.destroy()
        ttk.Button(bar, text="Guardar", style="Accent.TButton", command=save).pack(side="right")
        ttk.Button(bar, text="Cancelar", command=top.destroy).pack(side="right", padx=8)
        ttk.Label(bar, text="Formato: kick.com/canal = apodo, otro apodo", foreground=MUTED).pack(side="left")

    # ---------------------------------------------------------------- refresco periódico

    def _tick(self):
        if not (self.win and self.win.winfo_exists()):
            return
        if self.win.state() != "withdrawn":
            self._paint_status()
            self._paint_meter()
            self._paint_log()
            try:  # la lista cambió por voz ("agrega este canal a favoritos")
                if J.STREAMS_FILE.stat().st_mtime != self._streams_mtime:
                    self._streams_refresh(self._stream_sel())
            except OSError:
                pass
        self.win.after(120, self._tick)

    def _paint_status(self):
        s = self.state.get("s", "loading")
        paused = bool(self.listener and self.listener.paused)
        if paused:
            s = "paused"
        color = hex_color(J.STATE_COLORS.get(s, (150, 150, 150)))
        self.dot.delete("all")
        self.dot.create_oval(2, 2, 12, 12, fill=color, outline="")
        conn = self.hub.connected() if self.hub else False
        self.status.configure(text=f"{STATE_LABEL.get(s, s)}   ·   " +
                              ("navegador conectado" if conn else "navegador NO conectado (abre Opera con la extensión)"),
                              foreground=MUTED if conn else WARN)
        self.pause_btn.configure(text="Reanudar" if paused else "Pausar")

    def _paint_meter(self):
        c = self.meter
        w, h = max(c.winfo_width(), 10), 22
        c.delete("all")
        L = self.listener
        if not L or not L.is_alive():
            self.meter_label.configure(text="El micrófono no está activo.")
            return
        pos = lambda rms: max(0.0, min(1.0, (math.log10(max(rms, 1)) - 1.3) / 2.6)) * w
        lvl = pos(L.level)
        thr = pos(max(L.noise * 2.5, 150))
        c.create_rectangle(0, 0, lvl, h, fill=OK if L.level > max(L.noise * 2.5, 150) else "#4a5060", outline="")
        c.create_line(thr, 0, thr, h, fill=ACCENT, width=2)
        heard = time.time() - L.wake_t < 2
        self.meter_label.configure(text=("¡Te escuché decir «Jarvis»!" if heard else f"{L.mic_name or '…'}"),
                                   foreground=ACCENT if heard else MUTED)

    def _paint_log(self):
        key = (J.RECENT.count, len(self.results))
        if key == self._log_seen:
            return
        self._log_seen = key
        lines = list(J.RECENT.lines)[-80:]
        box = self.logbox
        at_end = box.yview()[1] > 0.98
        box.configure(state="normal")
        box.delete("1.0", "end")
        for line in lines:
            tag = "bad" if " ERROR " in line else "warn" if " WARNING " in line else "res" if "Resultado" in line or "Orden" in line else ""
            box.insert("end", line[11:19] + line[23:] + "\n", tag)  # sin fecha ni milisegundos
        box.configure(state="disabled")
        if at_end:
            box.see("end")
