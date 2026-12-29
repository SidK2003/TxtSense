"""Editable preferences. Managed engine, networking and model settings stay separate."""

import re
import tkinter as tk
from tkinter import messagebox, ttk

from . import config, store_dialog
from .hotkey import MOD_NOREPEAT, parse_hotkey
from .ui_style import (
    BG_HEADER, BG_SELECTION, BODY_FONT, BORDER_COLOR,
    BRASS, FOCUS_RING, HINT_FONT, TITLE_FONT, add_vertical_scrollbar, dialog_style,
)

SHORTCUTS = {"hotkey": "Explain", "ask_hotkey": "Ask", "selection_toggle_hotkey": "Switch selection mode"}
LIMITS = {
    "float_button_timeout_ms": ("Hide buttons after (ms)", 500, 60000),
    "idle_unload_seconds": ("Unload idle model after (seconds)", 0, 86400),
    "context_size": ("Context size (tokens)", 1024, 32768),
    "max_tokens": ("Explanation tokens", 1, 8192),
    "follow_up_max_tokens": ("Follow-up tokens", 1, 8192),
    "temperature": ("Temperature", 0, 2),
}
FLAGS = {"cache_enabled": "Cache explanations locally", "tray_notifications": "Show tray notifications",
         "require_ibeam_cursor": "Require a text cursor for automatic selection"}


def _binding(value, label):
    if not isinstance(value, str):
        raise ValueError(f"Check the {label} shortcut.")
    parts = [p.strip().upper() for p in value.split("+")]
    if not all(p in {"CTRL", "CONTROL", "ALT", "WIN", "SUPER", "SHIFT"} for p in parts[:-1]):
        raise ValueError(f"Use modifiers followed by one key for {label}.")
    binding = parse_hotkey(value)
    if binding[0] == MOD_NOREPEAT or not parts[-1]:
        raise ValueError(f"Include a modifier such as Ctrl for {label}.")
    return binding


def _shortcuts(data, *, strict):
    result, bindings = {}, {}
    toggle = "selection_toggle_hotkey"
    for key, label in SHORTCUTS.items():
        default = getattr(config.AppConfig, key)
        value = data.get(key, default)
        if key == toggle and isinstance(value, str) and not value.strip():
            result[key] = ""
            continue
        try:
            bindings[key] = _binding(value, label)
        except ValueError:
            if strict:
                raise
            # The config loader falls back to the default for an omitted key.
            bindings[key] = parse_hotkey(default)
        else:
            result[key] = value.strip()

    if bindings["hotkey"] == bindings["ask_hotkey"]:
        if strict:
            raise ValueError("Choose a different shortcut for each action.")
        # Keep Explain unless it would still collide with the default Ask key.
        reset = "hotkey" if bindings["hotkey"] == parse_hotkey(config.AppConfig.ask_hotkey) else "ask_hotkey"
        result.pop(reset, None)
        bindings[reset] = parse_hotkey(getattr(config.AppConfig, reset))

    # Older profiles can already use the new toggle's default for a lookup.
    if bindings.get(toggle) in (bindings["hotkey"], bindings["ask_hotkey"]):
        if strict:
            raise ValueError("Choose a different shortcut for each action.")
        result[toggle] = ""
    return result


def _number(key, value):
    label, low, high = LIMITS[key]
    try:
        if type(value) in (str, int, float):
            number = float(value) if key == "temperature" else int(str(value))
            if low <= number <= high:
                return number
    except (ValueError, OverflowError):
        pass
    raise ValueError(f"{label} must be between {low} and {high}.")


def _exclusions(names, *, strict):
    if not isinstance(names, (list, tuple)):
        raise ValueError("Enter one application per line.")
    result = {}
    invalid = False
    for name in names:
        if not isinstance(name, str):
            if strict:
                raise ValueError("Enter only application names.")
            invalid = True
            continue
        name = name.strip().lower()
        if not name:
            continue
        if not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]+\.exe', name):
            if strict:
                raise ValueError("Enter executable names such as example.exe, one per line.")
            invalid = True
            continue
        result[name] = None
    if invalid and not result:
        # Retain built-in exclusions if the entire saved list was malformed.
        raise ValueError("No valid application names.")
    return list(result)


def preferences(data, *, strict=False):
    """Reject bad form input. On launch ignore invalid edits without disabling valid settings."""
    result = _shortcuts(data, strict=strict)
    for key in LIMITS:
        if key in data:
            try:
                result[key] = _number(key, data[key])
            except ValueError:
                if strict:
                    raise
    for key in FLAGS:
        if type(data.get(key)) is bool:
            result[key] = data[key]
    if "excluded_processes" in data:
        try:
            result["excluded_processes"] = _exclusions(data["excluded_processes"], strict=strict)
        except ValueError:
            if strict:
                raise
    return result


def show_settings(root, lock, open_config=None):
    existing = root.children.get("advanced")
    if existing:
        existing.deiconify()
        existing.lift()
        existing.focus_force()
        return
    saved = config.load_config(prepare_environment=False)
    win = tk.Toplevel(root, name="advanced")
    contrast, bg, fg, muted = store_dialog.prepare(win, "Advanced Settings")
    accent = fg if contrast else BRASS
    edge = fg if contrast else BORDER_COLOR
    fields = dict(font=BODY_FONT, exportselection=False)
    if not contrast:
        fields.update(bg=BG_HEADER, fg=fg, insertbackground=BRASS, relief="flat",
                      highlightbackground=BORDER_COLOR, highlightcolor=FOCUS_RING,
                      highlightthickness=1, selectbackground=BG_SELECTION, selectforeground=fg)
    tk.Label(win, text="Advanced settings", font=TITLE_FONT, bg=bg, fg=fg).pack(anchor="w")
    tk.Label(win, text="Exit TxtSense from the tray and reopen it to apply saved changes.",
             font=HINT_FONT, bg=bg, fg=muted).pack(anchor="w", pady=(5, 12))
    tabs = tk.Frame(win, name="tabs", bg=bg)
    tabs.pack(fill="x")
    body = tk.Frame(win, bg=bg)
    body.pack(fill="both", expand=True, pady=14)
    body.columnconfigure(0, weight=1)
    body.rowconfigure(0, weight=1)
    pages, selectors, values = [], [], {}

    def select(index):
        for i, page in enumerate(pages):
            tab, line = selectors[i]
            active = i == index
            line.configure(bg=accent if active else edge, height=2 if active else 1)
            store_dialog.select_tab(tab, active, contrast)
            if active:
                page.grid()
            else:
                page.grid_remove()

    for i, label in enumerate(("Shortcuts", "Excluded apps", "Preferences", "Local AI")):
        tabs.columnconfigure(i, weight=1)
        tab = store_dialog.tab_button(tabs, label, lambda n=i: select(n), contrast, name=f"tab{i}")
        tab.grid(row=0, column=i, sticky="ew")
        tab.bind("<Return>", lambda event: event.widget.invoke())
        line = tk.Frame(tabs, height=2, bg=edge)
        line.grid(row=1, column=i, sticky="sew")
        selectors.append((tab, line))
        page = tk.Frame(body, name=f"page{i}", bg=bg)
        page.grid(row=0, column=0, sticky="nsew")
        pages.append(page)

    def hint(parent, text):
        tk.Label(parent, text=text, justify="left", bg=bg, fg=muted,
                 font=HINT_FONT).pack(anchor="w", pady=(4, 8))

    def entry(parent, key, label, width):
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x", pady=4)
        tk.Label(row, text=label, font=BODY_FONT, fg=fg, bg=bg).pack(side="left")
        values[key] = tk.StringVar(win)
        tk.Entry(row, name=key, width=width, justify="center", textvariable=values[key], **fields).pack(
            side="right", ipady=5, padx=(12, 0))

    shortcuts, exclusions, general, ai = pages
    hint(shortcuts, "Type a shortcut such as Ctrl+Shift+J. Ask requires local AI.")
    for key, label in SHORTCUTS.items():
        entry(shortcuts, key, label, 21)
    hint(shortcuts, "Leave Switch selection mode blank to disable that shortcut.")
    hint(exclusions, "Skip text selection in these apps. Enter one .exe name per line.")
    frame = tk.Frame(exclusions, bg=bg)
    frame.pack(fill="both", expand=True)
    names = tk.Text(frame, height=7, padx=8, pady=5, width=36, wrap="none", **fields)
    names.pack(fill="both", expand=True)
    add_vertical_scrollbar(frame, names)
    for key, label in FLAGS.items():
        values[key] = tk.BooleanVar(win)
        check_type = tk.Checkbutton if contrast else ttk.Checkbutton
        options = dict(font=BODY_FONT) if contrast else dict(style=dialog_style(general, "Flag"))
        check = check_type(general, name=key, text=label, variable=values[key], **options)
        check.pack(anchor="w", pady=2)
    for key, (label, low, high) in LIMITS.items():
        parent = general if key in ("float_button_timeout_ms", "idle_unload_seconds") else ai
        entry(parent, key, label, 12)
    hint(general, "Set idle time to 0 to keep the model loaded.")
    if open_config is not None:
        store_dialog.action(general, "config", "Open configuration file", open_config,
                            contrast).pack(anchor="w", pady=(4, 0))
    hint(ai, "Larger contexts use more memory. Lower temperatures\nmake answers more predictable.")

    def fill(settings):
        for key, var in values.items():
            var.set(getattr(settings, key))
        names.delete("1.0", "end")
        names.insert("1.0", "\n".join(settings.excluded_processes))

    def save():
        data = {key: var.get() for key, var in values.items()}
        data["excluded_processes"] = names.get("1.0", "end-1c").splitlines()
        try:
            changes = preferences(data, strict=True)
            # An open setup window may already have changed this preference.
            if changes["cache_enabled"] == saved.cache_enabled:
                changes.pop("cache_enabled")
            with lock:
                config.update_user_config(changes)
        except ValueError as exc:
            messagebox.showerror("Check your settings", str(exc), parent=win)
            return
        except OSError:
            messagebox.showerror("Advanced Settings", "Could not save settings. Please try again.", parent=win)
            return
        win.destroy()

    fill(saved)
    # Measure all pages before hiding inactive ones so switching never resizes the window.
    body.update_idletasks()
    body.grid_propagate(False)
    body.configure(width=body.winfo_reqwidth(), height=body.winfo_reqheight())
    select(0)
    tk.Frame(win, bg=edge, height=1).pack(fill="x", pady=(0, 12))
    actions = tk.Frame(win, name="actions", bg=bg)
    actions.pack(fill="x")
    store_dialog.action(actions, "restore", "Restore defaults", lambda: fill(config.AppConfig()),
                        contrast).pack(side="left")
    store_dialog.action(actions, "save", "Save changes", save, contrast, primary=True).pack(side="right")
    store_dialog.action(actions, "cancel", "Cancel", win.destroy, contrast).pack(side="right", padx=6)
    win.update_idletasks()
    win.minsize(win.winfo_reqwidth(), win.winfo_reqheight())
    store_dialog.present(win, contrast, selectors[0][0])
