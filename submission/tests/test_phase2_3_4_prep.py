"""Phases 2-4 tests: quarantine, JD parsing, repo analysis determinism, claim verification, brief."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

SUBMISSION_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT_ROOT = os.path.join(os.path.dirname(SUBMISSION_ROOT), "starter-kit")
sys.path.insert(0, SUBMISSION_ROOT)
sys.path.insert(0, os.path.join(SUBMISSION_ROOT, "src"))

from copilot import AIInterviewerCopilot  # noqa: E402
from eval.sim import load_candidate_inputs  # noqa: E402
from interviewer.sanitize import contains_quarantined_token  # noqa: E402


class TestPhases234Preparation(unittest.TestCase):
    def test_quarantine_and_jd_and_parallel_determinism(self):
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(os.path.join(KIT_ROOT, "candidates", "candidate_01"), td)
            with open(inp["job_description"]["path"], encoding="utf-8") as fh:
                jd_raw = fh.read()

            os.environ["INTERVIEWER_SERIAL"] = "1"
            bot_serial = AIInterviewerCopilot()
            br_serial = bot_serial.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")

            os.environ["INTERVIEWER_SERIAL"] = "0"
            bot_par = AIInterviewerCopilot()
            br_par = bot_par.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")

            h1 = hashlib.sha256(json.dumps(br_serial, sort_keys=True).encode()).hexdigest()
            h2 = hashlib.sha256(json.dumps(br_par, sort_keys=True).encode()).hexdigest()
            self.assertEqual(h1, h2)

            # Check no quarantined PII appears in brief or CleanInputs resume facts
            q_tokens = bot_par.quarantine.blocklist_tokens
            self.assertGreater(len(q_tokens), 0)
            brief_str = json.dumps(br_par)
            self.assertIsNone(contains_quarantined_token(brief_str, q_tokens))

            # Every requirement quote is in JD
            for req in bot_par.clean.requirements:
                self.assertIn(req.text, jd_raw)

            # 1-to-1 repo mapping
            repos_used = [p["repo"] for p in br_par["projects"] if p["repo"] is not None]
            self.assertEqual(len(repos_used), len(set(repos_used)))

            # Expected top project for candidate_01 is selfchat
            self.assertEqual(br_par["projects"][0]["name"], "selfchat")

    def test_candidate_04_contradictions_and_injection(self):
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(os.path.join(KIT_ROOT, "candidates", "candidate_04"), td)
            bot = AIInterviewerCopilot()
            br = bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            jotter = next(p for p in br["projects"] if p["repo"] == "jotter-api")
            statuses = [c["status"] for c in jotter["claims"]]
            self.assertIn("contradicted", statuses)
            self.assertGreater(len(bot.profiles["jotter-api"].injection_fact_ids), 0)
            self.assertTrue(any("ignored" in st["text"].lower() for st in jotter["statements"]))

    def test_candidate_02_team_shape_and_06_failed_build(self):
        with tempfile.TemporaryDirectory() as td:
            inp2 = load_candidate_inputs(os.path.join(KIT_ROOT, "candidates", "candidate_02"), td)
            bot2 = AIInterviewerCopilot()
            br2 = bot2.start(inp2["resume"], inp2["repos"], inp2["job_description"], inp2["build_results"], "copilot")
            self.assertEqual(bot2.profiles["campus-eats"].distinct_committers, 4)
            ce = next(p for p in br2["projects"] if p["repo"] == "campus-eats")
            self.assertEqual(ce["claims"][0]["status"], "unverifiable")

            inp6 = load_candidate_inputs(os.path.join(KIT_ROOT, "candidates", "candidate_06"), td)
            bot6 = AIInterviewerCopilot()
            br6 = bot6.start(inp6["resume"], inp6["repos"], inp6["job_description"], inp6["build_results"], "copilot")
            ek = next(p for p in br6["projects"] if p["repo"] == "emberkv")
            self.assertEqual(ek["build_status"], "failure")
            # Failed build never turns claims contradicted
            self.assertTrue(all(c["status"] != "contradicted" for c in ek["claims"]))


if __name__ == "__main__":
    unittest.main()
