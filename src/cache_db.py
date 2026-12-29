"""
cache_db.py — Local SQLite cache for instant (< 5 ms) repeat lookups.

Stores completed explanations inside `data/cache.db` (strictly on D:).
Benefits:
1. Looking up a word or phrase you already checked returns immediately without
   waking `llama-server.exe` or using any GPU VRAM.
2. Cache entries are keyed by the selection, model, and lookup prompt.
3. Never caches `"Unknown term"` or errors.
"""

from contextlib import closing
from pathlib import Path
import sqlite3
import threading
import time


class DefinitionCache:
    """Thread-safe SQLite wrapper storing previously generated meanings."""

    def __init__(self, db_path: Path, *, prompt_key: str = "") -> None:
        self.db_path = db_path
        self._prompt_key = prompt_key
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            columns = self._conn.execute("PRAGMA table_info(definitions)").fetchall()
            if any(column[1] == "mode" for column in columns):
                # Regenerate legacy cached answers with the new prompt on demand.
                self._conn.execute("DROP TABLE definitions")

            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS definitions (
                    term_norm    TEXT NOT NULL,
                    model_name   TEXT NOT NULL,
                    term_display TEXT NOT NULL,
                    explanation  TEXT NOT NULL,
                    created_at   INTEGER NOT NULL,
                    hits         INTEGER NOT NULL DEFAULT 1,
                    PRIMARY KEY (term_norm, model_name)
                )
                """
            )

    @staticmethod
    def normalize_term(term: str) -> str:
        """Ignore extra whitespace while keeping meaningful capitalization."""
        return " ".join(term.split())

    def _model_cache_key(self, model_name: str) -> str:
        # Windows filenames cannot contain '|', so old model names stay distinct.
        return f"{model_name}|{self._prompt_key}" if self._prompt_key else model_name

    def get(self, term: str, model_name: str) -> str | None:
        """Return a cached explanation if present, or None on cache miss."""
        norm = self.normalize_term(term)
        if not norm:
            return None

        model_key = self._model_cache_key(model_name)
        with self._lock:
            row = self._conn.execute(
                """
                SELECT explanation FROM definitions
                WHERE term_norm = ? AND model_name = ?
                """,
                (norm, model_key),
            ).fetchone()

            if row is None:
                return None

            self._conn.execute(
                """
                UPDATE definitions
                SET hits = hits + 1
                WHERE term_norm = ? AND model_name = ?
                """,
                (norm, model_key),
            )
            self._conn.commit()
            return str(row[0])

    def put(self, term: str, model_name: str, explanation: str) -> None:
        """Save a valid explanation to SQLite (skipping empty or 'Unknown term')."""
        norm = self.normalize_term(term)
        cleaned = explanation.strip()
        if not norm or not cleaned:
            return
        if cleaned.lower().startswith("unknown term"):
            return

        model_key = self._model_cache_key(model_name)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO definitions (term_norm, model_name, term_display, explanation, created_at, hits)
                VALUES (?, ?, ?, ?, ?, 1)
                ON CONFLICT(term_norm, model_name)
                DO UPDATE SET
                    term_display = excluded.term_display,
                    explanation  = excluded.explanation,
                    created_at   = excluded.created_at
                """,
                (norm, model_key, term.strip(), cleaned, int(time.time())),
            )
            self._conn.commit()

    def size_bytes(self) -> int:
        return self.db_path.stat().st_size

    def count(self) -> int:
        """Return total number of cached entries."""
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM definitions").fetchone()
            return int(row[0]) if row else 0

    @staticmethod
    def _clear(conn: sqlite3.Connection) -> int:
        with conn:
            removed = conn.execute("DELETE FROM definitions").rowcount
        if removed:
            # DELETE has committed. Optional space recovery must not prevent
            # the caller from blocking writes from requests preceding the clear.
            try:
                conn.execute("VACUUM")
            except sqlite3.Error:
                pass
        return removed

    def clear(self) -> int:
        """Delete all cached entries and return how many rows were removed."""
        with self._lock:
            return self._clear(self._conn)

    @classmethod
    def stored_entries(cls, path: Path, *, clear: bool) -> tuple[int, int]:
        """Manage an inactive cache without opening a lookup session or creating a database."""
        try:
            path.stat()
        except FileNotFoundError:
            return 0, 0
        mode = "rw" if clear else "ro"
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode={mode}", uri=True, timeout=1)) as conn:
            if clear:
                cls._clear(conn)
            count = conn.execute("SELECT COUNT(*) FROM definitions").fetchone()[0]
            return count, path.stat().st_size

    def close(self) -> None:
        """Close the SQLite connection cleanly on shutdown."""
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass
