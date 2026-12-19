"""Regression tests for ladder follow-up contract, altered-code lints, git hardening, and LLM/sanitizer guards."""

import os
import subprocess
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from eval.sim import load_candidate_inputs  # noqa: E402
from interviewer.config import resolve_default_git_ref  # noqa: E402
from interviewer.model import _extract_json_array, _verify_sha256sums, is_safe_llm_followup  # noqa: E402
from interviewer.mutate import generate_altered_code_probes  # noqa: E402
from interviewer.questions import lint_question  # noqa: E402
from interviewer.repo import analyze_repositories  # noqa: E402
from interviewer.sanitize import normalize_for_fairness  # noqa: E402
from interviewer.session import AIInterviewerCopilot  # noqa: E402

_KIT_CANDIDATES = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates")


class TestLadderAndAuditFixes(unittest.TestCase):
    def test_all_starter_kit_questions_and_ladders_pass_structural_lints(self) -> None:
        if not os.path.isdir(_KIT_CANDIDATES):
            self.skipTest("starter-kit/candidates not found")
        checked = 0
        for cname in sorted(os.listdir(_KIT_CANDIDATES)):
            cdir = os.path.join(_KIT_CANDIDATES, cname)
            if not os.path.isfile(os.path.join(cdir, "candidate.json")):
                continue
            with tempfile.TemporaryDirectory() as tmp:
                inp = load_candidate_inputs(cdir, tmp)
                bot = AIInterviewerCopilot()
                bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
                checked += 1
                self.assertTrue(bot.pool)
                for q in bot.pool:
                    ok, msg = lint_question(q, bot.clean, bot.quarantine, bot.profiles, bot.heuristics)
                    if not ok:
                        # Only privacy/quarantine blocks on raw runtime output are acceptable
                        self.assertIn("quarantined token", msg, f"{cname} {q.id}: {msg}")
                    if q.ladder is not None:
                        lok, lmsg = lint_question(q.ladder, bot.clean, bot.quarantine, bot.profiles, bot.heuristics)
                        if not lok:
                            self.assertIn("quarantined token", lmsg, f"{cname} {q.ladder.id}: {lmsg}")
        self.assertGreaterEqual(checked, 6)

    def test_ownership_probe_ladder_is_actually_asked_next(self) -> None:
        cdir = os.path.join(_KIT_CANDIDATES, "candidate_01")
        if not os.path.isdir(cdir):
            self.skipTest("candidate_01 not found")
        with tempfile.TemporaryDirectory() as tmp:
            inp = load_candidate_inputs(cdir, tmp)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            own_q = next(q for q in bot.pool if q.family == "ownership_probe" and q.ladder is not None)
            bot.last_suggestion = own_q
            bot.asked(own_q.text)
            fb = bot.record("i wrote the main code myself")
            self.assertIsNotNone(fb.get("follow_up"))
            self.assertIsNotNone(bot.pending_ladder)
            next_q = bot.suggest()
            self.assertEqual(next_q["question"], fb["follow_up"])

    def test_wrong_answer_queues_ladder_consistently_with_feedback(self) -> None:
        cdir = os.path.join(_KIT_CANDIDATES, "candidate_04")
        if not os.path.isdir(cdir):
            self.skipTest("candidate_04 not found")
        with tempfile.TemporaryDirectory() as tmp:
            inp = load_candidate_inputs(cdir, tmp)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            alt_q = next(q for q in bot.pool if q.family == "altered_code" and q.ladder is not None)
            bot.last_suggestion = alt_q
            bot.asked(alt_q.text)
            fb = bot.record("nothing differs, it is identical and exact same")
            self.assertIsNotNone(fb.get("follow_up"))
            self.assertIsNotNone(bot.pending_ladder)
            nxt = bot.suggest()
            self.assertEqual(nxt["question"], fb["follow_up"])

    def test_unlinted_ladder_is_suppressed_from_feedback_and_pending(self) -> None:
        cdir = os.path.join(_KIT_CANDIDATES, "candidate_01")
        if not os.path.isdir(cdir):
            self.skipTest("candidate_01 not found")
        with tempfile.TemporaryDirectory() as tmp:
            inp = load_candidate_inputs(cdir, tmp)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            own_q = next(q for q in bot.pool if q.family == "ownership_probe" and q.ladder is not None)
            # Break the ladder intentionally to simulate a failing lint
            own_q.ladder.text = "Follow up on that?"
            own_q.ladder.target_identifiers = ["nonexistent_module_xyz.py"]
            bot.last_suggestion = own_q
            bot.asked(own_q.text)
            fb = bot.record("i wrote it")
            self.assertIsNone(bot.pending_ladder)
            self.assertIsNone(fb.get("follow_up"))

    def test_master_default_branch_supported_in_repo_and_mutate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = os.path.join(tmp, "sample_master")
            os.makedirs(repo_dir)
            subprocess.run(["git", "init", "-b", "master", repo_dir], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "-C", repo_dir, "config", "user.name", "Dev User"], check=True)
            subprocess.run(["git", "-C", repo_dir, "config", "user.email", "dev@example.com"], check=True)
            src_path = os.path.join(repo_dir, "calc.py")
            with open(src_path, "w", encoding="utf-8") as fh:
                fh.write(
                    "def clamp_score(value, limit):\n"
                    "    if value <= limit:\n"
                    "        return value\n"
                    "    return limit\n"
                )
            subprocess.run(["git", "-C", repo_dir, "add", "calc.py"], check=True)
            subprocess.run(["git", "-C", repo_dir, "commit", "-m", "init master calc"], check=True, stdout=subprocess.DEVNULL)

            self.assertEqual(resolve_default_git_ref(repo_dir), "master")
            profiles, counts, commits, _ = analyze_repositories(
                [{"name": "sample_master", "path": repo_dir}],
                {},
                {},
                {"sample_master": "Sample Master"},
            )
            self.assertIn("sample_master", profiles)
            self.assertIn(("sample_master", "calc.py"), counts)
            self.assertEqual(len(commits["sample_master"]), 1)
            probes = generate_altered_code_probes(profiles["sample_master"], repo_dir, max_probes=1)
            self.assertEqual(len(probes), 1)
            self.assertEqual(probes[0]["path"], "calc.py")

    def test_model_and_sanitizer_guards(self) -> None:
        self.assertFalse(is_safe_llm_followup("Did he write this module?"))
        self.assertFalse(is_safe_llm_followup("Line one\nLine two?"))
        self.assertFalse(is_safe_llm_followup("Where did bob put it?", blocklist_tokens=("bob",)))
        self.assertTrue(is_safe_llm_followup("Which edge case in store.py fails first?"))

        fenced = '```json\n[{"subject": "p", "relation": "m", "value": "v", "quote": "q"}]\n```'
        parsed = _extract_json_array(fenced)
        self.assertIsNotNone(parsed)
        self.assertEqual(len(parsed), 1)

        with tempfile.TemporaryDirectory() as tmp:
            other = os.path.join(tmp, "other.gguf")
            target = os.path.join(tmp, "instruct.gguf")
            with open(other, "wb") as fh:
                fh.write(b"abc")
            with open(target, "wb") as fh:
                fh.write(b"xyz")
            import hashlib
            d_other = hashlib.sha256(b"abc").hexdigest()
            with open(os.path.join(tmp, "SHA256SUMS"), "w", encoding="utf-8") as fh:
                fh.write(f"{d_other}  other.gguf\n")
            self.assertIsNone(_verify_sha256sums(tmp, required_filename="instruct.gguf"))

        self.assertEqual(normalize_for_fairness("I don\u2019t remember that"), "i do not remember that")


if __name__ == "__main__":
    unittest.main()
