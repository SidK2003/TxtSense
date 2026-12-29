"""Shared first use, background work, and private-desktop setup surfaces."""
import errno
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Lock
import unittest
from unittest.mock import Mock, patch
from urllib.error import URLError

if __name__ != "__main__":
    from src import config, main, setup_job, dictionary
    from src.setup_job import Choice, RECOMMENDED_MODEL
    from src.gpu_check import GPU


def fixture_dictionary(folder):
    # CI runs before downloading WordNet. Exercise the same SQLite reader there.
    import sqlite3
    from src import dictionary
    if dictionary.DICTIONARY_PATH.is_file() and dictionary.lookup_definition("sunrise"):
        return dictionary.DICTIONARY_PATH
    path = folder / "test.sqlite3"
    db = sqlite3.connect(path)
    with db:
        db.executescript("""
            CREATE TABLE forms(term, synset, is_variant, sense_order);
            CREATE TABLE senses(synset, part_of_speech, definition);
            INSERT INTO forms VALUES ('curiosity', 1, 0, 0), ('sunrise', 2, 0, 0);
            INSERT INTO senses VALUES (1, 'n', 'a desire to know'), (2, 'n', 'the rising of the sun');
        """)
    db.close()
    return path


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "data/config.json"
        self.mock(dictionary, "DICTIONARY_PATH", fixture_dictionary(self.root))
        self.app = app = main.QuickMeaningApp.__new__(main.QuickMeaningApp)
        app.config = config.AppConfig(ai_enabled=False, gpu_layers=0)
        app.client = Mock()
        app.server = Mock()
        app.popup = Mock()
        app.tray = None
        app.hotkey_listener = Mock()
        app._model_lock = Lock()
        app._generation_lock = Lock()
        app._shutdown_lock = Lock()
        app._cache_lock = Lock()
        app._is_shutting_down = False
        app._model_switch_status = None
        app.cache = None
        self.choice = Choice(RECOMMENDED_MODEL)
        self.dedicated = GPU("Discrete", "Vulkan0")
        self.integrated = GPU("Shared", "Vulkan1", True)
        self.cuda = GPU("Discrete", "CUDA0")
        self.detect = self.mock(setup_job, "detect_gpus", return_value=[self.cuda, self.integrated, self.dedicated])
        self.mock(setup_job, "APP_ROOT", self.root)
        self.mock(main, "APP_ROOT", self.root)
        self.mock(config, "USER_CONFIG_FILE", self.path)
        self.save = self.mock(main, "update_user_config",
                              side_effect=lambda changes: config.update_user_config(changes, config_file=self.path))
        from src import ai_setup
        self.download = self.mock(ai_setup, "download_model", side_effect=self.transfer)
        self.engine = self.mock(ai_setup, "select_engine", side_effect=self.engine_path)
        self.probe = self.mock(main, "probe_model")

    def mock(self, module, name, *args, **kwargs):
        p = patch.object(module, name, *args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def transfer(self, preset, *, progress, models_dir, **kwargs):
        models_dir.mkdir(exist_ok=True)
        path = models_dir / setup_job.MODEL_PRESETS[preset]["filename"]
        progress(path.name, 25, 100)
        path.write_bytes(b"GGUF-test")

    def engine_path(self, candidate, root, gpu, report):
        candidate.server_exe = root / "server.exe"
        candidate.server_exe.touch()
        return candidate

    def join(self, expected):
        job = self.app.setup_job
        job.thread.join(5)
        self.assertFalse(job.thread.is_alive())
        self.assertEqual(job.progress.phase, expected, job.progress.message)
        self.assertFalse(self.app.setup_active)
        self.assertIsNone(self.app._model_switch_status)

    def dictionary(self, word="sunrise"):
        self.app._run_stream_worker(42, word, Event())
        args = self.app.popup.post_lookup_result.call_args.args
        self.assertEqual(args, (42, main.lookup_definition(word), "Dictionary"))
        self.assertTrue(args[1])
        self.app.popup.post_lookup_result.reset_mock()

    def test_read_during_download_and_probe_no_duplicate_or_replay(self):
        transfer, probing, release, finish = Event(), Event(), Event(), Event()

        def held(*args, **kwargs):
            self.transfer(*args, **kwargs)
            transfer.set()
            release.wait(5)

        def check(*args):
            probing.set()
            finish.wait(5)

        self.download.side_effect = held
        self.probe.side_effect = check
        app = self.app
        app._start_setup(self.choice)
        try:
            self.assertTrue(transfer.wait(3))
            job = app.setup_job
            self.assertEqual(job.progress.fraction, 25)
            self.assertEqual(app._ai_action(), "View progress")
            self.assertIsNone(app._ask_shortcut())
            app._start_setup(self.choice)
            app._request_ai_setup()
            self.assertIs(job, app.setup_job)
            self.dictionary()
            app._run_stream_worker(43, "missing dictionary sample 89347", Event())
            app.popup.post_ai_miss.assert_called_once_with(43)
            release.set()
            self.assertTrue(probing.wait(3))
            self.dictionary("curiosity")
            self.save.assert_not_called()
            self.assertFalse(app.config.ai_enabled)
            config.update_user_config({"cache_enabled": True, "explanation_language": "es"}, config_file=self.path)
        finally:
            finish.set()
            release.set()
        self.join("ready")
        self.assertIsNone(app._ai_action())
        self.assertTrue(app._ask_shortcut())
        app.hotkey_listener.set_ask_hotkey.assert_called_once()
        app.popup.post_close_streams.assert_not_called()
        app.server.ensure_running.assert_not_called()
        self.download.assert_called_once()
        self.assertEqual(self.engine.call_args.args[2], self.dedicated)
        restored = config.load_config(prepare_environment=False)
        self.assertTrue(restored.cache_enabled)
        self.assertEqual(restored.explanation_language, "es")

    def test_auto_cpu_and_explicit_cuda_consent(self):
        self.detect.return_value = [self.cuda, self.integrated]
        self.app._start_setup(self.choice)
        self.join("ready")
        self.assertIsNone(self.engine.call_args.args[2])
        from src import store_cuda
        with patch.object(store_cuda, "install") as download:
            self.app._start_setup(Choice(RECOMMENDED_MODEL, automatic=False, gpu=self.cuda, cuda=True))
            self.join("ready")
            download.assert_called_once()
            self.assertEqual(self.engine.call_args.args[2], self.cuda)

    def test_cancel_during_validation_and_retry(self):
        self.probe.side_effect = lambda *args: self.app.cancel_setup()
        self.app._start_setup(self.choice)
        self.join("cancelled")
        self.save.assert_not_called()
        self.dictionary()
        self.probe.side_effect = None
        self.app._start_setup(self.choice)
        self.join("ready")

    def test_low_disk_skips_download(self):
        with patch.object(setup_job.shutil, "disk_usage", return_value=Mock(free=50)):
            self.app._start_setup(self.choice)
            self.join("failed")
        self.download.assert_not_called()
        self.assertIn("space", self.app.setup_job.progress.message)
        self.dictionary()

    def test_failures_preserve_working_model_and_private_paths(self):
        old = self.app.config.model_path
        self.app.config.ai_enabled = True
        for mock, error in [(self.download, URLError("private")), (self.download, ValueError("private")),
                            (self.download, OSError(errno.ENOSPC, "private")),
                            (self.engine, FileNotFoundError("private")), (self.probe, RuntimeError("private"))]:
            with self.subTest(error=error):
                previous = mock.side_effect
                mock.side_effect = error
                self.app._start_setup(self.choice)
                self.join("failed")
                mock.side_effect = previous
                self.assertNotIn("private", self.app.setup_job.progress.message)
                self.assertEqual(self.app.config.model_path, old)
                self.assertTrue(self.app.config.ai_enabled)
                self.save.assert_not_called()
                self.dictionary()

    def test_existing_generation_is_not_interrupted(self):
        started = Event()
        self.engine.side_effect = lambda *args: (started.set(), self.engine_path(*args))[1]
        with self.app._generation_lock:
            self.app._start_setup(self.choice)
            self.assertTrue(started.wait(3))
            self.app.server.unload.assert_not_called()
            self.app.cancel_setup()
        self.join("cancelled")
        self.probe.assert_not_called()

    def test_unreadable_gguf(self):
        self.app._start_setup(Choice("local", self.root / "gone.gguf"))
        self.join("failed")
        self.probe.assert_not_called()
        self.download.assert_not_called()

    def test_malformed_settings_never_replaced(self):
        self.path.parent.mkdir()
        for invalid in ("{", "[]"):
            self.path.write_text(invalid)
            with self.assertRaises(ValueError):
                config.load_config(prepare_environment=False)
            self.assertEqual(self.path.read_text(), invalid)

    def test_shutdown_cancels_transfer_and_waits(self):
        entered = Event()

        def transfer(*args, **kwargs):
            entered.set()
            self.app.setup_job.cancelled.wait(4)
            kwargs["progress"]("Checking")

        self.download.side_effect = transfer
        app = self.app
        app.mouse_monitor = Mock()
        app._switch_cancel = Event()
        app._dismiss_capture = Mock()
        app._cancel_active_stream = Mock()
        app._start_setup(self.choice)
        self.assertTrue(entered.wait(3))
        with patch.object(main, "wait_for_copy_cleanup", return_value=True):
            app.shutdown()
        self.join("cancelled")
        self.save.assert_not_called()
        app.popup.stop.assert_called_once()

    def test_pending_and_old_profiles(self):
        for settings, pending in [({"installed_version": "1.8.9"}, False),
                                  ({"onboarding_pending": True}, True), ({"onboarding_pending": False}, False)]:
            config.update_user_config(settings, config_file=self.path)
            self.assertEqual(config.load_config(prepare_environment=False).onboarding_pending, pending)


class SurfaceTests(unittest.TestCase):
    def test_shared_onboarding_private_desktop(self):
        result = subprocess.run([sys.executable, "-B", __file__, "msix" if config.is_msix else "exe"],
                                capture_output=True, text=True, timeout=45)
        if result.returncode == 77:
            self.skipTest("Windows could not create a private desktop")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    import ctypes
    from ctypes import wintypes
    import os
    from test_windows_clipboard import bind, require
    user = ctypes.WinDLL("user32", use_last_error=True)
    create = bind(user, "CreateDesktopW", wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPCWSTR,
                  ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
    desktop = create(f"TxtSenseSetup{os.getpid()}", None, None, 0, 0x02000000, None)
    if not desktop:
        sys.exit(77)
    require(bind(user, "SetThreadDesktop", wintypes.BOOL, wintypes.HANDLE)(desktop))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import tkinter as tk
    from tkinter import ttk
    from src import distribution

    def children(parent):
        for widget in parent.winfo_children():
            yield widget
            yield from children(widget)

    def button(root, text):
        return next(w for w in children(root) if isinstance(w, ttk.Button) and w["text"] == text)

    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if "msix" in sys.argv:
            distribution.store_root = folder
        from src import first_run, setup_ui, setup_job, config, store_startup
        settings = folder / "data/config.json"
        scale = 100
        present = setup_ui.Surface.present
        original_tk = tk.Tk

        def interact(view, primary):
            present(view, primary)
            win = view.window
            win.update()
            assert primary.winfo_ismapped()
            assert primary.winfo_width() >= primary.winfo_reqwidth()
            assert win.winfo_height() < win.winfo_screenheight(), (scale, win.geometry())
            checks = [w for w in children(win) if isinstance(w, ttk.Checkbutton) and
                      w["text"] == "Start TxtSense when I sign in" and w.winfo_ismapped()]
            assert len(checks) == int(mode.startswith("install") or config.is_msix)
            if checks:
                assert checks[0].instate(["selected"])
                if mode in ("install-off", "skip"):
                    checks[0].invoke()
                    assert checks[0].instate(["!selected"])
            if mode.startswith("install"):
                assert primary["text"] == "Install & continue"
                win.after(20, primary.invoke)
            else:
                assert primary["text"] == "Download & continue"
                assert button(win, "Continue without AI").winfo_ismapped()
                assert not any(w.winfo_ismapped() for w in children(win) if isinstance(w, ttk.Combobox))
                customize = button(win, "Customize AI setup…")
                assert customize.winfo_ismapped() and customize["style"] != "Link.TButton"
                for w in children(win):
                    if isinstance(w, (ttk.Button, ttk.Label)):
                        assert all(text not in str(w["text"]) for text in
                                   ("Privacy", "Third-party licenses", "pystray", "watches for selections"))
                if mode == "custom":
                    button(win, "Customize AI setup…").invoke()
                    win.update()
                    assert primary.winfo_ismapped()
                    assert win.winfo_height() < win.winfo_screenheight(), (scale, win.geometry())
                    assert primary.winfo_rooty() + primary.winfo_height() <= win.winfo_screenheight(), win.geometry()
                    assert any(w.winfo_ismapped() for w in children(win) if isinstance(w, ttk.Combobox))
                callback = {"skip": button(win, "Continue without AI").invoke,
                            "close": win.destroy}.get(mode, primary.invoke)
                win.after(20, callback)

        class ScaledTk(original_tk):
            def __init__(self):
                super().__init__()
                self.tk.call("tk", "scaling", scale / 75)

        with (patch.object(tk, "Tk", ScaledTk), patch.object(setup_ui.Surface, "present", interact),
              patch.object(first_run, "MODELS_DIR", folder / "models"),
              patch.object(first_run, "update_user_config",
                           side_effect=lambda changes: config.update_user_config(changes, config_file=settings)),
              patch.object(store_startup, "set_enabled", return_value=True) as store_choice,
              patch.object(first_run, "detect_gpus", return_value=[]) as detect):
            if not config.is_msix:
                with (patch.object(first_run, "APP_ROOT", folder), patch.object(first_run, "remember_install_folder"),
                      patch.object(first_run, "set_autostart") as startup):
                    for mode in ("install", "install-off"):
                        assert first_run.install(config.AppConfig()) == folder
                        startup.assert_called_once_with(mode == "install", executable=folder / "TxtSense.exe")
                        startup.reset_mock()
                        assert '"onboarding_pending": true' in settings.read_text()
                        settings.unlink()
            for mode in ("close", "skip", "download", "custom"):
                for scale in (100, 125, 150, 200):
                    result = first_run.run_first_setup(config.AppConfig(ai_enabled=False))
                    if config.is_msix and mode != "close":
                        store_choice.assert_called_once_with(mode != "skip")
                        store_choice.reset_mock()
                    else:
                        store_choice.assert_not_called()
                    if mode == "close":
                        assert result is None and not settings.exists()
                    else:
                        assert result.preset == ("skip" if mode == "skip" else "qwen3.5-4b")
                        assert result.automatic == (mode != "custom")
                        assert '"ai_enabled": false' in settings.read_text()
                        settings.unlink()
                if mode != "custom":
                    detect.assert_not_called()

        root = original_tk()
        root.tk.call("tk", "scaling", 100 / 75)
        root.withdraw()
        app = Mock(setup_view=None, setup_active=True, config=config.AppConfig(ai_enabled=False))
        app.hotkey_listener.conflicts = ()
        app.popup.root = root
        app.setup_job.cancelled = Event()
        app.setup_job.progress = setup_job.Progress("working", "Downloading Qwen3.5 4B", 685000000, 2740000000)
        setup_ui.show_progress(app, welcome=True)
        root.update()
        assert not any(isinstance(w, tk.Text) for w in children(app.setup_view))
        assert not any(isinstance(w, ttk.Button) and w["text"].startswith("Explain") for w in children(app.setup_view))
        assert button(app.setup_view, "Cancel setup").winfo_ismapped()
        assert any(isinstance(w, ttk.Progressbar) and w["value"] == 25 for w in children(app.setup_view))
        button(app.setup_view, "Start using TxtSense").invoke()
        app.cancel_setup.assert_not_called()
        setup_ui.show_progress(app)
        root.update()
        button(app.setup_view, "Cancel setup").invoke()
        app.cancel_setup.assert_called_once()
        app.setup_view.destroy()
        app.setup_job = None
        app.setup_active = False
        setup_ui.show_progress(app, welcome=True)
        root.update()
        assert not any(isinstance(w, (tk.Text, ttk.Progressbar)) and w.winfo_ismapped()
                       for w in children(app.setup_view))
        assert [w["text"] for w in children(app.setup_view)
                if isinstance(w, ttk.Button) and w.winfo_ismapped()] == ["Start using TxtSense"]
        root.destroy()
