"""Shared, compact setup surfaces. Keep actions visible on short screens."""
import tkinter as tk
from tkinter import ttk
from PIL import ImageTk

from . import __version__
from .app_icon import load_app_icon, set_window_icon
from .dictionary import lookup_definition
from .ui_style import (BG_CARD, BG_HEADER, BG_BUTTON_HOVER, BODY_FONT, BORDER_COLOR, BRASS,
                       FOCUS_RING, HINT_FONT, SEMIBOLD, TEXT_MUTED, style_dark_setup)
from .windows_theme import darken_window_frame, high_contrast_enabled


class Surface:
    def __init__(self, parent, title, *, contrast=None):
        self.window = win = tk.Toplevel(parent) if parent else tk.Tk()
        win.withdraw()
        win.title(title)
        set_window_icon(win)
        win.resizable(False, False)
        style = ttk.Style(win)
        if contrast is None:
            contrast = high_contrast_enabled()
        self.contrast = contrast
        if not contrast:
            win.configure(background=BG_CARD)
            if "Setup.Checkbutton.indicator" not in style.element_names():
                style_dark_setup(style)
                (parent or win).setup_style = style
            style.configure("Gold.TLabel", foreground=BRASS)
            style.configure("ModelPanel.TFrame", background=BG_HEADER)
            style.configure("PanelTitle.TLabel", foreground=BRASS, background=BG_HEADER)
            style.configure("PanelHint.TLabel", foreground=TEXT_MUTED, background=BG_HEADER)
            style.configure("Link.TButton", foreground=BRASS, background=BG_CARD, bordercolor=BG_CARD,
                            padding=(4, 3), font=HINT_FONT, width=0)
            style.map("Link.TButton", background=[("active", BG_BUTTON_HOVER)], bordercolor=[("focus", FOCUS_RING)])
            style.configure("Setup.TSeparator", background=BORDER_COLOR)
            win.bind("<Map>", lambda e: darken_window_frame(int(win.wm_frame(), 0))
                     if e.widget is win else None)
        style.configure(".", font=BODY_FONT)
        style.configure("SetupHint.TLabel", font=HINT_FONT)
        style.configure("SetupTitle.TLabel", font=(SEMIBOLD, 17))
        style.configure("Model.TLabel", font=(SEMIBOLD, 12))
        self.wrap = min(win.winfo_pixels("5.2i"), win.winfo_screenwidth() - 120)
        outer = ttk.Frame(win, padding=(22, 15))
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 12))
        size = win.winfo_pixels("23p")
        self.icon = ImageTk.PhotoImage(load_app_icon().resize((size, size)), master=win)
        ttk.Label(header, image=self.icon).pack(side="left", padx=(0, 8))
        ttk.Label(header, text="Txt", style="Model.TLabel").pack(side="left")
        ttk.Label(header, text="Sense", style="Gold.TLabel", font=(SEMIBOLD, 12)).pack(side="left")
        ttk.Label(header, text=__version__, style="SetupHint.TLabel").pack(side="right")
        pane = ttk.Frame(outer)
        pane.pack(fill="both", expand=True)
        self.canvas = canvas = tk.Canvas(pane, highlightthickness=0, bd=0, width=1, height=1,
                                         background="SystemButtonFace" if contrast else BG_CARD)
        canvas.pack(side="left", fill="both", expand=True)
        self.scroll = ttk.Scrollbar(pane, command=canvas.yview)
        canvas.configure(yscrollcommand=self.scroll.set)
        self.body = ttk.Frame(canvas)
        self.body.columnconfigure(0, weight=1)
        self.item = canvas.create_window(0, 0, anchor="nw", window=self.body)
        ttk.Separator(outer, style="Setup.TSeparator").pack(fill="x", pady=(12, 10))
        self.footer = ttk.Frame(outer)
        self.footer.pack(fill="x")
        self.body.bind("<Configure>", self.fit)
        self.last_height = 0
        win.bind("<Configure>", self.keep_visible)
        win.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-int(e.delta / 120), "units"))
        win.bind("<FocusIn>", self.reveal)
        win.bind("<Escape>", lambda e: win.destroy())
        win.bind("<Return>", lambda e: e.widget.invoke() if isinstance(e.widget, ttk.Button) else None)

    def reveal(self, event):
        widget, canvas = event.widget, self.canvas
        if not str(widget).startswith(str(self.body) + "."):
            return
        y = widget.winfo_rooty() - canvas.winfo_rooty()
        if y < 0 or y + widget.winfo_height() > canvas.winfo_height():
            canvas.yview_moveto((canvas.canvasy(y) - 8) / max(1, self.body.winfo_height()))

    def fit(self, event=None):
        win, canvas = self.window, self.canvas
        width = max(self.wrap, self.body.winfo_reqwidth(), self.footer.winfo_reqwidth())
        height = self.body.winfo_reqheight()
        limit = max(100, win.winfo_screenheight() - win.winfo_pixels("2.2i") - 64)
        canvas.itemconfigure(self.item, width=width)
        canvas.configure(width=width, height=min(height, limit), scrollregion=(0, 0, width, height))
        if height > limit:
            self.scroll.pack(side="right", fill="y", padx=(6, 0))
        else:
            self.scroll.pack_forget()
            canvas.yview_moveto(0)

    def keep_visible(self, event):
        win = self.window
        if event.widget is not win or event.height == self.last_height:
            return
        self.last_height = event.height
        # After expanding Customize move up only as far as needed for the footer.
        y = max(0, win.winfo_screenheight() - event.height - 90)
        if 0 <= win.winfo_x() < win.winfo_screenwidth() and y < win.winfo_y() < win.winfo_screenheight():
            win.geometry(f"+{max(0, win.winfo_x() - 8)}+{y}")

    def present(self, primary):
        win = self.window
        win.update_idletasks()
        self.fit()
        win.update_idletasks()
        x = max(0, (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2)
        y = max(0, (win.winfo_screenheight() - win.winfo_reqheight() - 65) // 2)
        win.geometry(f"+{x}+{y}")
        win.deiconify()
        primary.focus_set()

    def line(self, text, style="TLabel", gap=6):
        label = ttk.Label(self.body, text=text, justify="left", wraplength=self.wrap, style=style)
        label.grid(sticky="w", pady=(0, gap))
        return label


def show_progress(app, *, welcome=False):
    """An optional view, never the owner of the running download."""
    existing = getattr(app, "setup_view", None)
    if existing is not None and existing.winfo_exists():
        existing.deiconify()
        existing.lift()
        return
    view = Surface(app.popup.root, "TxtSense")
    app.setup_view = win = view.window
    if welcome:
        view.line("Your dictionary is ready", "SetupTitle.TLabel")
        view.line("Select a word below, then choose Explain.", "SetupHint.TLabel")
        sample = tk.Text(view.body, height=2, width=1, font=BODY_FONT, wrap="word",
                         exportselection=False, relief="flat", padx=10, pady=8)
        if not view.contrast:
            from .ui_style import TEXT_PRIMARY, BG_SELECTION
            sample.configure(bg=BG_HEADER, fg=TEXT_PRIMARY, selectbackground=BG_SELECTION,
                             inactiveselectbackground=BG_SELECTION, selectforeground=TEXT_PRIMARY)
        sample.insert("1.0", "Curiosity is the beginning of discovery.")
        sample.tag_add("sel", "1.0", "1.9")
        sample.configure(state="disabled")
        sample.grid(sticky="ew")
        selected = "curiosity"

        def pick(event):
            nonlocal selected
            if sample.tag_ranges("sel"):
                selected = sample.get("sel.first", "sel.last").strip() or "curiosity"
                explain.configure(text=f"Explain “{selected[:24]}”")

        def define():
            definition = lookup_definition(selected)
            result.configure(text=definition.split("\n\n")[0] if definition else "No dictionary entry found.")

        sample.bind("<ButtonRelease-1>", pick)
        explain = ttk.Button(view.body, text="Explain “curiosity”", command=define)
        explain.grid(sticky="w", pady=6)
        result = view.line("", "Gold.TLabel")
        keys = view.line("", "SetupHint.TLabel", 10)
    view.line("Local AI", "Gold.TLabel")
    status = view.line("")
    bar = ttk.Progressbar(view.body, maximum=100)
    bar.grid(sticky="ew", pady=(0, 6))
    details = view.line("", "SetupHint.TLabel")
    controls = ttk.Frame(view.body)
    controls.grid(sticky="w")

    def open_options():
        win.destroy()
        app._request_ai_setup()

    def retry():
        app._start_setup(app.setup_job.choice)

    def settings():
        from .settings_ui import show_settings
        show_settings(app)
        app.popup.root.children["settings"].select(1)

    action = ttk.Button(controls)
    action.pack(side="left")
    ttk.Button(controls, text="Local AI settings", command=settings).pack(side="left", padx=6)
    if welcome:
        view.line("Click the gold magnifying glass in the system tray to open Settings.", "SetupHint.TLabel", 0).grid(
            pady=(12, 0))
    primary = ttk.Button(view.footer, text="Start using TxtSense" if welcome else "Close",
                         command=win.destroy, style="SetupPrimary.TButton")
    primary.pack(side="right")
    previous = None

    def refresh():
        nonlocal previous
        job = app.setup_job
        state = job.progress if job else None
        stopping = bool(job and app.setup_active and job.cancelled.is_set())
        current = state, app.hotkey_listener.conflicts, app.config.ai_enabled, app.setup_active, stopping
        if current != previous:
            previous = current
            if welcome:
                cfg = app.config
                shortcuts = [f"Explain  {cfg.hotkey}", f"Ask  {cfg.ask_hotkey}"]
                if cfg.selection_toggle_hotkey:
                    shortcuts.append(f"Switch mode  {cfg.selection_toggle_hotkey}")
                text = "     ·     ".join(shortcuts)
                if not cfg.ai_enabled:
                    text += "\nAsk becomes available with local AI."
                if current[1]:
                    text += "\nUnavailable: " + ", ".join(current[1])
                keys.configure(text=text)
            text = state.message if state else "Set up AI later in Settings → Local AI."
            if not app.config.ai_enabled and state and state.phase == "ready":
                text = "Local AI is off."
            status.configure(text=text)
            if state and state.total:
                bar.grid()
                bar.configure(value=state.fraction)
            else:
                bar.grid_remove()
            if app.setup_active:
                details.configure(text=(state.detail + "\n" if state.detail else "") +
                                  "You can close this window. Setup continues while TxtSense runs.")
                action.configure(text="Cancelling…" if stopping else "Cancel setup",
                                 state="disabled" if stopping else "normal", command=app.cancel_setup)
            else:
                action.configure(state="normal")
                details.configure(text="Your dictionary stays available offline." if state else "")
                if state and state.phase in ("failed", "cancelled"):
                    action.configure(text="Try again", command=retry)
                else:
                    action.configure(text="Customize AI" if state else "Set up AI", command=open_options)
        win.after(250, refresh)

    refresh()
    view.present(primary)
