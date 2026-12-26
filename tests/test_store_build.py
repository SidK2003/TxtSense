import unittest
from pathlib import Path

from scripts.audit_store_native import check_framework, python_origin


class StoreBuildTests(unittest.TestCase):
    def setUp(self):
        self.base = Path("base").resolve()
        self.venv = Path("venv").resolve()

    def test_store_launcher_scaling(self):
        from scripts.audit_store_native import check_dpi
        xml = (Path(__file__).resolve().parents[1] / "packaging/msix/TxtSense.exe.manifest").read_bytes()
        check_dpi(xml)
        with self.assertRaises(ValueError):
            check_dpi(xml.replace(b"PerMonitorV2", b"System"))

    def test_store_gpu_probe_uses_system_path(self):
        from unittest.mock import patch
        from src import gpu_check
        with patch.object(gpu_check, "STORE_PREVIEW", True), patch.object(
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
        from src.store_notices import open_notices
        import sys
        with patch("os.startfile") as launch:
            open_notices(cuda=True)
            launch.assert_called_once_with(str(Path(sys.executable).parent / "Notices" / "NVIDIA-CUDA-12.4.txt"))

    def test_store_tray_actions_and_icon_states(self):
        from unittest.mock import Mock, patch
        from src import tray
        state = ["float"]
        select = lambda value: lambda: state.__setitem__(0, value)
        actions = Mock()
        controller = tray.TrayController(
            lambda: state[0] != "paused", select("float"), select("instant"), select("paused"),
            list, lambda: None, actions.device, lambda: Path("example.gguf"), lambda: True,
            actions.unload, lambda: 512, lambda: 1, actions.clear, actions.settings, actions.exit,
            is_instant_explain_enabled=lambda: state[0] == "instant",
            on_open_saved_terms=actions.saved, on_setup_ai=actions.setup, on_language=actions.language,
            on_disable_ai=actions.disable)
        with (patch.object(tray, "STORE_PREVIEW", True), patch.object(tray, "_TrayIcon") as factory,
              patch.object(tray, "prefer_dark_menus")):
            controller.start()
            menu = factory.call_args.kwargs["menu"]
            icon = factory.return_value
            items = {item.text: item for item in menu if item is not tray.pystray.Menu.SEPARATOR}
            modes = [item for item in items.values() if item.radio]
            self.assertEqual([item.text for item in modes], [
                "Show Buttons on Text Selection", "Explain Automatically on Text Selection",
                "Use Keyboard Shortcuts Only"])
            images = set()
            for active in (1, 2, 0):
                modes[active](icon)
                self.assertEqual([item.checked for item in modes], [i == active for i in range(3)])
                images.add(icon.icon.tobytes())
            self.assertEqual(len(images), 3)
            self.assertIn("AI Processing Mode (CPU/GPU)", items)
            self.assertNotIn("Start with Windows", items)
            self.assertEqual(list(items)[-1], "Exit")
            version = items[f"Version {tray.__version__}"]
            self.assertTrue(version.enabled)
            import sys
            with patch("os.startfile") as launch:
                version(icon)
                launch.assert_called_once_with(str(Path(sys.executable).parent / "Notices"))
            for label, callback in [("Setup AI", actions.setup), ("Disable AI", actions.disable),
                                    ("Explanation Language (English)...", actions.language),
                                    ("Unload Model Now", actions.unload),
                                    ("Saved Words && Explanations", actions.saved),
                                    ("Clear Cache (512 B)", actions.clear), ("Exit", actions.exit)]:
                items[label](icon)
                callback.assert_called_once()

    def test_standard_and_venv_sources(self):
        self.assertEqual(python_origin(self.base/"DLLs"/"tk.dll", self.venv, self.base), "CPython")
        self.assertEqual(python_origin(self.venv/"Lib"/"site-packages"/"test.pyd", self.venv, self.base),
                         "Store venv")

    def test_rejects_unrelated_paths_and_global_packages(self):
        for path in (Path("other-tool/libcrypto.dll"), self.base/"Lib/site-packages/global.pyd",
                     self.base/"../leak.dll", Path("venv-copy/module.pyd")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                python_origin(path, self.venv, self.base)
