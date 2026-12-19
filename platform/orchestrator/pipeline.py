"""Bounded-concurrency pipeline orchestrator, state machine, cache, and SSE progress hub."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import queue
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from extract.identity import extract_identity
from extract.links import extract_links
from extract.profile import extract_resume_profile
from extract.text import extract_resume_text
from fetch.cloner import ClonePolicy, safe_clone
from fetch.resolver import ResolvedRepo, ResolveSettings, discover_repo_via_profile, resolve
from fetch.store import RepoStore
from screening.priority import compute_priority

from orchestrator.db import PlatformDB
from orchestrator.engine_client import EngineCoordinator

logger = logging.getLogger("platform.orchestrator.pipeline")

PIPELINE_STAGES: Tuple[str, ...] = ("extract", "fetch", "build", "prepare", "screen")

STAGE_TO_STATE: Dict[str, str] = {
    "extract": "Extracted",
    "fetch": "Fetched",
    "build": "Built",
    "prepare": "Prepared",
    "screen": "Screened",
}

ALL_CANDIDATE_STATES: Tuple[str, ...] = (
    "Ingested",
    "Extracted",
    "Fetched",
    "Built",
    "Prepared",
    "Screened",
    "InterviewReady",
    "InterviewInProgress",
    "InterviewPaused",
    "InterviewCompleted",
    "Reported",
    "Failed",
)

PLATFORM_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SUBMISSION_DIR = PLATFORM_DIR.parent / "submission"


class PermanentStageError(RuntimeError):
    """Non-retriable stage failure for a single candidate."""


class TransientStageError(RuntimeError):
    """Retriable transient stage failure for a single candidate."""


@dataclass(frozen=True)
class ConcurrencyConfig:
    """Bounded worker limits per pipeline stage derived from available memory."""

    available_mb: int
    extract_workers: int
    fetch_workers: int
    build_workers: int
    prepare_workers: int
    screen_workers: int

    def for_stage(self, stage: str) -> int:
        return {
            "extract": self.extract_workers,
            "fetch": self.fetch_workers,
            "build": self.build_workers,
            "prepare": self.prepare_workers,
            "screen": self.screen_workers,
        }.get(stage, 2)


def detect_available_memory_mb() -> int:
    """Detect physical system RAM in MiB safely across macOS/Linux."""
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        if isinstance(pages, int) and isinstance(page_size, int) and pages > 0 and page_size > 0:
            return max(512, int((pages * page_size) // (1024 * 1024)))
    except (ValueError, OSError, AttributeError):
        pass
    return 4096


def derive_concurrency(available_mb: Optional[int] = None) -> ConcurrencyConfig:
    """Derive bounded stage concurrency (~170-320 MB per engine worker)."""
    avail = available_mb if available_mb is not None else detect_available_memory_mb()
    usable_mb = max(250, int(avail * 0.5))
    cpus = max(1, os.cpu_count() or 2)
    prepare_workers = max(1, min(4, usable_mb // 250))
    build_workers = max(1, min(2, usable_mb // 512))
    extract_workers = max(2, min(8, cpus))
    fetch_workers = max(1, min(4, cpus))
    screen_workers = max(2, min(4, cpus))
    return ConcurrencyConfig(
        available_mb=avail,
        extract_workers=extract_workers,
        fetch_workers=fetch_workers,
        build_workers=build_workers,
        prepare_workers=prepare_workers,
        screen_workers=screen_workers,
    )


def compute_engine_version(submission_dir: Optional[Path] = None) -> str:
    """Compute a deterministic digest of submission/src/interviewer Python files."""
    base = (submission_dir or DEFAULT_SUBMISSION_DIR) / "src" / "interviewer"
    if not base.exists():
        return "engine-missing"
    h = hashlib.sha256()
    for path in sorted(base.rglob("*.py")):
        rel = path.relative_to(base).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        h.update(path.read_bytes())
        h.update(b"\x00")
    return h.hexdigest()[:16]


def compute_cache_key(
    resume_sha256: str,
    job_sha256: str,
    repo_head_shas: List[str],
    engine_version: str,
    settings: Dict[str, Any],
) -> str:
    """Deterministic prepare/screen cache key: resume + job + repo HEADs + engine + settings."""
    payload = {
        "resume_sha256": resume_sha256,
        "job_sha256": job_sha256,
        "repo_head_shas": sorted(repo_head_shas),
        "engine_version": engine_version,
        "settings": settings,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _sanitize_error_message(msg: str) -> str:
    """Strip local filesystem paths or noisy tracebacks for safe UI/log display."""
    cleaned = msg.strip().splitlines()[0] if msg.strip() else "Stage failed"
    return cleaned[:240]


class SSEHub:
    """Thread-safe Server-Sent Events progress hub (zero PII in emitted events)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: List[Tuple[Optional[str], "queue.Queue[Dict[str, Any]]"]] = []

    def publish(self, event: Dict[str, Any]) -> None:
        enriched = dict(event)
        enriched.setdefault("timestamp", time.time())
        batch_id = enriched.get("batch_id")
        with self._lock:
            subs = list(self._subscribers)
        for sub_batch, q in subs:
            if sub_batch is None or sub_batch == batch_id:
                try:
                    q.put_nowait(enriched)
                except queue.Full:
                    pass

    def subscribe(self, batch_id: Optional[str] = None) -> "queue.Queue[Dict[str, Any]]":
        q: "queue.Queue[Dict[str, Any]]" = queue.Queue(maxsize=1000)
        with self._lock:
            self._subscribers.append((batch_id, q))
        return q

    def unsubscribe(self, q: "queue.Queue[Dict[str, Any]]") -> None:
        with self._lock:
            self._subscribers = [(b, sq) for (b, sq) in self._subscribers if sq is not q]

    def iter_sse_lines(
        self, batch_id: Optional[str] = None, heartbeat_s: float = 15.0, stop_event: Optional[threading.Event] = None
    ) -> Iterator[str]:
        q = self.subscribe(batch_id)
        try:
            while stop_event is None or not stop_event.is_set():
                try:
                    item = q.get(timeout=heartbeat_s)
                    yield f"event: {item.get('type', 'progress')}\ndata: {json.dumps(item, ensure_ascii=True)}\n\n"
                except queue.Empty:
                    yield ": heartbeat\n\n"
        finally:
            self.unsubscribe(q)


class _BatchControl:
    def __init__(self) -> None:
        self.pause_event = threading.Event()
        self.cancel_event = threading.Event()


ExtractHook = Callable[[Dict[str, Any], Dict[str, Any]], Tuple[Dict[str, Any], bool]]
FetchHook = Callable[[Dict[str, Any], Dict[str, Any], Dict[str, Any]], List[Dict[str, Any]]]
BuildHook = Callable[[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any]], Dict[str, Any]]
PrepareHook = Callable[[Dict[str, Any], Dict[str, Any], Dict[str, Any], List[Dict[str, Any]], Dict[str, Any]], Tuple[Dict[str, Any], Dict[str, Any]]]
ScreenHook = Callable[[Dict[str, Any], Dict[str, Any], Dict[str, Any]], Optional[Dict[str, Any]]]


class PipelineOrchestrator:
    """Headless multi-stage batch orchestrator with retries, cache, pause/resume/cancel, and crash recovery."""

    def __init__(
        self,
        db: PlatformDB,
        repo_store: RepoStore,
        *,
        concurrency: Optional[ConcurrencyConfig] = None,
        engine_version: Optional[str] = None,
        engine_coordinator: Optional[EngineCoordinator] = None,
        max_attempts: int = 3,
        backoff_base_s: float = 0.05,
        sse_hub: Optional[SSEHub] = None,
        extract_hook: Optional[ExtractHook] = None,
        fetch_hook: Optional[FetchHook] = None,
        build_hook: Optional[BuildHook] = None,
        prepare_hook: Optional[PrepareHook] = None,
        screen_hook: Optional[ScreenHook] = None,
    ) -> None:
        self.db = db
        self.repo_store = repo_store
        self.concurrency = concurrency or derive_concurrency()
        self.engine_version = engine_version or compute_engine_version()
        self.engine_coordinator = engine_coordinator or EngineCoordinator(db.event_store)
        self.max_attempts = max_attempts
        self.backoff_base_s = backoff_base_s
        self.sse = sse_hub or SSEHub()

        self._extract_hook = extract_hook or self._default_extract
        self._fetch_hook = fetch_hook or self._default_fetch
        self._build_hook = build_hook or self._default_build
        self._prepare_hook = prepare_hook or self._default_prepare
        self._screen_hook = screen_hook or self._default_screen

        self._ctrl_lock = threading.Lock()
        self._controls: Dict[str, _BatchControl] = {}

    def _get_control(self, batch_id: str) -> _BatchControl:
        with self._ctrl_lock:
            ctrl = self._controls.get(batch_id)
            if ctrl is None:
                ctrl = _BatchControl()
                self._controls[batch_id] = ctrl
            return ctrl

    def recover_interrupted_batches(self) -> int:
        """Reset interrupted running stage rows on startup so paused/crashed batches can resume."""
        count = self.db.reset_interrupted_running_stages()
        logger.info("Recovered %d interrupted pipeline stages", count)
        return count

    def pause_batch(self, batch_id: str) -> None:
        ctrl = self._get_control(batch_id)
        ctrl.pause_event.set()
        self.db.update_batch_status(batch_id, "paused")
        self.sse.publish({"type": "batch_status", "batch_id": batch_id, "status": "paused"})

    def cancel_batch(self, batch_id: str) -> None:
        ctrl = self._get_control(batch_id)
        ctrl.cancel_event.set()
        self.db.update_batch_status(batch_id, "cancelled")
        self.sse.publish({"type": "batch_status", "batch_id": batch_id, "status": "cancelled"})

    def retry_candidate(self, batch_id: str, candidate_id: str) -> None:
        """Reset failed stages for a single candidate back to pending so it can be resumed."""
        stages = self.db.get_candidate_stages(candidate_id)
        last_good_state = "Ingested"
        reset_from_here = False
        for st in stages:
            if st["status"] == "failed" or reset_from_here:
                reset_from_here = True
                self.db.set_stage_status(candidate_id, st["stage"], "pending", attempts=0, error_message=None)
            elif st["status"] == "completed":
                last_good_state = STAGE_TO_STATE.get(st["stage"], last_good_state)
        self.db.update_candidate_fields(
            candidate_id,
            state=last_good_state,
            error_message=None,
            error_stage=None,
        )
        self.sse.publish(
            {
                "type": "candidate_retry",
                "batch_id": batch_id,
                "candidate_id": candidate_id,
                "state": last_good_state,
            }
        )

    def retry_failed(self, batch_id: str) -> int:
        candidates = self.db.list_candidates(batch_id)
        retried = 0
        for cand in candidates:
            if cand["state"] == "Failed":
                self.retry_candidate(batch_id, cand["candidate_id"])
                retried += 1
        return retried

    # ---- Default Stage Handlers ----
    def _default_extract(self, cand: Dict[str, Any], upload: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        stored_path = Path(upload["stored_path"])
        if not stored_path.exists():
            raise PermanentStageError("Stored resume file is missing.")
        if int(upload["byte_size"]) == 0:
            raise PermanentStageError("Uploaded resume file is empty.")

        file_kind = upload["file_kind"]
        try:
            if file_kind == "pdf":
                header = stored_path.read_bytes()[:5]
                if header != b"%PDF-":
                    raise PermanentStageError("Uploaded PDF file is corrupt or not a valid PDF.")
                extracted = extract_resume_text(pdf_path=stored_path)
            else:
                raw_bytes = stored_path.read_bytes()
                if b"\x00" in raw_bytes:
                    raise PermanentStageError("Uploaded text file contains binary bytes or is corrupted.")
                try:
                    decoded = raw_bytes.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise PermanentStageError("Uploaded resume text is not valid UTF-8.") from exc
                extracted = extract_resume_text(raw_text=decoded)
        except PermanentStageError:
            raise
        except Exception as exc:
            raise PermanentStageError(f"Failed to read resume text: {_sanitize_error_message(str(exc))}") from exc

        ident = extract_identity(extracted.text)
        self.db.save_quarantined_identity(cand["resume_sha256"], ident.name, ident.email, ident.phone)

        links = extract_links(extracted.text, extracted.annotations)
        profile = extract_resume_profile(
            extracted.text,
            resume_sha256=cand["resume_sha256"],
            annotations=extracted.annotations,
        )
        profile_dict = {
            "resume_sha256": profile.resume_sha256,
            "extractor": extracted.extractor,
            "needs_ocr": extracted.needs_ocr,
            "links": [asdict(lk) for lk in links],
            "projects": [
                {
                    "title": p.title,
                    "description_lines": [asdict(x) for x in p.description_lines],
                    "technologies": [asdict(x) for x in p.technologies],
                    "metrics": [asdict(x) for x in p.metrics],
                    "scope_phrases": [asdict(x) for x in p.scope_phrases],
                    "links": [asdict(x) for x in p.links],
                    "provenance_line": p.provenance_line,
                    "exact_title_line": p.exact_title_line,
                }
                for p in profile.projects
            ],
            "skills_technologies": [asdict(x) for x in profile.skills_technologies],
            "unattached_links": [asdict(x) for x in profile.unattached_links],
        }
        return profile_dict, bool(extracted.needs_ocr)

    @staticmethod
    def _resolved_to_dict(res: Any, fallback_name: str) -> Dict[str, Any]:
        if isinstance(res, ResolvedRepo):
            return {
                "name": res.name,
                "url": res.url,
                "path": res.path,
                "head_sha": res.head_sha,
                "original_branch": res.original_branch,
                "matched": True,
                "provenance": res.provenance,
                "reason": "",
            }
        return {
            "name": fallback_name,
            "url": getattr(res, "link", ""),
            "path": None,
            "head_sha": None,
            "original_branch": None,
            "matched": False,
            "provenance": "not_found",
            "reason": getattr(res, "reason", "Not found"),
        }

    def _default_fetch(
        self,
        _cand: Dict[str, Any],
        profile: Dict[str, Any],
        batch_settings: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        resolve_settings = ResolveSettings(
            network_fetch_enabled=bool(batch_settings.get("network_fetch_enabled", False)),
            enable_profile_discovery=bool(batch_settings.get("enable_profile_discovery", False)),
        )
        network_cloner = None
        if resolve_settings.network_fetch_enabled:
            clone_policy = ClonePolicy(network_enabled=True)

            def _cloner(u: str, s: RepoStore) -> Any:
                return safe_clone(u, clone_policy, s)

            network_cloner = _cloner
        seen_urls: set[str] = set()
        results: List[Dict[str, Any]] = []

        for proj in profile.get("projects", []):
            proj_title = str(proj.get("title", ""))
            proj_techs = [
                str(t.get("value", "")) if isinstance(t, dict) else str(t)
                for t in proj.get("technologies", [])
            ]
            proj_links = proj.get("links", [])
            matched_for_proj = False
            for lk in proj_links:
                url = str(lk.get("normalized_url", "")) if isinstance(lk, dict) else str(lk)
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                res = resolve(url, resolve_settings, self.repo_store, network_cloner=network_cloner)
                fallback = str(lk.get("repo", "")) if isinstance(lk, dict) else Path(url).name
                results.append(self._resolved_to_dict(res, fallback or Path(url).name))
                matched_for_proj = True
            if not proj_links and not matched_for_proj:
                disc = discover_repo_via_profile(
                    project_title=proj_title,
                    project_technologies=proj_techs,
                    store=self.repo_store,
                )
                if isinstance(disc, ResolvedRepo) and disc.url not in seen_urls:
                    seen_urls.add(disc.url)
                    results.append(self._resolved_to_dict(disc, proj_title))

        for lk in profile.get("links", []):
            url = str(lk.get("normalized_url", "")) if isinstance(lk, dict) else str(lk)
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            res = resolve(url, resolve_settings, self.repo_store, network_cloner=network_cloner)
            fallback = str(lk.get("repo", "")) if isinstance(lk, dict) else Path(url).name
            results.append(self._resolved_to_dict(res, fallback or Path(url).name))
        return results

    def _default_build(
        self,
        cand: Dict[str, Any],
        repos: List[Dict[str, Any]],
        _batch_settings: Dict[str, Any],
    ) -> Dict[str, Any]:
        upload = self.db.get_candidate_upload(cand["candidate_id"])
        sample_builds = (upload or {}).get("sample_build_results")
        if isinstance(sample_builds, list) and sample_builds:
            return {
                "mode": "sample",
                "engine_build_results": list(sample_builds),
                "repos": {str(b.get("repo", "")): dict(b) for b in sample_builds if isinstance(b, dict)},
            }
        return {
            "mode": "unknown",
            "engine_build_results": [],
            "repos": {
                r["name"]: {
                    "repo": r["name"],
                    "status": "unknown",
                    "test_count": None,
                    "notes": "Build runner not enabled; treated as unknown.",
                }
                for r in repos
                if r.get("matched")
            },
        }

    def _materialize_job_path(self, job: Dict[str, Any]) -> str:
        src = Path(str(job.get("source_path") or ""))
        if src.is_file():
            sha = hashlib.sha256(src.read_bytes()).hexdigest()
            if sha == job.get("sha256"):
                return str(src)
        cache_dir = self.db.db_path.parent / "jd_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        out = cache_dir / f"{job['sha256']}.md"
        if not out.is_file():
            out.write_text(str(job.get("markdown_text", "")), encoding="utf-8")
        return str(out)

    def _default_prepare(
        self,
        cand: Dict[str, Any],
        job: Dict[str, Any],
        _profile: Dict[str, Any],
        repos: List[Dict[str, Any]],
        build_results: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        upload = self.db.get_candidate_upload(cand["candidate_id"])
        if not upload:
            raise PermanentStageError("Upload record missing during prepare.")

        resume_param: Dict[str, str] = {}
        if upload["file_kind"] == "pdf":
            resume_param["pdf_path"] = str(upload["stored_path"])
        else:
            resume_param["text_path"] = str(upload["stored_path"])
            if upload.get("companion_pdf_path"):
                resume_param["pdf_path"] = str(upload["companion_pdf_path"])

        repos_param: List[Dict[str, str]] = []
        for r in repos:
            if not r.get("matched") or not r.get("path"):
                continue
            url = str(r.get("url") or "")
            name = url.rstrip("/").rsplit("/", 1)[-1] if "/" in url else str(r.get("name") or "repo")
            repos_param.append({"name": name, "url": url, "path": str(r["path"])})

        jd_path = self._materialize_job_path(job)
        engine_builds = list(build_results.get("engine_build_results") or [])
        batch = self.db.get_batch(cand["batch_id"])
        mode = str((batch or {}).get("mode") or "copilot")
        prep_iv_id = f"prep_{cand['candidate_id']}"

        try:
            reply = self.engine_coordinator.call_method(
                prep_iv_id,
                "start",
                {
                    "resume": resume_param,
                    "repos": repos_param,
                    "job_description": {"path": jd_path},
                    "build_results": engine_builds,
                    "mode": mode,
                },
            )
        finally:
            self.engine_coordinator.close_interview(prep_iv_id)

        signals = dict(reply.get("screening_signals") or {})
        brief = {k: v for k, v in reply.items() if k != "screening_signals"}
        return brief, signals

    def _default_screen(
        self,
        cand: Dict[str, Any],
        _brief: Dict[str, Any],
        signals: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        reqs: Optional[List[Dict[str, Any]]] = None
        if not signals.get("requirements"):
            batch = self.db.get_batch(cand["batch_id"])
            if batch:
                job = self.db.get_job(batch["job_id"])
                if job:
                    reqs = list(job.get("requirements") or [])
        entry = compute_priority(
            signals,
            reqs,
            candidate_id=cand["candidate_id"],
            candidate_label=cand["candidate_label"],
        )
        return entry.to_dict()

    # ---- Stage Execution with Retries & Isolation ----
    def _execute_stage_with_retries(
        self,
        batch_id: str,
        cand_id: str,
        stage: str,
        ctrl: _BatchControl,
        fn: Callable[[], Any],
    ) -> Tuple[bool, Any]:
        for attempt in range(1, self.max_attempts + 1):
            if ctrl.cancel_event.is_set():
                self.db.set_stage_status(cand_id, stage, "cancelled")
                return False, None
            if ctrl.pause_event.is_set():
                return False, None

            t0 = time.monotonic()
            self.db.set_stage_status(cand_id, stage, "running", attempts=attempt, error_message=None)
            self.sse.publish(
                {
                    "type": "candidate_stage",
                    "batch_id": batch_id,
                    "candidate_id": cand_id,
                    "stage": stage,
                    "status": "running",
                    "attempt": attempt,
                }
            )
            try:
                result = fn()
                elapsed_ms = (time.monotonic() - t0) * 1000.0
                self.db.set_stage_status(cand_id, stage, "completed", attempts=attempt, elapsed_ms=elapsed_ms)
                new_state = STAGE_TO_STATE[stage]
                self.db.update_candidate_fields(cand_id, state=new_state, error_message=None, error_stage=None)
                self.sse.publish(
                    {
                        "type": "candidate_stage",
                        "batch_id": batch_id,
                        "candidate_id": cand_id,
                        "stage": stage,
                        "status": "completed",
                        "state": new_state,
                        "elapsed_ms": round(elapsed_ms, 2),
                    }
                )
                return True, result
            except TransientStageError as exc:
                elapsed_ms = (time.monotonic() - t0) * 1000.0
                if attempt < self.max_attempts and not ctrl.cancel_event.is_set() and not ctrl.pause_event.is_set():
                    delay = self.backoff_base_s * (2 ** (attempt - 1))
                    time.sleep(delay)
                    continue
                clean = _sanitize_error_message(str(exc))
                self.db.set_stage_status(cand_id, stage, "failed", attempts=attempt, error_message=clean, elapsed_ms=elapsed_ms)
                self.db.update_candidate_fields(cand_id, state="Failed", error_message=clean, error_stage=stage)
                self.sse.publish(
                    {
                        "type": "candidate_stage",
                        "batch_id": batch_id,
                        "candidate_id": cand_id,
                        "stage": stage,
                        "status": "failed",
                        "state": "Failed",
                        "error": clean,
                    }
                )
                return False, None
            except Exception as exc:
                elapsed_ms = (time.monotonic() - t0) * 1000.0
                clean = _sanitize_error_message(str(exc))
                self.db.set_stage_status(cand_id, stage, "failed", attempts=attempt, error_message=clean, elapsed_ms=elapsed_ms)
                self.db.update_candidate_fields(cand_id, state="Failed", error_message=clean, error_stage=stage)
                self.sse.publish(
                    {
                        "type": "candidate_stage",
                        "batch_id": batch_id,
                        "candidate_id": cand_id,
                        "stage": stage,
                        "status": "failed",
                        "state": "Failed",
                        "error": clean,
                    }
                )
                return False, None
        return False, None

    def _run_candidate_remaining(self, batch_id: str, cand_id: str, job: Dict[str, Any], batch: Dict[str, Any], ctrl: _BatchControl, semaphores: Dict[str, threading.Semaphore]) -> None:
        batch_settings = dict(batch.get("settings", {}))
        settings_hash = hashlib.sha256(
            json.dumps(batch_settings, sort_keys=True, ensure_ascii=True).encode("utf-8")
        ).hexdigest()[:16]

        cand = self.db.get_candidate(cand_id)
        if not cand or cand["deleted_at"] is not None or cand["state"] == "Failed":
            return

        stages_map = {s["stage"]: s["status"] for s in self.db.get_candidate_stages(cand_id)}

        # Stage 1: Extract
        if stages_map.get("extract") != "completed":
            upload = self.db.get_candidate_upload(cand_id)
            if not upload:
                self.db.set_stage_status(cand_id, "extract", "failed", error_message="Upload record missing.")
                self.db.update_candidate_fields(cand_id, state="Failed", error_message="Upload record missing.", error_stage="extract")
                return
            cand_snap = cand
            with semaphores["extract"]:
                ok, res = self._execute_stage_with_retries(
                    batch_id,
                    cand_id,
                    "extract",
                    ctrl,
                    lambda: self._extract_hook(cand_snap, upload),
                )
            if not ok:
                return
            profile_res, needs_ocr = res
            self.db.update_candidate_fields(cand_id, profile=profile_res, needs_ocr=needs_ocr)
            cand = self.db.get_candidate(cand_id) or cand

        profile: Dict[str, Any] = cand["profile"] or {}

        # Stage 2: Fetch
        if stages_map.get("fetch") != "completed":
            cand_snap2 = cand
            with semaphores["fetch"]:
                ok, repos_res = self._execute_stage_with_retries(
                    batch_id,
                    cand_id,
                    "fetch",
                    ctrl,
                    lambda: self._fetch_hook(cand_snap2, profile, batch_settings),
                )
            if not ok:
                return
            self.db.update_candidate_fields(cand_id, repos=repos_res)
            cand = self.db.get_candidate(cand_id) or cand

        repos = cand["repos"] or []
        repo_head_shas = [str(r.get("head_sha") or "missing") for r in repos]
        ckey = compute_cache_key(
            cand["resume_sha256"],
            batch["job_sha256"],
            repo_head_shas,
            self.engine_version,
            {"hash": settings_hash, **batch_settings},
        )

        # Check Prepare/Screen Cache if build/prepare/screen aren't completed yet
        if any(stages_map.get(st) != "completed" for st in ("build", "prepare", "screen")):
            cached = self.db.lookup_prepare_cache(ckey)
            if cached is not None and cached.get("brief") is not None and cached.get("screening_signals") is not None:
                self.db.update_candidate_fields(
                    cand_id,
                    build_results=cached["build_results"],
                    brief=cached["brief"],
                    screening_signals=cached["screening_signals"],
                    priority=cached.get("priority"),
                    cache_key=ckey,
                    from_cache=True,
                    state="Screened",
                )
                for st in ("build", "prepare", "screen"):
                    if stages_map.get(st) != "completed":
                        self.db.set_stage_status(cand_id, st, "completed", attempts=1, elapsed_ms=0.0)
                        self.sse.publish(
                            {
                                "type": "candidate_stage",
                                "batch_id": batch_id,
                                "candidate_id": cand_id,
                                "stage": st,
                                "status": "completed",
                                "state": STAGE_TO_STATE[st],
                                "from_cache": True,
                            }
                        )
                return

        # Stage 3: Build
        if stages_map.get("build") != "completed":
            cand_snap3 = cand
            with semaphores["build"]:
                ok, build_res = self._execute_stage_with_retries(
                    batch_id,
                    cand_id,
                    "build",
                    ctrl,
                    lambda: self._build_hook(cand_snap3, repos, batch_settings),
                )
            if not ok:
                return
            self.db.update_candidate_fields(cand_id, build_results=build_res)
            cand = self.db.get_candidate(cand_id) or cand

        build_results: Dict[str, Any] = cand["build_results"] or {"mode": "unknown", "repos": {}}

        # Stage 4: Prepare
        if stages_map.get("prepare") != "completed":
            cand_snap4 = cand
            with semaphores["prepare"]:
                ok, prep_res = self._execute_stage_with_retries(
                    batch_id,
                    cand_id,
                    "prepare",
                    ctrl,
                    lambda: self._prepare_hook(cand_snap4, job, profile, repos, build_results),
                )
            if not ok:
                return
            brief_res, signals_res = prep_res
            self.db.update_candidate_fields(cand_id, brief=brief_res, screening_signals=signals_res, cache_key=ckey)
            cand = self.db.get_candidate(cand_id) or cand

        brief = cand["brief"] or {}
        signals = cand["screening_signals"] or {}

        # Stage 5: Screen
        if stages_map.get("screen") != "completed":
            with semaphores["screen"]:
                ok, prio = self._execute_stage_with_retries(
                    batch_id,
                    cand_id,
                    "screen",
                    ctrl,
                    lambda: self._screen_hook(cand, brief, signals),
                )
            if not ok:
                return
            self.db.update_candidate_fields(cand_id, priority=prio, cache_key=ckey)
            self.db.store_prepare_cache(
                {
                    "cache_key": ckey,
                    "resume_sha256": cand["resume_sha256"],
                    "job_sha256": batch["job_sha256"],
                    "repo_head_shas": repo_head_shas,
                    "engine_version": self.engine_version,
                    "settings_hash": settings_hash,
                    "profile": profile,
                    "repos": repos,
                    "build_results": build_results,
                    "brief": brief,
                    "screening_signals": signals,
                    "priority": prio,
                }
            )

    def run_batch(self, batch_id: str) -> Dict[str, Any]:
        """Run or resume a batch synchronously with bounded per-stage concurrency."""
        batch = self.db.get_batch(batch_id)
        if not batch:
            raise ValueError(f"Unknown batch_id '{batch_id}'")
        job = self.db.get_job(batch["job_id"])
        if not job:
            raise ValueError(f"Unknown job_id '{batch['job_id']}' for batch '{batch_id}'")

        ctrl = self._get_control(batch_id)
        ctrl.pause_event.clear()
        ctrl.cancel_event.clear()
        self.db.update_batch_status(batch_id, "running")
        self.sse.publish({"type": "batch_status", "batch_id": batch_id, "status": "running"})

        semaphores = {
            st: threading.Semaphore(self.concurrency.for_stage(st))
            for st in PIPELINE_STAGES
        }
        pool_workers = max(self.concurrency.extract_workers, self.concurrency.prepare_workers)
        candidates = self.db.list_candidates(batch_id)
        todo = [
            c["candidate_id"]
            for c in candidates
            if c["state"] not in ("Screened", "Reported", "InterviewCompleted", "Failed")
        ]

        futures: List[Future[None]] = []
        with ThreadPoolExecutor(max_workers=pool_workers, thread_name_prefix="ai_iv_pipe") as pool:
            for cid in todo:
                if ctrl.cancel_event.is_set() or ctrl.pause_event.is_set():
                    break
                futures.append(
                    pool.submit(
                        self._run_candidate_remaining,
                        batch_id,
                        cid,
                        job,
                        batch,
                        ctrl,
                        semaphores,
                    )
                )
            while futures:
                done, pending = wait(futures, timeout=0.5, return_when=FIRST_COMPLETED)
                for f in done:
                    f.result()
                futures = list(pending)
                if ctrl.cancel_event.is_set() or ctrl.pause_event.is_set():
                    # Remaining queued unstarted tasks won't proceed past stage guard
                    pass

        if ctrl.cancel_event.is_set():
            final_status = "cancelled"
        elif ctrl.pause_event.is_set():
            final_status = "paused"
        else:
            refreshed = self.db.list_candidates(batch_id)
            failed_count = sum(1 for c in refreshed if c["state"] == "Failed")
            final_status = "completed_with_errors" if failed_count > 0 else "completed"

        self.db.update_batch_status(batch_id, final_status)
        summary = self.db.get_batch_stage_summary(batch_id)
        self.sse.publish({"type": "batch_status", "batch_id": batch_id, "status": final_status, "summary": summary})
        return {"batch_id": batch_id, "status": final_status, "summary": summary}

    def resume_batch(self, batch_id: str) -> Dict[str, Any]:
        """Recover interrupted stages cleanly and resume batch."""
        self.db.reset_interrupted_running_stages()
        return self.run_batch(batch_id)
