"""Step 3 tests: 12-run baseline parity, crash recovery via replay, timeouts, error surfacing, and log scrubbing."""

import hashlib
import json
import sys
import tempfile
from pathlib import Path

import pytest

PLATFORM_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PLATFORM_ROOT.parent
STARTER_KIT_DIR = PROJECT_ROOT / "starter-kit"
SUBMISSION_DIR = PROJECT_ROOT / "submission"
BASELINE_DIR = Path(__file__).resolve().parent / "baseline"

sys.path.insert(0, str(PLATFORM_ROOT))
sys.path.insert(0, str(SUBMISSION_DIR))
sys.path.insert(0, str(SUBMISSION_DIR / "src"))

from orchestrator.engine_client import EngineCoordinator, EngineError, EngineProcess, EngineTimeoutError  # noqa: E402
from orchestrator.events import EventStore  # noqa: E402


def _h(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def test_drive_all_12_samples_match_baseline_and_replay_identical(tmp_path: Path):
    from eval.sim import load_candidate_inputs  # type: ignore

    store = EventStore(tmp_path / "events.db")
    coord = EngineCoordinator(store, no_model=False, workers=2)
    baseline = json.loads((BASELINE_DIR / "hashes.json").read_text(encoding="utf-8"))
    script = json.loads((STARTER_KIT_DIR / "examples" / "scripts" / "demo_script.json").read_text(encoding="utf-8"))
    answers = [str(t.get("answer") or "") for t in script.get("turns", [])]
    jd_path = str(STARTER_KIT_DIR / "ranking" / "job_description.md")

    with tempfile.TemporaryDirectory() as td:
        for idx in range(1, 7):
            cand = f"candidate_{idx:02d}"
            inputs = load_candidate_inputs(str(STARTER_KIT_DIR / "candidates" / cand), td)
            start_params = {
                "resume": inputs["resume"],
                "repos": inputs["repos"],
                "job_description": {"path": jd_path},
                "build_results": inputs["build_results"],
                "mode": "copilot",
            }
            for mode in ("copilot", "ai_only"):
                sp = dict(start_params, mode=mode)
                iid = f"{cand}_{mode}"
                brief = coord.call_method(iid, "start", sp)
                assert "screening_signals" in brief
                brief_pre = {"summary": brief["summary"], "projects": brief["projects"], "plan": brief["plan"]}

                sugs, fbs, nts = [], [], []
                for ans in answers:
                    s = coord.call_method(iid, "suggest", {})
                    sugs.append(s)
                    if s.get("question") is None:
                        break
                    coord.call_method(iid, "asked", {"question": s["question"]})
                    fbs.append(coord.call_method(iid, "record", {"candidate_answer": ans}))
                    nts.append(coord.call_method(iid, "notes", {}))

                rep = coord.call_method(iid, "report", {})
                exp = baseline[iid]
                assert _h(brief_pre) == exp["brief"], f"brief diff on {iid}"
                assert _h(sugs) == exp["suggestions"], f"suggestions diff on {iid}"
                assert _h(fbs) == exp["feedback"], f"feedback diff on {iid}"
                assert _h(nts) == exp["notes"], f"notes diff on {iid}"
                assert _h(rep) == exp["report"], f"report diff on {iid}"

                # Replay first two sample runs end-to-end to prove clean deterministic process replay
                if idx == 1:
                    rep_res = coord.replay(iid)
                    assert rep_res["status"] == "identical"
                    assert rep_res["identical"] is True


def test_crash_mid_interview_recovery_and_log_scrubbing(tmp_path: Path):
    from eval.sim import load_candidate_inputs  # type: ignore

    store = EventStore(tmp_path / "recover.db")
    coord = EngineCoordinator(store, no_model=True, workers=1)
    baseline = json.loads((BASELINE_DIR / "hashes.json").read_text(encoding="utf-8"))
    script = json.loads((STARTER_KIT_DIR / "examples" / "scripts" / "demo_script.json").read_text(encoding="utf-8"))
    answers = [str(t.get("answer") or "") for t in script.get("turns", [])]
    jd_path = str(STARTER_KIT_DIR / "ranking" / "job_description.md")

    with tempfile.TemporaryDirectory() as td:
        inputs = load_candidate_inputs(str(STARTER_KIT_DIR / "candidates" / "candidate_01"), td)
        iid = "crash_test_01"
        coord.call_method(
            iid,
            "start",
            {
                "resume": inputs["resume"],
                "repos": inputs["repos"],
                "job_description": {"path": jd_path},
                "build_results": inputs["build_results"],
                "mode": "copilot",
            },
        )
        s1 = coord.call_method(iid, "suggest", {})
        coord.call_method(iid, "asked", {"question": s1["question"]})
        coord.call_method(iid, "record", {"candidate_answer": answers[0]})
        coord.call_method(iid, "notes", {})

        # Simulate hard crash (SIGKILL) mid-interview
        coord.kill_interview(iid)
        assert iid not in coord._procs

        # Continuing transparently recovers state by replaying prior SQLite events
        for ans in answers[1:]:
            s = coord.call_method(iid, "suggest", {})
            coord.call_method(iid, "asked", {"question": s["question"]})
            coord.call_method(iid, "record", {"candidate_answer": ans})
            coord.call_method(iid, "notes", {})

        rep = coord.call_method(iid, "report", {})
        assert _h(rep) == baseline["candidate_01_copilot"]["report"]
        assert coord.replay(iid)["status"] == "identical"

        # Logs must contain zero PII / answers
        joined_logs = "\n".join(coord.logs)
        assert "Placeholder answer" not in joined_logs
        assert "puii" not in joined_logs.lower()


def test_timeout_and_error_reply_surfaced(tmp_path: Path):
    slow = tmp_path / "slow.py"
    slow.write_text("import sys, time\nsys.stdin.readline()\ntime.sleep(5)\n", encoding="utf-8")
    p_slow = EngineProcess(cmd_override=[sys.executable, str(slow)])
    p_slow.start_process()
    with pytest.raises(EngineTimeoutError):
        p_slow.call("suggest", {}, timeout=0.25)
    assert not p_slow.is_alive

    err_srv = tmp_path / "err_srv.py"
    err_srv.write_text('import sys\nsys.stdin.readline()\nprint(\'{"error": "boom"}\', flush=True)\n', encoding="utf-8")
    p_err = EngineProcess(cmd_override=[sys.executable, str(err_srv)])
    p_err.start_process()
    with pytest.raises(EngineError, match="boom"):
        p_err.call("suggest", {})
    p_err.close()
