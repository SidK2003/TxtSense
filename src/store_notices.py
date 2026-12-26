"""Read-only access to the local MSIX notices."""
import ctypes
import os
from pathlib import Path
import sys


def open_notices(*, cuda=False):
    folder = Path(sys.executable).parent / "Notices"
    try:
        os.startfile(str(folder / "NVIDIA-CUDA-12.4.txt" if cuda else folder))
    except OSError:
        ctypes.windll.user32.MessageBoxW(
            None, f"Open the notices in this folder:\n{folder}", "TxtSense licenses", 0x40)
