"""Step 19 benchmark: 500 synthetic resumes with local repos, wall-clock, peak RSS, and byte-for-byte determinism."""

from __future__ import annotations

import hashlib
import json
import resource
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

PLATFORM_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = PLATFORM_DIR.parent
STARTER_KIT_DIR = PROJECT_ROOT / "starter-kit"

if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from fetch.store import RepoStore, make_tree_writable, seed_sample_bundles  # noqa: E402
from jd_library.parse import parse_jd_markdown  # noqa: E402
from orchestrator.db import PlatformDB  # noqa: E402
from orchestrator.pipeline import PIPELINE_STAGES, PipelineOrchestrator  # noqa: E402
from screening.priority import PriorityEntry, rank_priority_entries  # noqa: E402


def _peak_rss_mb() -> float:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS reports bytes; Linux reports KiB
    if sys.platform == "darwin":
        return round(rss / (1024 * 1024), 2)
    return round(rss / 1024, 2)


def _load_job(db: PlatformDB) -> Dict[str, Any]:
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


def _make_synthetic_resumes(out_dir: Path, count: int) -> List[Dict[str, Any]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    # Reuse the 6 starter-kit sample templates (each already references valid local bundles)
    # with deterministic synthetic unique markers so every resume has a distinct SHA-256.
    templates = [
        (STARTER_KIT_DIR / "candidates" / f"candidate_{i:02d}" / "resume.txt").read_text(encoding="utf-8")
        for i in range(1, 7)
    ]
    items: List[Dict[str, Any]] = []
    for idx in range(count):
        base = templates[idx % len(templates)]
        content = f"{base}\n\nNote: Synthetic benchmark record #{idx:04d}.\n"
        path = out_dir / f"synth_{idx:04d}.txt"
        raw = content.encode("utf-8")
        path.write_bytes(raw)
        items.append(
            {
                "resume_sha256": hashlib.sha256(raw).hexdigest(),
                "stored_path": str(path),
                "companion_pdf_path": None,
                "sample_build_results": None,
                "file_kind": "txt",
                "byte_size": len(raw),
                "original_filename": f"synth_{idx:04d}.txt",
            }
        )
    return items


def _canonical_priority_bytes(db: PlatformDB, batch_id: str) -> bytes:
    entries: List[PriorityEntry] = []
    for cand in db.list_candidates(batch_id):
        pr = cand.get("priority") or {}
        if not pr:
            continue
        entries.append(
            PriorityEntry(
                candidate_id=cand["candidate_id"],
                candidate_label=cand["candidate_label"],
                score_lower=pr["score_lower"],
                score_upper=pr["score_upper"],
                midpoint=pr["midpoint"],
                coverage_lower=pr["coverage_lower"],
                coverage_upper=pr["coverage_upper"],
                evidence_lower=pr["evidence_lower"],
                evidence_upper=pr["evidence_upper"],
                must_have_covered=pr["must_have_covered"],
                must_have_total=pr["must_have_total"],
                nice_to_have_covered=pr["nice_to_have_covered"],
                nice_to_have_total=pr["nice_to_have_total"],
                verified_evidence_count=pr["verified_evidence_count"],
                has_missing_repo=pr["has_missing_repo"],
                has_failed_build=pr["has_failed_build"],
                verification_chips=[],
                reasons=list(pr.get("reasons", [])),
                order_uncertain_reasons=list(pr.get("order_uncertain_reasons", [])),
            )
        )
    ranked = rank_priority_entries(entries)
    sha_by_cid = {c["candidate_id"]: c["resume_sha256"] for c in db.list_candidates(batch_id)}
    payload = [
        {
            "resume_sha256": sha_by_cid[e.candidate_id],
            "score_lower": e.score_lower,
            "score_upper": e.score_upper,
            "midpoint": e.midpoint,
            "coverage_lower": e.coverage_lower,
            "coverage_upper": e.coverage_upper,
            "evidence_lower": e.evidence_lower,
            "evidence_upper": e.evidence_upper,
            "must_have_covered": e.must_have_covered,
            "must_have_total": e.must_have_total,
            "has_missing_repo": e.has_missing_repo,
            "has_failed_build": e.has_failed_build,
        }
        for e in ranked
    ]
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def run_benchmark(count: int = 500) -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="step19_bench_") as td:
        root = Path(td)
        resumes_dir = root / "resumes"
        items = _make_synthetic_resumes(resumes_dir, count)

        run_results: List[Dict[str, Any]] = []
        priority_bytes: List[bytes] = []

        for run_idx in (1, 2):
            run_dir = root / f"run_{run_idx}"
            store = RepoStore(run_dir / "repo_store")
            seed_sample_bundles(store, STARTER_KIT_DIR)
            db = PlatformDB(run_dir / "platform.db")
            job = _load_job(db)
            orch = PipelineOrchestrator(db, store)
            batch_id = f"bench_{count}"
            db.create_batch(batch_id, job["job_id"], job["sha256"], mode="copilot", settings={"offline": True})
            db.add_batch_uploads(batch_id, items, PIPELINE_STAGES)

            t0 = time.perf_counter()
            res = orch.run_batch(batch_id)
            elapsed_s = round(time.perf_counter() - t0, 2)

            cands = db.list_candidates(batch_id)
            screened = sum(1 for c in cands if c["state"] == "Screened")
            failed = sum(1 for c in cands if c["state"] == "Failed")
            pbytes = _canonical_priority_bytes(db, batch_id)
            priority_bytes.append(pbytes)
            run_results.append(
                {
                    "run": run_idx,
                    "status": res["status"],
                    "total": len(cands),
                    "screened": screened,
                    "failed": failed,
                    "wall_clock_s": elapsed_s,
                    "throughput_per_s": round(count / max(elapsed_s, 0.001), 2),
                    "priority_sha256": hashlib.sha256(pbytes).hexdigest(),
                    "concurrency": {
                        "extract": orch.concurrency.extract_workers,
                        "fetch": orch.concurrency.fetch_workers,
                        "build": orch.concurrency.build_workers,
                        "prepare": orch.concurrency.prepare_workers,
                        "screen": orch.concurrency.screen_workers,
                    },
                }
            )
            make_tree_writable(run_dir / "repo_store")

        byte_equal = priority_bytes[0] == priority_bytes[1]
        return {
            "synthetic_count": count,
            "priority_byte_identical": byte_equal,
            "peak_rss_mb": _peak_rss_mb(),
            "runs": run_results,
        }


if __name__ == "__main__":
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 500
    print(json.dumps(run_benchmark(count), indent=2))
