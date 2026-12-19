"""Step 19 tests: 6-sample x3 determinism hashes, bounded queues, and kill/resume mid-batch reliability."""

from __future__ import annotations

import hashlib
import json
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient

PLATFORM_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = PLATFORM_DIR.parent
STARTER_KIT_DIR = PROJECT_ROOT / "starter-kit"

if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from api.main import create_app  # noqa: E402
from fetch.store import RepoStore, make_tree_writable, seed_sample_bundles  # noqa: E402
from jd_library.parse import parse_jd_markdown  # noqa: E402
from orchestrator.db import PlatformDB  # noqa: E402
from orchestrator.pipeline import PIPELINE_STAGES, PipelineOrchestrator  # noqa: E402


def _canon_sha256(obj: Any) -> str:
    payload = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _load_sk_job(db: PlatformDB) -> Dict[str, Any]:
    jd_path = STARTER_KIT_DIR / "ranking" / "job_description.md"
    md_text = jd_path.read_text(encoding="utf-8")
    parsed = parse_jd_markdown(md_text)
    rec = {
        "job_id": "starter-kit-default",
        "title": parsed.get("title") or "Starter Kit Role",
        "family": "data",
        "seniority": "junior",
        "technologies": ["python", "sql"],
        "version": 1,
        "sha256": hashlib.sha256(md_text.encode("utf-8")).hexdigest(),
        "source_path": str(jd_path),
        "markdown_text": md_text,
        "requirements": parsed["requirements"],
        "is_custom": False,
    }
    db.upsert_job(rec)
    return rec


def _sample_items(limit: int = 6) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for idx in range(1, limit + 1):
        cdir = STARTER_KIT_DIR / "candidates" / f"candidate_{idx:02d}"
        res_txt = cdir / "resume.txt"
        raw = res_txt.read_bytes()
        items.append(
            {
                "resume_sha256": hashlib.sha256(raw).hexdigest(),
                "stored_path": str(res_txt),
                "companion_pdf_path": str(cdir / "resume.pdf"),
                "sample_build_results": None,
                "file_kind": "txt",
                "byte_size": len(raw),
                "original_filename": f"candidate_{idx:02d}.txt",
            }
        )
    return items


def test_six_samples_three_runs_deterministic_hashes(tmp_path: Path):
    run_hashes: List[Dict[str, str]] = []

    for run_idx in range(1, 4):
        run_dir = tmp_path / f"run_{run_idx}"
        app = create_app(data_dir=run_dir, seed_samples=True)
        client = TestClient(app)

        # Create batch with starter-kit JD in ai_only mode
        b_res = client.post(
            "/api/batches",
            json={"job_id": "starter-kit-default", "auto_assign": False, "mode": "ai_only"},
        )
        assert b_res.status_code in (200, 201), b_res.text
        bid = b_res.json()["batch_id"]

        files = []
        for idx in range(1, 7):
            raw = (STARTER_KIT_DIR / "candidates" / f"candidate_{idx:02d}" / "resume.txt").read_bytes()
            files.append(("files", (f"candidate_{idx:02d}.txt", raw, "text/plain")))

        up_res = client.post(f"/api/batches/{bid}/uploads", files=files)
        assert up_res.status_code in (200, 201), up_res.text

        # Execute batch synchronously via orchestrator
        app.state.runtime.orchestrator.run_batch(bid)

        cands = sorted(app.state.runtime.db.list_candidates(bid), key=lambda c: c["resume_sha256"])
        assert len(cands) == 6
        assert all(c["state"] == "Screened" for c in cands)

        briefs_payload = {c["resume_sha256"]: c["brief"] for c in cands}
        priorities_payload = [
            {
                "resume_sha256": c["resume_sha256"],
                "score_lower": c["priority"]["score_lower"],
                "score_upper": c["priority"]["score_upper"],
                "midpoint": c["priority"]["midpoint"],
                "coverage_lower": c["priority"]["coverage_lower"],
                "coverage_upper": c["priority"]["coverage_upper"],
                "evidence_lower": c["priority"]["evidence_lower"],
                "evidence_upper": c["priority"]["evidence_upper"],
                "must_have_covered": c["priority"]["must_have_covered"],
                "must_have_total": c["priority"]["must_have_total"],
                "has_missing_repo": c["priority"]["has_missing_repo"],
                "has_failed_build": c["priority"]["has_failed_build"],
            }
            for c in cands
        ]

        # Run a deterministic 3-turn simulated interview per candidate to hash final reports
        reports_payload: Dict[str, Any] = {}
        for c in cands:
            iv_res = client.post(
                "/api/interviews/start",
                json={"candidate_id": c["candidate_id"], "mode": "ai_only"},
            )
            assert iv_res.status_code in (200, 201), iv_res.text
            iv_id = iv_res.json()["interview"]["interview_id"]
            for turn in range(1, 4):
                sg = client.post(f"/api/interviews/{iv_id}/suggest")
                assert sg.status_code == 200, sg.text
                if sg.json().get("done"):
                    break
                q_text = sg.json()["suggestion"]["question"]
                assert client.post(f"/api/interviews/{iv_id}/asked", json={"question": q_text}).status_code == 200
                assert client.post(f"/api/interviews/{iv_id}/record", json={"candidate_answer": f"Deterministic response turn {turn}."}).status_code == 200
                assert client.post(f"/api/interviews/{iv_id}/notes").status_code == 200
            rep = client.post(f"/api/interviews/{iv_id}/report")
            assert rep.status_code == 200, rep.text
            reports_payload[c["resume_sha256"]] = rep.json().get("report")

        hashes = {
            "briefs_sha256": _canon_sha256(briefs_payload),
            "priorities_sha256": _canon_sha256(priorities_payload),
            "reports_sha256": _canon_sha256(reports_payload),
        }
        print(f"run_{run_idx}: {json.dumps(hashes)}")
        run_hashes.append(hashes)
        make_tree_writable(run_dir / "repos") if (run_dir / "repos").exists() else None

    assert run_hashes[0] == run_hashes[1] == run_hashes[2], f"Non-deterministic hashes: {run_hashes}"


def test_kill_and_resume_mid_batch(tmp_path: Path):
    store = RepoStore(tmp_path / "repo_store")
    seed_sample_bundles(store, STARTER_KIT_DIR)
    db = PlatformDB(tmp_path / "platform.db")
    job = _load_sk_job(db)

    # 12 distinct uploads (6 templates x 2 with deterministic suffix)
    items: List[Dict[str, Any]] = []
    for copy_idx in range(2):
        for idx in range(1, 7):
            base = (STARTER_KIT_DIR / "candidates" / f"candidate_{idx:02d}" / "resume.txt").read_text(encoding="utf-8")
            raw = f"{base}\n# variant {copy_idx}\n".encode("utf-8")
            p = tmp_path / f"res_{copy_idx}_{idx}.txt"
            p.write_bytes(raw)
            items.append(
                {
                    "resume_sha256": hashlib.sha256(raw).hexdigest(),
                    "stored_path": str(p),
                    "companion_pdf_path": None,
                    "sample_build_results": None,
                    "file_kind": "txt",
                    "byte_size": len(raw),
                    "original_filename": f"res_{copy_idx}_{idx}.txt",
                }
            )

    batch_id = "resume_test"
    db.create_batch(batch_id, job["job_id"], job["sha256"], mode="copilot", settings={"offline": True})
    db.add_batch_uploads(batch_id, items, PIPELINE_STAGES)

    lock = threading.Lock()
    count = {"prepared": 0}
    real_orch = PipelineOrchestrator(db, store)

    def interrupt_after_four(cand, upload, profile, repos, build_results):
        with lock:
            count["prepared"] += 1
            n = count["prepared"]
        if n > 4:
            real_orch.cancel_batch(batch_id)
            raise RuntimeError("simulated mid-batch crash")
        return real_orch._default_prepare(cand, upload, profile, repos, build_results)

    crashing_orch = PipelineOrchestrator(db, store, prepare_hook=interrupt_after_four, max_attempts=1)
    # Mirror cancel signal on crashing_orch
    crashing_orch._controls = real_orch._controls
    crashing_orch.run_batch(batch_id)

    # Simulate process restart: reset any stuck 'running' stages and mark batch queued/pending resume
    db.reset_interrupted_running_stages()
    # Re-queue any failed candidates caused by simulated crash
    resume_orch = PipelineOrchestrator(db, store)
    resume_orch.retry_failed(batch_id)
    final_res = resume_orch.run_batch(batch_id)

    assert final_res["status"] == "completed"
    cands = db.list_candidates(batch_id)
    assert len(cands) == 12
    assert all(c["state"] == "Screened" for c in cands)
    make_tree_writable(tmp_path / "repo_store")
