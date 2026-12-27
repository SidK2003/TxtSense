"""User-initiated email reporting. Never read the active card or selection."""

import os
import tkinter as tk
from typing import Callable

from . import store_dialog
from .ui_style import BG_HEADER, BODY_FONT, BRASS, HINT_FONT, TITLE_FONT


REPORT_ADDRESS = "siddharthkhodke1009@gmail.com"


def show_report_dialog(root):
    def open_draft():
        os.startfile(f"mailto:{REPORT_ADDRESS}?subject=TxtSense%20AI%20response")

    show_report(root, REPORT_ADDRESS, open_draft)


def show_report(root: tk.Tk, address: str, open_draft: Callable[[], None]) -> None:
    existing = root.children.get("report")
    if existing:
        existing.deiconify()
        existing.lift()
        existing.focus_force()
        return

    win = tk.Toplevel(root, name="report")
    contrast, bg, fg, muted = store_dialog.prepare(win, "Report AI response")
    win.resizable(False, False)
    tk.Label(win, text="Report an AI response", font=TITLE_FONT, bg=bg, fg=fg).pack(anchor="w")
    tk.Label(win, text="Describe what went wrong. Leave out personal information.\n"
             "TxtSense won’t attach your selection or the AI response.",
             justify="left", font=HINT_FONT, bg=bg, fg=muted).pack(anchor="w", pady=(5, 12))
    email = tk.Entry(win, name="address", relief="flat", font=BODY_FONT, width=34,
                     readonlybackground=bg if contrast else BG_HEADER,
                     fg=fg if contrast else BRASS, exportselection=False)
    email.insert(0, address)
    email.configure(state="readonly")
    email.pack(fill="x", ipady=6)
    status = tk.Label(win, name="status", anchor="w", text="You choose what to include and when to send.",
                      bg=bg, fg=muted, font=HINT_FONT)
    status.pack(fill="x", pady=(8, 12))

    def launch():
        try:
            open_draft()
        except OSError:
            status.configure(text="Couldn’t open email. Copy the address instead.")
        else:
            status.configure(text="No draft? Copy the address and use your usual email app.")

    def copy():
        try:
            root.clipboard_clear()
            root.clipboard_append(address)
        except tk.TclError:
            status.configure(text="Copy failed. Select the address above and press Ctrl+C.")
        else:
            status.configure(text="Support email copied.")

    controls = tk.Frame(win, name="actions", bg=bg)
    controls.pack(fill="x")
    for name, label, action in (("open", "Open email app", launch), ("copy", "Copy support email", copy)):
        primary = name == "open"
        button = store_dialog.action(controls, name, label, action, contrast, primary)
        button.pack(side="left", expand=True, fill="x", padx=(0, 6) if primary else (0, 0))

    store_dialog.present(win, contrast, controls.children["open"])
