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

    def test_normal_launch_is_quiet_but_storage_failure_is_reported(self):
        from src.main import QuickMeaningApp
        from src.config import AppConfig

        app = Mock(config=AppConfig(ai_enabled=False), _gpu_fallback_notice=None)
        app.cache = None
        with patch("builtins.print"), patch("src.main.is_autostart_enabled", return_value=False):
            app._storage_warning = False
            QuickMeaningApp.start(app)
            app.tray.notify.assert_not_called()
            app._storage_warning = True
            QuickMeaningApp.start(app)
            app.tray.notify.assert_called_once()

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

    def test_fresh_and_upgraded_cache_defaults(self):
        from tempfile import TemporaryDirectory
        from src import config

        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            with patch.object(config, "USER_CONFIG_FILE", path):
                self.assertFalse(config.load_config(prepare_environment=False).cache_enabled)
                config.update_user_config({"ai_enabled": False}, config_file=path)
                self.assertFalse(config.load_config(prepare_environment=False).cache_enabled)
                path.write_text('{"ai_enabled": false}')
                self.assertTrue(config.load_config(prepare_environment=False).cache_enabled)
                for choice in (False, True):
                    config.update_user_config({"cache_enabled": choice}, config_file=path)
                    self.assertEqual(config.load_config(prepare_environment=False).cache_enabled, choice)

    def test_clear_protected_cache_while_off(self):
        from contextlib import closing
        from tempfile import TemporaryDirectory
        from src.main import QuickMeaningApp
        from src.config import AppConfig
        from src.protected_storage import ProtectedCache, ProtectedTerms

        with TemporaryDirectory() as directory:
            path = Path(directory) / "cache.db"
            app = QuickMeaningApp.__new__(QuickMeaningApp)
            app.config = AppConfig(cache_path=path, cache_enabled=False)
            app._cache_lock, app._stream_lock = threading.Lock(), threading.Lock()
            app._request_counter = 7
            app._cache_factory, app.cache = ProtectedCache, None
            self.assertEqual(app.cache_storage(), (0, 0))
            self.assertFalse(path.exists())
            saves = ProtectedTerms(path.with_name("saved_terms.db"))
            saves.save("term", "keep")
            with closing(ProtectedCache(path)) as cache:
                cache.put("sample", "model", "value")
            self.assertEqual(app.cache_storage()[0], 1)
            self.assertEqual(app.cache_storage(clear=True)[0], 0)
            self.assertIsNone(app.cache)
            self.assertFalse(app.config.cache_enabled)
            with closing(ProtectedCache(path)) as cache:
                self.assertEqual(cache.count(), 0)
            self.assertEqual(saves.list()[0].meaning, "keep")

    def test_locked_cache_is_retryable_without_recreating_it(self):
        from contextlib import closing
        import sqlite3
        from tempfile import TemporaryDirectory
        from src.cache_db import DefinitionCache
        from src.protected_storage import ProtectedCache

        with TemporaryDirectory() as directory:
            path = Path(directory) / "old cache #1.db"
            with closing(ProtectedCache(path)) as cache:
                cache.put("term", "model", "answer")
            with closing(sqlite3.connect(path)) as db:
                db.execute("BEGIN IMMEDIATE")
                with self.assertRaises(sqlite3.OperationalError):
                    DefinitionCache.stored_entries(path, clear=True)
                db.rollback()
            self.assertEqual(DefinitionCache.stored_entries(path, clear=False)[0], 1)
            self.assertEqual(DefinitionCache.stored_entries(path, clear=True)[0], 0)

    def test_shortcut_warning_respects_notifications_and_stale_results(self):
        from src.main import QuickMeaningApp

        failed = ("Explain (Ctrl+Shift+Space)",)
        app = Mock(_is_shutting_down=False)
        app.hotkey_listener.conflicts = failed
        app.config.tray_notifications = False
        QuickMeaningApp._shortcut_status_changed(app, failed)
        app._refresh_tray.assert_called_once()
        app.tray.notify.assert_not_called()
        app.config.tray_notifications = True
        QuickMeaningApp._shortcut_status_changed(app, failed)
        self.assertIn("Ctrl+Shift+Space", app.tray.notify.call_args.args[0])
        app.hotkey_listener.conflicts = ()
        QuickMeaningApp._shortcut_status_changed(app, failed)
        app.tray.notify.assert_called_once()

    def test_ai_setup_changes_cache_only_after_success(self):
        from src import main
        from dataclasses import replace

        app = Mock(config=main.AppConfig(ai_enabled=False), _is_shutting_down=False)
        app._model_lock, app._shutdown_lock = threading.Lock(), threading.Lock()
        candidate = replace(app.config, cache_enabled=True)
        with patch.object(main, "load_config", return_value=app.config), patch.object(main, "update_user_config") as save:
            save.side_effect = OSError
            with self.assertRaises(OSError):
                main.QuickMeaningApp._apply_ai(app, candidate, setup_cache=False)
            self.assertFalse(app.config.cache_enabled)
            save.side_effect = None
            main.QuickMeaningApp._apply_ai(app, candidate, setup_cache=False)
            self.assertTrue(save.call_args.args[0]["cache_enabled"])
            self.assertTrue(app.config.cache_enabled)
            main.QuickMeaningApp._apply_ai(app, replace(candidate, cache_enabled=False))
            self.assertNotIn("cache_enabled", save.call_args.args[0])
            self.assertTrue(app.config.cache_enabled)

    def test_settings_on_private_desktop(self):
        from src.config import is_msix
        result = subprocess.run([sys.executable, "-B", __file__, "msix" if is_msix else "exe"], capture_output=True, text=True, timeout=30)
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
            app.setup_job = None
            app.setup_active = False
            app._ai_action.return_value = "Set up AI"
            app.server.is_running.return_value = False
            app.selection_mode.return_value = "float_button"
            app.hotkey_listener.conflicts = ()
            app.config.cache_enabled = True
            app.cache_storage.return_value = (2, 16384)
            app._gpus = []
            app._selected_gpu.return_value = None
            with (patch.object(store_dialog, "high_contrast_enabled", return_value=contrast),
                  patch.object(ui, "is_msix", "msix" in sys.argv),
                  patch.object(ui, "is_autostart_enabled", return_value=False),
                  patch.object(ui.store_settings.config, "load_config", return_value=AppConfig()),
                  patch.object(ui, "show_report_dialog") as report,
                  patch.object(ui, "show_about") as about,
                  patch.object(ui, "show_licenses") as licenses):
                ui.show_settings(app)
                root.update()
                win = root.children["settings"]
                ui.show_settings(app)
                assert root.children["settings"] is win
                assert win.mode.get() == "float_button"
                app.hotkey_listener.conflicts = ("Explain (Ctrl+Shift+Space)",)
                win.refresh()
                root.update()
                assert win.shortcut_warning.winfo_ismapped() and "Ctrl+Shift+Space" in win.shortcut_warning["text"]
                app.hotkey_listener.conflicts = ()
                win.refresh()
                root.update()
                assert not win.shortcut_warning.winfo_ismapped()

                def wait_cache():
                    while win._cache_busy:
                        callbacks.get(timeout=3)()
                    root.update_idletasks()

                win.radios[1].invoke()
                app._set_selection_mode.assert_called_once_with("instant")
                app.selection_mode.return_value = "paused"
                app.config.explanation_language = "de"
                ui.refresh_settings(root)
                assert win.mode.get() == "paused" and win.language["text"] == "German…"
                win.language.invoke()
                app._choose_language.assert_called_once()
                if ui.is_msix:
                    callbacks.get(timeout=3)()
                    assert not win.autostart.get()
                    app.autostart_enabled.return_value = True
                win.startup.invoke()
                if ui.is_msix:
                    assert str(win.startup["state"]) == "disabled"
                    callbacks.get(timeout=3)()
                    assert win.autostart.get() and str(win.startup["state"]) == "normal"
                app._toggle_autostart.assert_called_once()
                button(win, "advanced").invoke()
                advanced = root.children["advanced"]
                if ui.is_msix:
                    assert not any(w.winfo_name() == "config" for w in widgets(advanced))
                else:
                    button(advanced, "config").invoke()
                    app._open_config_file.assert_called_once()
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
                    if i == 2:
                        wait_cache()
                    assert [page.winfo_ismapped() for page in win.pages] == [int(j == i) for j in range(4)]
                    assert size == win.geometry().split("+")[0], (scale, i, size, win.geometry())
                    for widget in widgets(win.pages[i]):
                        if widget.winfo_ismapped() and isinstance(widget, (tk.Label, tk.Button, ttk.Button)):
                            assert widget.winfo_width() >= widget.winfo_reqwidth(), (scale, widget["text"])
                win.select(2)
                wait_cache()
                assert win.cache_stats["text"] == "2 entries · 16.0 KiB"
                app.config.cache_enabled = False
                win.refresh()
                wait_cache()
                assert win.cache_stats["text"] == "Cache off · 2 entries · 16.0 KiB"
                app.cache_storage.reset_mock()
                with patch.object(ui.messagebox, "askyesno", side_effect=[False, True]):
                    win.clear.invoke()
                    app.cache_storage.assert_not_called()
                    app.cache_storage.return_value = (0, 0)
                    win.clear.invoke()
                    assert str(win.clear["state"]) == "disabled"
                    wait_cache()
                    app.cache_storage.assert_called_once_with(clear=True)
                    assert win.cache_stats["text"] == "Cache off"
                button(win, "saved").invoke()
                app.popup.post_open_saved_terms.assert_called_once()
                win.select(3)
                for name, action in (("report", report), ("about", about), ("licenses", licenses)):
                    button(win, name).invoke()
                    action.assert_called_once_with(root)
                with patch.object(ui.webbrowser, "open") as policy:
                    button(win, "privacy").invoke()
                    policy.assert_called_once_with("https://sidk2003.github.io/TxtSense/privacy.html")
                if ui.is_msix:
                    assert not any(w.winfo_name() == "updates" for w in widgets(win))
                    app._check_updates.assert_not_called()
                else:
                    button(win, "updates").invoke()
                    app._check_updates.assert_called_once()
                win.select(2)  # Queue a storage result, then close before it arrives.
                win.event_generate("<Escape>")
                root.update()
                assert "settings" not in root.children
                ui.refresh_settings(root)
                callbacks.get(timeout=3)()
                app.shutdown.assert_not_called()
    finally:
        root.destroy()


if __name__ == "__main__":
    exercise_settings()
