"""Windows user storage. SQLite receives encrypted content and keyed lookup tokens."""

from contextlib import closing, contextmanager
import ctypes
from ctypes import wintypes
import hmac
import json
import secrets
import sqlite3
import time

from .cache_db import DefinitionCache
from .saved_terms import SavedTerm, SavedTermsStore


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


_crypt = ctypes.WinDLL("crypt32", use_last_error=True)
_free = ctypes.WinDLL("kernel32", use_last_error=True).LocalFree
_free.argtypes = [ctypes.c_void_p]
_free.restype = ctypes.c_void_p
for _func in (_crypt.CryptProtectData, _crypt.CryptUnprotectData):
    _func.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob),
                      ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    _func.restype = wintypes.BOOL


def _dpapi(value: bytes, purpose: bytes, *, decrypt=False) -> bytes:
    if not isinstance(value, bytes) or not value:
        raise OSError("Invalid protected record.")
    buf = ctypes.create_string_buffer(value)
    extra = ctypes.create_string_buffer(purpose)
    source = _Blob(len(value), ctypes.addressof(buf))
    entropy = _Blob(len(purpose), ctypes.addressof(extra))
    result = _Blob()
    operation = _crypt.CryptUnprotectData if decrypt else _crypt.CryptProtectData
    # CRYPTPROTECT_UI_FORBIDDEN, current Windows user only.
    if not operation(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 1,
                     ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(result.data, 0, result.size)
        _free(result.data)


def _encode(*values) -> bytes:
    return json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _index_key(conn, purpose: bytes) -> bytes:
    conn.execute("CREATE TABLE IF NOT EXISTS protection (id INTEGER PRIMARY KEY, secret BLOB NOT NULL)")
    row = conn.execute("SELECT secret FROM protection WHERE id=1").fetchone()
    if not row:
        key = secrets.token_bytes(32)
        conn.execute("INSERT INTO protection VALUES (1, ?)", (_dpapi(key, purpose),))
        return key
    return _dpapi(row[0], purpose, decrypt=True)


def _columns(conn, table):
    return {row[1] for row in conn.execute("SELECT * FROM pragma_table_info(?)", (table,))}


class ProtectedCache(DefinitionCache):
    def _init_schema(self):
        conn = self._conn
        try:
            with conn:
                conn.execute("PRAGMA secure_delete=ON")
                conn.execute("BEGIN IMMEDIATE")
                columns = _columns(conn, "definitions")
                legacy = "term_norm" in columns
                if legacy:
                    conn.execute("ALTER TABLE definitions RENAME TO old_definitions")
                conn.execute("CREATE TABLE IF NOT EXISTS definitions "
                             "(token BLOB PRIMARY KEY, payload BLOB NOT NULL)")
                self._key = _index_key(conn, b"TxtSense cache v1")
                if legacy:
                    # The obsolete mode schema was already invalidated by DefinitionCache.
                    if "mode" not in columns:
                        for term, model_key, answer in conn.execute(
                            "SELECT term_norm, model_name, explanation FROM old_definitions"
                        ):
                            token = hmac.digest(self._key, _encode(term, model_key), "sha256")
                            conn.execute("INSERT INTO definitions VALUES (?, ?)",
                                         (token, _dpapi(answer.encode("utf-8"), token)))
                    conn.execute("DROP TABLE old_definitions")
        except Exception:
            conn.close()
            raise

    def _token(self, term, model_name):
        return hmac.digest(self._key, _encode(self.normalize_term(term), self._model_cache_key(model_name)),
                           "sha256")

    def get(self, term, model_name):
        token = self._token(term, model_name)
        try:
            with self._lock:
                row = self._conn.execute("SELECT payload FROM definitions WHERE token=?", (token,)).fetchone()
            if row:
                return _dpapi(row[0], token, decrypt=True).decode("utf-8")
        except (OSError, sqlite3.Error, UnicodeError):
            # A damaged cache is a miss. Never fall back to plaintext storage.
            pass
        return None

    def put(self, term, model_name, explanation):
        answer = explanation.strip()
        if not term.strip() or not answer or answer.lower().startswith("unknown term"):
            return
        token = self._token(term, model_name)
        try:
            encrypted = _dpapi(answer.encode("utf-8"), token)
            with self._lock, self._conn:
                self._conn.execute("INSERT OR REPLACE INTO definitions VALUES (?, ?)", (token, encrypted))
        except (OSError, sqlite3.Error):
            # Cache failure must not discard an otherwise complete answer.
            return


class ProtectedTerms(SavedTermsStore):
    def prepare(self):
        """Upgrade existing saves on startup even if the user never opens the list."""
        with self._connect():
            pass

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=1.0)) as conn, conn:
            # Convert inside one transaction. A lock, disk or DPAPI error leaves
            # all original rows intact and the next access can safely retry.
            columns = _columns(conn, "saved_terms")
            if "text" in columns:
                conn.execute("PRAGMA secure_delete=ON")
                conn.execute("BEGIN IMMEDIATE")
                columns = _columns(conn, "saved_terms")
                if "text" in columns:
                    conn.execute("ALTER TABLE saved_terms RENAME TO old_saved_terms")
            conn.execute("CREATE TABLE IF NOT EXISTS saved_terms (id INTEGER PRIMARY KEY, "
                         "token BLOB UNIQUE NOT NULL, payload BLOB NOT NULL, saved_at INTEGER NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS saved_terms_view (id INTEGER PRIMARY KEY, "
                         "sort TEXT, density TEXT, width INTEGER, height INTEGER)")
            if "text" in columns:
                key = _index_key(conn, b"TxtSense saves v1")
                source_column = "source" if "source" in columns else "NULL"
                for ident, text, meaning, saved_at, source in conn.execute(
                    f"SELECT id, text, meaning, saved_at, {source_column} FROM old_saved_terms"
                ):
                    token = self._token(key, text, meaning)
                    payload = _dpapi(_encode(text, meaning, source), token)
                    conn.execute("INSERT INTO saved_terms VALUES (?, ?, ?, ?)",
                                 (ident, token, payload, saved_at))
                conn.execute("DROP TABLE old_saved_terms")
            conn.commit()
            yield conn

    @staticmethod
    def _token(key, text, meaning):
        normalized = " ".join(text.casefold().split())
        return hmac.digest(key, _encode(normalized, meaning), "sha256")

    def save(self, text, meaning, *, source=None):
        meaning = meaning.strip()
        if not text.strip() or not meaning:
            return False
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            key = _index_key(conn, b"TxtSense saves v1")
            token = self._token(key, text, meaning)
            row = conn.execute("SELECT payload FROM saved_terms WHERE token=?", (token,)).fetchone()
            if row:
                original, _, old_source = json.loads(_dpapi(row[0], token, decrypt=True))
                if old_source is None and source is not None:
                    payload = _dpapi(_encode(original, meaning, source), token)
                    conn.execute("UPDATE saved_terms SET payload=? WHERE token=?", (payload, token))
                return False
            payload = _dpapi(_encode(text, meaning, source), token)
            conn.execute("INSERT INTO saved_terms(token, payload, saved_at) VALUES (?, ?, ?)",
                         (token, payload, int(time.time())))
            return True

    def list(self):
        with self._connect() as conn:
            entries = []
            for ident, token, payload, saved_at in conn.execute(
                "SELECT id, token, payload, saved_at FROM saved_terms ORDER BY saved_at DESC, id DESC"
            ):
                text, meaning, source = json.loads(_dpapi(payload, token, decrypt=True))
                entries.append(SavedTerm(ident, text, meaning, saved_at, source))
            return entries
