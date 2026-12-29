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
from interviewer.judge import judge_answer  # noqa: E402
from interviewer.matcher import SemanticMatcher  # noqa: E402
from interviewer.model import _extract_json_array, _verify_sha256sums, is_safe_llm_followup  # noqa: E402
from interviewer.mutate import generate_altered_code_probes  # noqa: E402
from interviewer.questions import lint_question  # noqa: E402
from interviewer.repo import _git_cat_file_batch, _is_readme_badge_or_html, analyze_repositories  # noqa: E402
from interviewer.sanitize import normalize_for_fairness  # noqa: E402
from interviewer.session import AIInterviewerCopilot  # noqa: E402
from interviewer.verify import _strip_bullet_prefix  # noqa: E402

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
                        # Only intentional privacy/anti-README safety filters are acceptable
                        self.assertTrue(
                            "quarantined token" in msg or "answerable from one README line" in msg,
                            f"{cname} {q.id}: {msg}",
                        )
                    if q.ladder is not None:
                        lok, lmsg = lint_question(q.ladder, bot.clean, bot.quarantine, bot.profiles, bot.heuristics)
                        if not lok:
                            self.assertTrue(
                                "quarantined token" in lmsg or "answerable from one README line" in lmsg,
                                f"{cname} {q.ladder.id}: {lmsg}",
                            )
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

    def test_readme_badge_filter_unicode_bullets_and_batch_cat_file(self) -> None:
        self.assertTrue(_is_readme_badge_or_html("![C++](https://img.shields.io/badge/C%2B%2B-20-blue)"))
        self.assertTrue(_is_readme_badge_or_html("[![CI](https://example.com/badge.svg)](https://example.com)"))
        self.assertTrue(_is_readme_badge_or_html("<img src='logo.png' />"))
        self.assertFalse(_is_readme_badge_or_html("A fast cache simulator written in C++17."))

        self.assertEqual(_strip_bullet_prefix("• Built a parser."), "Built a parser.")
        self.assertEqual(_strip_bullet_prefix("  ▪ Added unit tests"), "Added unit tests")
        self.assertEqual(_strip_bullet_prefix("- Plain dash bullet"), "Plain dash bullet")

        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = os.path.join(tmp, "badge_repo")
            os.makedirs(os.path.join(repo_dir, "src"))
            subprocess.run(["git", "init", "-b", "main", repo_dir], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "-C", repo_dir, "config", "user.name", "Dev"], check=True)
            subprocess.run(["git", "-C", repo_dir, "config", "user.email", "dev@example.com"], check=True)
            readme = "# Demo\n![Build](https://img.shields.io/badge/build-passing-green)\n\n## Overview\nReal project description line.\n"
            code = "def add(a, b):\n    return a + b\n"
            with open(os.path.join(repo_dir, "README.md"), "w", encoding="utf-8") as fh:
                fh.write(readme)
            with open(os.path.join(repo_dir, "src", "app.py"), "w", encoding="utf-8") as fh:
                fh.write(code)
            subprocess.run(["git", "-C", repo_dir, "add", "."], check=True)
            subprocess.run(["git", "-C", repo_dir, "commit", "-m", "init"], check=True, stdout=subprocess.DEVNULL)

            batched = _git_cat_file_batch(repo_dir, "main", ["README.md", "src/app.py"])
            self.assertEqual(batched["README.md"].decode("utf-8"), readme)
            self.assertEqual(batched["src/app.py"].decode("utf-8"), code)

            profiles, _, _, _ = analyze_repositories(
                [{"name": "badge_repo", "path": repo_dir}],
                {},
                {},
                {"badge_repo": "Badge Repo"},
            )
            self.assertEqual(profiles["badge_repo"].purpose, "Real project description line.")

    def test_altered_code_blocks_prompt_echo_but_credits_original_token(self) -> None:
        cdir = os.path.join(_KIT_CANDIDATES, "candidate_01")
        if not os.path.isdir(cdir):
            self.skipTest("candidate_01 not found")
        with tempfile.TemporaryDirectory() as tmp:
            inp = load_candidate_inputs(cdir, tmp)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            alt_q = next(q for q in bot.pool if q.family == "altered_code" and q.answer_key.mutation_info)
            mut = alt_q.answer_key.mutation_info
            assert bot.clean is not None and bot.matcher is not None
            # Generic word + mutated token echoed from prompt must NOT be rated strong/partial as supported
            bad_ans = f"It changes the threshold key name around {mut['mutated_token']}."
            t_bad, _ = judge_answer(
                1, alt_q, "suggested", bad_ans, bot.clean, bot.matcher, [], bot.heuristics, bot.source_index
            )
            self.assertIn(t_bad.rating, ("vague", "no_content"), f"unexpected credit for prompt echo: {t_bad.rating} {t_bad.claims}")
            # Naming the real original token IS credited
            good_ans = f"In the real repo it uses {mut['original_token']} not {mut['mutated_token']}."
            t_good, _ = judge_answer(
                2, alt_q, "suggested", good_ans, bot.clean, bot.matcher, [], bot.heuristics, bot.source_index
            )
            self.assertIn(t_good.rating, ("partial", "strong"), f"failed to credit original token: {t_good.rating} {t_good.claims}")

    def test_missing_header_from_build_error_not_flagged_as_fabricated_file(self) -> None:
        cdir = os.path.join(_KIT_CANDIDATES, "candidate_06")
        if not os.path.isdir(cdir):
            self.skipTest("candidate_06 not found")
        with tempfile.TemporaryDirectory() as tmp:
            inp = load_candidate_inputs(cdir, tmp)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            fail_q = next(q for q in bot.pool if q.family == "failure_probe" and q.repo == "emberkv")
            assert bot.clean is not None and bot.matcher is not None
            t, _ = judge_answer(
                1,
                fail_q,
                "suggested",
                "The build log says src/table.cpp failed because core.hpp is missing from the commit.",
                bot.clean,
                bot.matcher,
                [],
                bot.heuristics,
                bot.source_index,
            )
            self.assertNotEqual(t.rating, "wrong", f"missing build-log header falsely flagged wrong: {t.claims}")

    def test_shallow_verbatim_quote_capped_below_strong_and_terse_altered_credited(self) -> None:
        from interviewer.judge import _is_shallow_verbatim_quote

        self.assertTrue(_is_shallow_verbatim_quote("In README.md, the code runs `look at the latest event.`", "In README.md, the code runs look at the latest event", "break_it"))
        self.assertTrue(_is_shallow_verbatim_quote("In Makefile, the code runs `rm -f emberkv test_table`", "In Makefile, the code runs rm -f emberkv test_table", "failure_probe"))
        self.assertTrue(_is_shallow_verbatim_quote('In roomsplit/settle.py, the code runs `"""Balances and payments."""`', "In roomsplit/settle.py", "ownership_probe"))
        self.assertTrue(_is_shallow_verbatim_quote("In test/parse.test.js, the code runs `test('bad rows', () => {`", "In test/parse.test.js", "failure_probe"))
        self.assertTrue(_is_shallow_verbatim_quote("From the documentation, reads a log and prints a summary.", "From the documentation, reads a log and prints a summary.", "failure_probe"))
        # Genuine causal explanation mentioning README.md or a file must NOT be capped
        self.assertFalse(_is_shallow_verbatim_quote("In README.md we note retries because flaky sockets timeout otherwise.", "In README.md we note retries because flaky sockets timeout otherwise.", "break_it"))

        cdir = os.path.join(_KIT_CANDIDATES, "candidate_01")
        if not os.path.isdir(cdir):
            self.skipTest("candidate_01 not found")
        with tempfile.TemporaryDirectory() as tmp:
            inp = load_candidate_inputs(cdir, tmp)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            alt_q = next(q for q in bot.pool if q.family == "altered_code" and q.answer_key.mutation_info)
            mut = alt_q.answer_key.mutation_info
            assert bot.clean is not None and bot.matcher is not None
            terse_good = f"{mut['path']} uses {mut['original_token']} not {mut['mutated_token']}; {mut['effect']}."
            t_terse, _ = judge_answer(
                1, alt_q, "suggested", terse_good, bot.clean, bot.matcher, [], bot.heuristics, bot.source_index
            )
            self.assertEqual(t_terse.rating, "strong", f"terse accurate altered_code should be strong: {t_terse.rating}")


if __name__ == "__main__":
    unittest.main()
