"""Exercise local server sessions, protected data upgrades and user-initiated reports."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from scripts import download_llm
from src import protected_storage, report_ui
from src.cache_db import DefinitionCache
from src.config import AppConfig, save_user_config
from src.llm_client import LlamaClient
from src.llm_server import LlamaServerManager
from src.main import _prepare_background_logs
from src.protected_storage import ProtectedCache, ProtectedTerms
from src.saved_terms import SavedTermsStore, SavedTermsView


class ProtectedStorageTests(unittest.TestCase):
    def test_saved_terms_offline_reopen_dedup_view_and_delete(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "saved_terms.db"
            terms = ProtectedTerms(path)
            text = "SeedlingPrivate  \u65e5"
            answer = "Private explanation"
            self.assertTrue(terms.save(text, answer))
            self.assertFalse(terms.save(text.lower(), answer + " ", source="Private source"))
            self.assertTrue(terms.save(text, "Another meaning"))
            view = SavedTermsView(width=720)
            terms.save_view(view)
            terms = ProtectedTerms(path)
            self.assertEqual(terms.load_view(), view)
            newest, older = terms.list()
            self.assertEqual((older.text, older.meaning, older.source), (text, answer, "Private source"))
            terms.delete(newest.id)
            self.assertEqual(terms.list(), [older])
            for secret in (text, text.lower(), answer, "Private source", "Another meaning"):
                self.assertNotIn(secret.encode(), path.read_bytes())

    def test_cache_reopen_clear_and_private_lookup_keys(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "cache.db"
            saved = ProtectedTerms(folder / "saved_terms.db")
            saved.save("SavedText", "SavedMeaning")
            term, model, answer = "CaseSensitiveTerm", "PersonalModelPath", "SecretAnswer"
            cache = ProtectedCache(path, prompt_key="language1")
            cache.put(term, model, answer)
            cache.put("other", model, "Unknown term")
            cache.close()
            for value in (term, model, answer, "language1"):
                self.assertNotIn(value.encode(), path.read_bytes())
            cache = ProtectedCache(path, prompt_key="language2")
            self.assertIsNone(cache.get(term, model))
            cache.close()
            cache = ProtectedCache(path, prompt_key="language1")
            try:
                self.assertEqual(cache.get(term, model), answer)
                self.assertIsNone(cache.get(term.lower(), model))
                self.assertIsNone(cache.get(term, model + "2"))
                self.assertEqual(cache.clear(), 1)
                self.assertEqual(saved.list()[0].text, "SavedText")
            finally:
                cache.close()

    def test_protection_failure_never_writes_plaintext(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = ProtectedCache(root / "cache.db")
            terms = ProtectedTerms(root / "saved_terms.db")
            try:
                with patch("src.protected_storage._dpapi", side_effect=OSError):
                    cache.put("secret", "model", "sensitive")
                    with self.assertRaises(OSError):
                        terms.save("secret", "sensitive")
                self.assertEqual(cache.count(), 0)
                self.assertEqual(terms.list(), [])
                cache.put("secret", "model", "sensitive")
                with cache._conn:
                    cache._conn.execute("UPDATE definitions SET payload=?", (b"damaged",))
                self.assertIsNone(cache.get("secret", "model"))
            finally:
                cache.close()

    def test_upgrade_preserves_saved_text_and_cache_keys(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "saved_terms.db"
            terms = SavedTermsStore(db)
            terms.save("SecretPhrase", "OriginalAnswer", source="PrivateSource")
            terms.save("SecretPhrase", "SecondAnswer")
            terms.save_view(SavedTermsView(width=923))
            before = terms.list()
            upgraded = ProtectedTerms(db)
            upgraded.prepare()
            self.assertEqual(upgraded.list(), before)
            self.assertEqual(upgraded.load_view().width, 923)
            self.assertFalse(upgraded.save("secretphrase", "OriginalAnswer"))
            path = Path(tmp) / "cache.db"
            with closing(DefinitionCache(path, prompt_key="prompt")) as cache:
                cache.put("SecretPhrase", "PrivateModel", "OriginalAnswer")
            with closing(ProtectedCache(path, prompt_key="prompt")) as cache:
                self.assertEqual(cache.get("SecretPhrase", "PrivateModel"), "OriginalAnswer")
                self.assertIsNone(cache.get("secretphrase", "PrivateModel"))
            for value in ("SecretPhrase", "OriginalAnswer", "SecondAnswer", "PrivateSource", "PrivateModel"):
                self.assertNotIn(value.encode(), db.read_bytes() + path.read_bytes())

    def test_pre_source_upgrade_and_failed_encryption_roll_back(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "saved_terms.db"
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute("CREATE TABLE saved_terms (id INTEGER PRIMARY KEY, text, text_key, meaning, saved_at)")
                conn.executemany("INSERT INTO saved_terms VALUES (?,?,?,?,?)",
                                 [(1, "Old", "old", "First", 50), (4, "New", "new", "Second", 60)])
            store = ProtectedTerms(path)
            real = protected_storage._dpapi

            def fail_second(value, purpose):
                if b"Second" in value:
                    raise OSError("Synthetic protection error")
                return real(value, purpose)

            with patch.object(protected_storage, "_dpapi", fail_second), self.assertRaises(OSError):
                store.prepare()
            with closing(sqlite3.connect(path)) as conn:
                self.assertEqual(conn.execute("SELECT meaning FROM saved_terms ORDER BY id").fetchall(),
                                 [("First",), ("Second",)])
            self.assertEqual([(s.id, s.source, s.saved_at) for s in store.list()], [(4, None, 60), (1, None, 50)])

    def test_cache_migration_failure_is_retryable(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "cache.db"
            with closing(DefinitionCache(path)) as cache:
                cache.put("Private", "model", "value")
            with patch.object(protected_storage, "_dpapi", side_effect=OSError), self.assertRaises(OSError):
                ProtectedCache(path)
            with closing(ProtectedCache(path)) as cache:
                self.assertEqual(cache.get("Private", "model"), "value")


class SessionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg = AppConfig(server_exe=self.root / "server.exe", model_path=self.root / "demo.gguf",
                             gpu_layers=0, log_path=self.root / "ai-setup.log")
        self.cfg.model_path.touch()
        self.cfg.server_exe.touch()
        # These process mocks run outside the MSIX framework package graph.
        env = patch("src.distribution.store_root", None)
        env.start()
        self.addCleanup(env.stop)
        self.server = LlamaServerManager(self.cfg)
        self.addCleanup(self.server.shutdown)

    def test_dynamic_loopback_key_rotation_and_log_cleanup(self):
        with patch("subprocess.Popen") as spawn, patch.dict(os.environ, {"LLAMA_ARG_HOST": "remote"}):
            previous = ""
            for _ in range(2):
                self.server._spawn_process_locked()
                cmd = spawn.call_args.args[0]
                env = spawn.call_args.kwargs["env"]
                self.assertEqual(cmd[cmd.index("--host") + 1], "127.0.0.1")
                self.assertGreater(self.cfg.port, 0)
                self.assertEqual(cmd[cmd.index("--port") + 1], str(self.cfg.port))
                self.assertNotIn("LLAMA_ARG_HOST", env)
                key = self.cfg.session_key
                self.assertEqual(len(key), 64)
                self.assertNotEqual(key, previous)
                self.assertEqual(env["LLAMA_API_KEY"], key)
                self.assertNotIn(key, " ".join(cmd) + repr(self.cfg))
                data = json.loads(save_user_config(self.cfg, root=self.root).read_text())
                self.assertFalse({"session_key", "host", "port"} & data.keys())
                self.server.unload()
                self.assertFalse(self.cfg.log_path.exists())
                self.assertFalse(self.cfg.session_key)
                previous = key

    def test_unauthenticated_engine_is_stopped_before_lookup(self):
        with (patch("subprocess.Popen") as spawn, patch.object(self.server, "is_healthy", side_effect=[False, True]),
              patch("http.client.HTTPConnection") as http):
            spawn.return_value.poll.return_value = None
            http.return_value.getresponse.return_value.status = 200
            with self.assertRaisesRegex(RuntimeError, "authentication"):
                self.server.ensure_running()
            self.assertFalse(self.server.is_running())
            self.assertFalse(self.cfg.log_path.exists())

    def test_json_and_streaming_use_bearer_header(self):
        self.cfg.session_key = "test-only"
        client = LlamaClient(self.cfg)
        with patch("http.client.HTTPConnection") as connection:
            conn = connection.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = b"{}"
            client._post_json("/tokenize", {})
            self.assertEqual(conn.request.call_args.args[3]["Authorization"], "Bearer test-only")
            response.readline.return_value = b'data: {"choices":[{"finish_reason":"stop"}]}\n'
            list(client._stream_chat([], Event(), max_tokens=10))
            self.assertEqual(conn.request.call_args.kwargs["headers"]["Authorization"], "Bearer test-only")

    def test_failed_launch_cleans_log_and_session(self):
        with patch("subprocess.Popen", side_effect=OSError), self.assertRaises(OSError):
            self.server.ensure_running()
        self.assertFalse(self.cfg.session_key)
        self.assertFalse(self.cfg.log_path.exists())
        for name in ("ai-setup.log", "llama-server.log", "app.log", "other.log"):
            (self.root / name).touch()
        _prepare_background_logs(self.root)
        self.assertEqual(list(self.root.glob("*.log")), [self.root / "other.log"])

    def test_report_opens_draft_only_on_explicit_action(self):
        with patch("src.report_ui.show_report") as show, patch("os.startfile") as launch:
            root = Mock()
            report_ui.show_report_dialog(root)
            launch.assert_not_called()
            self.assertEqual(show.call_args.args[:2], (root, report_ui.REPORT_ADDRESS))
            show.call_args.args[2]()
            launch.assert_called_once_with(f"mailto:{report_ui.REPORT_ADDRESS}?subject=TxtSense%20AI%20response")

    def test_existing_preset_with_wrong_digest_is_rejected_without_overwriting(self):
        for key, preset in download_llm.MODEL_PRESETS.items():
            path = self.root / preset["filename"]
            path.write_bytes(b"GGUFchanged")
            with patch("urllib.request.urlopen") as request, self.assertRaises(ValueError):
                download_llm.download_model(key, models_dir=self.root)
            request.assert_not_called()
            self.assertEqual(path.read_bytes(), b"GGUFchanged")
