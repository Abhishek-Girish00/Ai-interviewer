"""Step 6 tests: offline store resolution of 6 sample bundles, read-only perms, near-miss rejection, and baseline brief parity."""

import hashlib
import json
import os
import stat
import sys
from pathlib import Path

PLATFORM_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PLATFORM_ROOT.parent
STARTER_KIT_DIR = PROJECT_ROOT / "starter-kit"
SUBMISSION_DIR = PROJECT_ROOT / "submission"
BASELINE_DIR = Path(__file__).resolve().parent / "baseline"

sys.path.insert(0, str(PLATFORM_ROOT))
sys.path.insert(0, str(SUBMISSION_DIR))
sys.path.insert(0, str(SUBMISSION_DIR / "src"))

from extract.profile import extract_resume_profile  # noqa: E402
from extract.text import extract_resume_text  # noqa: E402
from fetch.resolver import NotFound, ResolvedRepo, ResolveSettings, discover_repo_via_profile, resolve  # noqa: E402
from fetch.store import RepoStore, make_tree_writable, seed_sample_bundles  # noqa: E402
from orchestrator.engine_client import EngineCoordinator  # noqa: E402
from orchestrator.events import EventStore  # noqa: E402


def _h(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def test_offline_mirror_resolves_all_six_samples_and_matches_baseline_briefs(tmp_path: Path):
    store_root = tmp_path / "repo_store"
    store = RepoStore(store_root)
    seeded = seed_sample_bundles(store, STARTER_KIT_DIR)
    assert len(seeded) == 12

    try:
        # Verify <host>/<owner>/<repo>@<head_sha> read-only permissions
        sample_repo = Path(seeded[0].path)
        assert "@" in sample_repo.name
        assert sample_repo.parent.name == seeded[0].owner
        assert sample_repo.parent.parent.name == seeded[0].host
        readme = next((p for p in sample_repo.iterdir() if p.is_file()), None)
        assert readme is not None
        assert (os.stat(readme).st_mode & stat.S_IWUSR) == 0

        baseline = json.loads((BASELINE_DIR / "hashes.json").read_text(encoding="utf-8"))
        coord = EngineCoordinator(EventStore(tmp_path / "events.db"), no_model=True)
        jd_path = str(STARTER_KIT_DIR / "ranking" / "job_description.md")
        settings = ResolveSettings(network_fetch_enabled=False)

        for idx in range(1, 7):
            cdir = STARTER_KIT_DIR / "candidates" / f"candidate_{idx:02d}"
            cj = json.loads((cdir / "candidate.json").read_text(encoding="utf-8"))
            ext = extract_resume_text(text_path=cdir / "resume.txt", pdf_path=cdir / "resume.pdf")
            prof = extract_resume_profile(ext.text, resume_sha256=ext.sha256, annotations=ext.annotations)

            repos_arg = []
            for p in prof.projects:
                assert len(p.links) >= 1
                res = resolve(p.links[0].normalized_url, settings, store)
                assert isinstance(res, ResolvedRepo)
                assert res.provenance == "local_mirror"
                repos_arg.append({"name": res.name, "url": res.url, "path": res.path})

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

            brief = coord.call_method(
                f"s6_c{idx:02d}",
                "start",
                {
                    "resume": {"text_path": str(cdir / "resume.txt"), "pdf_path": str(cdir / "resume.pdf")},
                    "repos": repos_arg,
                    "job_description": {"path": jd_path},
                    "build_results": builds_arg,
                    "mode": "copilot",
                },
            )
            pre = {"summary": brief["summary"], "projects": brief["projects"], "plan": brief["plan"]}
            assert _h(pre) == baseline[f"candidate_{idx:02d}_copilot"]["brief"]
            coord.kill_interview(f"s6_c{idx:02d}")
    finally:
        make_tree_writable(store_root)


def test_profile_discovery_requires_both_signals_and_rejects_near_miss(tmp_path: Path):
    store_root = tmp_path / "repo_store"
    store = RepoStore(store_root)
    seed_sample_bundles(store, STARTER_KIT_DIR, sample_ids=(1,))

    try:
        # Unknown link with network off returns NotFound cleanly
        nf = resolve("https://github.com/unknown/nonexistent", ResolveSettings(network_fetch_enabled=False), store)
        assert isinstance(nf, NotFound)

        # Two agreeing signals -> matched via profile
        ok = discover_repo_via_profile(
            project_title="selfchat",
            project_technologies=["python", "unittest"],
            store=store,
        )
        assert isinstance(ok, ResolvedRepo)
        assert ok.provenance == "matched via profile"

        # Near-miss wrong name rejected
        near = discover_repo_via_profile(
            project_title="selfchat-v2-cloud",
            project_technologies=["python", "unittest"],
            store=store,
        )
        assert isinstance(near, NotFound)

        # Matching name WITHOUT overlapping technology rejected
        no_tech = discover_repo_via_profile(
            project_title="selfchat",
            project_technologies=["haskell", "erlang"],
            store=store,
        )
        assert isinstance(no_tech, NotFound)
    finally:
        make_tree_writable(store_root)
