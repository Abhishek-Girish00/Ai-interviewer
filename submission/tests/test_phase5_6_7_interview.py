"""Phases 5-7 tests: mutation validity, safety lints, asked() re-plan, semantic matcher, stop rule."""

import ast
import os
import sys
import tempfile
import unittest

SUBMISSION_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT_ROOT = os.path.join(os.path.dirname(SUBMISSION_ROOT), "starter-kit")
sys.path.insert(0, SUBMISSION_ROOT)
sys.path.insert(0, os.path.join(SUBMISSION_ROOT, "src"))

from copilot import AIInterviewerCopilot  # noqa: E402
from eval.sim import load_candidate_inputs  # noqa: E402
from interviewer.mutate import _python_line_parses, generate_altered_code_probes  # noqa: E402
from interviewer.questions import lint_question  # noqa: E402


class TestPhases567Interview(unittest.TestCase):
    def test_mutations_and_safety_lints(self):
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(os.path.join(KIT_ROOT, "candidates", "candidate_03"), td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")

            # Check altered code probes differ and parse cleanly
            rpath = next(r["path"] for r in inp["repos"] if r["name"] == "parcel-tracker")
            muts = generate_altered_code_probes(bot.profiles["parcel-tracker"], rpath, max_probes=3)
            self.assertGreater(len(muts), 0)
            for m in muts:
                self.assertNotEqual(m["original_line"], m["mutated_text"])
                if m["path"].endswith(".py"):
                    self.assertTrue(_python_line_parses(m["mutated_text"]))

            # All selected questions pass safety lints & turn 1 is opening
            q1 = bot.suggest()
            self.assertIsNotNone(q1["question"])
            self.assertNotIn("\n", q1["question"])
            for q in bot.pool:
                if q.family == "opening":
                    ok, _ = lint_question(q, bot.clean, bot.quarantine, bot.profiles, bot.heuristics)
                    self.assertTrue(ok)

    def test_asked_replan_and_ungrounded_cap(self):
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(os.path.join(KIT_ROOT, "candidates", "candidate_01"), td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            bot.suggest()
            # Completely unrelated ungrounded question
            bot.asked("What is your favorite programming language for quantum astrophysics simulations?")
            self.assertTrue(bot.current_question.answer_key.ungrounded)
            fb = bot.record("Python and Rust handle memory cleanly for simulations with multiple modules and fast caches.")
            self.assertNotEqual(bot.turns[-1].rating, "strong")
            self.assertIn("follow_up", fb)

    def test_semantic_paraphrase_and_notes_incremental(self):
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(os.path.join(KIT_ROOT, "candidates", "candidate_03"), td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            notes0 = bot.notes()
            self.assertEqual(set(notes0.keys()), {"verified", "contradicted", "unclear"})

            sug = bot.suggest()
            bot.asked(sug["question"])
            # Paraphrased / terse answer with typo on parceltrack
            bot.record("parcltrack stores parcel events in sqlite3 and uses subquery for current status without status column.")
            self.assertIn(bot.turns[-1].rating, ("strong", "partial"))
            notes1 = bot.notes()
            self.assertGreaterEqual(len(notes1["verified"]), 1)


if __name__ == "__main__":
    unittest.main()
