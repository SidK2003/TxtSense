"""Tray dispatch, Settings state and live controls without a desktop app installation."""

from pathlib import Path
import queue
import subprocess
import sys
import threading
import unittest
from unittest.mock import Mock, patch


class SettingsTests(unittest.TestCase):
    def test_tray_quick_actions_and_live_status(self):
        from src import tray

        actions = Mock()
        mode = "float_button"
        status = "AI off"
        controller = tray.TrayController(
            get_mode=lambda: mode, select_mode=actions.select, ai_status=lambda: status,
            open_settings=actions.settings, open_saved_terms=actions.saved, on_exit=actions.exit,
        )
        with patch.object(tray.pystray, "Icon") as factory, patch.object(tray, "prefer_dark_menus"):
            controller.start()
            menu = factory.call_args.kwargs["menu"]
            self.assertEqual(factory.call_args.kwargs["title"], "TxtSense · Show buttons · AI off")
            settings, saved, modes, rule, quit_app = menu
            self.assertIs(rule, tray.pystray.Menu.SEPARATOR)
            self.assertEqual([item.text for item in (settings, saved, modes, quit_app)],
                             ["Open settings", "Saved terms", "Selection mode", "Exit TxtSense"])
            menu(None)  # Windows left-click invokes the default action.
            actions.settings.assert_called_once_with()
            saved(None)
            actions.saved.assert_called_once_with()
            choices = list(modes.submenu)
            self.assertEqual([item.text for item in choices], ["Show buttons", "Auto-explain", "Shortcuts only"])
            status = "Model loaded"
            images = {factory.call_args.kwargs["icon"].tobytes()}
            for index, mode in enumerate(("float_button", "instant", "paused")):
                choices[index](None)
                actions.select.assert_called_with(mode)
                controller.refresh()
                if index:
                    images.add(factory.return_value.icon.tobytes())
                self.assertEqual([item.checked for item in choices], [i == index for i in range(3)])
                self.assertTrue(choices[index].radio)
                self.assertEqual(factory.return_value.title, f"TxtSense · {choices[index].text} · Model loaded")
            self.assertEqual(len(images), 3)
            quit_app(None)
            actions.exit.assert_called_once_with()

    def test_manual_unload_waits_for_generation_and_updates_ui(self):
        from src.main import QuickMeaningApp

        app = QuickMeaningApp.__new__(QuickMeaningApp)
        app.server = Mock()
        app._model_switch_status = None
        app._shutdown_lock = threading.Lock()
        app._generation_lock = threading.Lock()
        app._is_shutting_down = False
        done = threading.Event()
        app._refresh_tray = lambda: done.set() if app._model_switch_status is None else None
        with app._generation_lock:
            app.unload_model()
            self.assertTrue(app._model_switch_status)
            app.unload_model()
            app.server.unload.assert_not_called()
        self.assertTrue(done.wait(3))
        app.server.unload.assert_called_once_with("manual")
        self.assertIsNone(app._model_switch_status)

    def test_settings_on_private_desktop(self):
        result = subprocess.run([sys.executable, "-B", __file__], capture_output=True, text=True, timeout=30)
        if result.returncode == 77:
            self.skipTest(result.stdout.strip())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)


def exercise_settings():
    import ctypes
    import os
    from ctypes import wintypes
    from test_windows_clipboard import bind, require

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    create = bind(user32, "CreateDesktopW", wintypes.HANDLE, wintypes.LPCWSTR,
                  wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
    desktop = create(f"TxtSenseSettings{os.getpid()}", None, None, 0, 0x02000000, None)
    if not desktop:
        print("Cannot create an isolated desktop", ctypes.get_last_error())
        sys.exit(77)
    require(bind(user32, "SetThreadDesktop", wintypes.BOOL, wintypes.HANDLE)(desktop))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import tkinter as tk
    from tkinter import ttk
    from src import settings_ui as ui, store_dialog
    from src.config import AppConfig
    from src import main, store_settings
    from src.gpu_check import GPU

    root = tk.Tk()
    root.withdraw()

    def widgets(parent):
        for child in parent.winfo_children():
            yield child
            yield from widgets(child)

    def button(parent, name):
        return next(item for item in widgets(parent) if item.winfo_name() == name)

    try:
        for scale, contrast in ((100, False), (125, False), (150, False), (200, False), (100, True)):
            root.tk.call("tk", "scaling", scale / 75)
            app = Mock()
            app.popup.root = root
            callbacks = queue.Queue()
            app.popup.post_callback = callbacks.put
            app.autostart_enabled.return_value = False
            app.config = AppConfig(ai_enabled=False, model_path=Path("long-model-" * 18 + ".gguf"))
            app._gpu_fallback_notice = None
            app._model_switch_status = None
            app._ai_action.return_value = "Set up AI"
            app.server.is_running.return_value = False
            app.selection_mode.return_value = "float_button"
            app.cache.size_bytes.return_value = 16384
            app.cache.count.return_value = 2
            app._gpus = []
            app._selected_gpu.return_value = None
            with (patch.object(store_dialog, "high_contrast_enabled", return_value=contrast),
                  patch.object(ui, "STORE_PREVIEW", True),
                  patch.object(main, "STORE_PREVIEW", True),
                  patch.object(store_settings.config, "load_config", return_value=AppConfig()),
                  patch.object(ui, "show_report_dialog") as report,
                  patch.object(ui, "show_about") as about,
                  patch.object(ui, "show_licenses") as licenses):
                ui.show_settings(app)
                root.update()
                win = root.children["settings"]
                ui.show_settings(app)
                assert root.children["settings"] is win
                assert win.mode.get() == "float_button"
                win.radios[1].invoke()
                app._set_selection_mode.assert_called_once_with("instant")
                app.selection_mode.return_value = "paused"
                app.config.explanation_language = "de"
                ui.refresh_settings(root)
                assert win.mode.get() == "paused" and win.language["text"] == "German…"
                win.language.invoke()
                app._choose_language.assert_called_once()
                callbacks.get(timeout=3)()
                assert not win.autostart.get()
                app.autostart_enabled.return_value = True
                win.startup.invoke()
                assert str(win.startup["state"]) == "disabled"
                callbacks.get(timeout=3)()
                app._toggle_autostart.assert_called_once()
                assert win.autostart.get() and str(win.startup["state"]) == "normal"
                app._open_user_settings.side_effect = lambda: main.QuickMeaningApp._open_user_settings(app)
                button(win, "advanced").invoke()
                advanced = root.children["advanced"]
                assert not any(w.winfo_name() == "config" for w in widgets(advanced))
                advanced.destroy()
                win.tabs[0].focus_force()
                root.update()
                size = win.geometry().split("+")[0]
                win.tabs[0].event_generate("<Right>")
                root.update()
                assert win.index == 1
                if not contrast:
                    style = ttk.Style(win)
                    name = win.tabs[1]["style"]
                    assert ".focus" not in str(style.layout(name))
                    assert style.lookup(name, "background", ("focus",)) == ui.BG_BUTTON_HOVER
                assert win.status["text"] == "Local AI is off"
                win.toggle.invoke()
                app._request_ai_setup.assert_called_once_with()
                app.config.ai_enabled = True
                app._ai_action.return_value = "Locate model"
                win.refresh()
                assert win.setup["text"] == "Locate model…" and str(win.processing["state"]) == "disabled"
                app._ai_action.return_value = None
                app.server.is_running.return_value = True
                win.refresh()
                win.unload.invoke()
                app.unload_model.assert_called_once()
                with (patch.object(win.picker, "tk_popup"),
                      patch.object(ui, "model_choices", return_value=[("Test", Path("sample.gguf"), False)])):
                    win.models.invoke()
                    win.picker.invoke(0)
                    app._switch_model.assert_called_once_with(Path("sample.gguf"))
                    win.picker.invoke("end")
                    app._request_ai_setup.assert_called_with(add_model=True)
                    win.processing.invoke()
                    assert win.picker.entrycget("end", "state") == "disabled"
                    gpu = GPU("Very long device name " * 6, "Vulkan0")
                    app._gpus = [gpu]
                    app._selected_gpu.return_value = gpu
                    win.processing.invoke()
                    win.picker.invoke(0)
                    app._switch_mode.assert_called_with(gpu)
                    win.picker.invoke(1)
                    app._switch_mode.assert_called_with(None)
                win.toggle.invoke()
                app._disable_ai.assert_called_once()
                app._model_switch_status = "Preparing " + app.config.model_path.name
                win.refresh()
                assert all(str(b["state"]) == "disabled" for b in (win.models, win.toggle, win.setup, win.unload))
                for i in (1, 2, 3, 0):
                    win.tabs[i].invoke()
                    root.update()
                    assert [page.winfo_ismapped() for page in win.pages] == [int(j == i) for j in range(4)]
                    assert size == win.geometry().split("+")[0], (scale, i, size, win.geometry())
                    for widget in widgets(win.pages[i]):
                        if widget.winfo_ismapped() and isinstance(widget, (tk.Label, tk.Button, ttk.Button)):
                            assert widget.winfo_width() >= widget.winfo_reqwidth(), (scale, widget["text"])
                win.select(2)
                assert win.cache_stats["text"] == "2 entries · 16.0 KiB"
                with patch.object(ui.messagebox, "askyesno", side_effect=[False, True]):
                    win.clear.invoke()
                    app.cache.clear.assert_not_called()
                    app.cache.count.return_value = 0
                    win.clear.invoke()
                    app.cache.clear.assert_called_once()
                    assert str(win.clear["state"]) == "disabled"
                button(win, "saved").invoke()
                app.popup.post_open_saved_terms.assert_called_once()
                app.cache = None
                app.config.cache_enabled = False
                win.refresh()
                assert win.cache_stats["text"] == "Cache off"
                win.select(3)
                for name, action in (("report", report), ("about", about), ("licenses", licenses)):
                    button(win, name).invoke()
                    action.assert_called_once_with(root)
                assert not any(w.winfo_name() == "updates" for w in widgets(win))
                app._check_updates.assert_not_called()
                win.event_generate("<Escape>")
                root.update()
                assert "settings" not in root.children
                ui.refresh_settings(root)
                callbacks.get(timeout=3)()  # Finished after the window closed.
                app.shutdown.assert_not_called()
    finally:
        root.destroy()


if __name__ == "__main__":
    exercise_settings()
