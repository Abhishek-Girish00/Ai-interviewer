"""FastAPI server for the AI Interviewer platform with strict security headers and engine protocol enforcement."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import secrets
import shutil
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, cast

from extract.profile import extract_resume_profile
from extract.text import extract_resume_text
from fastapi import Body, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fetch.store import RepoStore, make_tree_writable, seed_sample_bundles
from jd_library.checker import check_jd_markdown, convert_jd_to_engine_format
from jd_library.library import DATA_DIR as JD_DATA_DIR
from jd_library.library import list_jobs as list_library_jobs
from jd_library.matcher import match_resume_to_jobs
from jd_library.parse import parse_jd_markdown
from orchestrator.db import PlatformDB
from orchestrator.engine_client import EngineCoordinator, EngineError, EngineTimeoutError
from orchestrator.pipeline import PIPELINE_STAGES, PipelineOrchestrator, SSEHub
from pydantic import BaseModel, Field
from screening.priority import PriorityEntry, compute_priority, rank_priority_entries

from api.evidence import (
    resolve_answer_evidence,
    resolve_build_evidence,
    resolve_code_evidence,
    resolve_commit_evidence,
    resolve_jd_evidence,
    resolve_resume_evidence,
)
from api.uploads import UploadValidationError, store_batch_uploads

PLATFORM_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = PLATFORM_ROOT.parent
STARTER_KIT_DIR = PROJECT_ROOT / "starter-kit"
SUBMISSION_DIR = PROJECT_ROOT / "submission"
DEFAULT_WEB_DIST = PLATFORM_ROOT / "web" / "dist"

DEFAULT_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'"
)

_PHASE_AFTER_START = "awaiting_suggest"
_PHASE_AFTER_SUGGEST = "awaiting_asked"
_PHASE_AFTER_ASKED = "awaiting_record"
_PHASE_AFTER_RECORD = "awaiting_notes"
_PHASE_READY_REPORT = "ready_for_report"
_PHASE_REPORTED = "reported"
_PHASE_PAUSED = "paused"

_PERSONA_NAMES = (
    "A_genuine_fluent",
    "B_genuine_terse",
    "C_genuine_non_native",
    "D_ai_fed_generic",
    "E_copied_repo",
    "F_partial_author",
    "G_failed_build",
    "H_overclaimer",
    "I_forgetful_genuine",
)


# ---- Request Models ----
class JobCheckRequest(BaseModel):
    markdown_text: str


class JobConvertRequest(BaseModel):
    raw_text: str
    title: Optional[str] = None


class JobImportRequest(BaseModel):
    title: str
    family: str = "custom"
    seniority: str = "mid"
    technologies: List[str] = Field(default_factory=list)
    markdown_text: str
    job_id: Optional[str] = None


class JobDuplicateRequest(BaseModel):
    new_title: Optional[str] = None
    new_job_id: Optional[str] = None


class JobEditRequest(BaseModel):
    title: Optional[str] = None
    family: Optional[str] = None
    seniority: Optional[str] = None
    technologies: Optional[List[str]] = None
    markdown_text: str


class JobMatchRequest(BaseModel):
    resume_text: Optional[str] = None
    candidate_id: Optional[str] = None
    top_k: int = 3


class BatchCreateRequest(BaseModel):
    job_id: str = "starter-kit-default"
    mode: str = "copilot"
    auto_assign: bool = False
    settings: Dict[str, Any] = Field(default_factory=dict)


class BatchBulkLinksRequest(BaseModel):
    candidate_ids: Optional[List[str]] = None
    top_k: int = 3
    mode: str = "ai_only"
    ttl_hours: int = 72


class CandidateOverrideRequest(BaseModel):
    actor: str = "operator"
    field_path: str
    new_value: Any
    reason: str = ""


class InterviewStartRequest(BaseModel):
    candidate_id: str
    mode: str = "copilot"
    answer_source: str = "human"
    generate_portal_token: bool = False
    ttl_hours: int = 72


class InterviewAskedRequest(BaseModel):
    question: str


class InterviewRecordRequest(BaseModel):
    candidate_answer: str


class InterviewSimulateStepRequest(BaseModel):
    persona_id: str = "A_genuine_fluent"
    scripted_answer: Optional[str] = None
    question_override: Optional[str] = None


class PortalAnswerRequest(BaseModel):
    candidate_answer: str


class RankingCreateRequest(BaseModel):
    job_id: str
    interview_ids: List[str]
    batch_id: Optional[str] = None


class SettingsUpdateRequest(BaseModel):
    blind_mode: Optional[bool] = None
    network_fetch_enabled: Optional[bool] = None
    sandbox_build_enabled: Optional[bool] = None
    allowed_hosts: Optional[List[str]] = None
    retention_days: Optional[int] = None


class BonusAnalyzeJdRequest(BaseModel):
    jd_markdown: str


class BonusSourceRequest(BaseModel):
    jd_markdown: str
    max_users: int = 5
    allow_network: bool = False


# ---- Helper Utilities ----
def _default_settings() -> Dict[str, Any]:
    return {
        "blind_mode": True,
        "network_fetch_enabled": False,
        "sandbox_build_enabled": False,
        "allowed_hosts": ["github.com", "gitlab.com", "bitbucket.org"],
        "retention_days": 30,
    }


def _seed_library_jobs(db: PlatformDB) -> None:
    existing = {j["job_id"] for j in db.list_jobs()}
    # Seed starter-kit default JD if available
    sk_jd = STARTER_KIT_DIR / "ranking" / "job_description.md"
    if sk_jd.is_file() and "starter-kit-default" not in existing:
        md = sk_jd.read_text(encoding="utf-8")
        parsed = parse_jd_markdown(md)
        db.upsert_job(
            {
                "job_id": "starter-kit-default",
                "title": parsed.get("title") or "Junior Software Engineer (Sample)",
                "family": "backend",
                "seniority": "junior",
                "technologies": ["python", "sql", "git", "http"],
                "version": 1,
                "sha256": hashlib.sha256(md.encode("utf-8")).hexdigest(),
                "source_path": str(sk_jd),
                "markdown_text": md,
                "requirements": parsed["requirements"],
                "is_custom": False,
            }
        )

    for item in list_library_jobs(include_markdown=True):
        jid = str(item["id"])
        if jid in existing:
            continue
        md = str(item.get("markdown") or "")
        parsed = parse_jd_markdown(md)
        db.upsert_job(
            {
                "job_id": jid,
                "title": str(item.get("title") or jid),
                "family": str(item.get("family") or "general"),
                "seniority": str(item.get("seniority") or "mid"),
                "technologies": list(item.get("technologies") or []),
                "version": int(item.get("version") or 1),
                "sha256": str(item.get("sha256") or hashlib.sha256(md.encode("utf-8")).hexdigest()),
                "source_path": str(JD_DATA_DIR / str(item.get("filename") or f"{jid}.md")),
                "markdown_text": md,
                "requirements": parsed["requirements"],
                "is_custom": False,
            }
        )


def _materialize_job_path(db: PlatformDB, job: Dict[str, Any]) -> str:
    src = Path(str(job.get("source_path") or ""))
    if src.is_file() and hashlib.sha256(src.read_bytes()).hexdigest() == job.get("sha256"):
        return str(src)
    cache_dir = db.db_path.parent / "jd_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    out = cache_dir / f"{job['sha256']}.md"
    if not out.is_file():
        out.write_text(str(job.get("markdown_text") or ""), encoding="utf-8")
    return str(out)


def _format_candidate_for_api(
    db: PlatformDB,
    cand: Dict[str, Any],
    stages: List[Dict[str, Any]],
    *,
    blind_mode: bool,
    overrides: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    out = {
        "candidate_id": cand["candidate_id"],
        "batch_id": cand["batch_id"],
        "candidate_label": cand["candidate_label"],
        "resume_sha256": cand["resume_sha256"],
        "state": cand["state"],
        "profile": cand["profile"],
        "repos": cand["repos"],
        "build_results": cand["build_results"],
        "brief": cand["brief"],
        "screening_signals": cand["screening_signals"],
        "priority": cand["priority"],
        "from_cache": cand["from_cache"],
        "error_message": cand["error_message"],
        "error_stage": cand["error_stage"],
        "manual_override": cand["manual_override"],
        "needs_ocr": cand["needs_ocr"],
        "stages": stages,
        "overrides": overrides or [],
        "blind_mode": blind_mode,
        "identity": None if blind_mode else db.get_quarantined_identity(cand["resume_sha256"]),
    }
    return out


def _synthesize_persona_answer(
    persona_id: str,
    suggestion: Dict[str, Any],
    cand: Dict[str, Any],
    turn_num: int,
) -> str:
    """Synthesize deterministic offline persona answer matching eval/personas.py archetypes."""
    proj_name = str(suggestion.get("project") or "the project")
    hint = str(suggestion.get("answer_key_hint") or "").strip()
    brief = cand.get("brief") or {}
    proj_info: Dict[str, Any] = next(
        (p for p in (brief.get("projects") or []) if isinstance(p, dict) and p.get("name") == proj_name),
        {},
    )
    summary = str(proj_info.get("summary") or proj_name)
    hint_snippet = hint[:180] if hint else summary[:180]

    if persona_id in ("A_genuine_fluent", "G_failed_build"):
        return (
            f"In {proj_name}, the implementation handles requests through structured modules: "
            f"{hint_snippet}. During turn {turn_num} verification, state transitions and error cases "
            f"are checked against edge inputs and unit tests."
        )
    if persona_id == "B_genuine_terse":
        return f"{proj_name}: {hint_snippet[:100]} — tested end to end."
    if persona_id == "C_genuine_non_native":
        return f"For {proj_name}, my code is organize like this: {hint_snippet[:130]}. It checks input and avoids crash."
    if persona_id == "D_ai_fed_generic":
        return (
            f"In modern software engineering, {proj_name} follows clean separation of concerns, "
            f"modular architecture, scalability, and maintainability best practices."
        )
    if persona_id == "E_copied_repo":
        return f"I built {proj_name} quickly for a class assignment using standard utilities."
    if persona_id == "F_partial_author":
        return f"For {proj_name}, I wrote the core flow ({hint_snippet[:80]}), while another teammate handled tests."
    if persona_id == "H_overclaimer":
        return (
            f"I built {proj_name} end to end with enterprise Redis caching, JWT auth, Kubernetes clusters, "
            f"and 99% coverage across all endpoints."
        )
    if persona_id == "I_forgetful_genuine":
        return (
            f"I do not recall exact line numbers from months ago, but {proj_name} checks inputs cleanly: {hint_snippet[:90]}."
        )
    return f"In {proj_name}, {hint_snippet[:120]}."


class PlatformRuntime:
    """Container holding DB, RepoStore, EngineCoordinator, and PipelineOrchestrator."""

    def __init__(
        self,
        *,
        data_dir: Path,
        seed_samples: bool = True,
        web_dist: Optional[Path] = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir = self.data_dir / "uploads"
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.db = PlatformDB(self.data_dir / "platform.db")
        self.repo_store = RepoStore(self.data_dir / "repo_store")
        self.coordinator = EngineCoordinator(self.db.event_store)
        self.sse = SSEHub()
        self.orchestrator = PipelineOrchestrator(
            self.db,
            self.repo_store,
            engine_coordinator=self.coordinator,
            sse_hub=self.sse,
        )
        self.web_dist = Path(web_dist) if web_dist else DEFAULT_WEB_DIST
        self._bg_lock = threading.Lock()
        self._bg_threads: Dict[str, threading.Thread] = {}

        for k, v in _default_settings().items():
            if self.db.get_setting(k) is None:
                self.db.set_setting(k, v)
        _seed_library_jobs(self.db)
        if seed_samples and STARTER_KIT_DIR.is_dir() and not self.repo_store.list_all():
            seed_sample_bundles(self.repo_store, STARTER_KIT_DIR)
        self.orchestrator.recover_interrupted_batches()

    def current_settings(self) -> Dict[str, Any]:
        merged = _default_settings()
        merged.update(self.db.get_all_settings())
        return merged

    def start_batch_async(self, batch_id: str) -> None:
        with self._bg_lock:
            t = threading.Thread(target=self.orchestrator.run_batch, args=(batch_id,), daemon=True)
            self._bg_threads[batch_id] = t
            t.start()

    def shutdown(self) -> None:
        for t in list(self._bg_threads.values()):
            if t.is_alive():
                t.join(timeout=2.0)


def create_app(
    *,
    data_dir: Optional[Path] = None,
    seed_samples: bool = True,
    web_dist: Optional[Path] = None,
) -> FastAPI:
    eff_data = Path(data_dir or os.environ.get("AI_INTERVIEWER_DATA_DIR") or (PLATFORM_ROOT / "data"))
    runtime = PlatformRuntime(data_dir=eff_data, seed_samples=seed_samples, web_dist=web_dist)

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        runtime.shutdown()

    app = FastAPI(
        title="AI Interviewer Platform API",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url="/openapi.json",
        lifespan=_lifespan,
    )
    app.state.runtime = runtime

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next: Any) -> Response:
        response = cast(Response, await call_next(request))
        response.headers["Content-Security-Policy"] = DEFAULT_CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    # ---- Health & Personas ----
    @app.get("/api/health")
    def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "version": "1.0.0",
            "engine_version": runtime.orchestrator.engine_version,
            "default_bind": "127.0.0.1",
            "settings": runtime.current_settings(),
        }

    @app.get("/api/personas")
    def list_personas() -> Dict[str, Any]:
        return {"personas": list(_PERSONA_NAMES)}

    # ---- Jobs ----
    @app.get("/api/jobs")
    def api_list_jobs(
        q: str = "",
        family: Optional[str] = None,
        seniority: Optional[str] = None,
        technology: Optional[str] = None,
    ) -> Dict[str, Any]:
        jobs = runtime.db.list_jobs()
        out: List[Dict[str, Any]] = []
        ql = q.strip().lower()
        fl = family.strip().lower() if family else None
        sl = seniority.strip().lower() if seniority else None
        tl = technology.strip().lower() if technology else None
        for j in jobs:
            if fl and j["family"].lower() != fl:
                continue
            if sl and j["seniority"].lower() != sl:
                continue
            techs = [str(t).lower() for t in j.get("technologies", [])]
            if tl and tl not in techs:
                continue
            if ql:
                hay = f"{j['job_id']} {j['title']} {j['family']} {' '.join(techs)} {j['markdown_text']}".lower()
                if ql not in hay:
                    continue
            out.append(j)
        return {"jobs": out, "total": len(out)}

    @app.get("/api/jobs/{job_id}")
    def api_get_job(job_id: str) -> Dict[str, Any]:
        job = runtime.db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        return job

    @app.post("/api/jobs/check")
    def api_check_job(req: JobCheckRequest) -> Dict[str, Any]:
        return asdict(check_jd_markdown(req.markdown_text))

    @app.post("/api/jobs/convert")
    def api_convert_job(req: JobConvertRequest) -> Dict[str, Any]:
        return dict(convert_jd_to_engine_format(req.raw_text, title=req.title or "Converted Role"))

    @app.post("/api/jobs/import")
    def api_import_job(req: JobImportRequest) -> Dict[str, Any]:
        parsed = parse_jd_markdown(req.markdown_text)
        if not parsed.get("requirements"):
            raise HTTPException(status_code=400, detail="Job description parses to zero requirements; add Requirements bullets.")
        sha = hashlib.sha256(req.markdown_text.encode("utf-8")).hexdigest()
        jid = req.job_id or f"custom-{sha[:10]}"
        rec = {
            "job_id": jid,
            "title": req.title,
            "family": req.family,
            "seniority": req.seniority,
            "technologies": req.technologies,
            "version": 1,
            "sha256": sha,
            "source_path": "",
            "markdown_text": req.markdown_text,
            "requirements": parsed["requirements"],
            "is_custom": True,
        }
        runtime.db.upsert_job(rec)
        saved = runtime.db.get_job(jid)
        assert saved is not None
        return saved

    @app.post("/api/jobs/{job_id}/duplicate")
    def api_duplicate_job(job_id: str, req: JobDuplicateRequest = Body(default_factory=JobDuplicateRequest)) -> Dict[str, Any]:
        orig = runtime.db.get_job(job_id)
        if not orig:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        new_id = req.new_job_id or f"{job_id}-copy-{secrets.token_hex(3)}"
        new_title = req.new_title or f"{orig['title']} (Copy)"
        rec = {
            "job_id": new_id,
            "title": new_title,
            "family": orig["family"],
            "seniority": orig["seniority"],
            "technologies": orig["technologies"],
            "version": 1,
            "sha256": orig["sha256"],
            "source_path": "",
            "markdown_text": orig["markdown_text"],
            "requirements": orig["requirements"],
            "is_custom": True,
        }
        runtime.db.upsert_job(rec)
        saved = runtime.db.get_job(new_id)
        assert saved is not None
        return saved

    @app.put("/api/jobs/{job_id}")
    def api_edit_job(job_id: str, req: JobEditRequest) -> Dict[str, Any]:
        orig = runtime.db.get_job(job_id)
        if not orig:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        parsed = parse_jd_markdown(req.markdown_text)
        if not parsed.get("requirements"):
            raise HTTPException(status_code=400, detail="Edited job description parses to zero requirements; save refused.")
        rec = {
            "job_id": job_id,
            "title": req.title if req.title is not None else orig["title"],
            "family": req.family if req.family is not None else orig["family"],
            "seniority": req.seniority if req.seniority is not None else orig["seniority"],
            "technologies": req.technologies if req.technologies is not None else orig["technologies"],
            "version": int(orig["version"]) + 1,
            "sha256": hashlib.sha256(req.markdown_text.encode("utf-8")).hexdigest(),
            "source_path": "",
            "markdown_text": req.markdown_text,
            "requirements": parsed["requirements"],
            "is_custom": True,
            "created_at": orig["created_at"],
        }
        runtime.db.upsert_job(rec)
        saved = runtime.db.get_job(job_id)
        assert saved is not None
        return saved

    @app.get("/api/jobs/{job_id}/export")
    def api_export_job(job_id: str) -> PlainTextResponse:
        job = runtime.db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        return PlainTextResponse(
            str(job["markdown_text"]),
            headers={"Content-Disposition": f'attachment; filename="{job_id}.md"'},
        )

    @app.post("/api/jobs/match")
    def api_match_jobs(req: JobMatchRequest) -> Dict[str, Any]:
        text = req.resume_text or ""
        if not text and req.candidate_id:
            upload = runtime.db.get_candidate_upload(req.candidate_id)
            if upload and Path(upload["stored_path"]).is_file():
                p = Path(upload["stored_path"])
                ext = extract_resume_text(pdf_path=p) if upload["file_kind"] == "pdf" else extract_resume_text(text_path=p)
                text = ext.text
        if not text.strip():
            raise HTTPException(status_code=400, detail="Provide resume_text or a valid candidate_id.")
        prof = extract_resume_profile(text, resume_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())
        matches = match_resume_to_jobs(prof, top_k=max(1, min(10, req.top_k)))
        return {"matches": matches}

    # ---- Batches & Uploads ----
    @app.get("/api/batches")
    def api_list_batches() -> Dict[str, Any]:
        batches = runtime.db.list_batches()
        enriched = []
        for b in batches:
            cands = runtime.db.list_candidates(b["batch_id"])
            summary = runtime.db.get_batch_stage_summary(b["batch_id"])
            enriched.append({**b, "candidate_count": len(cands), "summary": summary})
        return {"batches": enriched}

    @app.post("/api/batches")
    def api_create_batch(req: BatchCreateRequest) -> Dict[str, Any]:
        if req.mode not in ("copilot", "ai_only"):
            raise HTTPException(status_code=400, detail="mode must be 'copilot' or 'ai_only'.")
        job = runtime.db.get_job(req.job_id)
        if not job:
            raise HTTPException(status_code=404, detail=f"Job '{req.job_id}' not found.")
        cur_settings = runtime.current_settings()
        eff_settings = {
            "network_fetch_enabled": bool(req.settings.get("network_fetch_enabled", cur_settings["network_fetch_enabled"])),
            "sandbox_build_enabled": bool(req.settings.get("sandbox_build_enabled", cur_settings["sandbox_build_enabled"])),
            "mode": req.mode,
            "auto_assign": bool(req.auto_assign),
        }
        batch_id = f"batch_{int(time.time())}_{secrets.token_hex(3)}"
        batch = runtime.db.create_batch(batch_id, job["job_id"], job["sha256"], mode=req.mode, settings=eff_settings)
        return {**batch, "candidate_count": 0, "summary": runtime.db.get_batch_stage_summary(batch_id)}

    @app.get("/api/batches/{batch_id}")
    def api_get_batch(batch_id: str) -> Dict[str, Any]:
        batch = runtime.db.get_batch(batch_id)
        if not batch:
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        cands = runtime.db.list_candidates(batch_id)
        return {
            **batch,
            "candidate_count": len(cands),
            "summary": runtime.db.get_batch_stage_summary(batch_id),
        }

    @app.post("/api/batches/{batch_id}/uploads")
    async def api_upload_resumes(
        batch_id: str,
        files: List[UploadFile] = File(...),
        relative_paths: Optional[List[str]] = Form(default=None),
    ) -> Dict[str, Any]:
        batch = runtime.db.get_batch(batch_id)
        if not batch:
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        raw_pairs: List[tuple[str, bytes]] = []
        for idx, f in enumerate(files):
            content = await f.read()
            rel = (relative_paths[idx] if relative_paths and idx < len(relative_paths) else None) or f.filename or f"file_{idx}.txt"
            raw_pairs.append((rel, content))
        try:
            descriptors = store_batch_uploads(runtime.uploads_dir, batch_id, raw_pairs)
        except UploadValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        created = runtime.db.add_batch_uploads(batch_id, descriptors, PIPELINE_STAGES)
        return {"uploaded": len(descriptors), "candidates": created}

    @app.post("/api/batches/{batch_id}/start")
    def api_start_batch(batch_id: str, sync: bool = Query(default=False)) -> Dict[str, Any]:
        batch = runtime.db.get_batch(batch_id)
        if not batch:
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        if sync:
            return runtime.orchestrator.run_batch(batch_id)
        runtime.start_batch_async(batch_id)
        return {"batch_id": batch_id, "status": "running"}

    @app.post("/api/batches/{batch_id}/pause")
    def api_pause_batch(batch_id: str) -> Dict[str, Any]:
        if not runtime.db.get_batch(batch_id):
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        runtime.orchestrator.pause_batch(batch_id)
        return {"batch_id": batch_id, "status": "paused"}

    @app.post("/api/batches/{batch_id}/resume")
    def api_resume_batch(batch_id: str, sync: bool = Query(default=False)) -> Dict[str, Any]:
        if not runtime.db.get_batch(batch_id):
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        if sync:
            return runtime.orchestrator.resume_batch(batch_id)
        runtime.db.reset_interrupted_running_stages()
        runtime.start_batch_async(batch_id)
        return {"batch_id": batch_id, "status": "running"}

    @app.post("/api/batches/{batch_id}/cancel")
    def api_cancel_batch(batch_id: str) -> Dict[str, Any]:
        if not runtime.db.get_batch(batch_id):
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        runtime.orchestrator.cancel_batch(batch_id)
        return {"batch_id": batch_id, "status": "cancelled"}

    @app.post("/api/batches/{batch_id}/retry-failed")
    def api_retry_failed_batch(batch_id: str, sync: bool = Query(default=False)) -> Dict[str, Any]:
        if not runtime.db.get_batch(batch_id):
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        retried = runtime.orchestrator.retry_failed(batch_id)
        if retried > 0:
            if sync:
                res = runtime.orchestrator.run_batch(batch_id)
                return {"retried": retried, **res}
            runtime.start_batch_async(batch_id)
        return {"retried": retried, "batch_id": batch_id}

    @app.get("/api/batches/{batch_id}/events")
    def api_batch_sse(batch_id: str, once: bool = Query(default=False)) -> StreamingResponse:
        if not runtime.db.get_batch(batch_id):
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")

        def _gen():
            summary = runtime.db.get_batch_stage_summary(batch_id)
            yield f"event: snapshot\ndata: {json.dumps({'type': 'snapshot', 'batch_id': batch_id, 'summary': summary})}\n\n"
            if once:
                return
            stop_ev = threading.Event()
            try:
                for line in runtime.sse.iter_sse_lines(batch_id, heartbeat_s=5.0, stop_event=stop_ev):
                    yield line
            finally:
                stop_ev.set()

        return StreamingResponse(_gen(), media_type="text/event-stream")

    @app.get("/api/batches/{batch_id}/priority")
    def api_batch_priority(batch_id: str) -> Dict[str, Any]:
        batch = runtime.db.get_batch(batch_id)
        if not batch:
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        job = runtime.db.get_job(batch["job_id"])
        reqs = list((job or {}).get("requirements") or [])
        cands = runtime.db.list_candidates(batch_id)

        entries: List[PriorityEntry] = []
        for c in cands:
            sigs = c.get("screening_signals")
            if not sigs:
                continue
            entries.append(
                compute_priority(
                    sigs,
                    reqs,
                    candidate_id=c["candidate_id"],
                    candidate_label=c["candidate_label"],
                )
            )
        ranked = rank_priority_entries(entries)
        blind = bool(runtime.current_settings().get("blind_mode", True))
        by_cid = {c["candidate_id"]: c for c in cands}
        rows = []
        for idx, pe in enumerate(ranked, 1):
            c = by_cid[pe.candidate_id]
            d = pe.to_dict()
            d["rank"] = idx
            d["state"] = c["state"]
            d["identity"] = None if blind else runtime.db.get_quarantined_identity(c["resume_sha256"])
            rows.append(d)
        return {"batch_id": batch_id, "job_id": batch["job_id"], "entries": rows}

    @app.get("/api/batches/{batch_id}/observations")
    def api_batch_observations(batch_id: str) -> Dict[str, Any]:
        if not runtime.db.get_batch(batch_id):
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        from screening.observations import detect_batch_observations  # local optional import (Step 17)

        try:
            obs = detect_batch_observations(runtime.db.list_candidates(batch_id))
            return {"batch_id": batch_id, "observations": obs}
        except Exception:
            return {"batch_id": batch_id, "observations": []}

    @app.post("/api/batches/{batch_id}/candidate-links")
    def api_bulk_candidate_links(batch_id: str, req: BatchBulkLinksRequest) -> Dict[str, Any]:
        if not runtime.db.get_batch(batch_id):
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        prio = api_batch_priority(batch_id)["entries"]
        target_ids = list(req.candidate_ids) if req.candidate_ids else [e["candidate_id"] for e in prio[: req.top_k]]
        links = []
        for cid in target_ids:
            started = api_start_interview(
                InterviewStartRequest(
                    candidate_id=cid,
                    mode=req.mode,
                    answer_source="human",
                    generate_portal_token=True,
                    ttl_hours=req.ttl_hours,
                )
            )
            links.append(
                {
                    "candidate_id": cid,
                    "interview_id": started["interview"]["interview_id"],
                    "portal_token": started["interview"]["portal_token"],
                }
            )
        return {"links": links}

    # ---- Candidates ----
    @app.get("/api/batches/{batch_id}/candidates")
    def api_list_candidates(
        batch_id: str,
        state: Optional[str] = None,
        chip: Optional[str] = None,
        q: str = "",
    ) -> Dict[str, Any]:
        if not runtime.db.get_batch(batch_id):
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        blind = bool(runtime.current_settings().get("blind_mode", True))
        ql = q.strip().lower()
        out = []
        for c in runtime.db.list_candidates(batch_id):
            if state and c["state"] != state:
                continue
            prio = c.get("priority") or {}
            chips = [ch.get("code") for ch in (prio.get("verification_chips") or [])]
            if chip and chip not in chips:
                continue
            if ql:
                hay = f"{c['candidate_label']} {c['candidate_id']} {json.dumps(c.get('profile') or {})}".lower()
                if ql not in hay:
                    continue
            stages = runtime.db.get_candidate_stages(c["candidate_id"])
            out.append(_format_candidate_for_api(runtime.db, c, stages, blind_mode=blind))
        return {"candidates": out, "blind_mode": blind}

    @app.get("/api/candidates/{candidate_id}")
    def api_get_candidate(candidate_id: str) -> Dict[str, Any]:
        c = runtime.db.get_candidate(candidate_id)
        if not c or c["deleted_at"] is not None:
            raise HTTPException(status_code=404, detail=f"Candidate '{candidate_id}' not found.")
        blind = bool(runtime.current_settings().get("blind_mode", True))
        stages = runtime.db.get_candidate_stages(candidate_id)
        overrides = runtime.db.list_overrides(candidate_id)
        iv = next((i for i in runtime.db.list_interviews(c["batch_id"]) if i["candidate_id"] == candidate_id), None)
        rep = runtime.db.get_report_for_candidate(candidate_id)
        res = _format_candidate_for_api(runtime.db, c, stages, blind_mode=blind, overrides=overrides)
        res["interview"] = iv
        res["report"] = rep
        return res

    @app.post("/api/candidates/{candidate_id}/retry")
    def api_retry_candidate(candidate_id: str, sync: bool = Query(default=False)) -> Dict[str, Any]:
        c = runtime.db.get_candidate(candidate_id)
        if not c:
            raise HTTPException(status_code=404, detail="Candidate not found.")
        runtime.orchestrator.retry_candidate(c["batch_id"], candidate_id)
        if sync:
            runtime.orchestrator.run_batch(c["batch_id"])
        else:
            runtime.start_batch_async(c["batch_id"])
        return {"candidate_id": candidate_id, "status": "retrying"}

    @app.post("/api/candidates/{candidate_id}/overrides")
    def api_record_override(candidate_id: str, req: CandidateOverrideRequest) -> Dict[str, Any]:
        c = runtime.db.get_candidate(candidate_id)
        if not c:
            raise HTTPException(status_code=404, detail="Candidate not found.")
        profile = dict(c.get("profile") or {})
        old_val = profile.get(req.field_path)
        profile[req.field_path] = req.new_value
        oid = f"ov_{secrets.token_hex(6)}"
        runtime.db.record_override(oid, candidate_id, req.actor, req.field_path, old_val, req.new_value, req.reason)
        runtime.db.update_candidate_fields(candidate_id, profile=profile, manual_override=True)
        return {"override_id": oid, "manual_override": True, "overrides": runtime.db.list_overrides(candidate_id)}

    @app.delete("/api/candidates/{candidate_id}")
    def api_delete_candidate(candidate_id: str) -> Dict[str, Any]:
        c = runtime.db.get_candidate(candidate_id)
        if not c:
            raise HTTPException(status_code=404, detail="Candidate not found.")
        runtime.db.soft_delete_candidate(candidate_id)
        upload = runtime.db.get_candidate_upload(candidate_id)
        if upload and Path(upload["stored_path"]).is_file():
            try:
                Path(upload["stored_path"]).unlink()
            except OSError:
                pass
        return {"candidate_id": candidate_id, "deleted": True}

    # ---- Interviews (Strict Call Order + 10-Question Enforcement) ----
    def _ensure_engine_live_and_call(iv: Dict[str, Any], method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        try:
            return runtime.coordinator.call_method(iv["interview_id"], method, params or {})
        except EngineTimeoutError as exc:
            raise HTTPException(status_code=504, detail=f"Engine timeout during '{method}': {exc}") from exc
        except EngineError as exc:
            raise HTTPException(status_code=400, detail=f"Engine error during '{method}': {exc}") from exc

    @app.get("/api/interviews")
    def api_list_interviews(batch_id: Optional[str] = None) -> Dict[str, Any]:
        return {"interviews": runtime.db.list_interviews(batch_id=batch_id)}

    @app.post("/api/interviews/start")
    def api_start_interview(req: InterviewStartRequest) -> Dict[str, Any]:
        cand = runtime.db.get_candidate(req.candidate_id)
        if not cand or cand["deleted_at"] is not None:
            raise HTTPException(status_code=404, detail="Candidate not found.")
        if cand["state"] in ("Ingested", "Extracted", "Fetched", "Failed"):
            raise HTTPException(status_code=400, detail=f"Candidate state '{cand['state']}' is not ready to interview.")
        if req.mode not in ("copilot", "ai_only"):
            raise HTTPException(status_code=400, detail="mode must be 'copilot' or 'ai_only'.")

        batch = runtime.db.get_batch(cand["batch_id"])
        job = runtime.db.get_job((batch or {}).get("job_id", ""))
        if not batch or not job:
            raise HTTPException(status_code=400, detail="Associated batch or job not found.")

        upload = runtime.db.get_candidate_upload(req.candidate_id)
        if not upload:
            raise HTTPException(status_code=400, detail="Candidate upload missing.")

        resume_param: Dict[str, str] = {}
        if upload["file_kind"] == "pdf":
            resume_param["pdf_path"] = str(upload["stored_path"])
        else:
            resume_param["text_path"] = str(upload["stored_path"])
            if upload.get("companion_pdf_path"):
                resume_param["pdf_path"] = str(upload["companion_pdf_path"])

        repos_param = [
            {
                "name": str(r.get("url") or "").rstrip("/").rsplit("/", 1)[-1] or str(r.get("name")),
                "url": str(r["url"]),
                "path": str(r["path"]),
            }
            for r in (cand.get("repos") or [])
            if r.get("matched") and r.get("path")
        ]
        jd_path = _materialize_job_path(runtime.db, job)
        engine_builds = list((cand.get("build_results") or {}).get("engine_build_results") or [])

        iv_id = f"iv_{req.candidate_id}_{secrets.token_hex(4)}"
        token = secrets.token_urlsafe(24) if (req.generate_portal_token or req.answer_source == "human") else None
        expires = time.time() + max(1, req.ttl_hours) * 3600.0 if token else None

        reply = runtime.coordinator.call_method(
            iv_id,
            "start",
            {
                "resume": resume_param,
                "repos": repos_param,
                "job_description": {"path": jd_path},
                "build_results": engine_builds,
                "mode": req.mode,
            },
        )
        iv = {
            "interview_id": iv_id,
            "candidate_id": req.candidate_id,
            "batch_id": cand["batch_id"],
            "job_id": job["job_id"],
            "mode": req.mode,
            "status": _PHASE_AFTER_START,
            "question_count": 0,
            "max_questions": 10,
            "current_suggestion": None,
            "latest_notes": {"verified": [], "contradicted": [], "unclear": []},
            "last_feedback": None,
            "portal_token": token,
            "portal_expires_at": expires,
            "answer_source": req.answer_source,
            "simulated_flag": req.answer_source == "simulated",
            "transcript": [],
        }
        runtime.db.upsert_interview(iv)
        runtime.db.update_candidate_fields(req.candidate_id, state="InterviewInProgress")
        saved_iv = runtime.db.get_interview(iv_id)
        return {"interview": saved_iv, "brief": reply}

    @app.get("/api/interviews/{interview_id}")
    def api_get_interview(interview_id: str) -> Dict[str, Any]:
        iv = runtime.db.get_interview(interview_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interview not found.")
        cand = runtime.db.get_candidate(iv["candidate_id"])
        rep = runtime.db.get_report_for_interview(interview_id)
        return {"interview": iv, "candidate": cand, "report": rep}

    @app.post("/api/interviews/{interview_id}/suggest")
    def api_interview_suggest(interview_id: str) -> Dict[str, Any]:
        iv = runtime.db.get_interview(interview_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interview not found.")
        if iv["status"] != _PHASE_AFTER_START:
            raise HTTPException(
                status_code=409,
                detail=f"Wrong call order: cannot call 'suggest' while interview is in state '{iv['status']}'.",
            )
        if int(iv["question_count"]) >= 10:
            raise HTTPException(
                status_code=400,
                detail="Maximum 10 questions reached; call /report or /end instead.",
            )

        res = _ensure_engine_live_and_call(iv, "suggest", {})
        if res.get("question") is None:
            iv["status"] = _PHASE_READY_REPORT
            iv["current_suggestion"] = res
            runtime.db.upsert_interview(iv)
            return {"interview": runtime.db.get_interview(interview_id), "suggestion": res, "done": True}

        iv["status"] = _PHASE_AFTER_SUGGEST
        iv["current_suggestion"] = res
        runtime.db.upsert_interview(iv)
        return {"interview": runtime.db.get_interview(interview_id), "suggestion": res, "done": False}

    @app.post("/api/interviews/{interview_id}/asked")
    def api_interview_asked(interview_id: str, req: InterviewAskedRequest) -> Dict[str, Any]:
        iv = runtime.db.get_interview(interview_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interview not found.")
        if int(iv["question_count"]) >= 10:
            raise HTTPException(status_code=400, detail="Maximum 10 questions reached; eleventh question is blocked.")
        if iv["status"] != _PHASE_AFTER_SUGGEST:
            raise HTTPException(
                status_code=409,
                detail=f"Wrong call order: 'asked' requires state '{_PHASE_AFTER_SUGGEST}', got '{iv['status']}'.",
            )
        q_text = req.question.strip()
        if not q_text:
            raise HTTPException(status_code=400, detail="Question cannot be empty.")
        if iv["mode"] == "ai_only":
            sug_q = str((iv.get("current_suggestion") or {}).get("question") or "").strip()
            if q_text != sug_q:
                raise HTTPException(status_code=400, detail="AI-only mode requires asking the exact suggested question verbatim.")

        res = _ensure_engine_live_and_call(iv, "asked", {"question": q_text})
        iv["question_count"] = int(iv["question_count"]) + 1
        iv["status"] = _PHASE_AFTER_ASKED
        iv["pending_question"] = q_text
        transcript = list(iv.get("transcript") or [])
        sug = iv.get("current_suggestion") or {}
        transcript.append(
            {
                "turn": iv["question_count"],
                "question": q_text,
                "suggested_question": sug.get("question"),
                "reason": sug.get("reason"),
                "area": sug.get("area"),
                "project": sug.get("project"),
                "answer": None,
                "assessment": None,
                "follow_up": None,
                "simulated": bool(iv.get("simulated_flag")),
            }
        )
        iv["transcript"] = transcript
        runtime.db.upsert_interview(iv)
        return {"interview": runtime.db.get_interview(interview_id), "result": res}

    @app.post("/api/interviews/{interview_id}/record")
    def api_interview_record(interview_id: str, req: InterviewRecordRequest) -> Dict[str, Any]:
        iv = runtime.db.get_interview(interview_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interview not found.")
        if iv["status"] != _PHASE_AFTER_ASKED:
            raise HTTPException(
                status_code=409,
                detail=f"Wrong call order: 'record' requires state '{_PHASE_AFTER_ASKED}', got '{iv['status']}'.",
            )
        res = _ensure_engine_live_and_call(iv, "record", {"candidate_answer": req.candidate_answer})
        iv["status"] = _PHASE_AFTER_RECORD
        iv["last_feedback"] = res
        transcript = list(iv.get("transcript") or [])
        if transcript:
            transcript[-1]["answer"] = req.candidate_answer
            transcript[-1]["assessment"] = res.get("assessment")
            transcript[-1]["follow_up"] = res.get("follow_up")
            transcript[-1]["evidence"] = res.get("evidence") or []
        iv["transcript"] = transcript
        runtime.db.upsert_interview(iv)
        return {"interview": runtime.db.get_interview(interview_id), "feedback": res}

    @app.post("/api/interviews/{interview_id}/notes")
    def api_interview_notes(interview_id: str) -> Dict[str, Any]:
        iv = runtime.db.get_interview(interview_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interview not found.")
        if iv["status"] != _PHASE_AFTER_RECORD:
            raise HTTPException(
                status_code=409,
                detail=f"Wrong call order: 'notes' requires state '{_PHASE_AFTER_RECORD}', got '{iv['status']}'.",
            )
        res = _ensure_engine_live_and_call(iv, "notes", {})
        iv["latest_notes"] = res
        iv["status"] = _PHASE_READY_REPORT if int(iv["question_count"]) >= 10 else _PHASE_AFTER_START
        runtime.db.upsert_interview(iv)
        return {"interview": runtime.db.get_interview(interview_id), "notes": res}

    @app.post("/api/interviews/{interview_id}/end")
    def api_interview_end(interview_id: str) -> Dict[str, Any]:
        iv = runtime.db.get_interview(interview_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interview not found.")
        if iv["status"] == _PHASE_REPORTED:
            return {"interview": iv}
        if iv["status"] in (_PHASE_AFTER_ASKED, _PHASE_AFTER_RECORD):
            raise HTTPException(
                status_code=409,
                detail=f"Complete current answer/notes turn before ending (current state: '{iv['status']}').",
            )
        iv["status"] = _PHASE_READY_REPORT
        runtime.db.upsert_interview(iv)
        return {"interview": runtime.db.get_interview(interview_id)}

    @app.post("/api/interviews/{interview_id}/report")
    def api_interview_report(interview_id: str) -> Dict[str, Any]:
        iv = runtime.db.get_interview(interview_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interview not found.")
        existing_rep = runtime.db.get_report_for_interview(interview_id)
        if existing_rep is not None:
            return {"interview": iv, "report": existing_rep["report"], "report_record": existing_rep}
        if iv["status"] not in (_PHASE_AFTER_START, _PHASE_READY_REPORT):
            raise HTTPException(
                status_code=409,
                detail=f"Wrong call order: cannot finalize report in state '{iv['status']}'. Finish notes or call /end.",
            )

        res = _ensure_engine_live_and_call(iv, "report", {})
        rep_id = f"rep_{interview_id}"
        runtime.db.save_report(
            {
                "report_id": rep_id,
                "interview_id": interview_id,
                "candidate_id": iv["candidate_id"],
                "batch_id": iv["batch_id"],
                "job_id": iv["job_id"],
                "verdict": str(res.get("verdict") or "Inconclusive"),
                "summary": str(res.get("summary") or ""),
                "report": res,
            }
        )
        iv["status"] = _PHASE_REPORTED
        runtime.db.upsert_interview(iv)
        runtime.db.update_candidate_fields(iv["candidate_id"], state="Reported")
        return {
            "interview": runtime.db.get_interview(interview_id),
            "report": res,
            "report_record": runtime.db.get_report_for_interview(interview_id),
        }

    @app.post("/api/interviews/{interview_id}/pause")
    def api_interview_pause(interview_id: str) -> Dict[str, Any]:
        iv = runtime.db.get_interview(interview_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interview not found.")
        if iv["status"] == _PHASE_PAUSED:
            return {"interview": iv}
        if iv["status"] not in (_PHASE_AFTER_START, _PHASE_AFTER_SUGGEST, _PHASE_READY_REPORT):
            raise HTTPException(status_code=409, detail=f"Cannot pause mid-turn while in state '{iv['status']}'.")
        runtime.db.set_setting(f"iv_resume_state:{interview_id}", iv["status"])
        iv["status"] = _PHASE_PAUSED
        runtime.db.upsert_interview(iv)
        runtime.coordinator.close_interview(interview_id)
        runtime.db.update_candidate_fields(iv["candidate_id"], state="InterviewPaused")
        return {"interview": runtime.db.get_interview(interview_id)}

    @app.post("/api/interviews/{interview_id}/resume")
    def api_interview_resume(interview_id: str) -> Dict[str, Any]:
        iv = runtime.db.get_interview(interview_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interview not found.")
        if iv["status"] != _PHASE_PAUSED:
            return {"interview": iv, "replayed": False}
        prev_status = runtime.db.get_setting(f"iv_resume_state:{interview_id}", _PHASE_AFTER_START)
        runtime.coordinator.recover_process(interview_id)
        iv["status"] = prev_status
        runtime.db.upsert_interview(iv)
        runtime.db.update_candidate_fields(iv["candidate_id"], state="InterviewInProgress")
        return {"interview": runtime.db.get_interview(interview_id), "replayed": True}

    @app.post("/api/interviews/{interview_id}/replay")
    def api_interview_replay(interview_id: str) -> Dict[str, Any]:
        iv = runtime.db.get_interview(interview_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interview not found.")
        return runtime.coordinator.replay(interview_id)

    @app.post("/api/interviews/{interview_id}/simulate-step")
    def api_interview_simulate_step(interview_id: str, req: InterviewSimulateStepRequest) -> Dict[str, Any]:
        iv = runtime.db.get_interview(interview_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interview not found.")
        cand = runtime.db.get_candidate(iv["candidate_id"])
        if not cand:
            raise HTTPException(status_code=404, detail="Candidate not found.")

        sug_out = api_interview_suggest(interview_id)
        if sug_out["done"]:
            return {"done": True, "interview": sug_out["interview"], "suggestion": sug_out["suggestion"]}

        sug = sug_out["suggestion"]
        q_to_ask = req.question_override.strip() if req.question_override and iv["mode"] == "copilot" else str(sug["question"])
        api_interview_asked(interview_id, InterviewAskedRequest(question=q_to_ask))

        iv_now = runtime.db.get_interview(interview_id)
        assert iv_now is not None
        iv_now["simulated_flag"] = True
        runtime.db.upsert_interview(iv_now)

        ans = req.scripted_answer
        if ans is None:
            ans = _synthesize_persona_answer(req.persona_id, sug, cand, int(iv_now["question_count"]))

        rec_out = api_interview_record(interview_id, InterviewRecordRequest(candidate_answer=ans))
        notes_out = api_interview_notes(interview_id)
        iv_final = notes_out["interview"]
        # Mark turn explicitly simulated in transcript record
        tr = list(iv_final.get("transcript") or [])
        if tr:
            tr[-1]["simulated"] = True
            tr[-1]["persona_id"] = req.persona_id
            iv_final["transcript"] = tr
            runtime.db.upsert_interview(iv_final)
        return {
            "done": iv_final["status"] == _PHASE_READY_REPORT,
            "interview": runtime.db.get_interview(interview_id),
            "suggestion": sug,
            "answer": ans,
            "feedback": rec_out["feedback"],
            "notes": notes_out["notes"],
        }

    # ---- Candidate Portal (Candidate-Only Isolated View) ----
    @app.get("/api/portal/{token}")
    def api_portal_state(token: str) -> Dict[str, Any]:
        iv = runtime.db.get_interview_by_token(token)
        if not iv:
            raise HTTPException(status_code=404, detail="Invalid candidate portal link.")
        expired = bool(iv.get("portal_expires_at") and time.time() > float(iv["portal_expires_at"]))
        cand = runtime.db.get_candidate(iv["candidate_id"])
        # Intentionally exclude brief, notes, verification chips, and verdict!
        current_q = None
        if iv["status"] == _PHASE_AFTER_ASKED and iv.get("transcript"):
            current_q = iv["transcript"][-1].get("question")
        elif iv["status"] == _PHASE_AFTER_SUGGEST and iv.get("current_suggestion"):
            current_q = iv["current_suggestion"].get("question")
        return {
            "candidate_label": (cand or {}).get("candidate_label", "Candidate"),
            "status": iv["status"],
            "expired": expired,
            "question_number": iv["question_count"],
            "max_questions": iv["max_questions"],
            "current_question": current_q,
            "completed": iv["status"] in (_PHASE_READY_REPORT, _PHASE_REPORTED),
        }

    @app.post("/api/portal/{token}/answer")
    def api_portal_submit_answer(token: str, req: PortalAnswerRequest) -> Dict[str, Any]:
        iv = runtime.db.get_interview_by_token(token)
        if not iv:
            raise HTTPException(status_code=404, detail="Invalid candidate portal link.")
        if iv.get("portal_expires_at") and time.time() > float(iv["portal_expires_at"]):
            raise HTTPException(status_code=403, detail="This candidate portal link has expired.")
        if iv["status"] == _PHASE_AFTER_SUGGEST and iv.get("current_suggestion", {}).get("question"):
            api_interview_asked(iv["interview_id"], InterviewAskedRequest(question=str(iv["current_suggestion"]["question"])))
        rec_out = api_interview_record(iv["interview_id"], InterviewRecordRequest(candidate_answer=req.candidate_answer))
        api_interview_notes(iv["interview_id"])
        return {"recorded": True, "portal": api_portal_state(token), "turn_complete": bool(rec_out)}

    # ---- Evidence Resolution (Opaque Server-Side Only) ----
    @app.get("/api/evidence/code")
    def api_evidence_code(
        candidate_id: str,
        repo: str,
        file: str,
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
        quote: Optional[str] = None,
    ) -> Dict[str, Any]:
        return resolve_code_evidence(
            runtime.db,
            candidate_id=candidate_id,
            repo=repo,
            file_path=file,
            start_line=start_line,
            end_line=end_line,
            quote=quote,
        )

    @app.get("/api/evidence/commit")
    def api_evidence_commit(
        candidate_id: str,
        repo: str,
        commit_sha: Optional[str] = None,
    ) -> Dict[str, Any]:
        blind = bool(runtime.current_settings().get("blind_mode", True))
        return resolve_commit_evidence(
            runtime.db,
            candidate_id=candidate_id,
            repo=repo,
            commit_sha=commit_sha,
            blind_mode=blind,
        )

    @app.get("/api/evidence/build")
    def api_evidence_build(
        candidate_id: str,
        repo: str,
        quote: Optional[str] = None,
    ) -> Dict[str, Any]:
        return resolve_build_evidence(runtime.db, candidate_id=candidate_id, repo=repo, quote=quote)

    @app.get("/api/evidence/answer")
    def api_evidence_answer(
        interview_id: str,
        turn: Optional[int] = None,
        quote: Optional[str] = None,
    ) -> Dict[str, Any]:
        return resolve_answer_evidence(runtime.db, interview_id=interview_id, turn=turn, quote=quote)

    @app.get("/api/evidence/resume")
    def api_evidence_resume(
        candidate_id: str,
        line: Optional[int] = None,
        quote: Optional[str] = None,
    ) -> Dict[str, Any]:
        return resolve_resume_evidence(runtime.db, candidate_id=candidate_id, line=line, quote=quote)

    @app.get("/api/evidence/job_description")
    def api_evidence_jd(
        job_id: str,
        quote: Optional[str] = None,
    ) -> Dict[str, Any]:
        return resolve_jd_evidence(runtime.db, job_id=job_id, quote=quote)

    # ---- Final Ranking (Engine) ----
    @app.post("/api/rankings")
    def api_run_final_ranking(req: RankingCreateRequest) -> Dict[str, Any]:
        if not req.interview_ids:
            raise HTTPException(status_code=400, detail="Select at least one finished interview to rank.")
        job = runtime.db.get_job(req.job_id)
        if not job:
            raise HTTPException(status_code=404, detail=f"Job '{req.job_id}' not found.")

        reports_payload: List[Dict[str, Any]] = []
        cand_by_id: Dict[str, Dict[str, Any]] = {}
        for iid in req.interview_ids:
            iv = runtime.db.get_interview(iid)
            if not iv:
                raise HTTPException(status_code=404, detail=f"Interview '{iid}' not found.")
            if iv["job_id"] != req.job_id:
                raise HTTPException(
                    status_code=400,
                    detail=f"Cannot mix job descriptions in one ranking run ('{iid}' used '{iv['job_id']}', expected '{req.job_id}').",
                )
            iv_batch = runtime.db.get_batch(iv["batch_id"])
            if iv_batch and iv_batch["job_sha256"] != job["sha256"]:
                raise HTTPException(
                    status_code=400,
                    detail=f"Job description version/hash mismatch for interview '{iid}'; all ranked interviews must share the exact job description.",
                )
            rep = runtime.db.get_report_for_interview(iid)
            if not rep:
                raise HTTPException(status_code=400, detail=f"Interview '{iid}' does not have a finalized report yet.")
            cand = runtime.db.get_candidate(iv["candidate_id"])
            reports_payload.append({"candidate": iv["candidate_id"], "report": rep["report"]})
            if cand:
                cand_by_id[iv["candidate_id"]] = cand

        jd_path = _materialize_job_path(runtime.db, job)
        res_a = runtime.coordinator.run_rank(job_description={"path": jd_path}, reports=reports_payload)
        res_b = runtime.coordinator.run_rank(job_description={"path": jd_path}, reports=list(reversed(reports_payload)))
        order_a = [r["candidate"] for r in (res_a.get("ranking") or [])]
        order_b = [r["candidate"] for r in (res_b.get("ranking") or [])]
        reproducible = order_a == order_b

        blind = bool(runtime.current_settings().get("blind_mode", True))
        enriched_rows = []
        for idx, r in enumerate(res_a.get("ranking") or [], 1):
            cid = str(r["candidate"])
            c = cand_by_id.get(cid)
            enriched_rows.append(
                {
                    "rank": idx,
                    "candidate_id": cid,
                    "candidate_label": (c or {}).get("candidate_label", cid),
                    "reason": r.get("reason", ""),
                    "identity": None if (blind or not c) else runtime.db.get_quarantined_identity(c["resume_sha256"]),
                }
            )

        ranking_id = f"rk_{int(time.time())}_{secrets.token_hex(3)}"
        record = {
            "ranking_id": ranking_id,
            "batch_id": req.batch_id,
            "job_id": job["job_id"],
            "job_sha256": job["sha256"],
            "interview_ids": list(req.interview_ids),
            "ranking": {"ranking": enriched_rows, "raw_engine_ranking": res_a, "reproducible": reproducible},
        }
        runtime.db.save_ranking(record)
        return record

    @app.get("/api/rankings/combined")
    def api_combined_view(batch_id: str, job_id: Optional[str] = None) -> Dict[str, Any]:
        batch = runtime.db.get_batch(batch_id)
        if not batch:
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        target_job_id = job_id or batch["job_id"]
        latest_rk = runtime.db.get_latest_ranking(target_job_id, batch_id=batch_id)
        final_rows = list(((latest_rk or {}).get("ranking") or {}).get("ranking") or [])
        interviewed_cids = {str(r["candidate_id"]) for r in final_rows}
        prio_rows = api_batch_priority(batch_id)["entries"]
        awaiting = [p for p in prio_rows if p["candidate_id"] not in interviewed_cids]
        return {
            "batch_id": batch_id,
            "job_id": target_job_id,
            "reproducible": ((latest_rk or {}).get("ranking") or {}).get("reproducible"),
            "interviewed_final_order": final_rows,
            "awaiting_interview_priority_order": awaiting,
            "numbers_merged": False,
        }

    # ---- Settings & Exports ----
    @app.get("/api/settings")
    def api_get_settings() -> Dict[str, Any]:
        return runtime.current_settings()

    @app.put("/api/settings")
    def api_update_settings(req: SettingsUpdateRequest) -> Dict[str, Any]:
        if req.blind_mode is not None:
            runtime.db.set_setting("blind_mode", bool(req.blind_mode))
        if req.network_fetch_enabled is not None:
            runtime.db.set_setting("network_fetch_enabled", bool(req.network_fetch_enabled))
        if req.sandbox_build_enabled is not None:
            runtime.db.set_setting("sandbox_build_enabled", bool(req.sandbox_build_enabled))
        if req.allowed_hosts is not None:
            runtime.db.set_setting("allowed_hosts", [str(h).strip().lower() for h in req.allowed_hosts if h.strip()])
        if req.retention_days is not None:
            runtime.db.set_setting("retention_days", max(1, min(365, int(req.retention_days))))
        return runtime.current_settings()

    # ---- Optional Bonus: Vague JD Detector & Public Candidate Sourcing (separate from offline interviews) ----
    def _load_bonus_sourcing() -> Any:
        import sys as _sys

        sub_root = str(PROJECT_ROOT / "submission")
        if sub_root not in _sys.path:
            _sys.path.insert(0, sub_root)
        from bonus import sourcing  # type: ignore[import-not-found]

        return sourcing

    @app.post("/api/bonus/analyze-jd")
    def api_bonus_analyze_jd(req: BonusAnalyzeJdRequest) -> Dict[str, Any]:
        if not req.jd_markdown.strip():
            raise HTTPException(status_code=400, detail="Job description text cannot be empty.")
        sourcing = _load_bonus_sourcing()
        res = sourcing.analyze_jd_vagueness(req.jd_markdown)
        return {
            "is_vague": res.is_vague,
            "reason": res.reason,
            "concrete_signal_count": res.concrete_signal_count,
            "signals_found": res.signals_found,
            "must_have": res.must_have,
            "good_to_have": res.good_to_have,
        }

    @app.post("/api/bonus/source")
    def api_bonus_source(req: BonusSourceRequest) -> Dict[str, Any]:
        if not req.jd_markdown.strip():
            raise HTTPException(status_code=400, detail="Job description text cannot be empty.")
        if not req.allow_network:
            raise HTTPException(
                status_code=400,
                detail="Online GitHub sourcing is disabled until allow_network=true is explicitly confirmed.",
            )
        sourcing = _load_bonus_sourcing()
        capped = max(1, min(10, int(req.max_users)))
        result: Dict[str, Any] = dict(sourcing.source_and_verify_candidates(req.jd_markdown, max_users=capped))
        return result

    @app.get("/api/exports/{batch_id}")
    def api_export_batch(batch_id: str, format: str = Query(default="json")) -> Response:
        batch = runtime.db.get_batch(batch_id)
        if not batch:
            raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
        prio = api_batch_priority(batch_id)["entries"]
        cands = runtime.db.list_candidates(batch_id)
        reports_map = {}
        for c in cands:
            rep = runtime.db.get_report_for_candidate(c["candidate_id"])
            if rep:
                reports_map[c["candidate_id"]] = rep["report"]
        combined = api_combined_view(batch_id, batch["job_id"])

        fmt = format.lower()
        if fmt == "json":
            return JSONResponse(
                {
                    "batch_id": batch_id,
                    "job_id": batch["job_id"],
                    "priority_list": prio,
                    "combined_view": combined,
                    "reports": reports_map,
                }
            )
        if fmt == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["rank", "candidate_id", "candidate_label", "state", "midpoint", "score_lower", "score_upper", "must_have", "nice_to_have", "chips", "verdict"])
            for row in prio:
                cid = row["candidate_id"]
                chips = ";".join(c["code"] for c in (row.get("verification_chips") or []))
                verdict = (reports_map.get(cid) or {}).get("verdict", "")
                writer.writerow([
                    row["rank"],
                    cid,
                    row["candidate_label"],
                    row["state"],
                    row["midpoint"],
                    row["score_lower"],
                    row["score_upper"],
                    f"{row['must_have_covered']}/{row['must_have_total']}",
                    f"{row['nice_to_have_covered']}/{row['nice_to_have_total']}",
                    chips,
                    verdict,
                ])
            return PlainTextResponse(
                buf.getvalue(),
                media_type="text/csv",
                headers={"Content-Disposition": f'attachment; filename="{batch_id}_report.csv"'},
            )
        if fmt in ("markdown", "md"):
            lines = [
                f"# Batch Export: {batch_id}",
                f"Job ID: `{batch['job_id']}`",
                "",
                "## Interview Priority (Pre-Interview)",
                "| Rank | Candidate | Midpoint | Interval | Must-Have | Chips |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
            for row in prio:
                chips = ", ".join(c["code"] for c in (row.get("verification_chips") or [])) or "none"
                lines.append(
                    f"| {row['rank']} | {row['candidate_label']} | {row['midpoint']:.2f} | [{row['score_lower']:.2f}, {row['score_upper']:.2f}] | {row['must_have_covered']}/{row['must_have_total']} | {chips} |"
                )
            lines.extend(["", "## Candidate Reports", ""])
            for cid, rep in reports_map.items():
                cand_obj = runtime.db.get_candidate(cid)
                lbl = (cand_obj or {}).get("candidate_label", cid)
                lines.append(f"### {lbl}: {rep.get('verdict')}")
                lines.append(str(rep.get("summary") or ""))
                lines.append("")
            return PlainTextResponse(
                "\n".join(lines),
                media_type="text/markdown",
                headers={"Content-Disposition": f'attachment; filename="{batch_id}_report.md"'},
            )
        raise HTTPException(status_code=400, detail="Unsupported export format; choose json, csv, or markdown.")

    # ---- Static Web UI Bundle (when built in Step 12+) ----
    if runtime.web_dist.is_dir():
        assets_dir = runtime.web_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str) -> Response:
            if full_path.startswith("api/") or full_path == "openapi.json":
                raise HTTPException(status_code=404, detail="Not found")
            index_file = runtime.web_dist / "index.html"
            if index_file.is_file():
                return FileResponse(str(index_file))
            raise HTTPException(status_code=404, detail="Frontend bundle not built yet.")

    return app


app = create_app()


def export_openapi_schema(output_path: Path) -> Path:
    """Export canonical OpenAPI JSON schema deterministically without needing live sockets."""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp_app = create_app(data_dir=Path(td), seed_samples=False)
        schema = tmp_app.openapi()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        try:
            make_tree_writable(Path(td) / "repo_store")
            shutil.rmtree(td, ignore_errors=True)
        except Exception:
            pass
    return output_path


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("api.main:app", host="127.0.0.1", port=8000, reload=False, workers=1)
