"""SQLite state and persistence layer for the AI Interviewer platform."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from orchestrator.events import EventStore

_PLATFORM_SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    family TEXT NOT NULL,
    seniority TEXT NOT NULL,
    technologies_json TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    sha256 TEXT NOT NULL,
    source_path TEXT NOT NULL DEFAULT '',
    markdown_text TEXT NOT NULL,
    requirements_json TEXT NOT NULL,
    is_custom INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS batches (
    batch_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    job_sha256 TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'copilot',
    status TEXT NOT NULL DEFAULT 'queued',
    settings_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS candidates (
    candidate_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES batches(batch_id) ON DELETE CASCADE,
    candidate_label TEXT NOT NULL,
    resume_sha256 TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'Ingested',
    profile_json TEXT,
    repos_json TEXT,
    build_results_json TEXT,
    brief_json TEXT,
    screening_signals_json TEXT,
    priority_json TEXT,
    cache_key TEXT,
    from_cache INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    error_stage TEXT,
    manual_override INTEGER NOT NULL DEFAULT 0,
    needs_ocr INTEGER NOT NULL DEFAULT 0,
    deleted_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(batch_id, resume_sha256)
);
CREATE INDEX IF NOT EXISTS idx_candidates_batch_sha ON candidates(batch_id, resume_sha256);

CREATE TABLE IF NOT EXISTS uploads (
    upload_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES batches(batch_id) ON DELETE CASCADE,
    candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    original_filename_quarantined TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    companion_pdf_path TEXT,
    sample_build_results_json TEXT,
    file_kind TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    resume_sha256 TEXT NOT NULL,
    upload_order INTEGER NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS candidate_identities (
    resume_sha256 TEXT PRIMARY KEY,
    name TEXT,
    email TEXT,
    phone TEXT,
    extracted_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS pipeline_stages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL REFERENCES batches(batch_id) ON DELETE CASCADE,
    candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    stage TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    started_at REAL,
    finished_at REAL,
    elapsed_ms REAL,
    UNIQUE(candidate_id, stage)
);
CREATE INDEX IF NOT EXISTS idx_stages_batch_stage ON pipeline_stages(batch_id, stage, status);

CREATE TABLE IF NOT EXISTS interviews (
    interview_id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    batch_id TEXT NOT NULL REFERENCES batches(batch_id) ON DELETE CASCADE,
    job_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'not_started',
    question_count INTEGER NOT NULL DEFAULT 0,
    max_questions INTEGER NOT NULL DEFAULT 10,
    current_suggestion_json TEXT,
    latest_notes_json TEXT,
    last_feedback_json TEXT,
    portal_token TEXT,
    portal_expires_at REAL,
    answer_source TEXT NOT NULL DEFAULT 'human',
    simulated_flag INTEGER NOT NULL DEFAULT 0,
    transcript_json TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_interviews_candidate ON interviews(candidate_id);

CREATE TABLE IF NOT EXISTS reports (
    report_id TEXT PRIMARY KEY,
    interview_id TEXT NOT NULL UNIQUE REFERENCES interviews(interview_id) ON DELETE CASCADE,
    candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    batch_id TEXT NOT NULL REFERENCES batches(batch_id) ON DELETE CASCADE,
    job_id TEXT NOT NULL,
    verdict TEXT NOT NULL,
    summary TEXT NOT NULL,
    report_json TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS rankings (
    ranking_id TEXT PRIMARY KEY,
    batch_id TEXT,
    job_id TEXT NOT NULL,
    job_sha256 TEXT NOT NULL,
    interview_ids_json TEXT NOT NULL,
    ranking_json TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS overrides (
    override_id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    actor TEXT NOT NULL,
    field_path TEXT NOT NULL,
    old_value_json TEXT,
    new_value_json TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS prepare_cache (
    cache_key TEXT PRIMARY KEY,
    resume_sha256 TEXT NOT NULL,
    job_sha256 TEXT NOT NULL,
    repo_head_shas_json TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    settings_hash TEXT NOT NULL,
    profile_json TEXT NOT NULL,
    repos_json TEXT NOT NULL,
    build_results_json TEXT NOT NULL,
    brief_json TEXT,
    screening_signals_json TEXT,
    priority_json TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cache_lookup ON prepare_cache(resume_sha256, job_sha256, engine_version, settings_hash);
"""


def _json_dumps(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def deterministic_candidate_id(batch_id: str, resume_sha256: str) -> str:
    return hashlib.sha256(f"{batch_id}:{resume_sha256}".encode("utf-8")).hexdigest()[:16]


class PlatformDB:
    """Thread-safe SQLite database holding all platform state and protocol events."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.event_store = EventStore(self.db_path)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(_PLATFORM_SCHEMA)
                conn.commit()
            finally:
                conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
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

    # ---- Settings ----
    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.transaction() as conn:
            row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
            if row is None:
                return default
            return json.loads(str(row["value_json"]))

    def set_setting(self, key: str, value: Any) -> None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO settings(key, value_json, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                (key, _json_dumps(value), now),
            )

    def get_all_settings(self) -> Dict[str, Any]:
        with self.transaction() as conn:
            rows = conn.execute("SELECT key, value_json FROM settings ORDER BY key").fetchall()
            return {str(r["key"]): json.loads(str(r["value_json"])) for r in rows}

    # ---- Jobs ----
    def upsert_job(self, job: Dict[str, Any]) -> None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO jobs(
                    job_id, title, family, seniority, technologies_json, version, sha256,
                    source_path, markdown_text, requirements_json, is_custom, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    title = excluded.title,
                    family = excluded.family,
                    seniority = excluded.seniority,
                    technologies_json = excluded.technologies_json,
                    version = excluded.version,
                    sha256 = excluded.sha256,
                    source_path = excluded.source_path,
                    markdown_text = excluded.markdown_text,
                    requirements_json = excluded.requirements_json,
                    is_custom = excluded.is_custom,
                    updated_at = excluded.updated_at
                """,
                (
                    str(job["job_id"]),
                    str(job["title"]),
                    str(job["family"]),
                    str(job["seniority"]),
                    _json_dumps(job.get("technologies", [])),
                    int(job.get("version", 1)),
                    str(job["sha256"]),
                    str(job.get("source_path", "")),
                    str(job.get("markdown_text", "")),
                    _json_dumps(job.get("requirements", [])),
                    1 if job.get("is_custom") else 0,
                    float(job.get("created_at", now)),
                    now,
                ),
            )

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._row_to_job(row) if row else None

    def list_jobs(self) -> List[Dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY family, seniority, job_id").fetchall()
            return [self._row_to_job(r) for r in rows]

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "job_id": str(row["job_id"]),
            "title": str(row["title"]),
            "family": str(row["family"]),
            "seniority": str(row["seniority"]),
            "technologies": json.loads(str(row["technologies_json"])),
            "version": int(row["version"]),
            "sha256": str(row["sha256"]),
            "source_path": str(row["source_path"]),
            "markdown_text": str(row["markdown_text"]),
            "requirements": json.loads(str(row["requirements_json"])),
            "is_custom": bool(row["is_custom"]),
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    # ---- Batches & Candidates & Uploads ----
    def create_batch(
        self,
        batch_id: str,
        job_id: str,
        job_sha256: str,
        mode: str = "copilot",
        settings: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO batches(batch_id, job_id, job_sha256, mode, status, settings_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'queued', ?, ?, ?)
                """,
                (batch_id, job_id, job_sha256, mode, _json_dumps(settings or {}), now, now),
            )
        batch = self.get_batch(batch_id)
        assert batch is not None
        return batch

    def update_batch_status(self, batch_id: str, status: str) -> None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                "UPDATE batches SET status = ?, updated_at = ? WHERE batch_id = ?",
                (status, now, batch_id),
            )

    def get_batch(self, batch_id: str) -> Optional[Dict[str, Any]]:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
            if not row:
                return None
            return {
                "batch_id": str(row["batch_id"]),
                "job_id": str(row["job_id"]),
                "job_sha256": str(row["job_sha256"]),
                "mode": str(row["mode"]),
                "status": str(row["status"]),
                "settings": json.loads(str(row["settings_json"])),
                "created_at": float(row["created_at"]),
                "updated_at": float(row["updated_at"]),
            }

    def list_batches(self) -> List[Dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute("SELECT * FROM batches ORDER BY created_at DESC").fetchall()
            out: List[Dict[str, Any]] = []
            for row in rows:
                out.append(
                    {
                        "batch_id": str(row["batch_id"]),
                        "job_id": str(row["job_id"]),
                        "job_sha256": str(row["job_sha256"]),
                        "mode": str(row["mode"]),
                        "status": str(row["status"]),
                        "settings": json.loads(str(row["settings_json"])),
                        "created_at": float(row["created_at"]),
                        "updated_at": float(row["updated_at"]),
                    }
                )
            return out

    def add_batch_uploads(
        self,
        batch_id: str,
        items: List[Dict[str, Any]],
        stages: Tuple[str, ...],
    ) -> List[Dict[str, Any]]:
        """Insert uploads and deterministic SHA-ordered candidates for a batch.

        `items` dicts contain: resume_sha256, stored_path, file_kind, byte_size, original_filename.
        Candidate labels and order are strictly assigned by sorting unique resume_sha256,
        completely independent of upload order or filenames.
        """
        now = time.time()
        unique_by_sha: Dict[str, Tuple[int, Dict[str, Any]]] = {}
        for idx, item in enumerate(items):
            sha = str(item["resume_sha256"])
            if sha not in unique_by_sha:
                unique_by_sha[sha] = (idx, item)

        sorted_shas = sorted(unique_by_sha.keys())
        created_candidates: List[Dict[str, Any]] = []
        with self.transaction() as conn:
            existing_rows = conn.execute(
                "SELECT resume_sha256 FROM candidates WHERE batch_id = ?", (batch_id,)
            ).fetchall()
            existing_shas = {str(r["resume_sha256"]) for r in existing_rows}
            base_idx = len(existing_shas)
            new_shas = [s for s in sorted_shas if s not in existing_shas]
            # Reassign deterministic labels across all batch candidates sorted by resume_sha256
            all_shas = sorted(existing_shas | set(new_shas))
            label_map = {s: f"Candidate {i + 1:03d}" for i, s in enumerate(all_shas)}

            for sha in existing_shas:
                conn.execute(
                    "UPDATE candidates SET candidate_label = ? WHERE batch_id = ? AND resume_sha256 = ?",
                    (label_map[sha], batch_id, sha),
                )

            for sha in new_shas:
                upload_order, item = unique_by_sha[sha]
                cid = deterministic_candidate_id(batch_id, sha)
                label = label_map[sha]
                conn.execute(
                    """
                    INSERT INTO candidates(
                        candidate_id, batch_id, candidate_label, resume_sha256,
                        state, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'Ingested', ?, ?)
                    """,
                    (cid, batch_id, label, sha, now, now),
                )
                uid = hashlib.sha256(f"{cid}:upload:{base_idx}:{upload_order}".encode("utf-8")).hexdigest()[:16]
                conn.execute(
                    """
                    INSERT INTO uploads(
                        upload_id, batch_id, candidate_id, original_filename_quarantined,
                        stored_path, companion_pdf_path, sample_build_results_json,
                        file_kind, byte_size, resume_sha256, upload_order, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uid,
                        batch_id,
                        cid,
                        str(item.get("original_filename", "resume")),
                        str(item["stored_path"]),
                        item.get("companion_pdf_path"),
                        _json_dumps(item["sample_build_results"]) if item.get("sample_build_results") is not None else None,
                        str(item.get("file_kind", "txt")),
                        int(item.get("byte_size", 0)),
                        sha,
                        upload_order,
                        now,
                    ),
                )
                for st in stages:
                    conn.execute(
                        """
                        INSERT INTO pipeline_stages(batch_id, candidate_id, stage, status, attempts)
                        VALUES (?, ?, ?, 'pending', 0)
                        """,
                        (batch_id, cid, st),
                    )
                created_candidates.append(
                    {
                        "candidate_id": cid,
                        "candidate_label": label,
                        "resume_sha256": sha,
                        "state": "Ingested",
                    }
                )
        return created_candidates

    def list_candidates(self, batch_id: str, include_deleted: bool = False) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM candidates WHERE batch_id = ?"
        if not include_deleted:
            sql += " AND deleted_at IS NULL"
        sql += " ORDER BY resume_sha256 ASC"
        with self.transaction() as conn:
            rows = conn.execute(sql, (batch_id,)).fetchall()
            return [self._row_to_candidate(r) for r in rows]

    def get_candidate(self, candidate_id: str) -> Optional[Dict[str, Any]]:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM candidates WHERE candidate_id = ?", (candidate_id,)).fetchone()
            return self._row_to_candidate(row) if row else None

    def get_candidate_upload(self, candidate_id: str) -> Optional[Dict[str, Any]]:
        """Return non-quarantined storage metadata (never passes original filename downstream)."""
        with self.transaction() as conn:
            row = conn.execute(
                """
                SELECT upload_id, stored_path, companion_pdf_path, sample_build_results_json,
                       file_kind, byte_size, resume_sha256
                FROM uploads WHERE candidate_id = ?
                """,
                (candidate_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "upload_id": str(row["upload_id"]),
                "stored_path": str(row["stored_path"]),
                "companion_pdf_path": str(row["companion_pdf_path"]) if row["companion_pdf_path"] else None,
                "sample_build_results": (
                    json.loads(str(row["sample_build_results_json"]))
                    if row["sample_build_results_json"]
                    else None
                ),
                "file_kind": str(row["file_kind"]),
                "byte_size": int(row["byte_size"]),
                "resume_sha256": str(row["resume_sha256"]),
            }

    @staticmethod
    def _row_to_candidate(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "candidate_id": str(row["candidate_id"]),
            "batch_id": str(row["batch_id"]),
            "candidate_label": str(row["candidate_label"]),
            "resume_sha256": str(row["resume_sha256"]),
            "state": str(row["state"]),
            "profile": json.loads(str(row["profile_json"])) if row["profile_json"] else None,
            "repos": json.loads(str(row["repos_json"])) if row["repos_json"] else None,
            "build_results": json.loads(str(row["build_results_json"])) if row["build_results_json"] else None,
            "brief": json.loads(str(row["brief_json"])) if row["brief_json"] else None,
            "screening_signals": json.loads(str(row["screening_signals_json"])) if row["screening_signals_json"] else None,
            "priority": json.loads(str(row["priority_json"])) if row["priority_json"] else None,
            "cache_key": str(row["cache_key"]) if row["cache_key"] else None,
            "from_cache": bool(row["from_cache"]),
            "error_message": str(row["error_message"]) if row["error_message"] else None,
            "error_stage": str(row["error_stage"]) if row["error_stage"] else None,
            "manual_override": bool(row["manual_override"]),
            "needs_ocr": bool(row["needs_ocr"]),
            "deleted_at": float(row["deleted_at"]) if row["deleted_at"] is not None else None,
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    def update_candidate_fields(self, candidate_id: str, **fields: Any) -> None:
        now = time.time()
        json_cols = {
            "profile": "profile_json",
            "repos": "repos_json",
            "build_results": "build_results_json",
            "brief": "brief_json",
            "screening_signals": "screening_signals_json",
            "priority": "priority_json",
        }
        assignments: List[str] = ["updated_at = ?"]
        values: List[Any] = [now]
        for k, v in fields.items():
            if k in json_cols:
                assignments.append(f"{json_cols[k]} = ?")
                values.append(_json_dumps(v) if v is not None else None)
            elif k in {"state", "cache_key", "error_message", "error_stage"}:
                assignments.append(f"{k} = ?")
                values.append(v)
            elif k in {"from_cache", "manual_override", "needs_ocr"}:
                assignments.append(f"{k} = ?")
                values.append(1 if v else 0)
        values.append(candidate_id)
        with self.transaction() as conn:
            conn.execute(f"UPDATE candidates SET {', '.join(assignments)} WHERE candidate_id = ?", tuple(values))

    def save_quarantined_identity(self, resume_sha256: str, name: Optional[str], email: Optional[str], phone: Optional[str]) -> None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO candidate_identities(resume_sha256, name, email, phone, extracted_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(resume_sha256) DO UPDATE SET
                    name = excluded.name, email = excluded.email, phone = excluded.phone, extracted_at = excluded.extracted_at
                """,
                (resume_sha256, name, email, phone, now),
            )

    def get_quarantined_identity(self, resume_sha256: str) -> Optional[Dict[str, Optional[str]]]:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT name, email, phone FROM candidate_identities WHERE resume_sha256 = ?",
                (resume_sha256,),
            ).fetchone()
            if not row:
                return None
            return {
                "name": str(row["name"]) if row["name"] else None,
                "email": str(row["email"]) if row["email"] else None,
                "phone": str(row["phone"]) if row["phone"] else None,
            }

    def soft_delete_candidate(self, candidate_id: str) -> None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                "UPDATE candidates SET deleted_at = ?, updated_at = ? WHERE candidate_id = ?",
                (now, now, candidate_id),
            )

    # ---- Pipeline stages ----
    def set_stage_status(
        self,
        candidate_id: str,
        stage: str,
        status: str,
        *,
        attempts: Optional[int] = None,
        error_message: Optional[str] = None,
        elapsed_ms: Optional[float] = None,
    ) -> None:
        now = time.time()
        with self.transaction() as conn:
            sets = ["status = ?"]
            vals: List[Any] = [status]
            if attempts is not None:
                sets.append("attempts = ?")
                vals.append(attempts)
            if error_message is not None or status in ("pending", "running", "completed"):
                sets.append("error_message = ?")
                vals.append(error_message)
            if status == "running":
                sets.append("started_at = ?")
                vals.append(now)
            if status in ("completed", "failed", "cancelled", "skipped"):
                sets.append("finished_at = ?")
                vals.append(now)
            if elapsed_ms is not None:
                sets.append("elapsed_ms = ?")
                vals.append(elapsed_ms)
            vals.extend([candidate_id, stage])
            conn.execute(
                f"UPDATE pipeline_stages SET {', '.join(sets)} WHERE candidate_id = ? AND stage = ?",
                tuple(vals),
            )

    def get_candidate_stages(self, candidate_id: str) -> List[Dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM pipeline_stages WHERE candidate_id = ? ORDER BY id ASC",
                (candidate_id,),
            ).fetchall()
            return [
                {
                    "stage": str(r["stage"]),
                    "status": str(r["status"]),
                    "attempts": int(r["attempts"]),
                    "error_message": str(r["error_message"]) if r["error_message"] else None,
                    "elapsed_ms": float(r["elapsed_ms"]) if r["elapsed_ms"] is not None else None,
                }
                for r in rows
            ]

    def get_batch_stage_summary(self, batch_id: str) -> Dict[str, Any]:
        with self.transaction() as conn:
            cand_rows = conn.execute(
                "SELECT state, COUNT(*) AS cnt FROM candidates WHERE batch_id = ? AND deleted_at IS NULL GROUP BY state",
                (batch_id,),
            ).fetchall()
            stage_rows = conn.execute(
                "SELECT stage, status, COUNT(*) AS cnt FROM pipeline_stages WHERE batch_id = ? GROUP BY stage, status",
                (batch_id,),
            ).fetchall()
            return {
                "states": {str(r["state"]): int(r["cnt"]) for r in cand_rows},
                "stages": [
                    {"stage": str(r["stage"]), "status": str(r["status"]), "count": int(r["cnt"])}
                    for r in stage_rows
                ],
            }

    def reset_interrupted_running_stages(self) -> int:
        """Recover cleanly from process crash/kill: reset any stuck 'running' stage to 'pending'."""
        now = time.time()
        with self.transaction() as conn:
            cur = conn.execute(
                "UPDATE pipeline_stages SET status = 'pending', error_message = NULL WHERE status = 'running'"
            )
            conn.execute(
                "UPDATE batches SET status = 'paused', updated_at = ? WHERE status = 'running'",
                (now,),
            )
            return cur.rowcount

    # ---- Prepare Cache ----
    def lookup_prepare_cache(self, cache_key: str) -> Optional[Dict[str, Any]]:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM prepare_cache WHERE cache_key = ?", (cache_key,)).fetchone()
            if not row:
                return None
            return {
                "cache_key": str(row["cache_key"]),
                "resume_sha256": str(row["resume_sha256"]),
                "job_sha256": str(row["job_sha256"]),
                "repo_head_shas": json.loads(str(row["repo_head_shas_json"])),
                "engine_version": str(row["engine_version"]),
                "settings_hash": str(row["settings_hash"]),
                "profile": json.loads(str(row["profile_json"])),
                "repos": json.loads(str(row["repos_json"])),
                "build_results": json.loads(str(row["build_results_json"])),
                "brief": json.loads(str(row["brief_json"])) if row["brief_json"] else None,
                "screening_signals": json.loads(str(row["screening_signals_json"])) if row["screening_signals_json"] else None,
                "priority": json.loads(str(row["priority_json"])) if row["priority_json"] else None,
            }

    def store_prepare_cache(self, entry: Dict[str, Any]) -> None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO prepare_cache(
                    cache_key, resume_sha256, job_sha256, repo_head_shas_json,
                    engine_version, settings_hash, profile_json, repos_json,
                    build_results_json, brief_json, screening_signals_json, priority_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    brief_json = excluded.brief_json,
                    screening_signals_json = excluded.screening_signals_json,
                    priority_json = excluded.priority_json,
                    created_at = excluded.created_at
                """,
                (
                    str(entry["cache_key"]),
                    str(entry["resume_sha256"]),
                    str(entry["job_sha256"]),
                    _json_dumps(entry["repo_head_shas"]),
                    str(entry["engine_version"]),
                    str(entry["settings_hash"]),
                    _json_dumps(entry["profile"]),
                    _json_dumps(entry["repos"]),
                    _json_dumps(entry["build_results"]),
                    _json_dumps(entry["brief"]) if entry.get("brief") is not None else None,
                    _json_dumps(entry["screening_signals"]) if entry.get("screening_signals") is not None else None,
                    _json_dumps(entry["priority"]) if entry.get("priority") is not None else None,
                    now,
                ),
            )

    # ---- Overrides ----
    def record_override(
        self,
        override_id: str,
        candidate_id: str,
        actor: str,
        field_path: str,
        old_value: Any,
        new_value: Any,
        reason: str = "",
    ) -> None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO overrides(override_id, candidate_id, actor, field_path, old_value_json, new_value_json, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (override_id, candidate_id, actor, field_path, _json_dumps(old_value), _json_dumps(new_value), reason, now),
            )
            conn.execute(
                "UPDATE candidates SET manual_override = 1, updated_at = ? WHERE candidate_id = ?",
                (now, candidate_id),
            )

    def list_overrides(self, candidate_id: str) -> List[Dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM overrides WHERE candidate_id = ? ORDER BY created_at ASC",
                (candidate_id,),
            ).fetchall()
            return [
                {
                    "override_id": str(r["override_id"]),
                    "candidate_id": str(r["candidate_id"]),
                    "actor": str(r["actor"]),
                    "field_path": str(r["field_path"]),
                    "old_value": json.loads(str(r["old_value_json"])) if r["old_value_json"] else None,
                    "new_value": json.loads(str(r["new_value_json"])),
                    "reason": str(r["reason"]),
                    "created_at": float(r["created_at"]),
                }
                for r in rows
            ]

    # ---- Interviews & Reports & Rankings ----
    def upsert_interview(self, interview: Dict[str, Any]) -> None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO interviews(
                    interview_id, candidate_id, batch_id, job_id, mode, status,
                    question_count, max_questions, current_suggestion_json, latest_notes_json,
                    last_feedback_json, portal_token, portal_expires_at, answer_source,
                    simulated_flag, transcript_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(interview_id) DO UPDATE SET
                    status = excluded.status,
                    question_count = excluded.question_count,
                    current_suggestion_json = excluded.current_suggestion_json,
                    latest_notes_json = excluded.latest_notes_json,
                    last_feedback_json = excluded.last_feedback_json,
                    portal_token = excluded.portal_token,
                    portal_expires_at = excluded.portal_expires_at,
                    answer_source = excluded.answer_source,
                    simulated_flag = excluded.simulated_flag,
                    transcript_json = excluded.transcript_json,
                    updated_at = excluded.updated_at
                """,
                (
                    str(interview["interview_id"]),
                    str(interview["candidate_id"]),
                    str(interview["batch_id"]),
                    str(interview["job_id"]),
                    str(interview["mode"]),
                    str(interview.get("status", "in_progress")),
                    int(interview.get("question_count", 0)),
                    int(interview.get("max_questions", 10)),
                    _json_dumps(interview["current_suggestion"]) if interview.get("current_suggestion") is not None else None,
                    _json_dumps(interview["latest_notes"]) if interview.get("latest_notes") is not None else None,
                    _json_dumps(interview["last_feedback"]) if interview.get("last_feedback") is not None else None,
                    interview.get("portal_token"),
                    interview.get("portal_expires_at"),
                    str(interview.get("answer_source", "human")),
                    1 if interview.get("simulated_flag") else 0,
                    _json_dumps(interview.get("transcript", [])),
                    float(interview.get("created_at", now)),
                    now,
                ),
            )

    def get_interview(self, interview_id: str) -> Optional[Dict[str, Any]]:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM interviews WHERE interview_id = ?", (interview_id,)).fetchone()
            return self._row_to_interview(row) if row else None

    def get_interview_by_token(self, token: str) -> Optional[Dict[str, Any]]:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM interviews WHERE portal_token = ?", (token,)).fetchone()
            return self._row_to_interview(row) if row else None

    def list_interviews(self, batch_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.transaction() as conn:
            if batch_id:
                rows = conn.execute(
                    "SELECT * FROM interviews WHERE batch_id = ? ORDER BY created_at DESC",
                    (batch_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM interviews ORDER BY created_at DESC").fetchall()
            return [self._row_to_interview(r) for r in rows]

    @staticmethod
    def _row_to_interview(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "interview_id": str(row["interview_id"]),
            "candidate_id": str(row["candidate_id"]),
            "batch_id": str(row["batch_id"]),
            "job_id": str(row["job_id"]),
            "mode": str(row["mode"]),
            "status": str(row["status"]),
            "question_count": int(row["question_count"]),
            "max_questions": int(row["max_questions"]),
            "current_suggestion": json.loads(str(row["current_suggestion_json"])) if row["current_suggestion_json"] else None,
            "latest_notes": json.loads(str(row["latest_notes_json"])) if row["latest_notes_json"] else None,
            "last_feedback": json.loads(str(row["last_feedback_json"])) if row["last_feedback_json"] else None,
            "portal_token": str(row["portal_token"]) if row["portal_token"] else None,
            "portal_expires_at": float(row["portal_expires_at"]) if row["portal_expires_at"] is not None else None,
            "answer_source": str(row["answer_source"]),
            "simulated_flag": bool(row["simulated_flag"]),
            "transcript": json.loads(str(row["transcript_json"])),
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    def save_report(self, report: Dict[str, Any]) -> None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO reports(report_id, interview_id, candidate_id, batch_id, job_id, verdict, summary, report_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(interview_id) DO UPDATE SET
                    verdict = excluded.verdict,
                    summary = excluded.summary,
                    report_json = excluded.report_json,
                    created_at = excluded.created_at
                """,
                (
                    str(report["report_id"]),
                    str(report["interview_id"]),
                    str(report["candidate_id"]),
                    str(report["batch_id"]),
                    str(report["job_id"]),
                    str(report["verdict"]),
                    str(report["summary"]),
                    _json_dumps(report["report"]),
                    float(report.get("created_at", now)),
                ),
            )

    def get_report_for_interview(self, interview_id: str) -> Optional[Dict[str, Any]]:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM reports WHERE interview_id = ?", (interview_id,)).fetchone()
            return self._row_to_report(row) if row else None

    def get_report_for_candidate(self, candidate_id: str) -> Optional[Dict[str, Any]]:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM reports WHERE candidate_id = ? ORDER BY created_at DESC LIMIT 1",
                (candidate_id,),
            ).fetchone()
            return self._row_to_report(row) if row else None

    @staticmethod
    def _row_to_report(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "report_id": str(row["report_id"]),
            "interview_id": str(row["interview_id"]),
            "candidate_id": str(row["candidate_id"]),
            "batch_id": str(row["batch_id"]),
            "job_id": str(row["job_id"]),
            "verdict": str(row["verdict"]),
            "summary": str(row["summary"]),
            "report": json.loads(str(row["report_json"])),
            "created_at": float(row["created_at"]),
        }

    def save_ranking(self, ranking: Dict[str, Any]) -> None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO rankings(ranking_id, batch_id, job_id, job_sha256, interview_ids_json, ranking_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ranking_id) DO UPDATE SET ranking_json = excluded.ranking_json, created_at = excluded.created_at
                """,
                (
                    str(ranking["ranking_id"]),
                    ranking.get("batch_id"),
                    str(ranking["job_id"]),
                    str(ranking["job_sha256"]),
                    _json_dumps(ranking["interview_ids"]),
                    _json_dumps(ranking["ranking"]),
                    float(ranking.get("created_at", now)),
                ),
            )

    def get_latest_ranking(self, job_id: str, batch_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self.transaction() as conn:
            if batch_id:
                row = conn.execute(
                    "SELECT * FROM rankings WHERE job_id = ? AND batch_id = ? ORDER BY created_at DESC LIMIT 1",
                    (job_id, batch_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM rankings WHERE job_id = ? ORDER BY created_at DESC LIMIT 1",
                    (job_id,),
                ).fetchone()
            if not row:
                return None
            return {
                "ranking_id": str(row["ranking_id"]),
                "batch_id": str(row["batch_id"]) if row["batch_id"] else None,
                "job_id": str(row["job_id"]),
                "job_sha256": str(row["job_sha256"]),
                "interview_ids": json.loads(str(row["interview_ids_json"])),
                "ranking": json.loads(str(row["ranking_json"])),
                "created_at": float(row["created_at"]),
            }
