"""Entry point for the offline MSIX. Windows owns installation."""

import ctypes
from pathlib import Path

from src import distribution


def initialize() -> Path:
    # Keep the frozen Python DLL search path out of child llama processes.
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    ctypes.windll.kernel32.SetErrorMode(ctypes.windll.kernel32.GetErrorMode() | 3)
    distribution.store_root = distribution.package_root()
    from src.config import APP_ROOT, is_msix
    if not is_msix or APP_ROOT != distribution.store_root:
        raise RuntimeError("Package storage was not initialized before configuration.")
    return distribution.store_root


def run() -> int:
    from src.config import USER_CONFIG_FILE, update_user_config
    from src.main import QuickMeaningApp
    from src.single_instance import SingleInstanceLock

    lock = SingleInstanceLock(None)
    message = ctypes.windll.user32.MessageBoxW
    if not lock.acquire():
        message(None, "Exit the running copy of TxtSense from the tray before opening this one.",
                "TxtSense", 0x40)
        return 0
    try:
        if not USER_CONFIG_FILE.exists():
            if message(None, "Start the offline English dictionary?\n\n"
                       "Select a word and press Ctrl+Shift+Space or click Explain. "
                       "TxtSense watches for selections and shortcuts. It may use Ctrl+C "
                       "if the selection cannot be read directly. Clipboard restoration can fail.\n\n"
                       "Click the gold tray icon for Settings. Right-click to change modes or exit. "
                       "Choose Local AI to add a model. AI answers can be inaccurate.\n\n"
                       "The tray menu uses pystray 0.19.5 (LGPL v3 or later). "
                       "Select Settings → About → Third-party licenses for notices and source instructions.",
                       "TxtSense", 0x41) != 1:
                return 0
            update_user_config({"auto_float_button": True, "instant_explain_mode": False})
        app = QuickMeaningApp()
        try:
            app.start()
        finally:
            app.shutdown()
    finally:
        lock.release()
    return 0


if __name__ == "__main__":
    initialize()
    raise SystemExit(run())
