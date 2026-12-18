"""F5 report invariant enforcement & F6 worker-count / multi-run determinism tests."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from typing import Any, Dict

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from interviewer.models import Fact  # noqa: E402
from interviewer.validate import EvidenceSourceIndex, validate_report  # noqa: E402


def _make_source_index_and_facts():
    idx = EvidenceSourceIndex(
        repo_line_counts={("selfchat", "selfchat/store.py"): 120},
        repo_commits={"selfchat": {"cc04d949abcdef"}},
    )
    idx.add_answer(1, "selfchat/store.py appends one json line per note")
    idx.add_answer(2, "Store.all in selfchat/store.py skips broken trailing lines")

    ans1 = {"type": "answer", "turn": 1, "quote": "selfchat/store.py appends one json line per note"}
    ans2 = {"type": "answer", "turn": 2, "quote": "Store.all in selfchat/store.py skips broken trailing lines"}
    code1 = {"type": "code", "repo": "selfchat", "path": "selfchat/store.py", "start_line": 70, "end_line": 84, "quote": "def all(self):"}
    commit1 = {"type": "commit", "repo": "selfchat", "commit": "cc04d949", "quote": "make it a package"}
    return idx, ans1, ans2, code1, commit1


def _base_report(ans1, code1) -> Dict[str, Any]:
    return {
        "verdict": "Author",
        "evidence": [ans1, code1],
        "summary": "Verdict: Author.",
        "projects": [{"name": "selfchat", "repo": "selfchat", "verdict": "Author", "evidence": [ans1, code1]}],
        "skills": {
            "ownership": {"level": 2, "evidence": [ans1, code1]},
            "understanding": {"level": 1, "evidence": [ans1]},
            "design_reasoning": {"level": None, "evidence": []},
        },
        "job_fit": [{"requirement": "Python", "level": 2, "evidence": [ans1, code1]}],
        "heuristics": [{"name": "strong_answer_claims", "raw_value": 2, "threshold": 2, "verdict": "ok", "source": "design choice, not calibrated"}],
        "turns_scored": 4,
    }


class TestF5Invariants(unittest.TestCase):
    def test_valid_author_report_passes_intact(self):
        idx, ans1, _, code1, _ = _make_source_index_and_facts()
        rep = validate_report(_base_report(ans1, code1), idx)
        self.assertEqual(rep["verdict"], "Author")
        self.assertIn("design_reasoning", rep["summary"])

    def test_author_missing_answer_or_code_downgraded(self):
        idx, ans1, _, code1, _ = _make_source_index_and_facts()
        for bad_ev in ([ans1], [code1]):
            raw = _base_report(ans1, code1)
            raw["evidence"] = bad_ev
            rep = validate_report(raw, idx)
            self.assertEqual(rep["verdict"], "Inconclusive")
            self.assertIn("invariant downgrade", rep["summary"].lower())

    def test_author_with_all_null_skills_downgraded(self):
        idx, ans1, _, code1, _ = _make_source_index_and_facts()
        raw = _base_report(ans1, code1)
        for area in raw["skills"]:
            raw["skills"][area]["level"] = None
        rep = validate_report(raw, idx)
        self.assertEqual(rep["verdict"], "Inconclusive")
        self.assertIn("non-null skill level", rep["summary"])

    def test_author_single_turn_downgraded(self):
        idx, ans1, _, code1, _ = _make_source_index_and_facts()
        raw = _base_report(ans1, code1)
        raw["turns_scored"] = 1
        rep = validate_report(raw, idx)
        self.assertEqual(rep["verdict"], "Inconclusive")

    def test_not_author_requires_two_distinct_sources_and_two_turns(self):
        idx, ans1, ans2, code1, _ = _make_source_index_and_facts()
        raw = _base_report(ans1, code1)
        raw["verdict"] = "Not Author"
        raw["projects"][0]["verdict"] = "Not Author"
        # Single source -> downgraded
        raw["evidence"] = [ans1]
        rep1 = validate_report(raw, idx)
        self.assertEqual(rep1["verdict"], "Inconclusive")

        # Two distinct sources but 1 turn -> downgraded
        raw["evidence"] = [ans1, code1]
        raw["turns_scored"] = 1
        rep2 = validate_report(raw, idx)
        self.assertEqual(rep2["verdict"], "Inconclusive")

        # Valid Not Author (>=2 distinct sources, >=2 turns, project Not Author)
        raw["turns_scored"] = 2
        raw["projects"][0]["evidence"] = [ans1, ans2]
        rep3 = validate_report(raw, idx)
        self.assertEqual(rep3["verdict"], "Not Author")

    def test_non_null_skill_without_valid_evidence_becomes_null_and_explained(self):
        idx, ans1, _, code1, _ = _make_source_index_and_facts()
        raw = _base_report(ans1, code1)
        raw["skills"]["ownership"]["evidence"] = [{"type": "code", "repo": "selfchat", "file": "fake.py", "quote": "nope"}]
        raw["skills"]["understanding"]["evidence"] = []
        rep = validate_report(raw, idx)
        self.assertIsNone(rep["skills"]["ownership"]["level"])
        self.assertIsNone(rep["skills"]["understanding"]["level"])
        self.assertEqual(rep["verdict"], "Inconclusive")
        self.assertIn("ownership", rep["summary"])
        self.assertIn("understanding", rep["summary"])


class TestF6Determinism(unittest.TestCase):
    def test_three_runs_and_one_vs_four_workers_byte_identical(self):
        script = (
            "import json, hashlib, tempfile\n"
            "from copilot import AIInterviewerCopilot\n"
            "from eval.personas import persona_genuine_fluent\n"
            "from eval.sim import simulate_interview\n"
            "with tempfile.TemporaryDirectory() as td:\n"
            "    res = simulate_interview('../starter-kit/candidates/candidate_01', persona_genuine_fluent, mode='ai_only', tmp_root=td)\n"
            "    payload = json.dumps({'brief': res['brief'], 'turns': res['turns'], 'report': res['report']}, sort_keys=True)\n"
            "    print(hashlib.sha256(payload.encode('utf-8')).hexdigest())\n"
        )
        hashes_w1 = []
        hashes_w4 = []
        for workers, bucket in (("1", hashes_w1), ("4", hashes_w4)):
            runs = 3 if workers == "1" else 2
            for _ in range(runs):
                env = dict(os.environ)
                env["PYTHONHASHSEED"] = "0"
                env["INTERVIEWER_WORKERS"] = workers
                env["INTERVIEWER_SERIAL"] = "0"
                env["PYTHONPATH"] = f"{_ROOT}:{os.path.join(_ROOT, 'src')}"
                out = subprocess.check_output([sys.executable, "-c", script], cwd=_ROOT, env=env, text=True).strip().splitlines()[-1]
                bucket.append(out)
        self.assertEqual(len(set(hashes_w1)), 1, f"1-worker runs non-deterministic: {hashes_w1}")
        self.assertEqual(len(set(hashes_w4)), 1, f"4-worker runs non-deterministic: {hashes_w4}")
        self.assertEqual(hashes_w1[0], hashes_w4[0], f"1-worker {hashes_w1[0]} != 4-worker {hashes_w4[0]}")


if __name__ == "__main__":
    unittest.main()
