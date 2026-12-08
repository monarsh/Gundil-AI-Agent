"""Shared memory store (SQLite). All sessions, web and API, use one store."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
import uuid

import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    content TEXT NOT NULL,
    embedding BLOB,
    session_id TEXT,
    source TEXT,
    created_at REAL NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    content, content='memories', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.id, old.content);
END;
"""


def _row(r: sqlite3.Row) -> dict:
    return {k: r[k] for k in r.keys() if k != "embedding"}  # noqa: SIM118 - Row iterates values


class MemoryStore:
    def __init__(self, path: str):
        self._lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        self.db.commit()

    # ---- sessions ----
    def ensure_session(self, session_id: str | None, source: str) -> str:
        sid = session_id or uuid.uuid4().hex
        now = time.time()
        with self._lock:
            self.db.execute(
                "INSERT INTO sessions(id, source, created_at, updated_at) VALUES (?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at",
                (sid, source, now, now),
            )
            self.db.commit()
        return sid

    def set_title_if_empty(self, sid: str, title: str) -> None:
        with self._lock:
            self.db.execute(
                "UPDATE sessions SET title=? WHERE id=? AND title=''", (title[:80], sid)
            )
            self.db.commit()

    def list_sessions(self) -> list[dict]:
        with self._lock:
            rows = self.db.execute("SELECT * FROM sessions ORDER BY updated_at DESC").fetchall()
        return [_row(r) for r in rows]

    def delete_session(self, sid: str) -> bool:
        with self._lock:
            cur = self.db.execute("DELETE FROM sessions WHERE id=?", (sid,))
            self.db.commit()
        return cur.rowcount > 0

    # ---- messages ----
    def add_message(self, sid: str, role: str, content: str) -> None:
        with self._lock:
            self.db.execute(
                "INSERT INTO messages(session_id, role, content, created_at) VALUES (?,?,?,?)",
                (sid, role, content, time.time()),
            )
            self.db.commit()

    def get_messages(self, sid: str, limit: int | None = None) -> list[dict]:
        with self._lock:
            if limit:
                rows = self.db.execute(
                    "SELECT * FROM (SELECT * FROM messages WHERE session_id=? "
                    "ORDER BY id DESC LIMIT ?) ORDER BY id",
                    (sid, limit),
                ).fetchall()
            else:
                rows = self.db.execute(
                    "SELECT * FROM messages WHERE session_id=? ORDER BY id", (sid,)
                ).fetchall()
        return [_row(r) for r in rows]

    # ---- long-term memories ----
    def add_memory(self, kind: str, content: str, embedding: list[float] | None,
                   session_id: str | None = None, source: str | None = None) -> int:
        blob = np.asarray(embedding, dtype=np.float32).tobytes() if embedding else None
        with self._lock:
            cur = self.db.execute(
                "INSERT INTO memories(kind, content, embedding, session_id, source, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (kind, content, blob, session_id, source, time.time()),
            )
            self.db.commit()
        return int(cur.lastrowid)

    def list_memories(self, kind: str | None = None, limit: int = 200) -> list[dict]:
        with self._lock:
            if kind:
                rows = self.db.execute(
                    "SELECT * FROM memories WHERE kind=? ORDER BY id DESC LIMIT ?", (kind, limit)
                ).fetchall()
            else:
                rows = self.db.execute(
                    "SELECT * FROM memories ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [_row(r) for r in rows]

    def delete_memory(self, mid: int) -> bool:
        with self._lock:
            cur = self.db.execute("DELETE FROM memories WHERE id=?", (mid,))
            self.db.commit()
        return cur.rowcount > 0

    def search(self, query: str, embedding: list[float] | None, k: int = 6,
               min_score: float = 0.35) -> list[dict]:
        """Vector search if an embedding is given, else keyword (FTS5) search."""
        if embedding:
            hits = self._vector_search(embedding, k, min_score)
            if hits:
                return hits
        return self._keyword_search(query, k)

    def _vector_search(self, embedding: list[float], k: int, min_score: float) -> list[dict]:
        q = np.asarray(embedding, dtype=np.float32)
        qn = np.linalg.norm(q)
        if not qn:
            return []
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM memories WHERE embedding IS NOT NULL"
            ).fetchall()
        rows = [r for r in rows if len(r["embedding"]) == q.nbytes]
        if not rows:
            return []
        mat = np.frombuffer(b"".join(r["embedding"] for r in rows), dtype=np.float32)
        mat = mat.reshape(len(rows), -1)
        scores = mat @ q / (np.linalg.norm(mat, axis=1) * qn + 1e-9)
        order = np.argsort(-scores)[:k]
        out = []
        for i in order:
            if scores[i] < min_score:
                break
            d = _row(rows[i])
            d["score"] = float(scores[i])
            out.append(d)
        return out

    def _keyword_search(self, query: str, k: int) -> list[dict]:
        words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2][:12]
        if not words:
            return []
        fts = " OR ".join(f'"{w}"' for w in words)
        with self._lock:
            rows = self.db.execute(
                "SELECT m.* FROM memories_fts f JOIN memories m ON m.id=f.rowid "
                "WHERE memories_fts MATCH ? ORDER BY bm25(memories_fts) LIMIT ?",
                (fts, k),
            ).fetchall()
        return [_row(r) for r in rows]

    def is_duplicate(self, embedding: list[float] | None, content: str,
                     threshold: float = 0.92) -> bool:
        if embedding:
            hits = self._vector_search(embedding, 1, threshold)
            return bool(hits)
        with self._lock:
            row = self.db.execute(
                "SELECT 1 FROM memories WHERE lower(content)=lower(?)", (content,)
            ).fetchone()
        return row is not None
