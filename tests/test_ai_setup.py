"""Offline setup, runtime reuse and recovery without network or GPU dependencies."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from src.gpu_check import GPU

from src import ai_setup
from src.config import AppConfig, load_config, save_user_config


class SetupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "QMF"
        self.server = self.root / "runtime" / "llama" / "llama-server.exe"
        self.model = Path(temp.name) / "my model.gguf"
        self.model.write_bytes(b"GGUFexample")
        self.cfg = AppConfig(server_exe=self.server, ai_enabled=False, gpu_layers=0)
        self.report = Mock()

    def prepare(self, preset="local", gpu=None):
        return ai_setup.prepare_ai(self.cfg, self.root, preset, self.model, gpu, self.report, Event())

    def test_skip_needs_no_engine_or_model(self):
        self.model.unlink()
        self.assertFalse(self.prepare("skip").ai_enabled)
        self.assertFalse(self.root.exists())
        self.report.assert_not_called()

    def test_invalid_local_file_does_not_start_setup(self):
        self.model.write_bytes(b"wrong format")
        with self.assertRaisesRegex(ValueError, "GGUF"):
            self.prepare()
        self.assertFalse(self.root.exists())

    @patch("src.ai_setup.download_model", side_effect=AssertionError("unexpected model download"))
    @patch("src.ai_setup.download_llama_server", side_effect=AssertionError("unexpected server download"))
    @patch("src.ai_setup.check_engine")
    @patch("src.ai_setup.probe_model")
    @patch("src.ai_setup.is_msix", False)
    def test_local_file_uses_bundle_then_reuses_it(self, probe, check, server_download, model_download):
        bundle = self.root.parent / "engine.zip"
        with ZipFile(bundle, "w") as archive:
            archive.writestr("llama-server.exe", b"engine")
            archive.writestr("ggml-vulkan.dll", b"test")
        with patch.object(ai_setup, "BUNDLE", bundle), patch("src.gpu_check.BUNDLE", bundle):
            candidate = self.prepare()
        self.assertEqual(candidate.model_path, self.model)
        self.assertEqual(candidate.known_models, (self.model,))
        self.assertTrue(candidate.ai_enabled)
        self.assertFalse(self.cfg.ai_enabled)
        self.assertFalse((self.root / "models").exists())
        self.assertFalse(candidate.server_exe.with_name("ggml-vulkan.dll").exists())
        self.assertEqual(candidate.server_exe.read_bytes(), b"engine")
        self.assertEqual(self.prepare().server_exe, candidate.server_exe)
        self.assertEqual(probe.call_count, 2)
        check.assert_called_with(candidate.server_exe)

    @patch("src.ai_setup.check_engine")
    @patch("src.ai_setup.is_msix", False)
    def test_existing_flat_runtime_and_failed_probe_preserve_config(self, check):
        self.server.parent.mkdir(parents=True)
        self.server.touch()
        with patch.object(ai_setup, "probe_model", side_effect=RuntimeError("No reply")):
            with self.assertRaisesRegex(RuntimeError, "No reply"):
                self.prepare()
        check.assert_called_once_with(self.server)
        self.assertFalse(self.cfg.ai_enabled)
        self.assertFalse((self.root / "data" / "config.json").exists())

    @patch("src.config.is_msix", False)
    def test_preferences_round_trip_keeps_custom_exe_settings(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from src import config, store_settings
        with TemporaryDirectory() as directory:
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
            self.assertEqual(restored.server_exe.name, "fake.exe")
            self.assertFalse(restored.ai_enabled)
            self.assertEqual(restored.explanation_language, "de")
            self.assertEqual(restored.excluded_processes, ("example.exe",))
            self.assertEqual(restored.temperature, 0.35)
            self.assertEqual(restored.idle_unload_seconds, 0)
            for key, value in edits.items():
                if key != "excluded_processes":
                    self.assertEqual(getattr(restored, key), value)

    @patch("src.config.is_msix", False)
    def test_invalid_saved_preferences_preserve_other_settings(self):
        from src import config
        path = self.root / "config.json"
        config.update_user_config({
            "temperature": "bad", "context_size": -1, "max_tokens": None,
            "hotkey": "Ctrl+", "cache_enabled": "false", "idle_unload_seconds": 120,
            "server_exe": "custom.exe", "enable_thinking": True,
        }, config_file=path)
        before = path.read_bytes()
        with patch.object(config, "USER_CONFIG_FILE", path):
            cfg = config.load_config(prepare_environment=False)
        for key in ("temperature", "context_size", "max_tokens", "hotkey", "cache_enabled"):
            self.assertEqual(getattr(cfg, key), getattr(AppConfig(), key))
        self.assertEqual(cfg.idle_unload_seconds, 120)
        self.assertEqual(cfg.server_exe.name, "custom.exe")
        self.assertTrue(cfg.enable_thinking)
        self.assertEqual(before, path.read_bytes())

    def test_reject_invalid_form_input(self):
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

    def test_store_download_verifies_contents_before_replacing(self):
        from io import BytesIO
        from hashlib import sha256
        from scripts import download_llm
        data = b"GGUFtest"
        with TemporaryDirectory() as tmp:
            self.assertEqual(set(download_llm.STORE_MODELS), set(download_llm.MODEL_PRESETS))
            key = "qwen3.5-2b"
            root = Path(tmp)
            path = root / download_llm.MODEL_PRESETS[key]["filename"]
            path.write_bytes(b"original")
            for digest in ("0" * 64, sha256(data).hexdigest()):
                response = BytesIO(data)
                response.headers = {}
                with (patch.dict(download_llm.STORE_MODELS, {key: ("revision", digest)}),
                      patch("urllib.request.urlopen", return_value=response) as request):
                    if digest.startswith("0000"):
                        with self.assertRaisesRegex(ValueError, "verification"):
                            download_llm.download_model(key, force=True, models_dir=root, progress=Mock())
                        self.assertEqual(path.read_bytes(), b"original")
                    else:
                        download_llm.download_model(key, force=True, models_dir=root, progress=Mock())
                        self.assertEqual(path.read_bytes(), data)
                    self.assertIn("/resolve/revision/", request.call_args.args[0].full_url)
                    self.assertFalse(path.with_suffix(".gguf.part").exists())

    def test_cuda_requires_consent_and_preserves_cpu_on_download_failure(self):
        from src import store_cuda
        cpu = self.server.parent / "cpu" / self.server.name
        cpu.parent.mkdir(parents=True)
        cpu.write_bytes(b"working")
        with patch.object(store_cuda, "download_file", side_effect=OSError("offline")) as download:
            with self.assertRaisesRegex(RuntimeError, "Set up AI"):
                self.prepare(gpu=GPU("NVIDIA", "CUDA0"))
            download.assert_not_called()
            with self.assertRaisesRegex(OSError, "offline"):
                store_cuda.install(self.report, self.root)
        self.assertEqual(cpu.read_bytes(), b"working")
        self.assertFalse((self.server.parent / "cuda").exists())

    @patch("src.store_cuda.is_msix", False)
    def test_cuda_legacy_layout_and_verified_staging(self):
        from hashlib import sha256
        from io import BytesIO
        from src import store_cuda
        payload = BytesIO()
        files = {"ggml-cuda.dll": b"library", "llama-server.exe": b"server"}
        with ZipFile(payload, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
            archive.writestr("unwanted.exe", b"ignore")
        data = payload.getvalue()
        hashes = {name: sha256(content).hexdigest() for name, content in files.items()}
        bundle = self.root.parent / "engine.zip"
        with ZipFile(bundle, "w") as archive:
            archive.writestr("LICENSE-llama.cpp", b"terms")
        archives = [("test.zip", "https://example.invalid/test.zip", sha256(data).hexdigest())]
        runtime = self.server.parent
        with (patch.object(store_cuda, "FILES", hashes), patch.object(store_cuda, "BUNDLE", bundle),
              patch.object(store_cuda, "engine_archives", return_value=archives),
              patch("urllib.request.urlopen") as fetch):
            for content in [b"damaged", data]:
                response = BytesIO(content)
                response.headers = {}
                fetch.return_value = response
                if content != data:
                    with self.assertRaisesRegex(ValueError, "verification"):
                        store_cuda.install(self.report, self.root)
                    self.assertFalse((runtime / "cuda").exists())
                else:
                    store_cuda.install(self.report, self.root)
            folder = runtime / "cuda"
            self.assertEqual(store_cuda.installed(self.root), folder)
            self.assertFalse((folder / "unwanted.exe").exists())
            store_cuda.install(self.report, self.root)
            self.assertEqual(fetch.call_count, 2)
            (folder / "llama-server.exe").write_bytes(b"changed")
            self.assertIsNone(store_cuda.installed(self.root))
            fetch.side_effect = InterruptedError
            with self.assertRaises(InterruptedError):
                store_cuda.install(self.report, self.root)
            self.assertEqual((folder / "llama-server.exe").read_bytes(), b"changed")
            for name, data in files.items():
                (runtime / name).write_bytes(data)
            self.assertEqual(store_cuda.installed(self.root), runtime)

    def test_nvidia_backend_choice_survives_device_renumbering(self):
        from src import gpu_check
        cuda = GPU("NVIDIA", "CUDA0")
        vulkan = GPU("NVIDIA", "Vulkan0")
        with (patch.object(gpu_check, "vulkan_devices", return_value=[vulkan]),
              patch.object(gpu_check.subprocess, "run", side_effect=FileNotFoundError)):
            devices = gpu_check.detect_gpus()
        self.assertEqual(devices, [cuda, vulkan])
        self.assertEqual(gpu_check.match_gpu(devices, "NVIDIA", "Vulkan1"), vulkan)
        self.assertIsNone(gpu_check.match_gpu([cuda], "NVIDIA", "Vulkan0"))

    @patch("src.config.is_msix", False)
    def test_settings_round_trip_and_legacy_defaults(self):
        config_path = self.root / "data" / "config.json"
        config_path.parent.mkdir(parents=True)
        config_path.write_text("{}")
        with patch("src.config.USER_CONFIG_FILE", config_path), patch("src.config.APP_ROOT", self.root):
            self.assertTrue(load_config(prepare_environment=False).ai_enabled)
            self.cfg.ai_hint_seen = True
            self.cfg.manual_models = (self.model,)
            self.cfg.model_path = self.model
            self.cfg.known_models = (self.model, self.root / "models" / "two.gguf")
            save_user_config(self.cfg, root=self.root)
            saved = load_config(prepare_environment=False)
            self.assertFalse(saved.ai_enabled)
            self.assertTrue(saved.ai_hint_seen)
            self.assertEqual(saved.manual_models, (self.model,))
            self.assertEqual(saved.model_path, self.model)
            self.assertEqual(saved.server_exe, self.server)
            self.assertEqual(saved.known_models, self.cfg.known_models)

    def test_selection_toggle_config_default_custom_and_disabled(self):
        config_path = self.root / "data" / "config.json"
        with patch("src.config.USER_CONFIG_FILE", config_path), patch("src.config.APP_ROOT", self.root):
            self.assertEqual(load_config(prepare_environment=False).selection_toggle_hotkey, "Ctrl+Space")
            for shortcut in ("Ctrl+Alt+B", ""):
                self.cfg.selection_toggle_hotkey = shortcut
                save_user_config(self.cfg, root=self.root)
                self.assertEqual(load_config(prepare_environment=False).selection_toggle_hotkey, shortcut)

    @patch("src.ai_setup.prepare_engine")
    @patch("src.ai_setup.probe_model")
    def test_relocation_updates_only_the_missing_entry_after_success(self, probe, engine):
        old = self.model.with_name("old.gguf")
        other = self.model.with_name("other.gguf")
        self.cfg.known_models = (old, other)
        self.cfg.manual_models = (old,)
        candidate = ai_setup.prepare_ai(
            self.cfg, self.root, "local", self.model, None, self.report, Event(), relocate=old,
        )
        self.assertEqual(candidate.known_models, (other, self.model))
        self.assertEqual(candidate.manual_models, (self.model,))
        self.assertEqual(self.cfg.known_models, (old, other))
        self.cfg = candidate
        self.assertEqual(self.prepare().known_models, candidate.known_models)

    def test_settings_tracks_folder_and_external_files(self):
        from src.settings_ui import model_choices

        models = self.root / "models"
        models.mkdir(parents=True)
        local = models / self.model.name
        local.write_bytes(b"GGUFexample")
        (models / "invalid.gguf").write_bytes(b"invalid")
        self.cfg.known_models = (self.model,)
        self.cfg.manual_models = (self.model,)
        self.cfg.model_path = self.model
        self.cfg.ai_enabled = True
        with patch("src.settings_ui.MODELS_DIR", models):
            items = list(model_choices(self.cfg))
            self.assertEqual(len(items), 2)
            self.assertNotEqual(items[0][0], items[1][0])
            self.assertEqual({item[1] for item in items}, {local, self.model})
            active, = [item for item in items if item[2]]
            self.assertIn("(manually added)", active[0])
            self.assertEqual(active[1], self.model)
            self.model.unlink()
            self.assertTrue(any(label.startswith("Locate ") and not checked
                                for label, _, checked in model_choices(self.cfg)))

    @patch("src.ai_setup.prepare_engine")
    @patch("src.ai_setup.probe_model")
    def test_only_explicit_file_picks_mark_model_manual(self, probe, engine):
        self.assertFalse(self.prepare().manual_models)
        self.cfg = ai_setup.prepare_ai(
            self.cfg, self.root, "local", self.model, None, self.report, Event(), manually_added=True,
        )
        self.assertEqual(self.prepare().manual_models, (self.model,))


class StoreAITests(unittest.TestCase):
    def test_msix_uses_bundled_engines_without_extracting(self):
        with (TemporaryDirectory() as temp, patch.object(ai_setup, "is_msix", True),
              patch.object(ai_setup, "RUNTIME_DIR", Path(temp) / "package"),
              patch.object(ai_setup, "check_engine") as check,
              patch.object(ai_setup, "download_llama_server") as download):
            root = Path(temp) / "LocalState"
            for backend in ("cpu", "vulkan"):
                path = ai_setup.prepare_engine(root, backend, Mock())
                self.assertEqual(path, ai_setup.RUNTIME_DIR / backend / "llama-server.exe")
                check.assert_called_with(path)
            with self.assertRaises(ValueError):
                ai_setup.prepare_engine(root, "../external", Mock())
            download.assert_not_called()
            self.assertFalse(root.exists())

    def test_store_uses_only_fixed_engine_paths_and_loopback(self):
        from src import config
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / "settings.json"
            with (patch.object(config, "is_msix", True),
                  patch.object(config, "USER_CONFIG_FILE", settings),
                  patch.object(config, "CUDA_DIR", root / "optional"),
                  patch.object(config, "RUNTIME_DIR", root / "package")):
                for device, layers, backend in [("CUDA0", 99, "cuda"), ("Vulkan1", 99, "vulkan"),
                                                 ("Vulkan1", 0, "cpu")]:
                    config.update_user_config({
                        "host": "example.invalid", "server_exe": "unsafe.exe", "ai_enabled": True,
                        "model_path": str(root / "my model.gguf"), "cache_enabled": True,
                        "gpu_layers": layers, "gpu_device": device,
                    }, config_file=settings)
                    cfg = config.load_config(prepare_environment=False)
                    self.assertEqual(cfg.host, "127.0.0.1")
                    self.assertTrue(cfg.ai_enabled)
                    self.assertTrue(cfg.cache_enabled)
                    folder = root / "optional" if backend == "cuda" else root / "package" / backend
                    self.assertEqual(cfg.server_exe, folder / "llama-server.exe")
                    cfg.session_key = "secret"
                    self.assertNotIn("secret", repr(cfg))
                    saved = config.ai_preferences(cfg)
                    self.assertNotIn("server_exe", saved)
                    self.assertNotIn("session_key", saved)

    def test_store_handles_both_backends_on_one_card(self):
        from src import gpu_check
        cuda = GPU("NVIDIA", "CUDA0")
        vulkan = GPU("NVIDIA", "Vulkan1")
        with (patch.object(gpu_check, "vulkan_devices", return_value=[vulkan]),
              patch.object(gpu_check.subprocess, "run", side_effect=FileNotFoundError)):
            devices = gpu_check.detect_gpus()
            self.assertEqual(devices, [cuda, vulkan])
            self.assertEqual(gpu_check.match_gpu(devices, "NVIDIA", "Vulkan0"), vulkan)
            self.assertIsNone(gpu_check.match_gpu([cuda], "NVIDIA", "Vulkan0"))

    def test_setup_rechecks_existing_preset_before_probing(self):
        from hashlib import sha256
        from scripts import download_llm
        key = "qwen3.5-4b"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "models" / download_llm.MODEL_PRESETS[key]["filename"]
            path.parent.mkdir()
            data = b"GGUFsample"
            path.write_bytes(data)
            with (patch.dict(download_llm.STORE_MODELS, {key: ("rev", sha256(data).hexdigest())}),
                  patch("urllib.request.urlopen") as fetch,
                  patch.object(ai_setup, "prepare_engine", return_value=root / "server"),
                  patch.object(ai_setup, "probe_model") as probe):
                for content in (data, b"GGUFchanged"):
                    path.write_bytes(content)
                    args = (AppConfig(), root, key, path, None, Mock(), Event())
                    if content == data:
                        self.assertEqual(ai_setup.prepare_ai(*args).model_path, path)
                    else:
                        with self.assertRaisesRegex(ValueError, "checksum"):
                            ai_setup.prepare_ai(*args)
                        self.assertEqual(path.read_bytes(), content)
                probe.assert_called_once()
                fetch.assert_not_called()

    def test_cuda_requires_setup_consent_before_install(self):
        from src import store_cuda
        with (patch.object(store_cuda, "is_msix", True),
              patch.object(store_cuda, "ready", return_value=False),
              patch.object(store_cuda, "download_file") as download,
              patch.object(ai_setup, "check_engine") as launch):
            with self.assertRaisesRegex(RuntimeError, "download NVIDIA CUDA"):
                ai_setup.prepare_engine(Path("."), "cuda", Mock())
            download.assert_not_called()
            launch.assert_not_called()

    def test_optional_cuda_verifies_reuses_and_rejects_changes(self):
        from hashlib import sha256
        from io import BytesIO
        from src import store_cuda
        payload = BytesIO()
        with ZipFile(payload, "w") as archive:
            archive.writestr("llama-server.exe", b"engine")
            archive.writestr("unwanted.exe", b"ignored")
        data = payload.getvalue()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "cuda"
            archives = [("test.zip", "https://example.invalid/test.zip", sha256(data).hexdigest())]
            with (patch.object(store_cuda, "is_msix", True),
                  patch.object(store_cuda, "CUDA_DIR", folder),
                  patch.object(store_cuda, "SUPPORT", ()),
                  patch.object(store_cuda, "FILES", {"llama-server.exe": sha256(b"engine").hexdigest()}),
                  patch.object(store_cuda, "engine_archives", return_value=archives),
                  patch("urllib.request.urlopen") as fetch):
                for content in [b"damaged", data]:
                    response = BytesIO(content)
                    response.headers = {}
                    fetch.return_value = response
                    if content != data:
                        with self.assertRaisesRegex(ValueError, "verification"):
                            store_cuda.install(Mock(), root)
                        self.assertFalse(list(root.iterdir()))
                    else:
                        store_cuda.install(Mock(), root)
                self.assertTrue(store_cuda.ready(folder))
                self.assertFalse((folder / "unwanted.exe").exists())
                store_cuda.install(Mock(), root)
                self.assertEqual(fetch.call_count, 2)
                (folder / "llama-server.exe").write_bytes(b"changed")
                self.assertFalse(store_cuda.ready(folder))
                fetch.side_effect = InterruptedError
                with self.assertRaises(InterruptedError):
                    store_cuda.install(Mock(), root)
                self.assertEqual(list(root.iterdir()), [folder])
                self.assertFalse(store_cuda.ready(folder))
