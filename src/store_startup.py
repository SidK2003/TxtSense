"""Per-user MSIX startup task. No Run key or external helper process."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import ctypes as c
from enum import IntEnum
import time
from uuid import UUID


TASK_ID = "TxtSenseStartup"
_STATICS = UUID("ee5b60bd-a148-41a7-b26e-e8b88a1e62f8").bytes_le
_ASYNC_INFO = UUID("00000036-0000-0000-c000-000000000046").bytes_le
_ptr = c.c_void_p
_runtime = c.OleDLL("combase")
_runtime.WindowsCreateString.argtypes = [c.c_wchar_p, c.c_uint32, c.POINTER(_ptr)]
_runtime.RoGetActivationFactory.argtypes = [_ptr, c.c_char_p, c.POINTER(_ptr)]
_uninitialize = c.WinDLL("combase").RoUninitialize
_uninitialize.restype = None
# Keep WinRT objects and waits off Tk's COM apartment. Only return plain values.
_worker = ThreadPoolExecutor(1, thread_name_prefix="StartupTask")


class State(IntEnum):
    DISABLED = 0
    USER_DISABLED = 1
    ENABLED = 2
    POLICY_DISABLED = 3
    POLICY_ENABLED = 4


def _method(obj, index, *types, result=c.HRESULT):
    # Slots from the Windows SDK IStartupTaskStatics, IStartupTask and
    # IAsyncOperation interfaces. IInspectable occupies slots 0 through 5.
    table = c.cast(obj, c.POINTER(c.POINTER(_ptr))).contents
    return c.WINFUNCTYPE(result, _ptr, *types)(table[index])


def _own(stack, obj):
    if not obj.value:
        raise OSError("Windows did not return the startup task.")
    stack.callback(_method(obj, 2, result=c.c_ulong), obj)  # IUnknown.Release
    return obj


def _string(stack, text):
    handle = _ptr()
    _runtime.WindowsCreateString(text, len(text), c.byref(handle))
    stack.callback(_runtime.WindowsDeleteString, handle)
    return handle


def _wait(stack, operation, result):
    _own(stack, operation)
    info = _ptr()
    _method(operation, 0, c.c_char_p, c.POINTER(_ptr))(operation, _ASYNC_INFO, c.byref(info))
    _own(stack, info)
    status = c.c_int()
    read_status = _method(info, 7, c.POINTER(c.c_int))
    deadline = time.monotonic() + 2
    while True:
        read_status(info, c.byref(status))
        if status.value:  # GetResults also propagates cancellation and errors.
            break
        if time.monotonic() >= deadline:
            raise TimeoutError("Windows startup task timed out.")
        time.sleep(0.005)
    _method(operation, 8, c.POINTER(type(result)))(operation, c.byref(result))


def _state(task):
    state = c.c_int()
    _method(task, 8, c.POINTER(c.c_int))(task, c.byref(state))
    return State(state.value)


def _access(toggle, desired=None):
    with ExitStack() as stack:
        _runtime.RoInitialize(1)  # RO_INIT_MULTITHREADED
        stack.callback(_uninitialize)
        factory = _ptr()
        name = _string(stack, "Windows.ApplicationModel.StartupTask")
        _runtime.RoGetActivationFactory(name, _STATICS, c.byref(factory))
        _own(stack, factory)
        op, task = _ptr(), _ptr()
        _method(factory, 7, _ptr, c.POINTER(_ptr))(factory, _string(stack, TASK_ID), c.byref(op))
        _wait(stack, op, task)
        _own(stack, task)
        current = _state(task)
        if not toggle or (desired is not None and _enabled(current) == desired):
            return current
        if current == State.DISABLED:
            request = _ptr()
            _method(task, 6, c.POINTER(_ptr))(task, c.byref(request))
            _wait(stack, request, c.c_int())
        elif current == State.ENABLED:
            _method(task, 7)(task)
        else:
            return current  # Respect the user's explicit block or Windows policy.
        changed = _state(task)
        if changed == current:
            raise OSError("Startup preference was unchanged.")
        return changed


def state(*, toggle=False):
    return _worker.submit(_access, toggle).result()


def _enabled(current):
    return current in (State.ENABLED, State.POLICY_ENABLED)


def set_enabled(desired: bool) -> bool:
    """Apply a confirmed setup choice once, without toggling an existing match."""
    current = _worker.submit(_access, True, desired).result()
    return _enabled(current) == desired


def enabled():
    try:
        return _enabled(state())
    except (OSError, ValueError):
        return False


def toggle_message():
    try:
        current = state(toggle=True)
    except (OSError, ValueError):
        return "Could not change startup. Check Windows Settings > Apps > Startup."
    if current == State.USER_DISABLED:
        return "To re-enable TxtSense, open Windows Settings > Apps > Startup."
    if current in (State.POLICY_ENABLED, State.POLICY_DISABLED):
        return "Your organization manages this startup setting."
    if current == State.ENABLED:
        return "TxtSense will start in the tray when you sign in."
    return "Start with Windows is off."
