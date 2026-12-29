"""Everyday controls for the tray app. All widget access runs on Tk's thread."""

from collections import Counter
from pathlib import Path
import sqlite3
import threading
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont, messagebox
from typing import TYPE_CHECKING
import webbrowser

from PIL import Image, ImageDraw, ImageTk

from scripts.download_llm import MODEL_PRESETS
from . import __version__, store_dialog, store_settings
from .about_ui import show_about, show_licenses
from .app_icon import load_app_icon
from .autostart import is_autostart_enabled
from .config import AppConfig, MODELS_DIR, is_msix, is_gguf
from .gpu_check import GPU
from .languages import language_name
from .report_ui import show_report_dialog
from .ui_style import (
    ACTION_FONT, BG_BUTTON_HOVER, BG_HEADER, BODY_FONT, BORDER_COLOR, BRASS,
    FIELD_EDGE, HINT_FONT, TITLE_FONT, TEXT_WARNING, dialog_style,
)

if TYPE_CHECKING:
    from .main import QuickMeaningApp


def model_name(path: Path) -> str:
    for preset in MODEL_PRESETS.values():
        if path == MODELS_DIR / preset["filename"]:
            return preset["name"]
    return path.name


def model_choices(config: AppConfig):
    """Recheck external drives and the models folder each time the picker opens."""
    paths = set(config.known_models)
    if config.ai_enabled or config.model_path.is_file():
        paths.add(config.model_path)
    paths.update(path for path in MODELS_DIR.glob("*.gguf") if is_gguf(path))
    names = Counter(path.name.casefold() for path in paths)
    for path in sorted(paths, key=lambda p: (p.name.casefold(), str(p))):
        label = model_name(path)
        if path in config.manual_models:
            label += " (manually added)"
        if names[path.name.casefold()] > 1:
            label += f" · {path.parent}"
        exists = path.is_file()
        if not exists:
            label = f"Locate {label}…"
        yield label, path, exists and config.ai_enabled and path == config.model_path


def device_choices(devices: list[GPU], selected: GPU | None):
    for gpu in devices:
        yield f"GPU · {gpu.name} ({gpu.device})", gpu, gpu == selected
    yield "CPU", None, selected is None


def _size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    value = size / 1024
    for unit in ("KiB", "MiB"):
        if value < 1024:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GiB"


def show_settings(app: "QuickMeaningApp") -> None:
    root = app.popup.root
    window = root.children.get("settings")
    if window is None:
        SettingsWindow(app)
    else:
        window.refresh()
        window.deiconify()
        window.lift()
        window.tabs[window.index].focus_force()


def refresh_settings(root: tk.Tk) -> None:
    window = root.children.get("settings")
    if window is not None:
        window.refresh()


class SettingsWindow(tk.Toplevel):
    def __init__(self, app: "QuickMeaningApp"):
        super().__init__(app.popup.root, name="settings")
        self.app = app
        self.contrast, self.bg, self.fg, self.muted = store_dialog.prepare(self, "Settings")
        self.accent = self.fg if self.contrast else BRASS
        self.edge = self.fg if self.contrast else BORDER_COLOR
        self.body_font = tkfont.Font(self, font=BODY_FONT)
        bar = tk.Frame(self, bg=self.bg)
        bar.pack(fill="x")
        body = tk.Frame(self, bg=self.bg)
        body.pack(fill="both", expand=True, pady=("12p", 0))
        body.columnconfigure(0, weight=1, minsize=self.winfo_pixels("312p"))
        body.rowconfigure(0, weight=1)
        self.tabs, self.lines, self.pages = [], [], []
        self.index = 0
        for i, title in enumerate(("General", "Local AI", "Storage", "About")):
            bar.columnconfigure(i, weight=1, uniform="tabs")
            tab = store_dialog.tab_button(bar, title, lambda n=i: self.select(n), self.contrast)
            tab.grid(row=0, column=i, sticky="ew")
            tab.bind("<Return>", lambda e: e.widget.invoke())
            tab.bind("<Left>", lambda e: self.select(self.index - 1))
            tab.bind("<Right>", lambda e: self.select(self.index + 1))
            line = tk.Frame(bar, bg=self.edge, height=1)
            line.grid(row=1, column=i, sticky="sew")
            page = tk.Frame(body, bg=self.bg)
            page.grid(row=0, column=0, sticky="nsew")
            self.tabs.append(tab)
            self.lines.append(line)
            self.pages.append(page)
        self.bind("<Control-Tab>", lambda _: self.select(self.index + 1))
        self.bind("<Control-Shift-Tab>", lambda _: self.select(self.index - 1))
        self._general(self.pages[0])
        self._show_conflicts()
        self._ai(self.pages[1])
        self._storage(self.pages[2])
        self._about(self.pages[3])
        # Hold the largest page size when switching tabs.
        self.update_idletasks()
        body.rowconfigure(0, minsize=body.winfo_reqheight())
        body.columnconfigure(0, minsize=body.winfo_reqwidth())
        self.select(0)
        self.update_idletasks()
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())
        self.bind("<FocusIn>", self._on_focus)
        store_dialog.present(self, self.contrast, self.tabs[0])

    def select(self, index):
        self.index = index % len(self.tabs)
        for i, tab in enumerate(self.tabs):
            active = i == self.index
            store_dialog.select_tab(tab, active, self.contrast)
            self.lines[i].configure(bg=self.accent if active else self.edge, height="1.5p" if active else 1)
            if active:
                self.pages[i].grid()
            else:
                self.pages[i].grid_remove()
        self.refresh()
        if is_msix and self.index == 0:
            self._read_startup()
        self.tabs[self.index].focus_set()
        return "break"

    def _text(self, parent, text, *, font=BODY_FONT, color=None, **kwargs):
        label = tk.Label(parent, text=text, font=font, fg=color or self.fg, bg=self.bg,
                         anchor="w", justify="left", **kwargs)
        label.pack(anchor="w", fill="both", expand=parent not in self.pages)
        return label

    def _hint(self, parent, text):
        return self._text(parent, text, font=HINT_FONT, color=self.muted, wraplength="300p")

    def _row(self, parent):
        tk.Frame(parent, bg=self.edge, height=1).pack(fill="x", pady=("7p", "6p"))
        frame = tk.Frame(parent, bg=self.bg)
        frame.pack(fill="x")
        return frame

    def _action(self, parent, name, text, command, *, primary=False, side="right"):
        button = store_dialog.action(parent, name, text, command, self.contrast, primary)
        button.pack(side=side)
        return button

    def _indicator(self, *, radio):
        """Use point-sized indicators. Tk's Windows bitmaps stay tiny at high scaling."""
        if self.contrast:
            return dict(font=BODY_FONT, pady="4p", anchor="w")
        size = self.winfo_pixels("11p")
        images = []
        for on in (False, True):
            image = Image.new("RGBA", (64, 64))
            draw = ImageDraw.Draw(image)
            edge = self.accent if on else FIELD_EDGE
            if radio:
                draw.ellipse((2, 2, 61, 61), outline=edge, width=5)
                if on:
                    draw.ellipse((17, 17, 46, 46), fill=edge)
            else:
                draw.rounded_rectangle((2, 2, 61, 61), radius=9, outline=edge, width=5,
                                       fill=edge if on else BG_HEADER)
                if on:
                    draw.line(((14, 32), (27, 45), (49, 19)), fill=BG_HEADER, width=7)
            images.append(ImageTk.PhotoImage(image.resize((size, size), Image.Resampling.LANCZOS), master=self))
        self.indicators.extend(images)
        return dict(image=(images[0], "selected", images[1]), compound="left",
                    style=dialog_style(self, "Choice"), padding=("5p", "4p"))

    def _general(self, page):
        self._text(page, "When I select text", font=TITLE_FONT)
        self.mode = tk.StringVar(self)
        self.indicators = []
        indicator = self._indicator(radio=True)
        self.radios = []
        radio_type = tk.Radiobutton if self.contrast else ttk.Radiobutton
        for mode, text in (("float_button", "Show selection buttons"), ("instant", "Explain automatically"),
                           ("paused", "Use keyboard shortcuts only")):
            radio = radio_type(page, text=text, value=mode, variable=self.mode,
                               command=lambda m=mode: self.app._set_selection_mode(m), **indicator)
            radio.bind("<Return>", lambda e: e.widget.invoke())
            radio.pack(anchor="w", pady=(2, 0))
            self.radios.append(radio)
        row = self._row(page)
        self.language = self._action(row, "language", "English…", self.app._choose_language)
        self._text(row, "Explain in")
        self.autostart = tk.BooleanVar(self)
        check_type = tk.Checkbutton if self.contrast else ttk.Checkbutton
        self._startup_pending = False
        self.startup = check_type(
            self._row(page), name="startup", text="Start with Windows", variable=self.autostart,
            command=lambda: self._read_startup(toggle=True),
            **self._indicator(radio=False),
        )
        self.startup.pack(side="left")
        self.startup.bind("<Return>", lambda e: e.widget.invoke())
        row = self._row(page)
        self.shortcut_warning = tk.Label(
            page, font=HINT_FONT, fg=self.fg if self.contrast else TEXT_WARNING,
            bg=self.bg, justify="left", wraplength="300p",
        )
        self._action(row, "advanced", "Advanced settings…", self._advanced, side="left")
        tk.Label(row, text="Requires restart", font=HINT_FONT, fg=self.muted, bg=self.bg).pack(side="right")

    def _on_focus(self, event):
        if event.widget is self:
            self.refresh()
            if is_msix and self.index == 0:
                self._read_startup()

    def _read_startup(self, *, toggle=False):
        if not is_msix:
            if toggle:
                self.app._toggle_autostart()
            self.autostart.set(is_autostart_enabled())
            return
        # WinRT may wait for Windows. Serialize reads and changes off the Tk thread.
        if self._startup_pending:
            return
        self._startup_pending = True
        self.startup.configure(state="disabled")

        def apply(enabled):
            if self.master.children.get("settings") is self:
                self.autostart.set(enabled)
                self.startup.configure(state="normal")
                self._startup_pending = False

        def run():
            if toggle:
                self.app._toggle_autostart()
            enabled = self.app.autostart_enabled()
            self.app.popup.post_callback(lambda: apply(enabled))

        threading.Thread(target=run, name="SettingsStartup").start()

    def _show_conflicts(self):
        conflicts = self.app.hotkey_listener.conflicts
        if conflicts:
            self.shortcut_warning.configure(text="Unavailable: " + ", ".join(conflicts) +
                                            ". Change shortcuts in Advanced settings.")
            self.shortcut_warning.pack(anchor="w", pady=(5, 0))
        else:
            self.shortcut_warning.pack_forget()

    def _advanced(self):
        def open_config():
            try:
                self.app._open_config_file()
            except (OSError, ValueError):
                messagebox.showerror("Advanced settings", "Could not open the configuration file.",
                                     parent=self.master.children["advanced"])

        store_settings.show_settings(self.master, self.app._model_lock, None if is_msix else open_config)

    def _ai(self, page):
        self.picker = tk.Menu(self, tearoff=False)
        self.current = tk.IntVar(self, -1)
        self._text(page, "English dictionary", font=TITLE_FONT)
        self._hint(page, "Available offline, even when local AI is off.")
        row = self._row(page)
        self.toggle = self._action(row, "toggle", "Disable AI", self._toggle_ai)
        self.status = self._text(row, "Local AI", font=ACTION_FONT, color=self.accent)
        row = self._row(page)
        self.models = self._action(row, "models", "Manage models…", self._models)
        self._text(row, "Model", font=HINT_FONT, color=self.muted)
        self.model = self._text(row, "No model selected")
        row = self._row(page)
        self.processing = self._action(row, "processing", "Change…", self._devices)
        self.processing_label = self._text(row, "Processing", font=HINT_FONT, color=self.muted)
        self.device = self._text(row, "CPU")
        row = self._row(page)
        self.setup = self._action(row, "setup", "Set up AI…", self.app._request_ai_setup, side="left")
        self.off_hint = self._hint(row, "Set up a model to ask questions, explain sentences and use other languages.")
        self.off_hint.pack_forget()
        self.unload = self._action(row, "unload", "Unload model", self.app.unload_model)

    def _toggle_ai(self):
        if self.app.setup_active:
            self.app._request_ai_setup()
        elif self.app.config.ai_enabled:
            self.app._disable_ai()
        else:
            self.app._request_ai_setup()

    def _picker(self, button, choices, select, *, models=False):
        menu = self.picker
        menu.delete(0, "end")
        self.current.set(-1)
        for index, (label, value, active) in enumerate(choices):
            if active:
                self.current.set(index)
            menu.add_radiobutton(label=label, variable=self.current, value=index,
                                 command=lambda item=value: select(item))
        if models:
            if menu.index("end") is not None:
                menu.add_separator()
            menu.add_command(label="Add model…", command=lambda: self.app._request_ai_setup(add_model=True))
        elif not self.app._gpus:
            menu.add_command(label="GPU unavailable", state="disabled")
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    def _models(self):
        self._picker(self.models, model_choices(self.app.config), self.app._switch_model, models=True)

    def _devices(self):
        choices = device_choices(self.app._gpus, self.app._selected_gpu())
        self._picker(self.processing, choices, self.app._switch_mode)

    def _storage(self, page):
        self._text(page, "AI cache", font=TITLE_FONT)
        self._cache_busy = False
        self._cache_refresh_pending = False
        self._hint(page, "Turning caching off keeps previous entries until you clear them.")
        row = self._row(page)
        self.clear = self._action(row, "clear", "Clear cache…", self._clear_cache)
        self.clear.configure(state="disabled")
        self.cache_stats = self._text(row, "", font=ACTION_FONT, color=self.accent, wraplength="205p")
        tk.Frame(page, bg=self.bg, height="14p").pack()
        self._text(self._row(page), "Saved terms", font=TITLE_FONT)
        self._hint(page, "Clearing the cache keeps your saved terms intact.")
        row = self._row(page)
        self._action(row, "saved", "Open saved terms", self.app.popup.post_open_saved_terms, side="left")

    def _clear_cache(self):
        if self._cache_busy:
            return
        # The native dialog can return focus to Settings before askyesno returns.
        self._cache_busy = True
        try:
            confirmed = messagebox.askyesno(
                "Clear AI cache", "Delete all cached AI explanations?\n\nYour saved terms will be kept.",
                parent=self, default="no")
        finally:
            self._cache_busy = False
        if confirmed or self._cache_refresh_pending:
            self._cache_refresh_pending = False
            self._read_cache(clear=confirmed)

    def _read_cache(self, *, clear=False):
        if self._cache_busy:
            self._cache_refresh_pending = True
            return
        self._cache_busy = True
        self.clear.configure(state="disabled")
        self.cache_stats.configure(text="Clearing…" if clear else "Checking…")
        app = self.app

        def finish(result):
            if self.master.children.get("settings") is not self:
                return
            self._cache_busy = False
            if result is None:
                self.cache_stats.configure(text="Cache unavailable. Reopen Storage to retry.")
                if clear:
                    messagebox.showerror("AI cache", "Could not clear the cache. Please try again.", parent=self)
            else:
                count, size = result
                stats = f"{count:,} {'entry' if count == 1 else 'entries'} · {_size(size)}"
                if not app.config.cache_enabled:
                    stats = "Cache off" + (f" · {stats}" if count else "")
                self.cache_stats.configure(text=stats)
                self.clear.configure(state="normal" if count else "disabled")
            if self._cache_refresh_pending:
                self._cache_refresh_pending = False
                if self.index == 2:
                    self._read_cache()

        def work():
            try:
                result = app.cache_storage(clear=clear)
            except (OSError, sqlite3.Error):
                result = None
            app.popup.post_callback(lambda: finish(result))

        threading.Thread(target=work, name="CacheStorage").start()

    def _about(self, page):
        header = tk.Frame(page, bg=self.bg)
        header.pack(fill="x", pady=(0, "6p"))
        size = self.winfo_pixels("34p")
        self.icon_image = ImageTk.PhotoImage(load_app_icon().resize((size, size)), master=self)
        tk.Label(header, bg=self.bg, image=self.icon_image).pack(side="left", padx=(0, 10))
        brand = tk.Frame(header, bg=self.bg)
        brand.pack(anchor="w")
        for text, color in (("Txt", self.fg), ("Sense", self.accent)):
            tk.Label(brand, bg=self.bg, text=text, font=TITLE_FONT, fg=color, padx=0, borderwidth=0).pack(side="left")
        edition = " · Store edition" if is_msix else ""
        self._text(header, f"Version {__version__}{edition}", font=HINT_FONT, color=self.muted)
        actions = [
            ("about", "About TxtSense", lambda: show_about(self.master)),
            ("report", "Report AI response by email…", lambda: show_report_dialog(self.master)),
            ("privacy", "Privacy policy", lambda: webbrowser.open("https://sidk2003.github.io/TxtSense/privacy.html")),
            ("licenses", "Third-party licenses", lambda: show_licenses(self.master)),
        ]
        if not is_msix:
            actions.insert(1, ("updates", "Check for updates…", self.app._check_updates))
        for name, title, callback in actions:
            button = store_dialog.action(page, name, title, callback, self.contrast, link=True)
            button.pack(fill="x", pady=("5p", 0))

    def refresh(self):
        app = self.app
        if self.index == 0:
            self.mode.set(app.selection_mode())
            self._show_conflicts()
            self.language.configure(text=language_name(app.config.explanation_language) + "…")
            if not is_msix:
                self.autostart.set(is_autostart_enabled())
        elif self.index == 1:
            self._refresh_ai()
        elif self.index == 2:
            self._read_cache()

    def _fit(self, text, width):
        # The picker retains full names, including directories for duplicate files.
        limit = self.winfo_pixels(width)
        if self.body_font.measure(text) <= limit:
            return text
        end = text[-9:]
        start = text[:-9]
        while start and self.body_font.measure(start + "…" + end) > limit:
            start = start[:-1]
        return start + "…" + end

    def _refresh_ai(self):
        app = self.app
        enabled = app.config.ai_enabled
        busy = app._model_switch_status
        action = app._ai_action()
        loaded = app.server.is_running()
        status = "Model loaded" if loaded else "Model unloaded"
        if action:
            status = "Model missing" if action == "Locate model" else "Engine missing"
        if not enabled:
            status = "Local AI is off"
        if app.setup_active:
            progress = app.setup_job.progress
            busy = progress.detail or progress.message
        elif app.setup_job and app.setup_job.progress.phase in ("failed", "cancelled"):
            status = "Setup stopped · Try again"
        self.status.configure(text=self._fit(busy or status, "186p"))
        self.toggle.configure(text="Disable AI" if enabled else "Set up AI…")
        name = model_name(app.config.model_path) if enabled else "No active model"
        self.model.configure(text=self._fit(name, "185p"))
        gpu = app._selected_gpu()
        device = gpu.name if gpu else "CPU"
        self.processing_label.configure(text=f"Processing · {gpu.device}" if gpu and enabled else "Processing")
        device = (app._gpu_fallback_notice or device) if enabled else "Not in use"
        self.device.configure(text=self._fit(device, "214p"))
        self.setup.configure(text="Locate model…" if action == "Locate model" else "Set up AI…")
        if enabled:
            self.off_hint.pack_forget()
            self.setup.pack(side="left")
            self.unload.pack(side="right")
        else:
            self.setup.pack_forget()
            self.unload.pack_forget()
            self.off_hint.pack(anchor="w")
        for button, available in ((self.toggle, True), (self.models, True), (self.setup, enabled),
                                  (self.processing, enabled and not action), (self.unload, enabled and loaded)):
            button.configure(state="normal" if available and not busy else "disabled")
        if app.setup_active:
            self.toggle.configure(text="View progress…", state="normal")
