"""Step 9 tests: Batch Prepare stage wired to resolver, fetcher, build results, and engine start()."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

PLATFORM_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = PLATFORM_DIR.parent
STARTER_KIT_DIR = PROJECT_ROOT / "starter-kit"
BASELINE_DIR = Path(__file__).resolve().parent / "baseline"

if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from fetch.store import RepoStore, make_tree_writable, seed_sample_bundles  # noqa: E402
from jd_library.parse import parse_jd_markdown  # noqa: E402
from orchestrator.db import PlatformDB  # noqa: E402
from orchestrator.pipeline import PIPELINE_STAGES, PipelineOrchestrator  # noqa: E402


def _canon_sha256(obj: Any) -> str:
    payload = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _load_starter_kit_jd_into_db(db: PlatformDB) -> Dict[str, Any]:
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


def _build_sample_upload_items(*, include_builds: bool = True) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for idx in range(1, 7):
        cdir = STARTER_KIT_DIR / "candidates" / f"candidate_{idx:02d}"
        res_txt = cdir / "resume.txt"
        res_pdf = cdir / "resume.pdf"
        cj = json.loads((cdir / "candidate.json").read_text(encoding="utf-8"))
        builds_arg = []
        if include_builds:
            builds_arg = [
                {
                    "repo": b["repo"],
                    "status": b["status"],
                    "environment": b["environment"],
                    "build_command": b["build_command"],
                    "build_exit_code": b["build_exit_code"],
                    "build_log_path": str(cdir / b["build_log"]),
                    "run_command": b["run_command"],
                    "run_exit_code": b["run_exit_code"],
                    "run_output_path": str(cdir / b["run_output"]) if b.get("run_output") else None,
                }
                for b in cj["build_results"]
            ]
        raw = res_txt.read_bytes()
        items.append(
            {
                "resume_sha256": hashlib.sha256(raw).hexdigest(),
                "stored_path": str(res_txt),
                "companion_pdf_path": str(res_pdf),
                "sample_build_results": builds_arg if include_builds else None,
                "file_kind": "txt",
                "byte_size": len(raw),
                "original_filename": f"candidate_{idx:02d}.txt",
            }
        )
    return items


def test_step9_batch_prepare_six_samples_matches_baseline_in_both_modes(tmp_path: Path):
    store_root = tmp_path / "repo_store"
    store = RepoStore(store_root)
    seed_sample_bundles(store, STARTER_KIT_DIR)
    baseline = json.loads((BASELINE_DIR / "hashes.json").read_text(encoding="utf-8"))

    db = PlatformDB(tmp_path / "platform.db")
    job = _load_starter_kit_jd_into_db(db)
    orch = PipelineOrchestrator(db, store)

    # Map resume_sha256 -> candidate_01..candidate_06 for baseline assertion ONLY inside test
    sha_to_key = {
        hashlib.sha256((STARTER_KIT_DIR / "candidates" / f"candidate_{i:02d}" / "resume.txt").read_bytes()).hexdigest(): f"candidate_{i:02d}"
        for i in range(1, 7)
    }

    try:
        for mode in ("copilot", "ai_only"):
            batch_id = f"batch_{mode}"
            db.create_batch(batch_id, job["job_id"], job["sha256"], mode=mode, settings={"offline": True, "mode": mode})
            db.add_batch_uploads(batch_id, _build_sample_upload_items(include_builds=True), PIPELINE_STAGES)

            res = orch.run_batch(batch_id)
            assert res["status"] == "completed"

            cands = db.list_candidates(batch_id)
            assert len(cands) == 6
            for cand in cands:
                assert cand["state"] == "Screened"
                stages = {s["stage"]: s["status"] for s in db.get_candidate_stages(cand["candidate_id"])}
                assert stages["prepare"] == "completed"
                brief = cand["brief"]
                signals = cand["screening_signals"]
                assert brief is not None
                assert signals is not None and signals["schema_version"] == "1.0"

                # Verify pre-existing brief fields equal Step 0 baseline SHA-256 identically!
                sample_key = f"{sha_to_key[cand['resume_sha256']]}_{mode}"
                pre_existing = {"summary": brief["summary"], "projects": brief["projects"], "plan": brief["plan"]}
                assert _canon_sha256(pre_existing) == baseline[sample_key]["brief"]

                # Ensure no quarantined identity tokens leaked into stored signals
                ident = db.get_quarantined_identity(cand["resume_sha256"])
                sig_dump = json.dumps(signals).lower()
                if ident and ident.get("email"):
                    assert ident["email"].lower() not in sig_dump

        # Verify unknown-build path cleanly runs prepare without sample build logs
        db.create_batch("batch_unknown_builds", job["job_id"], job["sha256"], mode="copilot", settings={"builds": "unknown"})
        db.add_batch_uploads("batch_unknown_builds", _build_sample_upload_items(include_builds=False), PIPELINE_STAGES)
        res_unk = orch.run_batch("batch_unknown_builds")
        assert res_unk["status"] == "completed"
        unk_cands = db.list_candidates("batch_unknown_builds")
        assert len(unk_cands) == 6
        for c in unk_cands:
            assert c["state"] == "Screened"
            projs = c["screening_signals"]["projects"]
            assert projs and all(p["build_status"] == "unknown" for p in projs)
    finally:
        make_tree_writable(store_root)
