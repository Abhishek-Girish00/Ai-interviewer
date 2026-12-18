"""Step 2 tests for additive screening_signals export on start() brief."""

import json
import os
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from copilot import AIInterviewerCopilot  # noqa: E402
from eval.sim import load_candidate_inputs  # noqa: E402
from interviewer.sanitize import contains_quarantined_token  # noqa: E402


class ScreeningSignalsTests(unittest.TestCase):
    def test_screening_signals_present_in_both_modes_and_no_quarantine_leak(self) -> None:
        cdir = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates", "candidate_01")
        with tempfile.TemporaryDirectory() as td:
            inputs = load_candidate_inputs(cdir, td)
            for mode in ("copilot", "ai_only"):
                bot = AIInterviewerCopilot()
                brief = bot.start(
                    inputs["resume"],
                    inputs["repos"],
                    inputs["job_description"],
                    inputs["build_results"],
                    mode,
                )
                self.assertIn("screening_signals", brief)
                sig = brief["screening_signals"]
                self.assertEqual(sig["schema_version"], "1.0")
                self.assertGreater(len(sig["requirements"]), 0)
                self.assertGreater(len(sig["projects"]), 0)
                serialized = json.dumps(sig, sort_keys=True).lower()
                assert bot.quarantine is not None
                for tok in bot.quarantine.blocklist_tokens:
                    self.assertFalse(
                        contains_quarantined_token(serialized, (tok,)),
                        f"quarantined token leaked into screening_signals: {tok}",
                    )
                self.assertNotIn("@", serialized)
                self.assertNotIn("/users/", serialized)

    def test_project_without_repo_yields_sensible_zeros(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            res_p = os.path.join(td, "resume.txt")
            jd_p = os.path.join(td, "jd.md")
            with open(res_p, "w", encoding="utf-8") as fh:
                fh.write("Jane Doe\njane@example.com\n\nPROJECTS\nGhostApp\n- Built CLI tool\n")
            with open(jd_p, "w", encoding="utf-8") as fh:
                fh.write("# Dev\n## Requirements\n- Python scripting\n")
            bot = AIInterviewerCopilot()
            brief = bot.start({"text_path": res_p}, [], {"path": jd_p}, [], "copilot")
            sig = brief["screening_signals"]
            self.assertEqual(len(sig["projects"]), 1)
            p = sig["projects"][0]
            self.assertFalse(p["has_repo"])
            self.assertEqual(p["commit_count"], 0)
            self.assertEqual(p["distinct_committers"], 0)
            self.assertEqual(p["test_count"], 0)
            self.assertEqual(p["build_status"], "unknown")
            self.assertFalse(p["untrusted_instruction_flag"])


if __name__ == "__main__":
    unittest.main()
