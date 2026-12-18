"""Step 2 regression test: verify all pre-existing engine fields match Step 0 baseline SHA-256 hashes."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUBMISSION_DIR = ROOT / "submission"
STARTER_KIT_DIR = ROOT / "starter-kit"
BASELINE_DIR = Path(__file__).resolve().parent / "baseline"


def _sha256_canonical(obj) -> str:
    data = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def test_engine_fields_unchanged():
    """Run all 6 samples x 2 modes under PYTHONHASHSEED=0 and assert pre-existing fields match baseline."""
    child_code = """
import hashlib, json, sys, tempfile
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[1] + "/src")
from copilot import AIInterviewerCopilot
from eval.sim import load_candidate_inputs

h = lambda o: hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")).hexdigest()
baseline = json.loads(open(sys.argv[3], encoding="utf-8").read())
script = json.loads(open(sys.argv[2] + "/examples/scripts/demo_script.json", encoding="utf-8").read())
answers = [str(t.get("answer") or "") for t in script.get("turns", [])]
jd_path = sys.argv[2] + "/ranking/job_description.md"

with tempfile.TemporaryDirectory() as tmpdir:
    for idx in range(1, 7):
        cand = f"candidate_{idx:02d}"
        inputs = load_candidate_inputs(f"{sys.argv[2]}/candidates/{cand}", tmpdir)
        inputs["job_description"] = {"path": jd_path}
        for mode in ("copilot", "ai_only"):
            bot = AIInterviewerCopilot()
            brief = bot.start(inputs["resume"], inputs["repos"], inputs["job_description"], inputs["build_results"], mode)
            assert "screening_signals" in brief, f"missing screening_signals on {cand}_{mode}"
            pre = {"summary": brief["summary"], "projects": brief["projects"], "plan": brief["plan"]}
            sugs, fbs, nts = [], [], []
            for ans in answers:
                s = bot.suggest()
                sugs.append(s)
                if s.get("question") is None:
                    break
                bot.asked(s["question"])
                fbs.append(bot.record(ans))
                nts.append(bot.notes())
            rep = bot.report()
            exp = baseline[f"{cand}_{mode}"]
            assert h(pre) == exp["brief"], f"brief diff on {cand}_{mode}"
            assert h(sugs) == exp["suggestions"], f"suggestions diff on {cand}_{mode}"
            assert h(fbs) == exp["feedback"], f"feedback diff on {cand}_{mode}"
            assert h(nts) == exp["notes"], f"notes diff on {cand}_{mode}"
            assert h(rep) == exp["report"], f"report diff on {cand}_{mode}"
print("ALL_12_REGRESSION_OK")
"""
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = "0"
    res = subprocess.run(
        [sys.executable, "-c", child_code, str(SUBMISSION_DIR), str(STARTER_KIT_DIR), str(BASELINE_DIR / "hashes.json")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Regression failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "ALL_12_REGRESSION_OK" in res.stdout
