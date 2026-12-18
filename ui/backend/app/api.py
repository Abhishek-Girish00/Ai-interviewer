"""FastAPI routes, SSE streams, protocol enforcement, AI-only drivers, portal, ranking, and exports."""

import asyncio
import copy
import csv
import hashlib
import io
import json
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from .config import (
    APP_VERSION,
    MAX_CANDIDATE_TOTAL_BYTES,
    MAX_QUESTIONS,
    MAX_TEXT_INPUT_CHARS,
    MAX_UPLOAD_FILE_BYTES,
    STARTER_KIT_ROOT,
    SUBMISSION_ROOT,
    WORKSPACES_DIR,
    write_ui_log,
)
from .db import append_event, get_all_settings, get_conn, get_events, new_id, next_candidate_label, update_settings
from .engine_client import EngineError, canonical_json_hash, engine_manager
from .evidence import resolve_evidence
from .intake import (
    analyze_resume_preview,
    extract_resume_pdf_text,
    match_projects_to_repos,
    parse_jd_requirements,
    prepare_interview_workspace,
    run_isolated_sandbox_build,
)
from .security import (
    UploadValidationError,
    ingest_repository_source,
    sanitize_engine_text,
    store_content_addressed_blob,
    verify_magic_bytes,
)
from .seed import seed_samples
from .validation import (
    build_turn_script_from_events,
    export_report_markdown,
    export_report_printable_html,
    generate_simulated_answer,
    validate_interview_transcript,
    validate_ranking_output,
)

router = APIRouter(prefix="/api")

_AUTO_CANCEL_FLAGS: Dict[str, threading.Event] = {}


# ---------------------------------------------------------------------------
# Pydantic request models
# ---------------------------------------------------------------------------

class JobCreateReq(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    markdown_text: str = Field(min_length=1)
    filename: str = "job_description.md"


class JDParseReq(BaseModel):
    markdown_text: str


class ResumePreviewReq(BaseModel):
    resume_text: str


class ProjectMatchReq(BaseModel):
    resume_projects: List[Dict[str, Any]]
    candidate_id: str


class CandidateCreateReq(BaseModel):
    real_name: Optional[str] = None
    display_label: Optional[str] = None


class InterviewCreateReq(BaseModel):
    candidate_id: str
    job_id: str
    mode: str = Field(pattern="^(copilot|ai_only)$")
    resume_text: Optional[str] = None
    projects: List[Dict[str, Any]] = Field(default_factory=list)
    build_results: List[Dict[str, Any]] = Field(default_factory=list)
    answer_source: str = "human"
    simulated: bool = False


class AskedReq(BaseModel):
    question_id: Optional[str] = None
    question_text: str
    origin: str = "suggested"


class RecordReq(BaseModel):
    raw_answer: str
    question_id: Optional[str] = None
    question_text: Optional[str] = None


class AiOnlyStepReq(BaseModel):
    answer: Optional[str] = None
    driver: str = "human"  # human | persona | script | ollama
    persona: str = "fluent"


class AiOnlyAutoReq(BaseModel):
    driver: str = "persona"  # persona | script | ollama
    persona: str = "fluent"
    script_answers: Optional[List[str]] = None
    max_turns: int = Field(default=MAX_QUESTIONS, ge=1, le=MAX_QUESTIONS)


class SandboxBuildReq(BaseModel):
    upload_id: str
    command: str
    allow_risky_sandbox: bool = False


class RankReq(BaseModel):
    job_id: str
    interview_ids: List[str] = Field(min_length=2)


class EvidenceResolveReq(BaseModel):
    interview_id: str
    kind: str
    repo: Optional[str] = None
    file: Optional[str] = None
    lines: Optional[List[int]] = None
    sha: Optional[str] = None
    quote: Optional[str] = None
    turn: Optional[int] = None


class SettingsPatchReq(BaseModel):
    blind_mode: Optional[bool] = None
    engine_mode: Optional[str] = None
    docker_image: Optional[str] = None
    no_model: Optional[bool] = None
    workers: Optional[int] = Field(default=None, ge=1, le=8)
    lan_enabled: Optional[bool] = None
    ollama_enabled: Optional[bool] = None
    ollama_model: Optional[str] = None
    retention_days: Optional[int] = Field(default=None, ge=1, le=3650)


class LabRunReq(BaseModel):
    suite: str = Field(pattern="^(scorers|attacks|redteam)$")


class PortalAnswerReq(BaseModel):
    answer: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_interview_or_404(interview_id: str) -> Dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT i.*, c.display_label, c.real_name, j.title AS job_title
            FROM interviews i
            JOIN candidates c ON c.id = i.candidate_id
            JOIN jobs j ON j.id = i.job_id
            WHERE i.id = ?
            """,
            (interview_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Interview '{interview_id}' not found.")
    return dict(row)


def _derive_protocol_state(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    started = False
    answered_count = 0
    pending_asked: Optional[Dict[str, Any]] = None
    last_suggestion: Optional[Dict[str, Any]] = None
    latest_notes: Optional[Dict[str, Any]] = None
    report_called = False

    for ev in events:
        t = ev["type"]
        if t == "start":
            started = True
        elif t == "suggest":
            last_suggestion = ev["reply"]
        elif t == "asked":
            pending_asked = {
                "question_text": ev["request"].get("question") or ev["request"].get("question_text"),
                "origin": ev.get("origin") or "suggested",
            }
            if last_suggestion and pending_asked["question_text"] == last_suggestion.get("question"):
                last_suggestion = None
        elif t == "record":
            answered_count += 1
            pending_asked = None
        elif t == "notes":
            latest_notes = ev["reply"]
        elif t == "report":
            report_called = True

    return {
        "started": started,
        "answered_count": answered_count,
        "pending_asked": pending_asked,
        "last_suggestion": last_suggestion,
        "latest_notes": latest_notes,
        "report_called": report_called,
    }


def _apply_blind_name(row_dict: Dict[str, Any], blind_mode: bool) -> Dict[str, Any]:
    out = dict(row_dict)
    if blind_mode:
        out["visible_name"] = out.get("display_label")
        out["real_name"] = None
    else:
        out["visible_name"] = out.get("real_name") or out.get("display_label")
    return out


# ---------------------------------------------------------------------------
# Health & Settings & Seeding
# ---------------------------------------------------------------------------

@router.get("/health")
def health() -> Dict[str, Any]:
    with get_conn() as conn:
        settings = get_all_settings(conn)
        cnt = conn.execute("SELECT COUNT(*) AS c FROM interviews").fetchone()["c"]
        latest_meta = conn.execute(
            "SELECT engine_version, model_hash FROM interviews WHERE engine_version IS NOT NULL ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
    return {
        "ok": True,
        "app_version": APP_VERSION,
        "engine_version": latest_meta["engine_version"] if latest_meta else None,
        "model_hash": latest_meta["model_hash"] if latest_meta else None,
        "settings": settings,
        "interview_count": cnt,
    }


@router.get("/settings")
def get_settings() -> Dict[str, Any]:
    with get_conn() as conn:
        return get_all_settings(conn)


@router.patch("/settings")
def patch_settings(req: SettingsPatchReq) -> Dict[str, Any]:
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    if "engine_mode" in updates and updates["engine_mode"] not in ("local", "docker"):
        raise HTTPException(status_code=400, detail="engine_mode must be 'local' or 'docker'.")
    with get_conn() as conn:
        return update_settings(conn, updates)


@router.post("/seed")
def seed_endpoint() -> Dict[str, Any]:
    return seed_samples()


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

@router.get("/jobs")
def list_jobs() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["parsed_requirements"] = json.loads(d["parsed_requirements"] or "{}")
        p = Path(d["stored_path"])
        d["markdown_text"] = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
        d.pop("stored_path", None)
        out.append(d)
    return out


@router.post("/jobs")
def create_job(req: JobCreateReq) -> Dict[str, Any]:
    clean_jd, modified, trunc_note = sanitize_engine_text(req.markdown_text)
    raw_bytes = clean_jd.encode("utf-8")
    try:
        verify_magic_bytes("job_description", req.filename, raw_bytes)
        blob_path, sha, _ = store_content_addressed_blob("job_description", req.filename, raw_bytes)
    except UploadValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    parsed = parse_jd_requirements(clean_jd)
    job_id = new_id("job")
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO jobs(id, title, source_filename, stored_path, parsed_requirements, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (job_id, req.title.strip(), req.filename, str(blob_path), json.dumps(parsed), time.time()),
        )
    return {
        "id": job_id,
        "title": req.title.strip(),
        "source_filename": req.filename,
        "sha256": sha,
        "parsed_requirements": parsed,
        "markdown_text": clean_jd,
        "sanitized_notice": trunc_note or ("Control characters removed from job description." if modified else None),
    }


@router.post("/jd/parse")
def parse_jd_preview(req: JDParseReq) -> Dict[str, Any]:
    clean_jd, _, _ = sanitize_engine_text(req.markdown_text)
    return parse_jd_requirements(clean_jd)


# ---------------------------------------------------------------------------
# Candidates & Secure Intake Uploads
# ---------------------------------------------------------------------------

@router.get("/candidates")
def list_candidates() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        settings = get_all_settings(conn)
        blind = bool(settings.get("blind_mode", True))
        cands = conn.execute("SELECT * FROM candidates ORDER BY created_at DESC").fetchall()
        uploads = conn.execute("SELECT id, candidate_id, kind, original_filename, sha256, size, meta_json, created_at FROM uploads").fetchall()
    up_map: Dict[str, List[Dict[str, Any]]] = {}
    for u in uploads:
        ud = dict(u)
        ud["meta"] = json.loads(ud.pop("meta_json", "{}") or "{}")
        up_map.setdefault(ud["candidate_id"], []).append(ud)
    out = []
    for c in cands:
        cd = _apply_blind_name(dict(c), blind)
        cd["uploads"] = up_map.get(cd["id"], [])
        out.append(cd)
    return out


@router.post("/candidates")
def create_candidate(req: CandidateCreateReq) -> Dict[str, Any]:
    cid = new_id("cand")
    with get_conn() as conn:
        settings = get_all_settings(conn)
        label = (req.display_label or "").strip() or next_candidate_label(conn)
        conn.execute(
            "INSERT INTO candidates(id, display_label, real_name, created_at) VALUES (?, ?, ?, ?)",
            (cid, label, req.real_name.strip() if req.real_name else None, time.time()),
        )
        row = dict(conn.execute("SELECT * FROM candidates WHERE id = ?", (cid,)).fetchone())
    return _apply_blind_name(row, bool(settings.get("blind_mode", True)))


@router.get("/candidates/{candidate_id}")
def get_candidate(candidate_id: str) -> Dict[str, Any]:
    with get_conn() as conn:
        settings = get_all_settings(conn)
        row = conn.execute("SELECT * FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Candidate not found.")
        ups = conn.execute(
            "SELECT id, candidate_id, kind, original_filename, sha256, size, meta_json, stored_path, created_at FROM uploads WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchall()
    res = _apply_blind_name(dict(row), bool(settings.get("blind_mode", True)))
    uploads_out = []
    resume_text = ""
    default_job_id = None
    for u in ups:
        ud = dict(u)
        meta = json.loads(ud.pop("meta_json", "{}") or "{}")
        ud["meta"] = meta
        sp = Path(ud.pop("stored_path", ""))
        if ud["kind"] == "resume_text" and sp.is_file():
            resume_text = sp.read_text(encoding="utf-8", errors="replace")
            if meta.get("default_job_id"):
                default_job_id = meta["default_job_id"]
        if ud["kind"] == "build_config" and meta.get("default_job_id") and not default_job_id:
            default_job_id = meta["default_job_id"]
        uploads_out.append(ud)
    res["uploads"] = uploads_out
    res["resume_text"] = resume_text
    res["default_job_id"] = default_job_id
    return res


@router.delete("/candidates/{candidate_id}")
def delete_candidate(candidate_id: str) -> Dict[str, Any]:
    with get_conn() as conn:
        exists = conn.execute("SELECT id FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="Candidate not found.")
        iids = [
            r["id"]
            for r in conn.execute("SELECT id FROM interviews WHERE candidate_id = ?", (candidate_id,)).fetchall()
        ]
    for iid in iids:
        engine_manager.close_interview(iid, graceful=False)
        ws = (WORKSPACES_DIR / iid).resolve()
        if ws.is_dir():
            shutil.rmtree(ws, ignore_errors=True)
    with get_conn() as conn:
        conn.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))
    write_ui_log("candidate_deleted", candidate_id=candidate_id, deleted_interviews=len(iids))
    return {"deleted": True, "candidate_id": candidate_id, "deleted_interviews": len(iids)}


@router.post("/candidates/{candidate_id}/uploads")
async def upload_candidate_artifact(
    candidate_id: str,
    kind: str = Form(...),
    repo_name: Optional[str] = Form(None),
    local_folder_path: Optional[str] = Form(None),
    branch: Optional[str] = Form("main"),
    text_content: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
) -> Dict[str, Any]:
    with get_conn() as conn:
        cand = conn.execute("SELECT id FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
        if cand is None:
            raise HTTPException(status_code=404, detail="Candidate not found.")
        total_row = conn.execute(
            "SELECT COALESCE(SUM(size), 0) AS total FROM uploads WHERE candidate_id = ?", (candidate_id,)
        ).fetchone()
        current_total = int(total_row["total"] or 0)

    raw_bytes = b""
    original_filename = ""
    if file is not None:
        original_filename = file.filename or "upload.bin"
        raw_bytes = await file.read()
        if len(raw_bytes) > MAX_UPLOAD_FILE_BYTES:
            raise HTTPException(status_code=400, detail=f"File exceeds per-file limit ({MAX_UPLOAD_FILE_BYTES} bytes).")
        if current_total + len(raw_bytes) > MAX_CANDIDATE_TOTAL_BYTES:
            raise HTTPException(status_code=400, detail=f"Candidate total storage exceeds {MAX_CANDIDATE_TOTAL_BYTES} bytes.")
    elif text_content is not None:
        raw_bytes = text_content.encode("utf-8")
        original_filename = f"{kind}.txt"
    elif kind != "repo_local_path":
        raise HTTPException(status_code=400, detail="Either file upload or text_content is required.")

    up_id = new_id("up")
    meta: Dict[str, Any] = {}
    extra: Dict[str, Any] = {}

    try:
        if kind in ("resume_pdf", "resume_text"):
            verify_magic_bytes(kind, original_filename, raw_bytes)
            stored_path, sha, size = store_content_addressed_blob(kind, original_filename, raw_bytes)
            if kind == "resume_pdf":
                extra = extract_resume_pdf_text(stored_path)
            else:
                txt, modified, trunc = sanitize_engine_text(raw_bytes.decode("utf-8", "replace"))
                extra = {
                    "text": txt,
                    "warning": trunc or ("Control characters stripped." if modified else None),
                }
        elif kind in ("repo_zip", "repo_bundle", "repo_local_path"):
            src_kind = {"repo_zip": "zip", "repo_bundle": "bundle", "repo_local_path": "local_path"}[kind]
            rname = (repo_name or (Path(original_filename).stem if original_filename else "") or (Path(local_folder_path or "").name)).strip()
            ingested = ingest_repository_source(
                source_kind=src_kind,
                repo_name=rname,
                raw_bytes=raw_bytes if raw_bytes else None,
                original_filename=original_filename,
                local_folder_path=local_folder_path,
                point_branch_to_main=branch,
            )
            stored_path = Path(ingested["stored_path"])
            sha = ingested["sha256"]
            size = int(ingested["blob_size"])
            kind = "repo"
            meta = {
                "repo_name": ingested["repo_name"],
                "default_branch": ingested.get("default_branch", "main"),
                "branches": ingested.get("branches", ["main"]),
                "file_count": ingested.get("file_count", 0),
                "branch_warning": None,
            }
            extra = meta
        elif kind in ("build_log", "build_config"):
            verify_magic_bytes("build_log", original_filename, raw_bytes)
            stored_path, sha, size = store_content_addressed_blob(kind, original_filename, raw_bytes)
            if kind == "build_config":
                try:
                    parsed_cfg = json.loads(raw_bytes.decode("utf-8", "replace"))
                    meta = {"builds": parsed_cfg if isinstance(parsed_cfg, list) else parsed_cfg.get("builds", [])}
                except Exception as exc:
                    raise UploadValidationError(f"Invalid build config JSON: {exc}") from exc
                extra = meta
        else:
            raise UploadValidationError(f"Unsupported upload kind '{kind}'.")
    except UploadValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO uploads(id, candidate_id, kind, original_filename, stored_path, sha256, size, meta_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (up_id, candidate_id, kind, original_filename, str(stored_path), sha, size, json.dumps(meta), time.time()),
        )

    return {
        "upload_id": up_id,
        "candidate_id": candidate_id,
        "kind": kind,
        "original_filename": original_filename,
        "sha256": sha,
        "size": size,
        "meta": meta,
        **extra,
    }


@router.post("/resume/preview")
def resume_preview(req: ResumePreviewReq) -> Dict[str, Any]:
    clean_text, _, _ = sanitize_engine_text(req.resume_text)
    return analyze_resume_preview(clean_text)


@router.post("/projects/match")
def match_projects(req: ProjectMatchReq) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, meta_json FROM uploads WHERE candidate_id = ? AND kind = 'repo'",
            (req.candidate_id,),
        ).fetchall()
    uploaded_repos = []
    for r in rows:
        meta = json.loads(r["meta_json"] or "{}")
        uploaded_repos.append({
            "upload_id": r["id"],
            "repo_name": meta.get("repo_name") or r["id"],
            "default_branch": meta.get("default_branch") or "main",
        })
    return match_projects_to_repos(req.resume_projects, uploaded_repos)


@router.post("/builds/sandbox")
def run_sandbox_build(req: SandboxBuildReq) -> Dict[str, Any]:
    if not req.allow_risky_sandbox:
        raise HTTPException(
            status_code=400,
            detail="Isolated container build runner is risky and disabled by default; explicitly opt in to run it.",
        )
    with get_conn() as conn:
        up = conn.execute("SELECT stored_path, kind FROM uploads WHERE id = ?", (req.upload_id,)).fetchone()
    if up is None or up["kind"] != "repo":
        raise HTTPException(status_code=404, detail="Uploaded repository not found.")
    repo_path = Path(up["stored_path"])
    if not repo_path.is_dir():
        raise HTTPException(status_code=404, detail="Repository directory missing on disk.")
    try:
        return run_isolated_sandbox_build(repo_path, req.command)
    except UploadValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Interviews Lifecycle & Protocol Calls
# ---------------------------------------------------------------------------

@router.get("/interviews")
def list_interviews(
    job_id: Optional[str] = None,
    mode: Optional[str] = None,
    status: Optional[str] = None,
    verdict: Optional[str] = None,
) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        settings = get_all_settings(conn)
        blind = bool(settings.get("blind_mode", True))
        rows = conn.execute(
            """
            SELECT i.*, c.display_label, c.real_name, j.title AS job_title,
                   r.report_json, r.replay_checksum, r.validation_errors_json
            FROM interviews i
            JOIN candidates c ON c.id = i.candidate_id
            JOIN jobs j ON j.id = i.job_id
            LEFT JOIN reports r ON r.interview_id = i.id
            ORDER BY i.created_at DESC
            """
        ).fetchall()

    out = []
    for r in rows:
        d = _apply_blind_name(dict(r), blind)
        rep = json.loads(d.pop("report_json")) if d.get("report_json") else None
        d["verdict"] = rep.get("verdict") if rep else None
        d["report"] = rep
        d["validation_errors"] = json.loads(d.pop("validation_errors_json") or "[]")
        d.pop("start_params_json", None)
        if job_id and d["job_id"] != job_id:
            continue
        if mode and d["mode"] != mode:
            continue
        if status and d["status"] != status:
            continue
        if verdict and d["verdict"] != verdict:
            continue
        out.append(d)
    return out


@router.post("/interviews")
def create_interview(req: InterviewCreateReq) -> Dict[str, Any]:
    with get_conn() as conn:
        settings = get_all_settings(conn)
        cand = conn.execute("SELECT * FROM candidates WHERE id = ?", (req.candidate_id,)).fetchone()
        if cand is None:
            raise HTTPException(status_code=404, detail="Candidate not found.")
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (req.job_id,)).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="Job description not found.")

        ups = conn.execute("SELECT * FROM uploads WHERE candidate_id = ?", (req.candidate_id,)).fetchall()

        resume_txt = req.resume_text or ""
        resume_pdf_src: Optional[Path] = None
        repo_lookup: Dict[str, Path] = {}
        default_builds: List[Dict[str, Any]] = []
        default_projects: List[Dict[str, Any]] = []

        for u in ups:
            sp = Path(u["stored_path"])
            meta = json.loads(u["meta_json"] or "{}")
            if u["kind"] == "resume_pdf" and sp.is_file():
                resume_pdf_src = sp
            elif u["kind"] == "resume_text" and not resume_txt and sp.is_file():
                resume_txt = sp.read_text(encoding="utf-8", errors="replace")
            elif u["kind"] == "repo" and sp.is_dir():
                repo_lookup[u["id"]] = sp
                default_projects.append({
                    "upload_id": u["id"],
                    "name": meta.get("repo_name") or u["id"],
                    "repo_name": meta.get("repo_name") or u["id"],
                    "branch": meta.get("default_branch") or "main",
                })
            elif u["kind"] == "build_config":
                default_builds = meta.get("builds") or []

        if not resume_txt.strip() and resume_pdf_src is not None:
            resume_txt = extract_resume_pdf_text(resume_pdf_src)["text"]
        if not resume_txt.strip():
            raise HTTPException(status_code=400, detail="Candidate has no resume text or extractable PDF resume.")

        jd_path = Path(job["stored_path"])
        jd_text = jd_path.read_text(encoding="utf-8", errors="replace") if jd_path.is_file() else ""

        interview_id = new_id("iv")
        portal_token = secrets.token_urlsafe(16) if req.mode == "ai_only" else None
        projects_spec = req.projects if req.projects else default_projects
        builds_spec = req.build_results if req.build_results else default_builds

        _, start_params, notices = prepare_interview_workspace(
            interview_id=interview_id,
            jd_text=jd_text,
            resume_text=resume_txt,
            resume_pdf_src=resume_pdf_src,
            projects_input=projects_spec,
            build_results_input=builds_spec,
            mode=req.mode,
            repo_lookup=repo_lookup,
        )

        engine_mode = str(settings.get("engine_mode", "local"))
        conn.execute(
            """
            INSERT INTO interviews(
                id, candidate_id, job_id, mode, status, engine_mode,
                answer_source, simulated, portal_token, start_params_json, created_at
            )
            VALUES (?, ?, ?, ?, 'created', ?, ?, ?, ?, ?, ?)
            """,
            (
                interview_id,
                req.candidate_id,
                req.job_id,
                req.mode,
                engine_mode,
                req.answer_source,
                1 if req.simulated else 0,
                portal_token,
                json.dumps(start_params),
                time.time(),
            ),
        )

    return {
        "interview_id": interview_id,
        "candidate_id": req.candidate_id,
        "job_id": req.job_id,
        "mode": req.mode,
        "status": "created",
        "portal_token": portal_token,
        "notices": notices,
        "start_params_preview": {
            "mode": start_params["mode"],
            "project_count": len(start_params["repos"]),
            "build_result_count": len(start_params["build_results"]),
        },
    }


@router.get("/interviews/{interview_id}")
def get_interview(interview_id: str) -> Dict[str, Any]:
    iv = _get_interview_or_404(interview_id)
    with get_conn() as conn:
        settings = get_all_settings(conn)
        events = get_events(conn, interview_id)
        rep_row = conn.execute("SELECT * FROM reports WHERE interview_id = ?", (interview_id,)).fetchone()
    state = _derive_protocol_state(events)
    out = _apply_blind_name(iv, bool(settings.get("blind_mode", True)))
    out["brief"] = json.loads(out.pop("brief_json")) if out.get("brief_json") else None
    out["notes"] = json.loads(out.pop("notes_json")) if out.get("notes_json") else state["latest_notes"]
    out["turns"] = build_turn_script_from_events(events)
    out["protocol_state"] = state
    out["events_count"] = len(events)
    out["report"] = json.loads(rep_row["report_json"]) if rep_row else None
    out["replay_checksum"] = rep_row["replay_checksum"] if rep_row else None
    out["validation_errors"] = json.loads(rep_row["validation_errors_json"]) if rep_row else []
    start_params = json.loads(out.pop("start_params_json") or "{}")
    out["project_names"] = [p.get("name") for p in ((start_params.get("repos") or []) or (start_params.get("projects") or []))]
    return out


def _execute_start_sync(interview_id: str) -> Dict[str, Any]:
    iv = _get_interview_or_404(interview_id)
    lock = engine_manager.get_interview_lock(interview_id)
    with lock:
        with get_conn() as conn:
            settings = get_all_settings(conn)
            events = get_events(conn, interview_id)
            if events and events[0]["type"] == "start":
                return {
                    "status": iv["status"],
                    "brief": json.loads(iv["brief_json"]) if iv.get("brief_json") else events[0]["reply"],
                }
            conn.execute(
                "UPDATE interviews SET status = 'starting', started_at = ?, error_message = NULL WHERE id = ?",
                (time.time(), interview_id),
            )

        start_params = json.loads(iv["start_params_json"])
        ws = (WORKSPACES_DIR / interview_id).resolve()
        proc = engine_manager.create_process(
            interview_id,
            engine_mode=iv["engine_mode"],
            docker_image=str(settings.get("docker_image", "submission")),
            workspace_root=ws,
            no_model=bool(settings.get("no_model", False)),
            workers=int(settings.get("workers", 2)),
        )
        try:
            brief, elapsed_ms = proc.call("start", start_params)
            # In ai_only mode, fetch initial notes if available or prepare ready state cleanly
            with get_conn() as conn:
                append_event(conn, interview_id, "start", start_params, brief, elapsed_ms, origin="system")
                conn.execute(
                    """
                    UPDATE interviews
                    SET status = 'in_progress', brief_json = ?, engine_version = ?, model_hash = ?
                    WHERE id = ?
                    """,
                    (
                        json.dumps(brief),
                        proc.engine_version or "1.0",
                        proc.model_hash,
                        interview_id,
                    ),
                )
            engine_manager.publish(interview_id, "started", {"interview_id": interview_id, "elapsed_ms": round(elapsed_ms, 2)})
            return {"status": "in_progress", "brief": brief, "elapsed_ms": round(elapsed_ms, 2)}
        except Exception as exc:
            engine_manager.close_interview(interview_id, graceful=False)
            with get_conn() as conn:
                conn.execute(
                    "UPDATE interviews SET status = 'failed', error_message = ? WHERE id = ?",
                    (str(exc), interview_id),
                )
            engine_manager.publish(interview_id, "start_error", {"error": str(exc)})
            raise


@router.post("/interviews/{interview_id}/start")
def start_interview(interview_id: str, wait: bool = Query(False)) -> Dict[str, Any]:
    iv = _get_interview_or_404(interview_id)
    if iv["status"] == "in_progress" and iv.get("brief_json"):
        return {"status": "in_progress", "brief": json.loads(iv["brief_json"])}

    if wait:
        try:
            return _execute_start_sync(interview_id)
        except EngineError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    def _bg() -> None:
        try:
            _execute_start_sync(interview_id)
        except Exception:
            pass

    threading.Thread(target=_bg, daemon=True).start()
    return {"status": "starting", "interview_id": interview_id}


@router.post("/interviews/{interview_id}/cancel")
def cancel_interview(interview_id: str) -> Dict[str, Any]:
    _get_interview_or_404(interview_id)
    flag = _AUTO_CANCEL_FLAGS.get(interview_id)
    if flag:
        flag.set()
    engine_manager.close_interview(interview_id, graceful=False)
    with get_conn() as conn:
        conn.execute(
            "UPDATE interviews SET status = 'cancelled', finished_at = ? WHERE id = ? AND status != 'finished'",
            (time.time(), interview_id),
        )
    engine_manager.publish(interview_id, "cancelled", {"interview_id": interview_id})
    return {"status": "cancelled", "interview_id": interview_id}


@router.post("/interviews/{interview_id}/pause")
def pause_interview(interview_id: str) -> Dict[str, Any]:
    _get_interview_or_404(interview_id)
    flag = _AUTO_CANCEL_FLAGS.get(interview_id)
    if flag:
        flag.set()
    engine_manager.close_interview(interview_id, graceful=True)
    with get_conn() as conn:
        conn.execute(
            "UPDATE interviews SET status = 'paused' WHERE id = ? AND status IN ('in_progress', 'starting')",
            (interview_id,),
        )
    return {"status": "paused", "interview_id": interview_id}


@router.post("/interviews/{interview_id}/resume")
def resume_interview(interview_id: str) -> Dict[str, Any]:
    iv = _get_interview_or_404(interview_id)
    if iv["status"] == "finished":
        return {"status": "finished", "interview_id": interview_id}
    with get_conn() as conn:
        settings = get_all_settings(conn)
    lock = engine_manager.get_interview_lock(interview_id)
    with lock:
        engine_manager.ensure_live_process(
            interview_id,
            no_model=bool(settings.get("no_model", False)),
            workers=int(settings.get("workers", 2)),
            docker_image=str(settings.get("docker_image", "submission")),
        )
        with get_conn() as conn:
            conn.execute("UPDATE interviews SET status = 'in_progress' WHERE id = ?", (interview_id,))
    return {"status": "in_progress", "interview_id": interview_id}


def _call_live_method(interview_id: str, method: str, params: Dict[str, Any], origin: str) -> Tuple[Any, float]:
    with get_conn() as conn:
        settings = get_all_settings(conn)
    lock = engine_manager.get_interview_lock(interview_id)
    with lock:
        proc = engine_manager.ensure_live_process(
            interview_id,
            no_model=bool(settings.get("no_model", False)),
            workers=int(settings.get("workers", 2)),
            docker_image=str(settings.get("docker_image", "submission")),
        )
        reply, elapsed_ms = proc.call(method, params)
        with get_conn() as conn:
            append_event(conn, interview_id, method, params, reply, elapsed_ms, origin=origin)
        return reply, elapsed_ms


@router.post("/interviews/{interview_id}/suggest")
def suggest_question(interview_id: str) -> Dict[str, Any]:
    iv = _get_interview_or_404(interview_id)
    if iv["status"] in ("finished", "cancelled", "failed"):
        raise HTTPException(status_code=400, detail=f"Cannot call suggest when interview is {iv['status']}.")
    with get_conn() as conn:
        events = get_events(conn, interview_id)
    state = _derive_protocol_state(events)
    if not state["started"]:
        raise HTTPException(status_code=400, detail="Call start before suggest.")
    try:
        reply, elapsed_ms = _call_live_method(interview_id, "suggest", {}, origin="engine")
    except EngineError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if not reply.get("question") and reply.get("reason"):
        with get_conn() as conn:
            conn.execute("UPDATE interviews SET stop_reason = ? WHERE id = ?", (str(reply["reason"]), interview_id))
    return {"suggestion": reply, "elapsed_ms": round(elapsed_ms, 2)}


@router.post("/interviews/{interview_id}/asked")
def mark_asked(interview_id: str, req: AskedReq) -> Dict[str, Any]:
    iv = _get_interview_or_404(interview_id)
    if iv["status"] in ("finished", "cancelled", "failed"):
        raise HTTPException(status_code=400, detail=f"Cannot ask a question when interview is {iv['status']}.")
    with get_conn() as conn:
        events = get_events(conn, interview_id)
    state = _derive_protocol_state(events)
    if not state["started"]:
        raise HTTPException(status_code=400, detail="Interview has not completed start.")
    if state["pending_asked"] is not None:
        raise HTTPException(status_code=400, detail="Previous question has not been recorded yet. Call record first.")
    if state["answered_count"] >= MAX_QUESTIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum question limit ({MAX_QUESTIONS}) reached. Cannot ask question 11.",
        )

    clean_q, modified, trunc_note = sanitize_engine_text(req.question_text, single_line=False)
    if not clean_q.strip():
        raise HTTPException(status_code=400, detail="Question text cannot be empty.")

    if iv["mode"] == "ai_only":
        sug = state["last_suggestion"]
        if sug is None or not sug.get("question"):
            raise HTTPException(status_code=400, detail="AI-only mode requires an active suggested question first.")
        if clean_q.strip() != str(sug.get("question")).strip():
            raise HTTPException(
                status_code=400,
                detail="In AI-only mode, questions cannot be edited or replaced; the suggested question must be asked unchanged.",
            )

    params: Dict[str, Any] = {
        "question": clean_q,
    }
    try:
        reply, elapsed_ms = _call_live_method(interview_id, "asked", params, origin=req.origin)
    except EngineError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "asked": reply,
        "elapsed_ms": round(elapsed_ms, 2),
        "sanitized_notice": trunc_note or ("Control characters stripped from question." if modified else None),
    }


@router.post("/interviews/{interview_id}/record")
def record_answer(interview_id: str, req: RecordReq) -> Dict[str, Any]:
    iv = _get_interview_or_404(interview_id)
    if iv["status"] in ("finished", "cancelled", "failed"):
        raise HTTPException(status_code=400, detail=f"Cannot record answer when interview is {iv['status']}.")
    with get_conn() as conn:
        events = get_events(conn, interview_id)
    state = _derive_protocol_state(events)
    if not state["started"]:
        raise HTTPException(status_code=400, detail="Interview has not completed start.")
    if state["pending_asked"] is None:
        raise HTTPException(status_code=400, detail="Call asked before record.")

    clean_ans, modified, trunc_note = sanitize_engine_text(req.raw_answer, max_chars=MAX_TEXT_INPUT_CHARS)
    params = {
        "candidate_answer": clean_ans,
    }
    origin = "simulated" if iv["simulated"] else "candidate"
    try:
        reply, elapsed_ms = _call_live_method(interview_id, "record", params, origin=origin)
        notes_reply, notes_ms = _call_live_method(interview_id, "notes", {}, origin="engine")
    except EngineError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    new_count = state["answered_count"] + 1
    with get_conn() as conn:
        conn.execute(
            "UPDATE interviews SET question_count = ?, notes_json = ? WHERE id = ?",
            (new_count, json.dumps(notes_reply), interview_id),
        )
    engine_manager.publish(interview_id, "turn_recorded", {"question_count": new_count})

    return {
        "feedback": reply,
        "notes": notes_reply,
        "question_count": new_count,
        "elapsed_ms": round(elapsed_ms + notes_ms, 2),
        "sanitized_notice": trunc_note or ("Control characters stripped from answer." if modified else None),
    }


@router.post("/interviews/{interview_id}/notes")
def refresh_notes(interview_id: str) -> Dict[str, Any]:
    _get_interview_or_404(interview_id)
    with get_conn() as conn:
        rep = conn.execute("SELECT report_json FROM reports WHERE interview_id = ?", (interview_id,)).fetchone()
    if rep:
        iv = _get_interview_or_404(interview_id)
        return {"notes": json.loads(iv["notes_json"]) if iv.get("notes_json") else None, "cached": True}
    try:
        notes_reply, elapsed_ms = _call_live_method(interview_id, "notes", {}, origin="engine")
    except EngineError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    with get_conn() as conn:
        conn.execute("UPDATE interviews SET notes_json = ? WHERE id = ?", (json.dumps(notes_reply), interview_id))
    return {"notes": notes_reply, "elapsed_ms": round(elapsed_ms, 2)}


@router.post("/interviews/{interview_id}/report")
def finalize_report(interview_id: str) -> Dict[str, Any]:
    iv = _get_interview_or_404(interview_id)
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM reports WHERE interview_id = ?", (interview_id,)).fetchone()
    if existing is not None:
        return {
            "report": json.loads(existing["report_json"]),
            "validation_errors": json.loads(existing["validation_errors_json"] or "[]"),
            "replay_checksum": existing["replay_checksum"],
            "cached": True,
        }

    with get_conn() as conn:
        events = get_events(conn, interview_id)
    state = _derive_protocol_state(events)
    if not state["started"]:
        raise HTTPException(status_code=400, detail="Cannot request report before start completes.")

    try:
        report, elapsed_ms = _call_live_method(interview_id, "report", {}, origin="engine")
    except EngineError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    with get_conn() as conn:
        all_events = get_events(conn, interview_id)
    turns = build_turn_script_from_events(all_events)
    start_params = json.loads(iv["start_params_json"] or "{}")
    brief = json.loads(iv["brief_json"]) if iv.get("brief_json") else None
    notes = json.loads(iv["notes_json"]) if iv.get("notes_json") else state["latest_notes"]

    val_errors = validate_interview_transcript(
        start_params=start_params,
        brief=brief,
        turns=turns,
        notes=notes,
        report=report,
        events=all_events,
    )
    checksum = canonical_json_hash(
        [{"sequence_number": ev["sequence_number"], "type": ev["type"], "request": ev["request"], "reply": ev["reply"]} for ev in all_events]
    )

    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO reports(interview_id, report_json, validation_errors_json, replay_checksum, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (interview_id, json.dumps(report), json.dumps(val_errors), checksum, time.time()),
        )
        conn.execute(
            "UPDATE interviews SET status = 'finished', finished_at = ? WHERE id = ?",
            (time.time(), interview_id),
        )

    engine_manager.close_interview(interview_id, graceful=True)
    engine_manager.publish(interview_id, "finished", {"verdict": report.get("verdict")})

    return {
        "report": report,
        "validation_errors": val_errors,
        "replay_checksum": checksum,
        "elapsed_ms": round(elapsed_ms, 2),
        "cached": False,
    }


@router.get("/interviews/{interview_id}/events")
async def stream_events(interview_id: str, request: Request):
    _get_interview_or_404(interview_id)
    q = engine_manager.subscribe(interview_id)

    async def event_gen():
        try:
            proc = engine_manager.get_process(interview_id)
            if proc and proc.stderr_tail:
                yield {"event": "stderr_batch", "data": json.dumps({"lines": proc.stderr_tail})}
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.to_thread(q.get, True, 1.0)
                    yield {"event": msg["event"], "data": json.dumps(msg["data"])}
                except Exception:
                    yield {"event": "ping", "data": json.dumps({"ts": round(time.time(), 1)})}
        finally:
            engine_manager.unsubscribe(interview_id, q)

    return EventSourceResponse(event_gen())


@router.post("/interviews/{interview_id}/replay")
def replay_interview_endpoint(interview_id: str) -> Dict[str, Any]:
    _get_interview_or_404(interview_id)
    with get_conn() as conn:
        settings = get_all_settings(conn)
    try:
        return engine_manager.replay_interview(
            interview_id,
            no_model=bool(settings.get("no_model", False)),
            workers=int(settings.get("workers", 2)),
            docker_image=str(settings.get("docker_image", "submission")),
        )
    except EngineError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# AI-Only Mode Drivers (Step, Auto Simulator, and Candidate Portal)
# ---------------------------------------------------------------------------

@router.post("/interviews/{interview_id}/ai-only/step")
def ai_only_step(interview_id: str, req: AiOnlyStepReq) -> Dict[str, Any]:
    iv = _get_interview_or_404(interview_id)
    if iv["mode"] != "ai_only":
        raise HTTPException(status_code=400, detail="Interview is not in ai_only mode.")
    with get_conn() as conn:
        settings = get_all_settings(conn)
        events = get_events(conn, interview_id)
    state = _derive_protocol_state(events)
    if not state["started"]:
        _execute_start_sync(interview_id)
        with get_conn() as conn:
            events = get_events(conn, interview_id)
        state = _derive_protocol_state(events)

    sug = state["last_suggestion"]
    if sug is None and state["pending_asked"] is None and state["answered_count"] < MAX_QUESTIONS:
        sug = suggest_question(interview_id)["suggestion"]

    if req.answer is None and req.driver == "human":
        if sug and not sug.get("question"):
            rep = finalize_report(interview_id)
            return {"done": True, "stop_reason": sug.get("reason"), "report": rep}
        return {"done": False, "suggestion": sug, "question_count": state["answered_count"]}

    if state["answered_count"] >= MAX_QUESTIONS:
        rep = finalize_report(interview_id)
        return {"done": True, "stop_reason": "Maximum 10 questions reached.", "report": rep}

    if sug and not sug.get("question"):
        rep = finalize_report(interview_id)
        return {"done": True, "stop_reason": sug.get("reason"), "report": rep}

    if state["pending_asked"] is None and sug is not None:
        mark_asked(interview_id, AskedReq(question_text=sug["question"], origin="suggested"))
        q_text = sug["question"]
        hint = sug.get("answer_key_hint")
    elif state["pending_asked"] is not None:
        q_text = str(state["pending_asked"]["question_text"])
        hint = None
    else:
        rep = finalize_report(interview_id)
        return {"done": True, "stop_reason": "No further suggested questions.", "report": rep}

    if req.answer is not None:
        ans = req.answer
    else:
        ans = generate_simulated_answer(
            driver=req.driver,
            question=q_text,
            turn_idx=state["answered_count"],
            answer_key_hint=hint,
            persona=req.persona,
            ollama_enabled=bool(settings.get("ollama_enabled", False)),
            ollama_model=str(settings.get("ollama_model", "qwen2.5:3b")),
        )
        with get_conn() as conn:
            conn.execute("UPDATE interviews SET simulated = 1, answer_source = ? WHERE id = ?", (req.driver, interview_id))

    rec = record_answer(interview_id, RecordReq(raw_answer=ans, question_text=q_text))
    if rec["question_count"] >= MAX_QUESTIONS:
        rep = finalize_report(interview_id)
        return {"done": True, "stop_reason": "Maximum 10 questions reached.", "feedback": rec["feedback"], "report": rep}

    next_sug = suggest_question(interview_id)["suggestion"]
    if not next_sug.get("question"):
        rep = finalize_report(interview_id)
        return {"done": True, "stop_reason": next_sug.get("reason"), "feedback": rec["feedback"], "report": rep}

    return {
        "done": False,
        "feedback": rec["feedback"],
        "notes": rec["notes"],
        "question_count": rec["question_count"],
        "suggestion": next_sug,
    }


@router.post("/interviews/{interview_id}/ai-only/auto")
def ai_only_auto(interview_id: str, req: AiOnlyAutoReq) -> Dict[str, Any]:
    iv = _get_interview_or_404(interview_id)
    if iv["mode"] != "ai_only":
        raise HTTPException(status_code=400, detail="Auto simulator requires ai_only mode.")

    with get_conn() as conn:
        settings = get_all_settings(conn)
        if req.driver == "ollama" and not settings.get("ollama_enabled", False):
            raise HTTPException(status_code=400, detail="Local Ollama simulator is off by default in Settings.")
        conn.execute(
            "UPDATE interviews SET simulated = 1, answer_source = ? WHERE id = ?",
            (f"simulated:{req.driver}", interview_id),
        )

    cancel_ev = threading.Event()
    _AUTO_CANCEL_FLAGS[interview_id] = cancel_ev
    try:
        iv = _get_interview_or_404(interview_id)
        if iv["status"] == "created":
            _execute_start_sync(interview_id)

        turns_done = 0
        stop_reason = None
        for _ in range(req.max_turns):
            if cancel_ev.is_set():
                stop_reason = "Paused/cancelled by operator."
                break
            with get_conn() as conn:
                events = get_events(conn, interview_id)
            state = _derive_protocol_state(events)
            if state["answered_count"] >= MAX_QUESTIONS:
                stop_reason = "Reached max 10 questions."
                break

            sug = state["last_suggestion"] or suggest_question(interview_id)["suggestion"]
            if not sug.get("question"):
                stop_reason = sug.get("reason") or "Engine elected to stop."
                break

            mark_asked(interview_id, AskedReq(question_text=sug["question"], origin="simulated"))
            ans = generate_simulated_answer(
                driver=req.driver,
                question=sug["question"],
                turn_idx=state["answered_count"],
                answer_key_hint=sug.get("answer_key_hint"),
                script_answers=req.script_answers,
                persona=req.persona,
                ollama_enabled=bool(settings.get("ollama_enabled", False)),
                ollama_model=str(settings.get("ollama_model", "qwen2.5:3b")),
            )
            record_answer(
                interview_id,
                RecordReq(raw_answer=ans, question_text=sug["question"]),
            )
            turns_done += 1

        if not cancel_ev.is_set():
            rep = finalize_report(interview_id)
            with get_conn() as conn:
                conn.execute("UPDATE interviews SET stop_reason = ? WHERE id = ?", (stop_reason or "Completed", interview_id))
            return {"done": True, "turns_completed": turns_done, "stop_reason": stop_reason, "report": rep}
        return {"done": False, "turns_completed": turns_done, "stop_reason": stop_reason}
    finally:
        _AUTO_CANCEL_FLAGS.pop(interview_id, None)


def _check_portal_access(iv: Dict[str, Any], token: str, request: Request) -> None:
    if iv["mode"] != "ai_only" or not iv.get("portal_token") or token != iv["portal_token"]:
        raise HTTPException(status_code=403, detail="Invalid or missing candidate portal token.")
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        with get_conn() as conn:
            settings = get_all_settings(conn)
        if not settings.get("lan_enabled", False):
            raise HTTPException(status_code=403, detail="LAN portal access is disabled in Settings.")


@router.get("/portal/{interview_id}")
def get_portal_state(interview_id: str, request: Request, token: str = Query(...)) -> Dict[str, Any]:
    """Candidate-only minimal view (zero brief, zero notes, zero scores, zero real name)."""
    iv = _get_interview_or_404(interview_id)
    _check_portal_access(iv, token, request)
    with get_conn() as conn:
        events = get_events(conn, interview_id)
    state = _derive_protocol_state(events)

    current_q: Optional[str] = None
    if iv["status"] not in ("finished", "cancelled", "failed") and state["started"]:
        if state["pending_asked"]:
            current_q = state["pending_asked"]["question_text"]
        elif state["last_suggestion"] and state["last_suggestion"].get("question"):
            current_q = state["last_suggestion"]["question"]
        elif state["answered_count"] < MAX_QUESTIONS:
            sug = suggest_question(interview_id)["suggestion"]
            if sug.get("question"):
                current_q = sug["question"]

    return {
        "interview_id": interview_id,
        "display_label": iv["display_label"],
        "status": iv["status"],
        "question_count": state["answered_count"],
        "max_questions": MAX_QUESTIONS,
        "current_question": current_q,
        "completed": iv["status"] == "finished",
    }


@router.post("/portal/{interview_id}/answer")
def post_portal_answer(interview_id: str, req: PortalAnswerReq, request: Request, token: str = Query(...)) -> Dict[str, Any]:
    iv = _get_interview_or_404(interview_id)
    _check_portal_access(iv, token, request)
    step = ai_only_step(interview_id, AiOnlyStepReq(answer=req.answer, driver="human"))
    next_q = None if step.get("done") else (step.get("suggestion") or {}).get("question")
    return {
        "accepted": True,
        "completed": bool(step.get("done")),
        "question_count": step.get("question_count", MAX_QUESTIONS),
        "current_question": next_q,
    }


# ---------------------------------------------------------------------------
# Evidence & Exports
# ---------------------------------------------------------------------------

@router.post("/evidence/resolve")
def resolve_evidence_endpoint(req: EvidenceResolveReq) -> Dict[str, Any]:
    try:
        return resolve_evidence(
            interview_id=req.interview_id,
            kind=req.kind,
            repo=req.repo,
            file=req.file,
            lines=req.lines,
            sha=req.sha,
            quote=req.quote,
            turn=req.turn,
        )
    except UploadValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/interviews/{interview_id}/export")
def export_report_endpoint(interview_id: str, format: str = Query("json", pattern="^(json|md|pdf)$")):
    iv = _get_interview_or_404(interview_id)
    with get_conn() as conn:
        settings = get_all_settings(conn)
        rep_row = conn.execute("SELECT * FROM reports WHERE interview_id = ?", (interview_id,)).fetchone()
        events = get_events(conn, interview_id)
    if rep_row is None:
        raise HTTPException(status_code=400, detail="Report has not been generated yet.")
    report = json.loads(rep_row["report_json"])
    checksum = rep_row["replay_checksum"]
    turns = build_turn_script_from_events(events)
    visible = _apply_blind_name(iv, bool(settings.get("blind_mode", True)))["visible_name"]

    if format == "json":
        return JSONResponse({
            "interview_id": interview_id,
            "candidate_label": visible,
            "mode": iv["mode"],
            "engine_version": iv.get("engine_version"),
            "model_hash": iv.get("model_hash"),
            "ui_version": APP_VERSION,
            "replay_checksum": checksum,
            "report": report,
            "turns": turns,
        })
    if format == "md":
        md = export_report_markdown(
            interview=iv,
            candidate_label=str(visible),
            report=report,
            replay_checksum=checksum,
            turns=turns,
        )
        return PlainTextResponse(md, media_type="text/markdown; charset=utf-8")

    html_doc = export_report_printable_html(
        interview=iv,
        candidate_label=str(visible),
        report=report,
        replay_checksum=checksum,
        turns=turns,
    )
    return HTMLResponse(html_doc)


# ---------------------------------------------------------------------------
# Ranking
# ---------------------------------------------------------------------------

@router.get("/rankings")
def list_rankings() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT r.*, j.title AS job_title
            FROM rankings r
            JOIN jobs j ON j.id = r.job_id
            ORDER BY r.created_at DESC
            """
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["interview_ids"] = json.loads(d["interview_ids"])
        d["ranking"] = json.loads(d.pop("ranking_json"))
        d["reproducible_ok"] = bool(d["reproducible_ok"])
        out.append(d)
    return out


@router.post("/rank")
def rank_interviews(req: RankReq) -> Dict[str, Any]:
    with get_conn() as conn:
        settings = get_all_settings(conn)
        blind = bool(settings.get("blind_mode", True))
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (req.job_id,)).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="Job description not found.")

        jd_path = Path(job["stored_path"])
        if not jd_path.is_file():
            raise HTTPException(status_code=500, detail="Job description file missing on disk.")

        rows_by_id: List[Any] = []
        for iid in req.interview_ids:
            row = conn.execute(
                """
                SELECT i.id, i.job_id, i.candidate_id, i.mode, i.status, i.simulated,
                       c.display_label, c.real_name, r.report_json
                FROM interviews i
                JOIN candidates c ON c.id = i.candidate_id
                LEFT JOIN reports r ON r.interview_id = i.id
                WHERE i.id = ?
                """,
                (iid,),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail=f"Interview '{iid}' not found.")
            if row["job_id"] != req.job_id:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot rank interviews from different job descriptions. Select only finished interviews for the same job.",
                )
            rows_by_id.append(row)

        reports_payload: List[Dict[str, Any]] = []
        meta_by_id: Dict[str, Dict[str, Any]] = {}
        for row in rows_by_id:
            iid = row["id"]
            if not row["report_json"]:
                raise HTTPException(
                    status_code=400,
                    detail=f"Interview '{iid}' does not have a finished report yet.",
                )
            vis = row["display_label"] if blind else (row["real_name"] or row["display_label"])
            rep = json.loads(row["report_json"])
            reports_payload.append({"candidate": iid, "report": rep})
            meta_by_id[iid] = {
                "interview_id": iid,
                "candidate_id": row["candidate_id"],
                "label": vis,
                "verdict": rep.get("verdict"),
                "simulated": bool(row["simulated"]),
            }

    try:
        ranking, elapsed_ms = engine_manager.run_rank(
            job_description_path=jd_path,
            reports=reports_payload,
            engine_mode=str(settings.get("engine_mode", "local")),
            docker_image=str(settings.get("docker_image", "submission")),
            no_model=bool(settings.get("no_model", False)),
            workers=int(settings.get("workers", 2)),
        )
        shuffled = list(reversed(reports_payload))
        ranking_shuffled, _ = engine_manager.run_rank(
            job_description_path=jd_path,
            reports=shuffled,
            engine_mode=str(settings.get("engine_mode", "local")),
            docker_image=str(settings.get("docker_image", "submission")),
            no_model=bool(settings.get("no_model", False)),
            workers=int(settings.get("workers", 2)),
        )
    except EngineError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    order_a = [item.get("candidate") for item in (ranking.get("ranking") or [])]
    order_b = [item.get("candidate") for item in (ranking_shuffled.get("ranking") or [])]
    reproducible_ok = order_a == order_b
    val_errors = validate_ranking_output(ranking, req.interview_ids)

    rank_id = new_id("rk")
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO rankings(id, job_id, interview_ids, ranking_json, reproducible_ok, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (rank_id, req.job_id, json.dumps(req.interview_ids), json.dumps(ranking), 1 if reproducible_ok else 0, time.time()),
        )

    return {
        "id": rank_id,
        "job_id": req.job_id,
        "ranking": ranking,
        "reproducible_ok": reproducible_ok,
        "validation_errors": val_errors,
        "meta_by_id": meta_by_id,
        "elapsed_ms": round(elapsed_ms, 2),
    }


@router.get("/rankings/{rank_id}/export")
def export_ranking(rank_id: str, format: str = Query("json", pattern="^(json|csv)$")):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM rankings WHERE id = ?", (rank_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Ranking not found.")
    ranking = json.loads(row["ranking_json"])
    if format == "json":
        return JSONResponse(ranking)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["rank", "candidate", "reason"])
    for idx, item in enumerate(ranking.get("ranking") or [], 1):
        writer.writerow([idx, item.get("candidate"), item.get("reason")])
    return PlainTextResponse(buf.getvalue(), media_type="text/csv; charset=utf-8")


# ---------------------------------------------------------------------------
# Read-only Evaluation Lab
# ---------------------------------------------------------------------------

@router.get("/lab/runs")
def list_lab_runs() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM lab_runs ORDER BY created_at DESC LIMIT 30").fetchall()
    return [
        {
            "id": r["id"],
            "suite_name": r["suite_name"],
            "candidate_label": r["candidate_label"],
            "metrics": json.loads(r["metrics_json"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


@router.post("/lab/run")
def run_lab_suite(req: LabRunReq) -> Dict[str, Any]:
    script_map = {
        "scorers": SUBMISSION_ROOT / "eval" / "scorers.py",
        "attacks": SUBMISSION_ROOT / "eval" / "attacks.py",
        "redteam": SUBMISSION_ROOT / "eval" / "redteam.py",
    }
    script = script_map[req.suite]
    if not script.is_file():
        raise HTTPException(status_code=404, detail=f"Eval script '{script.name}' not found.")
    py = SUBMISSION_ROOT / ".venv" / "bin" / "python"
    py_exe = str(py) if py.is_file() else (shutil.which("python3.11") or "python3")

    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            [py_exe, str(script)],
            cwd=str(SUBMISSION_ROOT),
            capture_output=True,
            text=True,
            timeout=180,
        )
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=504, detail=f"Eval suite '{req.suite}' timed out after 180s.") from exc

    elapsed_s = round(time.monotonic() - t0, 2)
    if proc.returncode != 0:
        raise HTTPException(status_code=500, detail=f"Eval suite failed: {(proc.stderr or proc.stdout)[-400:]}")

    try:
        metrics = json.loads(proc.stdout)
    except Exception:
        metrics = {"raw_output": proc.stdout[:4000]}
    metrics["elapsed_s"] = elapsed_s

    run_id = new_id("lab")
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO lab_runs(id, suite_name, candidate_label, metrics_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (run_id, req.suite, "All samples", json.dumps(metrics), time.time()),
        )
    return {"id": run_id, "suite_name": req.suite, "metrics": metrics}
