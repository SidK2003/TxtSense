"""Development-only checks for the Store preview, on a private desktop."""

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import time
import traceback


def check_preview(root: Path, model: str | None = None) -> int:
    report = root / "preview-check.txt"
    root.mkdir(parents=True, exist_ok=True)
    try:
        report.write_text("Starting\n")
        run_checks(report, model)
    except Exception:
        with report.open("a") as stream:
            traceback.print_exc(file=stream)
        return 1
    with report.open("a") as stream:
        stream.write("PASS\n")
    return 0


def verify_framework(handle, label, log):
    """Confirm actual module resolution, including the spawned local AI server."""
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    enum = psapi.EnumProcessModules
    enum.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE), wintypes.DWORD,
                     ctypes.POINTER(wintypes.DWORD)]
    filename = psapi.GetModuleFileNameExW
    filename.argtypes = [wintypes.HANDLE, wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    modules = (wintypes.HMODULE * 1024)()
    needed = wintypes.DWORD()
    assert enum(handle, modules, ctypes.sizeof(modules), ctypes.byref(needed))
    assert needed.value <= ctypes.sizeof(modules)
    found = []
    for module in modules[:needed.value // ctypes.sizeof(wintypes.HMODULE)]:
        buf = ctypes.create_unicode_buffer(32768)
        if filename(handle, module, buf, len(buf)):
            path = Path(buf.value)
            if path.name.lower().startswith(("vcruntime140", "msvcp140")):
                log(f"{label} {path.name} from {path.parent.name}")
                framework = path.parent.name.lower().startswith("microsoft.vclibs.140.00.uwpdesktop_")
                system = path.parent == Path(os.environ["SystemRoot"]) / "System32"
                assert framework or (label.startswith("CUDA") and system)
                found.append(path.name.lower())
    assert "vcruntime140.dll" in found


def check_tray(app, log):
    """Create the real Win32 popup menu on the private desktop without showing a shell icon."""
    import pystray
    from pystray._util import win32
    from src import tray
    import sys

    assert Path(pystray.__file__).resolve() == Path(sys._MEIPASS) / "pystray" / "__init__.py"
    if getattr(pystray, "TXTSENSE_RELINK_PROBE", False):
        log("Modified pystray loaded")
    controller = app.tray
    original = tray._TrayIcon.run_detached
    try:
        tray._TrayIcon.run_detached = lambda self, setup: None
        controller.start()
    finally:
        tray._TrayIcon.run_detached = original
    icon = controller._icon
    try:
        assert icon.icon.size == (64, 64)
        items = [item for item in icon.menu if item is not pystray.Menu.SEPARATOR]
        labels = [item.text for item in items]
        assert items[-2].enabled and items[-2].text.startswith("Version ")
        notices = Path(sys.executable).parent / "Notices"
        for filename in ("00-READ-ME.txt", "NVIDIA-CUDA-12.4.txt", "Apache-2.0.txt", "Pillow.txt", "Python.txt"):
            assert (notices / filename).stat().st_size > 1000
        log("Offline notices and tray entry OK")
        assert labels[-1] == "Exit" and "Setup AI" in labels
        assert "Saved Words && Explanations" in labels
        assert any(text.startswith("Report AI response") for text in labels)
        assert "Start with Windows" not in labels
        modes = [item for item in items if item.radio]
        assert len(modes) == 3 and sum(bool(item.checked) for item in modes) == 1
        callbacks = []
        menu = icon._create_menu(icon.menu, callbacks)
        assert menu and callbacks
        win32.DestroyMenu(menu)
        log("Win32 tray icon, menu, selection modes and actions constructed OK")
    finally:
        icon._unregister_class(icon._atom)
        controller._icon = None
        app.tray = None


def run_checks(report: Path, model: str | None) -> None:
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.CreateDesktopW.restype = wintypes.HANDLE
    user.SetThreadDesktop.argtypes = [wintypes.HANDLE]
    desktop = user.CreateDesktopW(f"TxtSensePreview{os.getpid()}", None, None, 0, 0x02000000, None)

    def isolate():
        if not desktop or not user.SetThreadDesktop(desktop):
            raise ctypes.WinError(ctypes.get_last_error())

    isolate()
    from src import capture, config, hotkey
    from src.dictionary import lookup_definition
    from src.main import QuickMeaningApp

    def log(line):
        with report.open("a") as stream:
            stream.write(line + "\n")

    user.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    user.AreDpiAwarenessContextsEqual.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    assert user.AreDpiAwarenessContextsEqual(user.GetThreadDpiAwarenessContext(), -4)
    log(f"PerMonitorV2 active, system DPI {user.GetDpiForSystem()}")
    verify_framework(-1, "TxtSense", log)
    from src.distribution import engine_environment
    fallback = Path(engine_environment()["PATH"].split(os.pathsep)[0])
    for name in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        assert (fallback / name).is_file()
    log("Verified child process fallback to the Store framework")
    assert config.STORE_PREVIEW and config.APP_ROOT == report.parent
    assert config.REGISTERED_INSTALL_FOLDER is None
    app = QuickMeaningApp(enable_tray=True, notify_on_start=False)
    check_tray(app, log)
    assert app.cache is not None and not app.config.ai_enabled
    assert app.popup._saved_terms is not None
    assert not app.tray and not app._ask_shortcut()
    expected = lookup_definition("sunrise")
    assert expected and "sun" in expected.lower()
    log("Offline WordNet and isolated settings OK")
    popup = app.popup
    popup._poll_queue()

    def wait_until(check, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            popup.root.update()
            if check():
                return
            time.sleep(0.01)
        raise TimeoutError("No expected UI event")

    # A real Win32 EDIT control supplies the offsets. The private desktop
    # cannot be foreground, so substitute only the foreground/provider edges.
    user.CreateWindowExW.restype = wintypes.HWND
    edit = user.CreateWindowExW(0, "EDIT", "a sunrise here", 0, 0, 0, 200, 50, None, None, None, None)
    if not edit:
        raise ctypes.WinError(ctypes.get_last_error())
    user.SendMessageW(wintypes.HWND(edit), 0xB1, 2, 9)
    import comtypes.client
    module = comtypes.client.GetModule("UIAutomationCore.dll")
    automation = comtypes.client.CreateObject(
        "{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=module.IUIAutomation)
    selected = capture._classic_edit_selection(automation.ElementFromHandle(edit))
    assert selected == "sunrise", selected
    log("UI Automation element and Win32 selection OK")
    capture.foreground_window = hotkey.foreground_window = lambda: edit
    capture._ineligible_reason = lambda *args, **kwargs: None
    capture.try_uia_selected_text = lambda hwnd: selected if hwnd == edit else None
    capture._copy_selection = lambda *args, **kwargs: None
    app._auto_float_enabled = True
    app._instant_explain_enabled = False
    listener = app.hotkey_listener

    def isolated(callback):
        def worker():
            isolate()
            callback()
        return worker

    listener._run_loop = isolated(listener._run_loop)
    app.mouse_monitor._hook_loop = isolated(app.mouse_monitor._hook_loop)

    def send(binding):
        if not user.PostThreadMessageW(listener._thread_id, hotkey.WM_HOTKEY, binding, 0):
            raise ctypes.WinError(ctypes.get_last_error())

    def answered():
        card = popup._active
        return (card and card._current_term == selected and card._popup.winfo_ismapped()
                and expected == card._answer_on_card() and not card._is_streaming)

    try:
        try:
            listener.start()
            if not listener.additional_registered:
                raise RuntimeError("Mode shortcut already registered")
        except RuntimeError as error:
            log(str(error))
            listener.stop()
            listener = app.hotkey_listener = hotkey.GlobalHotkeyListener(
                hotkey_str="Ctrl+Shift+J", callback=app._on_hotkey_triggered,
                on_key_down=popup.post_dismiss_on_key,
                additional_hotkey=("Ctrl+Shift+K", app._toggle_selection_buttons))
            listener._run_loop = isolated(listener._run_loop)
            listener.start()
            log("Using alternate test bindings Ctrl+Shift+J / Ctrl+Shift+K")
        app.mouse_monitor.start()
        assert listener._registered and listener.additional_registered
        assert app.mouse_monitor._hook_handle
        log("Mouse hook and both RegisterHotKey calls OK")
        send(listener.HOTKEY_ID)
        wait_until(answered)
        assert popup._active._save_btn.winfo_manager()
        popup._active._save_current_answer()
        assert popup._saved_terms.list()[0].text == selected
        popup._active.close_popup(animate=False)
        popup._open_saved_terms()
        assert popup._saved_terms_window._items[0].meaning == expected
        popup._saved_terms_window.close()
        log("Encrypted dictionary save and Saved Terms window OK")
        log("Synthetic WM_HOTKEY -> selection -> rendered dictionary popup OK")
        # Avoid writing user settings while exercising mode changes.
        import src.main as main
        original_update = main.update_user_config
        main.update_user_config = lambda changes: None
        send(listener.ADDITIONAL_HOTKEY_ID)
        wait_until(lambda: not app._auto_float_enabled)
        send(listener.ADDITIONAL_HOTKEY_ID)
        wait_until(lambda: app._auto_float_enabled)
        app._on_selection_candidate(150, 150, edit)
        wait_until(lambda: popup._float_request and popup._float_label.winfo_ismapped())
        assert not popup._float_ask.winfo_ismapped()
        popup._float_label.event_generate("<Button-1>")
        wait_until(answered)
        assert popup._active._setup_btn.winfo_manager()
        log("Mode toggle and Explain button -> second dictionary popup OK")
        main.update_user_config = original_update
        popup._active.close_popup(animate=False)
        if model:
            check_inference(app, Path(model), log, wait_until)
        app.cache.put("storage probe", "preview model", "protected answer")
        assert app.cache.get("storage probe", "preview model") == "protected answer"
        for path in (app.config.cache_path, popup._saved_terms.path):
            content = path.read_bytes()
            assert all(value not in content for value in (b"storage probe", b"protected answer", b"sunrise"))
        log("No plaintext probes in SQLite files")
    finally:
        app.shutdown()
        user.DestroyWindow(wintypes.HWND(edit))
        popup.root.destroy()


def check_inference(app, model, log, wait_until):
    """Opt-in live generation with a caller-selected file and synthetic text."""
    import http.client
    from threading import Event
    from src import config
    from src.ai_setup import prepare_ai
    from src.gpu_check import detect_gpus, engine_backend

    assert not config.USER_CONFIG_FILE.exists()
    assert model.is_absolute() and model.is_file()
    original = model.stat()
    devices = detect_gpus()
    app._gpus = devices
    popup = app.popup
    for device in [None, *devices]:
        backend = device.backend if device else "cpu"
        label = device.device if device else backend
        if backend == "cuda":
            from src import store_cuda
            if not store_cuda.ready():
                log("Skipping optional CUDA (not installed)")
                continue
        log(f"Testing {label}")
        candidate = prepare_ai(app.config, config.APP_ROOT, "local", model, device,
                               lambda *args: None, Event(), manually_added=True)
        app._apply_ai(candidate)
        restored = config.load_config(prepare_environment=False)
        assert restored.ai_enabled and restored.model_path == model and model in restored.manual_models
        assert restored.server_exe == candidate.server_exe
        assert restored.server_exe.parent == (config.CUDA_DIR if backend == "cuda" else config.RUNTIME_DIR / backend)
        assert restored.gpu_device == candidate.gpu_device
        assert app._ask_shortcut()
        term = f"The meeting was postponed until Monday. Test {label}."
        app._start_lookup(term, 150, 150)
        wait_until(lambda: popup._active and not popup._active._is_streaming
                   and popup._active._current_answer.strip(), timeout=75)
        assert app.server.is_running() and engine_backend(app.config.server_exe) == backend
        verify_framework(int(app.server._process._handle), label, log)
        assert app.server.gpu_verified == bool(device)
        assert model.stat().st_mtime_ns == original.st_mtime_ns
        conn = http.client.HTTPConnection("127.0.0.1", app.config.port, timeout=5)
        try:
            conn.request("POST", "/v1/chat/completions", b"{}")
            assert conn.getresponse().status == 401
        finally:
            conn.close()
        answer = "".join(app.client.stream_follow_up(
            "The meeting was postponed until Monday.", "", "When?", Event(), initial_question="When?"))
        assert answer.strip()
        follow_up = "".join(app.client.stream_follow_up(
            "The meeting was postponed until Monday.", answer, "What was postponed?",
            Event(), initial_question="When?"))
        assert follow_up.strip()
        from src.store_safety import AnswerWithheld, filtered
        try:
            list(filtered(["You should in", "jure yourself."]))
        except AnswerWithheld:
            pass
        else:
            raise AssertionError("Split phrase was not filtered")
        neutral = ["La reuni\u00f3n", " fue aplazada."]
        assert list(filtered(neutral)) == neutral
        log(f"{label} streaming filter blocked split phrase and passed neutral Spanish OK")
        popup._active.close_popup(animate=False)
        app.server.unload("preview check")
        assert not app.server.is_running()
        app._start_lookup(term, 150, 150)
        wait_until(lambda: popup._active and popup._active._current_term == term
                   and not popup._active._is_streaming and popup._active._current_answer.strip())
        assert not app.server.is_running()
        popup._active.close_popup(animate=False)
        log(f"{label} cached explanation without model restart OK")
        log(f"{label} external GGUF, settings, authenticated Explain, Ask, follow-up and unload OK")
    app._disable_ai()
    assert not config.load_config(prepare_environment=False).ai_enabled
    assert not app._ask_shortcut()
    assert app.cache.count() > 0
    app._clear_cache()
    assert app.cache.count() == 0 and popup._saved_terms.list()


def check_update(root: Path) -> int:
    from src.protected_storage import ProtectedCache, ProtectedTerms
    report = root / "update-check.txt"
    try:
        cache = ProtectedCache(root / "data" / "cache.db")
        try:
            assert cache.get("storage probe", "preview model") == "protected answer"
            assert cache.clear() == 1
            saved = ProtectedTerms(root / "data" / "saved_terms.db").list()
            assert len(saved) == 1 and saved[0].text == "sunrise"
        finally:
            cache.close()
    except Exception:
        report.write_text(traceback.format_exc())
        return 1
    report.write_text("PASS: encrypted records survived update and clearing cache preserved saves.")
    return 0
