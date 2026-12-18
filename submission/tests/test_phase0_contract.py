"""Phase 0 tests: protocol contract, stdout guard, safe fallbacks, 1MB/non-UTF8 inputs, clean EOF exit."""

import json
import os
import subprocess
import sys
import time
import unittest

SUBMISSION_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT_ROOT = os.path.join(os.path.dirname(SUBMISSION_ROOT), "starter-kit")
sys.path.insert(0, SUBMISSION_ROOT)
sys.path.insert(0, os.path.join(SUBMISSION_ROOT, "src"))

from interviewer.adapter import StdoutGuard, safe_fallback_reply  # noqa: E402
from eval.sim import load_candidate_inputs  # noqa: E402
from copilot import AIInterviewerCopilot  # noqa: E402
import tempfile  # noqa: E402


class TestPhase0Contract(unittest.TestCase):
    def test_stdout_guard_blocks_stray_prints(self):
        import io

        buf = io.StringIO()
        guard = StdoutGuard(buf)
        with self.assertRaises(RuntimeError):
            guard.write("stray debug print\n")
        guard._in_adapter = True
        guard.write('{"result":{}}\n')
        self.assertEqual(buf.getvalue(), '{"result":{}}\n')

    def test_safe_fallback_replies_all_methods(self):
        exc = ValueError("boom")
        self.assertIn("projects", safe_fallback_reply("start", exc))
        self.assertIsNone(safe_fallback_reply("suggest", exc)["question"])
        self.assertEqual(safe_fallback_reply("asked", exc), {})
        self.assertIsNone(safe_fallback_reply("record", exc)["follow_up"])
        notes = safe_fallback_reply("notes", exc)
        self.assertEqual(set(notes.keys()), {"verified", "contradicted", "unclear"})
        rep = safe_fallback_reply("report", exc)
        self.assertEqual(rep["verdict"], "Inconclusive")
        rk = safe_fallback_reply("rank", exc, [{"candidate": "c1", "report": {}}])
        self.assertEqual(rk["ranking"][0]["candidate"], "c1")

    def test_empty_1mb_and_non_utf8_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(os.path.join(KIT_ROOT, "candidates", "candidate_01"), td)
            bot = AIInterviewerCopilot()
            brief = bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            self.assertIn("summary", brief)
            sug = bot.suggest()
            bot.asked(sug["question"])
            fb_empty = bot.record("")
            self.assertIn("follow_up", fb_empty)
            sug2 = bot.suggest()
            bot.asked(sug2["question"])
            huge = "x " * 512000  # ~1 MB
            fb_huge = bot.record(huge)
            self.assertIn("assessment", fb_huge)
            sug3 = bot.suggest()
            bot.asked(sug3["question"])
            weird = b"\xff\xfe\xfd non utf8 \x80\x99".decode("utf-8", "replace")
            fb_weird = bot.record(weird)
            self.assertIn("assessment", fb_weird)
            rep = bot.report()
            self.assertIn(rep["verdict"], ("Author", "Not Author", "Inconclusive"))

    def test_stdio_process_exits_within_10s_after_rank_and_report(self):
        copilot_py = os.path.join(SUBMISSION_ROOT, "copilot.py")
        jd_path = os.path.join(KIT_ROOT, "ranking", "job_description.md")
        req = json.dumps({
            "method": "rank",
            "params": {"job_description": {"path": jd_path}, "reports": [{"candidate": "c1", "report": {}}]},
        }) + "\n"
        t0 = time.monotonic()
        proc = subprocess.run(
            [sys.executable, copilot_py],
            input=req.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        elapsed = time.monotonic() - t0
        self.assertEqual(proc.returncode, 0)
        self.assertLess(elapsed, 10.0)
        lines = proc.stdout.decode("utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        parsed = json.loads(lines[0])
        self.assertIn("result", parsed)
        self.assertIn("ranking", parsed["result"])


if __name__ == "__main__":
    unittest.main()
