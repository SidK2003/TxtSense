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
    from src.config import USER_CONFIG_FILE, load_config
    from src.first_run import first_choice
    from src.main import QuickMeaningApp
    from src.single_instance import SingleInstanceLock

    lock = SingleInstanceLock(None)
    message = ctypes.windll.user32.MessageBoxW
    if not lock.acquire():
        message(None, "Exit the running copy of TxtSense from the tray before opening this one.",
                "TxtSense", 0x40)
        return 0
    try:
        onboarding = None
        try:
            initial = load_config(prepare_environment=False)
        except (OSError, TypeError, ValueError, AttributeError):
            message(None, "Could not read TxtSense settings. Your files have been kept. "
                    "Try Repair in Windows Settings or contact support.", "TxtSense", 0x10)
            return 1
        if not USER_CONFIG_FILE.exists():
            onboarding = first_choice(initial)
            if onboarding is None:
                return 0
        app = QuickMeaningApp()
        try:
            app.start(onboarding=onboarding)
        finally:
            app.shutdown()
    finally:
        lock.release()
    return 0


if __name__ == "__main__":
    initialize()
    raise SystemExit(run())
