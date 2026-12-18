"""Step 8 tests: Orchestrator state machine, concurrency, retries, cache, recovery, and fairness."""

from __future__ import annotations

import hashlib
import json
import os
import random
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

PLATFORM_DIR = Path(__file__).resolve().parent.parent
STARTER_KIT_DIR = PLATFORM_DIR.parent / "starter-kit"
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from fetch.store import RepoStore, make_tree_writable, seed_sample_bundles  # noqa: E402
from jd_library.library import DATA_DIR, get_job, list_jobs  # noqa: E402
from orchestrator.db import PlatformDB  # noqa: E402
from orchestrator.pipeline import (  # noqa: E402
    PIPELINE_STAGES,
    PipelineOrchestrator,
    SSEHub,
    TransientStageError,
    derive_concurrency,
)


def _create_small_git_repo(base: Path, name: str, idx: int) -> tuple[Path, str]:
    repo_dir = base / name
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main", str(repo_dir)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo_dir), "config", "user.name", "Test Author"], check=True)
    subprocess.run(["git", "-C", str(repo_dir), "config", "user.email", "test@example.com"], check=True)
    (repo_dir / "README.md").write_text(f"# {name}\nSmall synthetic Python tool #{idx}.\n", encoding="utf-8")
    (repo_dir / "app.py").write_text(f"def solve_{idx}(x: int) -> int:\n    return x + {idx}\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo_dir), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo_dir), "commit", "-m", f"Initial commit {idx}"], check=True, capture_output=True)
    head = subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    return repo_dir, head


def _seed_job_into_db(db: PlatformDB, job_id: str | None = None) -> Dict[str, Any]:
    target_id = job_id or str(list_jobs()[0]["id"])
    raw = get_job(target_id)
    reqs = list((raw.get("parsed") or {}).get("requirements") or [])
    rec = {
        "job_id": raw["id"],
        "title": raw["title"],
        "family": raw["family"],
        "seniority": raw["seniority"],
        "technologies": raw.get("technologies", []),
        "version": raw.get("version", 1),
        "sha256": raw["sha256"],
        "source_path": str(DATA_DIR / str(raw.get("filename") or f"{raw['id']}.md")),
        "markdown_text": raw["markdown"],
        "requirements": reqs,
        "is_custom": False,
    }
    db.upsert_job(rec)
    return rec


def _ingest_files(db: PlatformDB, batch_id: str, files: List[tuple[Path, str]]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for path, orig_name in files:
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        ext = "pdf" if path.suffix.lower() == ".pdf" else "txt"
        items.append(
            {
                "resume_sha256": sha,
                "stored_path": str(path),
                "file_kind": ext,
                "byte_size": len(raw),
                "original_filename": orig_name,
            }
        )
    return db.add_batch_uploads(batch_id, items, PIPELINE_STAGES)


def test_concurrency_derivation_bounds():
    low = derive_concurrency(available_mb=512)
    high = derive_concurrency(available_mb=65536)
    assert low.prepare_workers == 1
    assert 1 <= high.prepare_workers <= 4
    assert 1 <= high.build_workers <= 2
    assert 2 <= high.extract_workers <= 8


def test_batch_six_samples_plus_30_synthetic_and_cache_and_order_invariance(tmp_path: Path):
    store_root = tmp_path / "repo_store"
    store = RepoStore(store_root)
    seed_sample_bundles(store, STARTER_KIT_DIR)

    # Generate 30 synthetic repos and resumes
    synth_dir = tmp_path / "synth"
    synth_dir.mkdir()
    uploads: List[tuple[Path, str]] = []

    for i in range(1, 7):
        res_txt = STARTER_KIT_DIR / "candidates" / f"candidate_{i:02d}" / "resume.txt"
        uploads.append((res_txt, f"candidate_{i:02d}.txt"))

    for i in range(1, 31):
        owner = f"synthuser{i:02d}"
        repo_name = f"synth-tool-{i:02d}"
        url = f"https://gitforge.example/{owner}/{repo_name}"
        rdir, _ = _create_small_git_repo(tmp_path / "work_repos", repo_name, i)
        store.store_working_clone(rdir, url)
        rfile = synth_dir / f"resume_{i:02d}.txt"
        rfile.write_text(
            f"Candidate Person {i}\nEmail: person{i}@example.org\n"
            f"PROJECTS\n{repo_name}\n{url}\n- Built Python CLI tool #{i} with tests\n",
            encoding="utf-8",
        )
        uploads.append((rfile, f"person_{i}_cv.txt"))

    db_path = tmp_path / "platform.db"
    db = PlatformDB(db_path)
    job = _seed_job_into_db(db)
    sse = SSEHub()
    sub_q = sse.subscribe("batch-main")

    prepare_calls = 0
    call_lock = threading.Lock()

    def counting_prepare(cand, _job, profile, repos, build_res):
        nonlocal prepare_calls
        with call_lock:
            prepare_calls += 1
        return (
            {
                "candidate_id": cand["candidate_id"],
                "candidate_label": cand["candidate_label"],
                "project_count": len(profile.get("projects", [])),
                "matched_repo_count": sum(1 for r in repos if r.get("matched")),
                "build_mode": build_res.get("mode", "unknown"),
            },
            {
                "schema_version": 1,
                "requirements": [r["text"] for r in _job["requirements"][:2]],
                "projects": [{"repo": r["name"], "head_sha": r.get("head_sha")} for r in repos if r.get("matched")],
            },
        )

    orch = PipelineOrchestrator(db, store, sse_hub=sse, prepare_hook=counting_prepare)
    db.create_batch("batch-main", job["job_id"], job["sha256"], mode="copilot", settings={"offline_cache_only": True})
    _ingest_files(db, "batch-main", uploads)

    try:
        res1 = orch.run_batch("batch-main")
        assert res1["status"] == "completed"
        assert prepare_calls == 36

        cands1 = db.list_candidates("batch-main")
        assert len(cands1) == 36
        assert all(c["state"] == "Screened" for c in cands1)
        assert all(c["brief"]["matched_repo_count"] >= 1 for c in cands1)

        # Verify SSE events contain zero identity strings
        sse_events: List[Dict[str, Any]] = []
        while not sub_q.empty():
            sse_events.append(sub_q.get_nowait())
        assert len(sse_events) >= 36
        sse_dump = json.dumps(sse_events)
        assert "person1@example.org" not in sse_dump
        assert "Candidate Person 1" not in sse_dump
        assert "person_1_cv.txt" not in sse_dump

        # Second run in shuffled upload order + unrelated filenames -> served from cache & identical!
        prepare_calls_before = prepare_calls
        shuffled = [(p, f"random_name_{idx}_ZZ.txt") for idx, (p, _n) in enumerate(reversed(uploads))]
        random.Random(42).shuffle(shuffled)
        db.create_batch("batch-shuffled", job["job_id"], job["sha256"], mode="copilot", settings={"offline_cache_only": True})
        _ingest_files(db, "batch-shuffled", shuffled)
        res2 = orch.run_batch("batch-shuffled")
        assert res2["status"] == "completed"
        assert prepare_calls == prepare_calls_before  # 100% cache hit!

        cands2 = db.list_candidates("batch-shuffled")
        assert len(cands2) == 36
        assert all(c["from_cache"] is True for c in cands2)
        for c1, c2 in zip(cands1, cands2):
            assert c1["resume_sha256"] == c2["resume_sha256"]
            assert c1["candidate_label"] == c2["candidate_label"]
            assert c1["brief"]["project_count"] == c2["brief"]["project_count"]
            assert c1["brief"]["matched_repo_count"] == c2["brief"]["matched_repo_count"]
            assert c1["screening_signals"] == c2["screening_signals"]
    finally:
        make_tree_writable(store_root)


def test_failure_isolation_and_retries(tmp_path: Path):
    store = RepoStore(tmp_path / "store")
    db = PlatformDB(tmp_path / "db.sqlite")
    job = _seed_job_into_db(db)

    good1 = tmp_path / "good1.txt"
    good2 = tmp_path / "good2.txt"
    corrupt = tmp_path / "corrupt.pdf"
    good1.write_text("PROJECTS\nalpha\n- Built python service\n", encoding="utf-8")
    good2.write_text("PROJECTS\nbeta\n- Built python script\n", encoding="utf-8")
    corrupt.write_bytes(b"NOT_A_PDF_CORRUPT_HEADER_0000")

    flaky_attempts: Dict[str, int] = {}

    def flaky_fetch(cand, _profile, _settings):
        cid = cand["candidate_id"]
        flaky_attempts[cid] = flaky_attempts.get(cid, 0) + 1
        # Fail candidate holding good2 permanently during fetch, succeed on good1 after 1 transient retry
        text = Path(db.get_candidate_upload(cid)["stored_path"]).read_text(encoding="utf-8", errors="ignore")
        if "beta" in text:
            raise TransientStageError("Simulated transient upstream 503 failure")
        if "alpha" in text and flaky_attempts[cid] == 1:
            raise TransientStageError("Transient blip, recovers on attempt 2")
        return []

    orch = PipelineOrchestrator(db, store, max_attempts=2, backoff_base_s=0.01, fetch_hook=flaky_fetch)
    db.create_batch("batch-iso", job["job_id"], job["sha256"])
    _ingest_files(db, "batch-iso", [(good1, "good1.txt"), (corrupt, "corrupt.pdf"), (good2, "good2.txt")])

    out = orch.run_batch("batch-iso")
    assert out["status"] == "completed_with_errors"
    cands = db.list_candidates("batch-iso")
    by_path = {Path(db.get_candidate_upload(c["candidate_id"])["stored_path"]).name: c for c in cands}

    assert by_path["good1.txt"]["state"] == "Screened"
    assert by_path["corrupt.pdf"]["state"] == "Failed"
    assert by_path["corrupt.pdf"]["error_stage"] == "extract"
    assert "corrupt" in (by_path["corrupt.pdf"]["error_message"] or "").lower()

    assert by_path["good2.txt"]["state"] == "Failed"
    assert by_path["good2.txt"]["error_stage"] == "fetch"
    good2_stages = {s["stage"]: s for s in db.get_candidate_stages(by_path["good2.txt"]["candidate_id"])}
    assert good2_stages["fetch"]["attempts"] == 2

    # Fix fetch hook and retry good2 individually
    orch._fetch_hook = lambda _c, _p, _s: []  # type: ignore[assignment]
    orch.retry_candidate("batch-iso", by_path["good2.txt"]["candidate_id"])
    orch.run_batch("batch-iso")
    assert db.get_candidate(by_path["good2.txt"]["candidate_id"])["state"] == "Screened"


def test_sigkill_mid_batch_crash_recovery_and_resume(tmp_path: Path):
    db_path = tmp_path / "crash.db"
    store_root = tmp_path / "store"
    RepoStore(store_root)
    db = PlatformDB(db_path)
    job = _seed_job_into_db(db)

    resumes: List[tuple[Path, str]] = []
    for i in range(6):
        p = tmp_path / f"r{i}.txt"
        p.write_text(f"PROJECTS\nproj{i}\n- Python tool {i}\n", encoding="utf-8")
        resumes.append((p, f"r{i}.txt"))
    db.create_batch("batch-crash", job["job_id"], job["sha256"])
    _ingest_files(db, "batch-crash", resumes)

    marker = tmp_path / "started_prepare.txt"
    worker_script = tmp_path / "run_worker.py"
    worker_script.write_text(
        f"""
import sys, time
from pathlib import Path
sys.path.insert(0, {repr(str(PLATFORM_DIR))})
from fetch.store import RepoStore
from orchestrator.db import PlatformDB
from orchestrator.pipeline import PipelineOrchestrator

def slow_prepare(cand, job, profile, repos, build_res):
    Path({repr(str(marker))}).write_text("in_prepare", encoding="utf-8")
    time.sleep(10.0)
    return {{"ok": True}}, {{"schema_version": 1}}

db = PlatformDB(Path({repr(str(db_path))}))
store = RepoStore(Path({repr(str(store_root))}))
orch = PipelineOrchestrator(db, store, prepare_hook=slow_prepare)
orch.run_batch("batch-crash")
""",
        encoding="utf-8",
    )

    proc = subprocess.Popen([sys.executable, str(worker_script)])
    try:
        deadline = time.monotonic() + 10.0
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert marker.exists(), "Worker did not reach prepare stage in time"
        time.sleep(0.15)
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5.0)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5.0)

    # New orchestrator recovers interrupted 'running' stages cleanly and finishes batch
    db2 = PlatformDB(db_path)
    store2 = RepoStore(store_root)
    orch2 = PipelineOrchestrator(db2, store2)
    recovered = orch2.recover_interrupted_batches()
    assert recovered >= 1
    res = orch2.resume_batch("batch-crash")
    assert res["status"] == "completed"
    cands = db2.list_candidates("batch-crash")
    assert len(cands) == 6
    assert all(c["state"] == "Screened" for c in cands)
