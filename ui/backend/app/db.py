"""SQLite data model and repository helpers (append-only events table as truth)."""

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from .config import DB_PATH, ensure_data_dirs

_DB_LOCK = threading.RLock()

_DEFAULT_SETTINGS: Dict[str, Any] = {
    "blind_mode": True,
    "engine_mode": "local",  # "local" | "docker"
    "docker_image": "submission",
    "no_model": False,
    "workers": 2,
    "lan_enabled": False,
    "ollama_enabled": False,  # strictly off by default
    "ollama_model": "qwen2.5:3b",
    "retention_days": 30,
}

_SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source_filename TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    parsed_requirements TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS candidates (
    id TEXT PRIMARY KEY,
    display_label TEXT NOT NULL,
    real_name TEXT,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS uploads (
    id TEXT PRIMARY KEY,
    candidate_id TEXT,
    kind TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidates(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS interviews (
    id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    engine_mode TEXT NOT NULL DEFAULT 'local',
    engine_version TEXT,
    model_hash TEXT,
    answer_source TEXT NOT NULL DEFAULT 'human',
    simulated INTEGER NOT NULL DEFAULT 0,
    portal_token TEXT,
    start_params_json TEXT NOT NULL DEFAULT '{}',
    brief_json TEXT,
    notes_json TEXT,
    stop_reason TEXT,
    error_message TEXT,
    question_count INTEGER NOT NULL DEFAULT 0,
    started_at REAL,
    finished_at REAL,
    created_at REAL NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidates(id) ON DELETE CASCADE,
    FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    interview_id TEXT NOT NULL,
    sequence_number INTEGER NOT NULL,
    type TEXT NOT NULL,
    origin TEXT,
    request_json TEXT NOT NULL,
    reply_json TEXT NOT NULL,
    elapsed_ms REAL NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(interview_id, sequence_number),
    FOREIGN KEY(interview_id) REFERENCES interviews(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS reports (
    interview_id TEXT PRIMARY KEY,
    report_json TEXT NOT NULL,
    validation_errors_json TEXT NOT NULL DEFAULT '[]',
    replay_checksum TEXT NOT NULL,
    created_at REAL NOT NULL,
    FOREIGN KEY(interview_id) REFERENCES interviews(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS rankings (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    interview_ids TEXT NOT NULL,
    ranking_json TEXT NOT NULL,
    reproducible_ok INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lab_runs (
    id TEXT PRIMARY KEY,
    suite_name TEXT NOT NULL,
    candidate_label TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""


def _connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    ensure_data_dirs()
    conn = sqlite3.connect(str(db_path or DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Optional[Path] = None) -> None:
    """Initialize SQLite schema and seed default settings."""
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            conn.executescript(_SCHEMA_SQL)
            for k, v in _DEFAULT_SETTINGS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings(key, value_json) VALUES (?, ?)",
                    (k, json.dumps(v)),
                )
            conn.commit()
        finally:
            conn.close()


@contextmanager
def get_conn(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    """Thread-safe SQLite connection context."""
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex[:12]
    return f"{prefix}_{raw}" if prefix else raw


def next_candidate_label(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT COUNT(*) AS cnt FROM candidates").fetchone()
    idx = int(row["cnt"] if row else 0) + 1
    while True:
        label = f"Candidate {idx:03d}"
        exists = conn.execute("SELECT 1 FROM candidates WHERE display_label = ?", (label,)).fetchone()
        if not exists:
            return label
        idx += 1


def get_all_settings(conn: sqlite3.Connection) -> Dict[str, Any]:
    out = dict(_DEFAULT_SETTINGS)
    for row in conn.execute("SELECT key, value_json FROM settings").fetchall():
        try:
            out[row["key"]] = json.loads(row["value_json"])
        except Exception:
            pass
    return out


def update_settings(conn: sqlite3.Connection, updates: Dict[str, Any]) -> Dict[str, Any]:
    for k, v in updates.items():
        if k in _DEFAULT_SETTINGS:
            conn.execute(
                "INSERT INTO settings(key, value_json) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (k, json.dumps(v)),
            )
    return get_all_settings(conn)


def append_event(
    conn: sqlite3.Connection,
    interview_id: str,
    event_type: str,
    request_obj: Any,
    reply_obj: Any,
    elapsed_ms: float,
    origin: Optional[str] = None,
) -> int:
    """Append one deterministic protocol event and return its sequence_number."""
    row = conn.execute(
        "SELECT COALESCE(MAX(sequence_number), 0) AS mx FROM events WHERE interview_id = ?",
        (interview_id,),
    ).fetchone()
    seq = int(row["mx"]) + 1
    conn.execute(
        """
        INSERT INTO events(id, interview_id, sequence_number, type, origin, request_json, reply_json, elapsed_ms, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            new_id("ev"),
            interview_id,
            seq,
            event_type,
            origin,
            json.dumps(request_obj, sort_keys=True, ensure_ascii=True),
            json.dumps(reply_obj, sort_keys=True, ensure_ascii=True),
            round(elapsed_ms, 3),
            time.time(),
        ),
    )
    return seq


def get_events(conn: sqlite3.Connection, interview_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM events WHERE interview_id = ? ORDER BY sequence_number ASC",
        (interview_id,),
    ).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        out.append({
            "id": r["id"],
            "sequence_number": r["sequence_number"],
            "type": r["type"],
            "origin": r["origin"],
            "request": json.loads(r["request_json"]),
            "reply": json.loads(r["reply_json"]),
            "elapsed_ms": r["elapsed_ms"],
            "created_at": r["created_at"],
        })
    return out
