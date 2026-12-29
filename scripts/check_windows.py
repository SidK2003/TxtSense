"""Check the frozen EXE and exercise upgrade and removal in a disposable folder."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PyInstaller.archive.readers import CArchiveReader

from src import __version__, first_run, uninstall, updates
from src.protected_storage import ProtectedTerms
from src.saved_terms import SavedTermsStore


def check(folder: Path) -> None:
    installer = folder / "installTxtSense.exe"
    alias = folder / "installQMF.exe"
    digest = sha256(installer.read_bytes()).digest()
    assert digest == sha256(alias.read_bytes()).digest()
    archive = CArchiveReader(str(installer))
    modules = archive.open_embedded_archive("PYZ.pyz").toc
    assert {"src.updates", "src.uninstall", "src.protected_storage", "src.settings_ui"} <= modules.keys()
    assert not {"scripts.check_store", "scripts.store_preview", "src.store_startup"}.intersection(modules)
    for name in ("assets/wordnet/wordnet-2025.sqlite3", "Notices/NVIDIA-CUDA-12.4.txt"):
        assert name in {key.replace("\\", "/") for key in archive.toc}
    with TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        for path in (installer, alias):
            profile = base / path.stem
            profile.mkdir()
            env = dict(os.environ, LOCALAPPDATA=str(profile), PATH=os.environ["SystemRoot"] + r"\System32")
            subprocess.run([str(path), "--autostart"], check=True, timeout=45,
                           creationflags=subprocess.CREATE_NO_WINDOW, cwd=profile, env=env)
            assert not list(profile.iterdir())
        print("Installer aliases, bundled modules, notices and quiet startup passed.")

        root = base / "legacy"
        data = root / "data"
        data.mkdir(parents=True)
        external = base / "external.gguf"
        external.write_bytes(b"GGUF-test")
        settings = data / "config.json"
        previous = {"installed_version": "1.8.0", "model_path": str(external), "custom": 7}
        settings.write_text(json.dumps(previous))
        launcher = root / "QuickMeaningFinder.exe"
        launcher.write_bytes(b"old")
        saved = data / "saved_terms.db"
        SavedTermsStore(saved).save("sunrise", "a synthetic definition")
        with patch.object(updates, "update_user_config", side_effect=OSError):
            try:
                updates.upgrade(installer, root)
            except OSError:
                pass
            else:
                raise AssertionError("Expected rollback")
        assert launcher.read_bytes() == b"old" and json.loads(settings.read_text()) == previous
        assert not (root / "Uninstall.exe").exists()
        assert updates.upgrade(installer, root) == launcher
        for path in (launcher, root / "Uninstall.exe"):
            assert sha256(path.read_bytes()).digest() == digest
        assert json.loads(settings.read_text())["installed_version"] == __version__
        ProtectedTerms(saved).prepare()
        assert b"a synthetic definition" not in saved.read_bytes()
        (data / "cache.db").touch()
        uninstall._remove_app_files(root, keep_settings=True)
        assert not (data / "cache.db").exists()
        with patch.object(first_run, "remember_install_folder") as remember:
            first_run.restore_preferences(root)
            remember.assert_called_once_with(root)
        restored = json.loads(settings.read_text())
        assert restored["model_path"] == str(external) and restored["custom"] == 7
        uninstall._remove_app_files(root, keep_settings=False)
        assert not settings.exists() and external.read_bytes() == b"GGUF-test"
        assert ProtectedTerms(saved).list()[0].meaning == "a synthetic definition"
        print("1.8.0 upgrade, rollback, migration, retained settings and both removal modes passed.")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
