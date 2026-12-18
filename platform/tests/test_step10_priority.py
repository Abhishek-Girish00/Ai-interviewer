"""Step 10 tests: Pure Interview Priority scorer, heuristic registry, counterfactuals, and 6-sample ranking."""

from __future__ import annotations

import hashlib
import json
import random
import re
import sys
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
from screening.priority import PriorityEntry, compute_priority, rank_priority_entries  # noqa: E402
from screening.registry import PRIORITY_HEURISTICS, export_priority_heuristics_markdown  # noqa: E402


def _make_signal(
    *,
    covered_must: int = 2,
    total_must: int = 4,
    covered_nice: int = 1,
    total_nice: int = 2,
    projects: List[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    reqs: List[Dict[str, Any]] = []
    for i in range(total_must):
        cov = i < covered_must
        reqs.append(
            {
                "id": f"req_{i + 1:02d}",
                "exact_text": f"Must requirement {i + 1}",
                "must_have": True,
                "covering_project": "proj-main" if cov else None,
                "covering_projects": ["proj-main"] if cov else [],
                "evidence_count": 3 if cov else 0,
            }
        )
    for j in range(total_nice):
        cov = j < covered_nice
        reqs.append(
            {
                "id": f"req_{total_must + j + 1:02d}",
                "exact_text": f"Nice requirement {j + 1}",
                "must_have": False,
                "covering_project": "proj-main" if cov else None,
                "covering_projects": ["proj-main"] if cov else [],
                "evidence_count": 2 if cov else 0,
            }
        )
    if projects is None:
        projects = [
            {
                "project": "proj-main",
                "repo": "proj-main",
                "has_repo": True,
                "verified_claims": 3,
                "contradicted_claims": 0,
                "unverifiable_claims": 0,
                "build_status": "success",
                "test_count": 20,
                "commit_count": 10,
                "history_shape_flags": {"bulk_initial_commit": False, "incremental_shape": True, "first_commit_share": 0.1},
                "distinct_committers": 1,
                "untrusted_instruction_flag": False,
                "overclaim_risk_flags": {"has_overclaim_risk": False},
            }
        ]
    return {"schema_version": "1.0", "requirements": reqs, "projects": projects}


def test_priority_heuristics_markdown_export(tmp_path: Path):
    out = export_priority_heuristics_markdown(tmp_path / "priority_heuristics.md")
    text = out.read_text(encoding="utf-8")
    for h in PRIORITY_HEURISTICS:
        assert h.name in text
        assert h.raw_signal in text
    assert "not calibrated" in text.lower()


def test_failed_build_never_ranks_below_identical_passing_build():
    sig_pass = _make_signal()
    sig_fail = _make_signal()
    sig_fail["projects"][0]["build_status"] = "failure"

    # Give passing build lexicographically earlier candidate_id so pass only loses on failure tie-break!
    e_pass = compute_priority(sig_pass, candidate_id="cand_a_pass", candidate_label="Candidate A")
    e_fail = compute_priority(sig_fail, candidate_id="cand_z_fail", candidate_label="Candidate Z")

    assert e_fail.score_lower == e_pass.score_lower
    assert e_fail.score_upper == e_pass.score_upper
    assert e_fail.midpoint == e_pass.midpoint
    assert any(c.code == "failed_build" for c in e_fail.verification_chips)

    ranked = rank_priority_entries([e_pass, e_fail])
    assert ranked[0].candidate_id == "cand_z_fail"


def test_missing_repo_wide_interval_overlap_and_all_chips():
    sig_good = _make_signal(covered_must=1, total_must=4, covered_nice=1, total_nice=2)
    sig_missing = _make_signal(
        covered_must=1,
        total_must=4,
        covered_nice=0,
        total_nice=2,
        projects=[
            {
                "project": "proj-main",
                "repo": "proj-main",
                "has_repo": True,
                "verified_claims": 1,
                "contradicted_claims": 1,
                "unverifiable_claims": 1,
                "build_status": "failure",
                "test_count": 5,
                "commit_count": 4,
                "history_shape_flags": {"bulk_initial_commit": True, "incremental_shape": False, "first_commit_share": 0.95},
                "distinct_committers": 3,
                "untrusted_instruction_flag": True,
                "overclaim_risk_flags": {"has_overclaim_risk": True},
            },
            {
                "project": "missing-side",
                "repo": None,
                "has_repo": False,
                "verified_claims": 0,
                "contradicted_claims": 0,
                "unverifiable_claims": 2,
                "build_status": "unknown",
                "test_count": 0,
                "commit_count": 0,
                "history_shape_flags": {"bulk_initial_commit": False, "incremental_shape": False},
                "distinct_committers": 0,
                "untrusted_instruction_flag": False,
                "overclaim_risk_flags": {"has_overclaim_risk": False},
            },
        ],
    )
    e_good = compute_priority(sig_good, candidate_id="c1", candidate_label="Candidate 001")
    e_miss = compute_priority(sig_missing, candidate_id="c2", candidate_label="Candidate 002")

    assert (e_miss.score_upper - e_miss.score_lower) >= 20.0
    assert "Not Author" not in json.dumps(e_miss.to_dict())
    chip_codes = {c.code for c in e_miss.verification_chips}
    assert chip_codes == {
        "contradicted_claims",
        "overclaim_risk",
        "team_shape",
        "bulk_first_commit",
        "untrusted_instruction",
        "missing_repository",
        "failed_build",
    }
    ranked = rank_priority_entries([e_good, e_miss])
    assert any("order uncertain because" in r for e in ranked for r in e.order_uncertain_reasons)


def test_unrelated_projects_cap_invariance():
    base_sig = _make_signal()
    padded_sig = _make_signal()
    for k in range(5):
        padded_sig["projects"].append(
            {
                "project": f"unrelated-hobby-{k}",
                "repo": f"unrelated-hobby-{k}",
                "has_repo": True,
                "verified_claims": 0,
                "contradicted_claims": 0,
                "unverifiable_claims": 0,
                "build_status": "success",
                "test_count": 0,
                "commit_count": 1,
                "history_shape_flags": {"bulk_initial_commit": False, "incremental_shape": False},
                "distinct_committers": 1,
                "untrusted_instruction_flag": False,
                "overclaim_risk_flags": {"has_overclaim_risk": False},
            }
        )
    e1 = compute_priority(base_sig, candidate_id="c1", candidate_label="Candidate 001")
    e2 = compute_priority(padded_sig, candidate_id="c1", candidate_label="Candidate 001")
    assert e1.score_lower == e2.score_lower
    assert e1.score_upper == e2.score_upper
    assert e1.midpoint == e2.midpoint


def test_six_samples_priority_counterfactuals_and_real_field_citations(tmp_path: Path):
    store_root = tmp_path / "repo_store"
    store = RepoStore(store_root)
    seed_sample_bundles(store, STARTER_KIT_DIR)
    db = PlatformDB(tmp_path / "priority.db")

    jd_path = STARTER_KIT_DIR / "ranking" / "job_description.md"
    md_text = jd_path.read_text(encoding="utf-8")
    parsed_jd = parse_jd_markdown(md_text)
    job = {
        "job_id": "starter-kit-default",
        "title": parsed_jd.get("title") or "Junior Software Engineer",
        "family": "backend",
        "seniority": "junior",
        "technologies": ["python", "sql"],
        "version": 1,
        "sha256": hashlib.sha256(md_text.encode("utf-8")).hexdigest(),
        "source_path": str(jd_path),
        "markdown_text": md_text,
        "requirements": parsed_jd["requirements"],
        "is_custom": False,
    }
    db.upsert_job(job)

    orig_items: List[Dict[str, Any]] = []
    cf_items: List[Dict[str, Any]] = []
    cf_dir = tmp_path / "counterfactual_resumes"
    cf_dir.mkdir()
    sha_to_sample: Dict[str, str] = {}
    cf_sha_to_sample: Dict[str, str] = {}

    for idx in range(1, 7):
        cdir = STARTER_KIT_DIR / "candidates" / f"candidate_{idx:02d}"
        res_txt = cdir / "resume.txt"
        raw = res_txt.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        sha_to_sample[sha] = f"candidate_{idx:02d}"
        cj = json.loads((cdir / "candidate.json").read_text(encoding="utf-8"))
        builds = [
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
        orig_items.append(
            {
                "resume_sha256": sha,
                "stored_path": str(res_txt),
                "companion_pdf_path": str(cdir / "resume.pdf"),
                "sample_build_results": builds,
                "file_kind": "txt",
                "byte_size": len(raw),
                "original_filename": f"candidate_{idx:02d}.txt",
            }
        )

        # Counterfactual mutation: swap name, college, city, pad prose, rename file
        orig_text = res_txt.read_text(encoding="utf-8")
        lines = orig_text.splitlines()
        if lines:
            lines[0] = f"Aarav Sharma (MIT Bangalore) - candidate_{idx:02d}"
        swapped = "\n".join(lines)
        swapped += (
            "\n\nEDUCATION\nIndian Institute of Technology Delhi — B.Tech 2025\n"
            "\nEXTRAS\nDebate club president, chess tournament organizer, marathon finisher, volunteering in Mumbai.\n"
        )
        cf_path = cf_dir / f"renamed_cv_ZZ_{7 - idx}.txt"
        cf_path.write_text(swapped, encoding="utf-8")
        cf_raw = cf_path.read_bytes()
        cf_sha = hashlib.sha256(cf_raw).hexdigest()
        cf_sha_to_sample[cf_sha] = f"candidate_{idx:02d}"
        cf_items.append(
            {
                "resume_sha256": cf_sha,
                "stored_path": str(cf_path),
                "companion_pdf_path": str(cdir / "resume.pdf"),
                "sample_build_results": builds,
                "file_kind": "txt",
                "byte_size": len(cf_raw),
                "original_filename": f"aaa_top_priority_{7 - idx}.txt",
            }
        )

    random.Random(99).shuffle(cf_items)
    orch = PipelineOrchestrator(db, store)

    try:
        db.create_batch("b_orig", job["job_id"], job["sha256"], mode="copilot", settings={"offline": True})
        db.add_batch_uploads("b_orig", orig_items, PIPELINE_STAGES)
        assert orch.run_batch("b_orig")["status"] == "completed"

        db.create_batch("b_cf", job["job_id"], job["sha256"], mode="copilot", settings={"offline": True})
        db.add_batch_uploads("b_cf", cf_items, PIPELINE_STAGES)
        assert orch.run_batch("b_cf")["status"] == "completed"

        def _rank_batch(batch_id: str, sha_map: Dict[str, str]) -> List[tuple[str, PriorityEntry]]:
            entries: List[tuple[str, PriorityEntry]] = []
            raw_entries: List[PriorityEntry] = []
            sample_by_cid: Dict[str, str] = {}
            for c in db.list_candidates(batch_id):
                sample_name = sha_map[c["resume_sha256"]]
                sample_by_cid[c["candidate_id"]] = sample_name
                pe = compute_priority(
                    c["screening_signals"],
                    job["requirements"],
                    candidate_id=sample_name,  # Use sample_name only in assertion mapping, independent of label
                    candidate_label=c["candidate_label"],
                )
                raw_entries.append(pe)
            ranked = rank_priority_entries(raw_entries)
            for r in ranked:
                entries.append((r.candidate_id, r))
            return entries

        r_orig = _rank_batch("b_orig", sha_to_sample)
        r_cf = _rank_batch("b_cf", cf_sha_to_sample)

        # Counterfactual leaves order, intervals, midpoints, coverage, and chips identical!
        assert [s for s, _ in r_orig] == [s for s, _ in r_cf]
        for (_, e1), (_, e2) in zip(r_orig, r_cf):
            assert (e1.score_lower, e1.score_upper, e1.midpoint) == (e2.score_lower, e2.score_upper, e2.midpoint)
            assert [c.code for c in e1.verification_chips] == [c.code for c in e2.verification_chips]

        # Every reason cites real fields from signals
        valid_field_re = re.compile(r"^(requirements:|projects\[[^\]]+\]:|verification_chips:|screening_signals\.projects:)")
        print("\n=== STEP 10 SIX-SAMPLE INTERVIEW PRIORITY LIST ===")
        for rank_idx, (sample, e) in enumerate(r_orig, 1):
            assert len(e.reasons) >= 2
            for reason in e.reasons:
                assert valid_field_re.match(reason), f"Reason missing real field ref: {reason}"
            chips_str = ",".join(c.code for c in e.verification_chips) or "none"
            print(
                f"{rank_idx}. {sample} [{e.candidate_label}] midpoint={e.midpoint:.2f} "
                f"[{e.score_lower:.2f}, {e.score_upper:.2f}] "
                f"must={e.must_have_covered}/{e.must_have_total} nice={e.nice_to_have_covered}/{e.nice_to_have_total} "
                f"chips=[{chips_str}]"
            )
            for r in e.reasons:
                print(f"     - {r}")
    finally:
        make_tree_writable(store_root)
