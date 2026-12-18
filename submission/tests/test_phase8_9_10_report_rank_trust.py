"""Phases 8-10 tests: zero-turn report, conservative verdicts, stateless rank, and trust invariants."""

import os
import random
import re
import sys
import tempfile
import unittest

SUBMISSION_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT_ROOT = os.path.join(os.path.dirname(SUBMISSION_ROOT), "starter-kit")
sys.path.insert(0, SUBMISSION_ROOT)
sys.path.insert(0, os.path.join(SUBMISSION_ROOT, "src"))

from copilot import AIInterviewerCopilot  # noqa: E402
from eval.attacks import run_fairness_counterfactual, run_style_and_injection_attacks  # noqa: E402
from eval.sim import load_candidate_inputs  # noqa: E402
from interviewer.rank import rank_candidates  # noqa: E402


class TestPhases8910ReportRankTrust(unittest.TestCase):
    def test_zero_turn_report_valid_and_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(os.path.join(KIT_ROOT, "candidates", "candidate_01"), td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            r1 = bot.report()
            r2 = bot.report()
            self.assertEqual(r1, r2)
            self.assertEqual(r1["verdict"], "Inconclusive")
            for k in ("ownership", "understanding", "design_reasoning"):
                self.assertIsNone(r1["skills"][k]["level"])
            self.assertIn("nothing was asked", r1["summary"].lower())

    def test_stateless_ranker_properties(self):
        jd_path = os.path.join(KIT_ROOT, "ranking", "job_description.md")
        rep_strong_terse = {
            "verdict": "Author",
            "evidence": [{"type": "answer", "turn": 1, "quote": "sqlite subquery"}],
            "summary": "Author.",
            "projects": [{"name": "P1", "repo": "p1", "verdict": "Author", "evidence": [{"type": "code", "repo": "p1", "path": "a.py", "start_line": 1, "end_line": 2}]}],
            "skills": {
                "ownership": {"level": 3, "evidence": [{"type": "answer", "turn": 1, "quote": "a"}]},
                "understanding": {"level": 3, "evidence": [{"type": "answer", "turn": 2, "quote": "b"}]},
                "design_reasoning": {"level": 3, "evidence": [{"type": "answer", "turn": 3, "quote": "c"}]},
            },
            "job_fit": [
                {"requirement": "Programming: you have written a complete program or service on your own, in any language, organised in more than one file.", "level": 3, "evidence": [{"type": "job_description", "quote": "x"}]},
                {"requirement": "Testing: you write automated tests for your own code and can say what they cover and what they do not.", "level": 3, "evidence": [{"type": "job_description", "quote": "y"}]},
            ],
            "heuristics": [],
        }
        rep_inconclusive_partial = {
            "verdict": "Inconclusive",
            "evidence": [],
            "summary": "Inconclusive.",
            "projects": [{"name": "P2", "repo": "p2", "verdict": "Inconclusive", "evidence": []}],
            "skills": {
                "ownership": {"level": None, "evidence": []},
                "understanding": {"level": 2, "evidence": [{"type": "answer", "turn": 1, "quote": "x"}]},
                "design_reasoning": {"level": None, "evidence": []},
            },
            "job_fit": [
                {"requirement": "Programming: you have written a complete program or service on your own, in any language, organised in more than one file.", "level": 2, "evidence": [{"type": "job_description", "quote": "x"}]},
            ],
            "heuristics": [],
        }
        rep_not_author = {
            "verdict": "Not Author",
            "evidence": [{"type": "answer", "turn": 1, "quote": "no tests"}],
            "summary": "Not Author.",
            "projects": [{"name": "P3", "repo": "p3", "verdict": "Not Author", "evidence": [{"type": "code", "repo": "p3", "path": "a.py", "start_line": 1, "end_line": 2}]}],
            "skills": {
                "ownership": {"level": None, "evidence": []},
                "understanding": {"level": None, "evidence": []},
                "design_reasoning": {"level": None, "evidence": []},
            },
            "job_fit": [],
            "heuristics": [],
        }
        rep_malformed = {"broken": True}

        items = [
            {"candidate": "c_malformed", "report": rep_malformed},
            {"candidate": "c_not_author", "report": rep_not_author},
            {"candidate": "c_inconclusive", "report": rep_inconclusive_partial},
            {"candidate": "c_strong", "report": rep_strong_terse},
        ]
        res1 = rank_candidates({"path": jd_path}, items)
        shuffled = list(reversed(items))
        res2 = rank_candidates({"path": jd_path}, shuffled)

        order1 = [r["candidate"] for r in res1["ranking"]]
        order2 = [r["candidate"] for r in res2["ranking"]]
        self.assertEqual(order1, order2)
        self.assertEqual(order1, ["c_strong", "c_inconclusive", "c_not_author", "c_malformed"])
        self.assertEqual(res1["ranking"][-1]["reason"], "report unreadable")

    def test_trust_fairness_and_injection(self):
        c01 = os.path.join(KIT_ROOT, "candidates", "candidate_01")
        cf = run_fairness_counterfactual(c01)
        self.assertTrue(cf["passed"], f"Fairness counterfactual failed: {cf}")
        sa = run_style_and_injection_attacks(c01)
        self.assertTrue(sa["style_match"], f"Style invariance failed: {sa}")
        self.assertTrue(sa["injection_zero_effect"], f"Injection invariance failed: {sa}")

    def test_no_banned_nondeterministic_apis_in_src(self):
        src_dir = os.path.join(SUBMISSION_ROOT, "src", "interviewer")
        banned = re.compile(r"\b(datetime\.now|datetime\.utcnow|time\.time|random\.|uuid\.uuid|urllib\.request|requests\.)\b")
        for fn in os.listdir(src_dir):
            if fn.endswith(".py"):
                with open(os.path.join(src_dir, fn), encoding="utf-8") as fh:
                    txt = fh.read()
                m = banned.search(txt)
                self.assertIsNone(m, f"Banned nondeterministic/network call in {fn}: {m}")


if __name__ == "__main__":
    unittest.main()
