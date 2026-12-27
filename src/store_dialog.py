"""Shared styling and placement for Store tray dialogs."""

import tkinter as tk
from tkinter import ttk

from .app_icon import set_window_icon
from .ui_style import ACTION_FONT, BG_CARD, TEXT_MUTED, TEXT_PRIMARY, dialog_style
from .windows_theme import darken_window_frame, high_contrast_enabled


def prepare(win, title):
    win.withdraw()
    win.title(f"{title} | TxtSense")
    set_window_icon(win)
    win.bind("<Escape>", lambda _: win.destroy())
    contrast = high_contrast_enabled()
    bg, fg, muted = ("SystemButtonFace", "SystemButtonText", "SystemButtonText") if contrast else (
        BG_CARD, TEXT_PRIMARY, TEXT_MUTED)
    win.configure(bg=bg, padx=20, pady=16)
    return contrast, bg, fg, muted


def action(parent, name, label, command, contrast, primary=False, *, link=False):
    if contrast:
        button = tk.Button(parent, name=name, text=label, command=command, font=ACTION_FONT,
                           padx=12, pady="7p" if link else 5, anchor="w" if link else "center")
    else:
        role = "Link" if link else "Primary" if primary else "Action"
        button = ttk.Button(parent, name=name, text=label, command=command,
                            style=dialog_style(parent, role), padding=(12, "7p" if link else 5))
    button.bind("<Return>", lambda event: event.widget.invoke())
    return button


def tab_button(parent, label, command, contrast, **kwargs):
    if contrast:
        return tk.Button(parent, text=label, font=ACTION_FONT, command=command, pady="5p", **kwargs)
    return ttk.Button(parent, text=label, command=command, padding=(6, "5p"),
                      style=dialog_style(parent, "Tab"), **kwargs)


def select_tab(tab, active, contrast):
    if contrast:
        tab.configure(relief="sunken" if active else "raised")
    else:
        tab.configure(style=dialog_style(tab, "Selected" if active else "Tab"))


def present(win, contrast, focus):
    win.update_idletasks()
    x = max(0, (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2)
    y = max(0, (win.winfo_screenheight() - win.winfo_reqheight()) // 2)
    win.geometry(f"+{x}+{y}")
    win.deiconify()
    if not contrast:
        darken_window_frame(int(win.wm_frame(), 0))
    win.lift()
    focus.focus_force()
