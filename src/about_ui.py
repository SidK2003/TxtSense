"""Local About and license windows, shared by both Windows editions."""

from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk

from PIL import ImageTk

from . import __version__, store_dialog
from .app_icon import load_app_icon
from .branding import APP_NAME
from .config import PROJECT_ROOT, IS_FROZEN
from .ui_style import (
    BG_HEADER, BODY_FONT, BRASS, HINT_FONT, SEMIBOLD, TITLE_FONT, add_vertical_scrollbar,
)


def _window(root, name):
    existing = root.children.get(name)
    if existing:
        existing.deiconify()
        existing.lift()
        existing.focus_force()
        return None
    return tk.Toplevel(root, name=name)


def show_about(root):
    win = _window(root, "about")
    if win is None:
        return
    contrast, bg, fg, muted = store_dialog.prepare(win, "About")
    win.resizable(False, False)
    header = tk.Frame(win, bg=bg)
    header.pack(fill="x")
    size = win.winfo_pixels("38p")
    icon = ImageTk.PhotoImage(load_app_icon().resize((size, size)), master=win)
    mark = tk.Label(header, image=icon, bg=bg)
    mark.image = icon
    mark.pack(side="left", padx=(0, 12))
    tk.Label(header, text=APP_NAME, font=(SEMIBOLD, 18), bg=bg, fg=fg).pack(anchor="w")
    tk.Label(header, name="version", text=f"Version {__version__}", font=HINT_FONT,
             bg=bg, fg=fg if contrast else BRASS).pack(anchor="w")
    tk.Label(win, text="Look up English words offline or use a local AI model "
             "to explain selected text and answer questions.", justify="left",
             wraplength=win.winfo_pixels("3.7i"), bg=bg, fg=fg, font=BODY_FONT).pack(anchor="w", pady=(16, 8))
    tk.Label(win, text="© 2026 Siddharth Khodke", bg=bg, fg=muted, font=HINT_FONT).pack(anchor="w")
    tk.Label(win, text="Tray menu by pystray 0.19.5 (LGPL v3 or later). See Third-party licenses for source instructions.",
             justify="left", wraplength=win.winfo_pixels("3.7i"), bg=bg, fg=muted, font=HINT_FONT).pack(anchor="w", pady=(8, 0))
    actions = tk.Frame(win, bg=bg)
    actions.pack(fill="x", pady=(18, 0))
    store_dialog.action(actions, "licenses", "Third-party licenses",
                        lambda: show_licenses(root), contrast).pack(side="left", padx=(0, 12))
    close = store_dialog.action(actions, "close", "Close", win.destroy, contrast, primary=True)
    close.pack(side="right")
    store_dialog.present(win, contrast, close)


def _notices():
    if IS_FROZEN:
        # One-file EXE extracts data under PROJECT_ROOT. MSIX stages Notices beside the launcher.
        folder = PROJECT_ROOT / "Notices"
        if not folder.is_dir():
            folder = Path(sys.executable).parent / "Notices"
        folders = [folder]
    else:
        folders = [PROJECT_ROOT / "assets" / "licenses", PROJECT_ROOT / "assets" / "wordnet",
                   PROJECT_ROOT / "packaging" / "msix" / "licenses"]
    entries = {}
    for folder in folders:
        for path in folder.glob("*"):
            if path.is_file() and (path.suffix.lower() in (".txt", ".md") or path.name.startswith("COPYING")):
                entries["Overview" if path.name == "00-READ-ME.txt" else path.name] = path
    return dict(sorted(entries.items(), key=lambda pair: (pair[0] != "Overview", pair[0].casefold())))


def show_licenses(root):
    win = _window(root, "licenses")
    if win is None:
        return
    contrast, bg, fg, muted = store_dialog.prepare(win, "Third-party licenses")
    tk.Label(win, text="Third-party licenses", bg=bg, fg=fg, font=TITLE_FONT).pack(anchor="w")
    entries = _notices()
    picker = ttk.Combobox(win, name="documents", values=list(entries), state="readonly", width=32)
    picker.pack(fill="x", pady=(10, 12))
    body = tk.Frame(win, bg=bg)
    body.pack(fill="both", expand=True)
    page = tk.Text(body, name="notice", wrap="word", width=68, height=18, padx=10, pady=8,
                   bg=bg if contrast else BG_HEADER, fg=fg, font=HINT_FONT, relief="flat")
    page.pack(fill="both", expand=True)
    add_vertical_scrollbar(body, page)

    def display(event=None):
        try:
            text = entries[picker.get()].read_text(encoding="utf-8-sig", errors="replace")
        except (KeyError, OSError):
            text = "This notice could not be read. Try reinstalling TxtSense."
        page.configure(state="normal")
        page.delete("1.0", "end")
        page.insert("1.0", text)
        page.yview_moveto(0)
        page.configure(state="disabled")

    if entries:
        picker.current(0)
    picker.bind("<<ComboboxSelected>>", display)
    display()
    store_dialog.action(win, "close", "Close", win.destroy, contrast, primary=True).pack(anchor="e", pady=(12, 0))
    store_dialog.present(win, contrast, picker)
