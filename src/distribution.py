"""The Store launcher selects package storage before importing src.config."""

import ctypes
import os
from pathlib import Path


store_root: Path | None = None


def engine_environment() -> dict[str, str] | None:
    """LocalState executables can start outside the parent package graph.

    Give the child a framework fallback without changing the user's PATH.
    Windows can resolve an installed system runtime first.
    """
    if store_root is None:
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    module = kernel.GetModuleHandleW
    module.argtypes = [ctypes.c_wchar_p]
    module.restype = ctypes.c_void_p
    filename = kernel.GetModuleFileNameW
    filename.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
    handle = module("vcruntime140.dll")
    path = ctypes.create_unicode_buffer(32768)
    if not handle or not filename(handle, path, len(path)):
        raise ctypes.WinError(ctypes.get_last_error())
    folder = Path(path.value).parent
    if not folder.name.lower().startswith("microsoft.vclibs.140.00.uwpdesktop_"):
        raise RuntimeError("Microsoft desktop runtime unavailable. Repair TxtSense in Windows Settings.")
    env = {k: v for k, v in os.environ.items() if not k.startswith("LLAMA_")}
    env["PATH"] = str(folder) + os.pathsep + env.get("PATH", "")
    return env


def package_root() -> Path:
    # Fail closed when run outside a registered package. Never consult the
    # direct install's registry key or infer a package from its filename.
    size = ctypes.c_uint(128)
    family = ctypes.create_unicode_buffer(size.value)
    status = ctypes.windll.kernel32.GetCurrentPackageFamilyName(ctypes.byref(size), family)
    if status:
        raise ctypes.WinError(status)
    return Path(os.environ["LOCALAPPDATA"]) / "Packages" / family.value / "LocalState"
