"""Append-only SQLite protocol event store."""

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List

_EVENTS_SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    interview_id TEXT NOT NULL,
    sequence_number INTEGER NOT NULL,
    method TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT 'engine',
    request_json TEXT NOT NULL,
    reply_json TEXT NOT NULL,
    elapsed_ms REAL NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(interview_id, sequence_number)
);

CREATE INDEX IF NOT EXISTS idx_events_interview_seq ON events(interview_id, sequence_number);
"""


def canonical_hash(obj: Any) -> str:
    payload = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class EventStore:
    """Thread-safe append-only SQLite event log per interview."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(_EVENTS_SCHEMA)
                conn.commit()
            finally:
                conn.close()

    @contextmanager
    def _conn_ctx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self._connect()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def append(
        self,
        interview_id: str,
        method: str,
        request_obj: Any,
        reply_obj: Any,
        elapsed_ms: float,
        origin: str = "engine",
    ) -> int:
        """Append one protocol call atomically and return sequence_number."""
        with self._conn_ctx() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(sequence_number), 0) AS mx FROM events WHERE interview_id = ?",
                (interview_id,),
            ).fetchone()
            seq = int(row["mx"]) + 1 if row else 1
            conn.execute(
                """
                INSERT INTO events(interview_id, sequence_number, method, origin, request_json, reply_json, elapsed_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    interview_id,
                    seq,
                    method,
                    origin,
                    json.dumps(request_obj, sort_keys=True, ensure_ascii=True),
                    json.dumps(reply_obj, sort_keys=True, ensure_ascii=True),
                    round(float(elapsed_ms), 3),
                    time.time(),
                ),
            )
            return seq

    def list_events(self, interview_id: str) -> List[Dict[str, Any]]:
        with self._conn_ctx() as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE interview_id = ? ORDER BY sequence_number ASC",
                (interview_id,),
            ).fetchall()
        return [
            {
                "sequence_number": int(r["sequence_number"]),
                "method": str(r["method"]),
                "origin": str(r["origin"]),
                "request": json.loads(r["request_json"]),
                "reply": json.loads(r["reply_json"]),
                "elapsed_ms": float(r["elapsed_ms"]),
                "created_at": float(r["created_at"]),
            }
            for r in rows
        ]
