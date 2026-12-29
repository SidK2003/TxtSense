import unittest
from pathlib import Path

from scripts.audit_store_native import check_framework, python_origin


class StoreBuildTests(unittest.TestCase):
    def setUp(self):
        self.base = Path("base").resolve()
        self.venv = Path("venv").resolve()

    def test_launchers_share_one_lock_across_separate_profiles(self):
        from tempfile import TemporaryDirectory
        from uuid import uuid4
        from src.single_instance import SingleInstanceLock

        with TemporaryDirectory() as tmp:
            pid = Path(tmp) / "standalone" / "app.pid"
            standalone, store = SingleInstanceLock(pid), SingleInstanceLock(None)
            self.assertEqual(standalone.mutex_name, store.mutex_name)
            # Keep the test independent of the user's running tray app.
            name = standalone.mutex_name + "_" + uuid4().hex
            standalone.mutex_name = store.mutex_name = name
            for owner, second in ((standalone, store), (store, standalone)):
                try:
                    self.assertTrue(owner.acquire())
                    self.assertFalse(second.acquire())
                    self.assertEqual(pid.exists(), owner is standalone)
                finally:
                    owner.release()
                self.assertFalse(pid.exists())

    def test_msix_cannot_enter_standalone_installation(self):
        from unittest.mock import patch
        from src import main, first_run
        with patch.object(main, "is_msix", True), patch.object(first_run, "is_msix", True):
            with self.assertRaisesRegex(RuntimeError, "MSIX launcher"):
                main.main()
            with self.assertRaisesRegex(RuntimeError, "MSIX installation"):
                first_run.run_first_setup(main.AppConfig(), choose_folder=True)

    def test_store_launcher_scaling(self):
        from scripts.audit_store_native import check_dpi
        xml = (Path(__file__).resolve().parents[1] / "packaging/msix/TxtSense.exe.manifest").read_bytes()
        check_dpi(xml)
        with self.assertRaises(ValueError):
            check_dpi(xml.replace(b"PerMonitorV2", b"System"))

    def test_store_gpu_probe_uses_system_path(self):
        from unittest.mock import patch
        from src import gpu_check
        with patch.object(
            gpu_check, "vulkan_devices", return_value=[gpu_check.GPU("NVIDIA GPU", "Vulkan0")]
        ), patch.object(gpu_check.subprocess, "run", side_effect=FileNotFoundError) as run:
            devices = gpu_check.detect_gpus()
            self.assertEqual(Path(run.call_args.args[0][0]), Path(gpu_check.os.environ["SystemRoot"]) / "System32/nvidia-smi.exe")
            self.assertEqual([g.device for g in devices], ["CUDA0", "Vulkan0"])

    def test_store_requires_microsoft_desktop_framework(self):
        manifest = (Path(__file__).resolve().parents[1] / "packaging/msix/AppxManifest.xml").read_bytes()
        check_framework(manifest, ["TxtSense.exe"])
        for key in (b"Microsoft.VCLibs.140.00.UWPDesktop", b"14.0.33728.0", b"CN=Microsoft Corporation"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_framework(manifest.replace(key, b"invalid"), [])

    def test_reject_local_runtime_anywhere(self):
        manifest = (Path(__file__).resolve().parents[1] / "packaging/msix/AppxManifest.xml").read_bytes()
        for file in ("_internal/VCRUNTIME140.dll", "engines/cpu/msvcp140.dll", "vulkan/vcruntime140_1.dll"):
            with self.subTest(file=file), self.assertRaises(ValueError):
                check_framework(manifest, [file])

    def test_cuda_does_not_ship_runtime(self):
        from src.store_cuda import FILES, SUPPORT
        self.assertIn("LICENSE-llama.cpp", SUPPORT)
        for name in (*FILES, *SUPPORT):
            self.assertFalse(name.lower().startswith(("msvcp14", "vcruntime14")))

    def test_license_gate_requires_both_texts_and_separate_source(self):
        from scripts.store_tray_license import files, validate
        entries = dict(files())
        validate(entries, ())
        for name in ("Notices/COPYING", "Notices/COPYING.LGPL", "Notices/PYSTRAY.txt",
                     "_internal/pystray/_win32.py"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate(set(entries) - {name}, ())
        with self.assertRaises(ValueError):
            validate(entries, ("pystray._base",))

    def test_notice_gate_rejects_missing_or_changed_files(self):
        from unittest.mock import Mock, patch
        from scripts import store_notices
        archive = Mock()
        with patch.object(store_notices, "sources", return_value=[("notice", b"original")]):
            archive.read.return_value = b"original"
            store_notices.verify(archive, Path())
            archive.read.return_value = b"changed"
            with self.assertRaises(ValueError):
                store_notices.verify(archive, Path())
            archive.read.side_effect = KeyError("missing")
            with self.assertRaises(KeyError):
                store_notices.verify(archive, Path())

    def test_cuda_terms_only_open_local_text(self):
        from unittest.mock import patch
        from src.store_notices import open_cuda_terms
        import sys
        with patch("os.startfile") as launch:
            open_cuda_terms()
            launch.assert_called_once_with(str(Path(sys.executable).parent / "Notices" / "NVIDIA-CUDA-12.4.txt"))

    def test_store_default_model_and_saved_override(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from src import config, main, first_run
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            with (patch.object(main, "is_msix", True),
                  patch.object(config, "is_msix", True),
                  patch.object(config, "USER_CONFIG_FILE", path),
                  patch.object(main, "load_config", side_effect=RuntimeError("stop after defaults")) as load):
                with self.assertRaisesRegex(RuntimeError, "stop after defaults"):
                    main.QuickMeaningApp()
                defaults = load.call_args.kwargs["defaults"]
                for saved in (None, "custom.gguf"):
                    config.update_user_config({"model_path": saved} if saved else {}, config_file=path)
                    cfg = config.load_config(defaults, prepare_environment=False)
                    self.assertFalse(cfg.ai_enabled)
                    self.assertEqual(cfg.model_path.name, saved or main.MODEL_PRESETS[first_run.RECOMMENDED_MODEL]["filename"])

    def test_store_settings_use_only_managed_services(self):
        from unittest.mock import Mock, patch
        from src import main, store_startup
        app = main.QuickMeaningApp.__new__(main.QuickMeaningApp)
        app.popup = Mock()
        app._model_lock = Mock()
        app.tray = Mock()
        with (patch.object(main, "is_msix", True),
              patch.object(store_startup, "enabled", return_value=True),
              patch.object(store_startup, "toggle_message", return_value="Changed"),
              patch.object(main, "is_autostart_enabled") as run_key,
              patch.object(main, "set_autostart") as set_run_key,
              patch("os.startfile") as launch, patch("src.updates.check_updates") as updates):
            self.assertTrue(app.autostart_enabled())
            app._toggle_autostart()
            app.tray.notify.assert_called_once_with("Changed")
            app._open_config_file()
            app._check_updates()
            for external in (updates, launch, run_key, set_run_key):
                external.assert_not_called()

    def test_store_preferences_round_trip_and_managed_server(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from src import config, store_settings
        with TemporaryDirectory() as directory, patch.object(config, "is_msix", True):
            path = Path(directory) / "config.json"
            config.update_user_config({"host": "remote", "port": 99, "server_exe": "fake.exe",
                                       "explanation_language": "de", "ai_enabled": False}, config_file=path)
            edits = store_settings.preferences({
                "hotkey": "Ctrl+Shift+J", "ask_hotkey": "Ctrl+Alt+K", "selection_toggle_hotkey": "",
                "excluded_processes": ["Example.exe", "example.EXE"], "cache_enabled": False,
                "temperature": "0.35", "idle_unload_seconds": "0", "max_tokens": "512",
                "follow_up_max_tokens": "450", "context_size": "8192", "float_button_timeout_ms": "5000",
                "tray_notifications": False, "require_ibeam_cursor": False,
                "server_exe": "ignored", "host": "ignored", "port": "123", "ai_enabled": True,
            }, strict=True)
            self.assertFalse(set(edits) & {"server_exe", "host", "port", "ai_enabled"})
            config.update_user_config(edits, config_file=path)
            with patch.object(config, "USER_CONFIG_FILE", path):
                restored = config.load_config(prepare_environment=False)
            self.assertEqual((restored.host, restored.port), ("127.0.0.1", 0))
            self.assertEqual(restored.server_exe, config.RUNTIME_DIR / "cpu" / "llama-server.exe")
            self.assertFalse(restored.ai_enabled)
            self.assertEqual(restored.explanation_language, "de")
            self.assertEqual(restored.excluded_processes, ("example.exe",))
            self.assertEqual(restored.temperature, 0.35)
            self.assertEqual(restored.idle_unload_seconds, 0)
            for key, value in edits.items():
                if key != "excluded_processes":
                    self.assertEqual(getattr(restored, key), value)

    def test_store_upgrade_preserves_valid_exclusions_and_lookup_shortcuts(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from src import config

        with TemporaryDirectory() as directory, patch.object(config, "is_msix", True):
            path = Path(directory) / "config.json"
            config.update_user_config({
                "excluded_processes": [" Private.EXE ", "badname", None, "private.exe", "Other.exe"],
                "hotkey": "Ctrl+Space", "ask_hotkey": "Ctrl+Alt+F",
            }, config_file=path)
            with patch.object(config, "USER_CONFIG_FILE", path):
                restored = config.load_config(prepare_environment=False)
            self.assertEqual(restored.excluded_processes, ("private.exe", "other.exe"))
            self.assertEqual(restored.hotkey, "Ctrl+Space")
            self.assertEqual(restored.ask_hotkey, "Ctrl+Alt+F")
            self.assertEqual(restored.selection_toggle_hotkey, "")

    def test_shortcut_conflicts_only_disable_the_conflicting_toggle(self):
        from src.store_settings import preferences

        for toggle in ("Control+Space", "Ctrl+Alt+F"):
            data = {"hotkey": "Ctrl+Space", "ask_hotkey": "Ctrl+Alt+F",
                    "selection_toggle_hotkey": toggle}
            with self.subTest(toggle=toggle):
                self.assertEqual(preferences(data), {**data, "selection_toggle_hotkey": ""})
                with self.assertRaises(ValueError):
                    preferences(data, strict=True)

    def test_duplicate_lookup_keys_preserve_unrelated_toggle(self):
        from src.store_settings import preferences

        data = {"hotkey": "Ctrl+K", "ask_hotkey": "Control+K", "selection_toggle_hotkey": "Alt+G"}
        self.assertEqual(preferences(data), {"hotkey": "Ctrl+K", "selection_toggle_hotkey": "Alt+G"})
        with self.assertRaises(ValueError):
            preferences(data, strict=True)

    def test_bad_entries_do_not_reset_unrelated_settings(self):
        from src.store_settings import preferences

        data = {"hotkey": None, "ask_hotkey": "Ctrl+Alt+F", "selection_toggle_hotkey": "Alt+G"}
        self.assertEqual(preferences(data), {"ask_hotkey": "Ctrl+Alt+F", "selection_toggle_hotkey": "Alt+G"})
        mixed = {"excluded_processes": ["private.exe", "badname"]}
        self.assertEqual(preferences(mixed)["excluded_processes"], ["private.exe"])
        with self.assertRaises(ValueError):
            preferences(mixed, strict=True)
        self.assertEqual(preferences({"excluded_processes": []})["excluded_processes"], [])

    def test_invalid_settings_cannot_break_launch(self):
        from src.store_settings import preferences
        for key, value in [("hotkey", "Ctrl+Alt+Space"), ("ask_hotkey", "Control+Shift+Space"),
                           ("hotkey", "A"), ("hotkey", "Ctrl+A+B"), ("hotkey", "Ctrl+"),
                           ("hotkey", None), ("max_tokens", -1), ("context_size", "1.5"),
                           ("temperature", "NaN"), ("excluded_processes", ["C:/example.exe"]),
                           ("excluded_processes", "oops"), ("float_button_timeout_ms", 499)]:
            with self.subTest(key=key, value=value):
                with self.assertRaises(ValueError):
                    preferences({key: value}, strict=True)
                data = preferences({key: value, "idle_unload_seconds": 120})
                self.assertNotIn(key, data)
                self.assertEqual(data["idle_unload_seconds"], 120)

    def test_startup_respects_user_and_policy(self):
        from unittest.mock import patch
        from src import store_startup as startup
        for state, expected, message in [
            (startup.State.USER_DISABLED, False, "Windows Settings"),
            (startup.State.POLICY_DISABLED, False, "organization"),
            (startup.State.POLICY_ENABLED, True, "organization"),
        ]:
            with patch.object(startup, "_state", return_value=state), patch.object(startup, "state", return_value=state):
                self.assertEqual(startup.enabled(), expected)
                self.assertIn(message, startup.toggle_message())
        with patch.object(startup, "state", side_effect=OSError):
            self.assertFalse(startup.enabled())
            self.assertIn("Windows Settings", startup.toggle_message())

    def test_standard_and_venv_sources(self):
        self.assertEqual(python_origin(self.base/"DLLs"/"tk.dll", self.venv, self.base), "CPython")
        self.assertEqual(python_origin(self.venv/"Lib"/"site-packages"/"test.pyd", self.venv, self.base),
                         "Store venv")

    def test_rejects_unrelated_paths_and_global_packages(self):
        for path in (Path("other-tool/libcrypto.dll"), self.base/"Lib/site-packages/global.pyd",
                     self.base/"../leak.dll", Path("venv-copy/module.pyd")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                python_origin(path, self.venv, self.base)
