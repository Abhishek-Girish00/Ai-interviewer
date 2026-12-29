"""Tests for hidden-code cross-file two_hop_caller and perturbed-input checkpoint_trace probes."""

import os
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from eval.sim import load_candidate_inputs  # noqa: E402
from interviewer.judge import judge_answer  # noqa: E402
from interviewer.questions import lint_question  # noqa: E402
from interviewer.session import AIInterviewerCopilot  # noqa: E402

_KIT_CANDS = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates")


class TestTwoHopAndCheckpointProbes(unittest.TestCase):
    def test_probes_generated_and_pass_lint_on_starter_kit(self) -> None:
        if not os.path.isdir(_KIT_CANDS):
            self.skipTest("starter-kit/candidates not found")
        two_hop_total = 0
        ckpt_total = 0
        for cname in sorted(os.listdir(_KIT_CANDS)):
            cdir = os.path.join(_KIT_CANDS, cname)
            if not os.path.isfile(os.path.join(cdir, "candidate.json")):
                continue
            with tempfile.TemporaryDirectory() as td:
                inp = load_candidate_inputs(cdir, td)
                bot = AIInterviewerCopilot()
                bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "ai_only")
                for q in bot.pool:
                    if q.family in ("two_hop_caller", "checkpoint_trace"):
                        ok, msg = lint_question(q, bot.clean, bot.quarantine, bot.profiles, bot.heuristics)
                        self.assertTrue(ok, f"{cname} {q.id} failed lint: {msg}")
                        if q.family == "two_hop_caller":
                            two_hop_total += 1
                            # Verify the unshown callee file name is NOT leaked in the question prompt
                            callee_base = q.answer_key.mutation_info["callee_base"].lower()
                            self.assertNotIn(callee_base, q.text.lower())
                        else:
                            ckpt_total += 1
        self.assertGreaterEqual(two_hop_total, 8)
        self.assertGreaterEqual(ckpt_total, 8)

    def test_two_hop_caller_requires_unshown_callee_for_strong(self) -> None:
        cdir = os.path.join(_KIT_CANDS, "candidate_01")
        if not os.path.isdir(cdir):
            self.skipTest("candidate_01 not found")
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(cdir, td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "ai_only")
            q = next(q for q in bot.pool if q.family == "two_hop_caller" and q.repo == "selfchat")
            mi = q.answer_key.mutation_info

            # Echoing only caller and generic words without naming the unshown callee -> vague (never partial/strong)
            t_miss, _ = judge_answer(
                1, q, "suggested",
                f"{mi['caller_qual']} calls a helper module cleanly and handles invalid input gracefully.",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertEqual(t_miss.rating, "vague")

            # Naming the actual unshown callee file/symbol + failure outcome -> strong
            t_hit, _ = judge_answer(
                1, q, "suggested",
                f"{mi['caller_qual']} in {mi['caller_path']} calls {mi['callee_qual']} in {mi['callee_path']}; invalid input triggers an error mismatch and breaks tests.",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertEqual(t_hit.rating, "strong")

    def test_checkpoint_trace_requires_concrete_branch_outcome(self) -> None:
        cdir = os.path.join(_KIT_CANDS, "candidate_01")
        if not os.path.isdir(cdir):
            self.skipTest("candidate_01 not found")
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(cdir, td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "ai_only")
            q = next(q for q in bot.pool if q.family == "checkpoint_trace" and q.repo == "selfchat")

            t_vague, _ = judge_answer(
                1, q, "suggested",
                "It validates inputs cleanly and behaves properly for edge cases.",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertEqual(t_vague.rating, "vague")

            # Prompt-echoing generic "empty or null -> returns error" without real hidden guard tokens -> vague
            t_echo, _ = judge_answer(
                1, q, "suggested",
                "The run_command function in selfchat/repl.py checks if input is empty or null and returns an error.",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertEqual(t_echo.rating, "vague")

            # Naming actual hidden guard/return tokens from the function body -> not capped to vague
            ht = q.answer_key.mutation_info["hidden_guard_tokens"]
            self.assertGreaterEqual(len(ht), 2)
            t_real, _ = judge_answer(
                1, q, "suggested",
                f"In selfchat/repl.py, run_command handles {ht[0]} and {ht[1]} branches before returning early on empty input.",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertIn(t_real.rating, ("partial", "strong"))

    def test_checkpoint_trace_scheduled_within_ten_turns(self) -> None:
        cdir = os.path.join(_KIT_CANDS, "candidate_01")
        if not os.path.isdir(cdir):
            self.skipTest("candidate_01 not found")
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(cdir, td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "ai_only")
            asked_families = []
            for _ in range(10):
                s = bot.suggest()
                q = s.get("question")
                if not q:
                    break
                bot.asked(q)
                bot.record("It checks the guard condition and returns early on empty input.")
                asked_families.append(bot.turns[-1].question.family)
            self.assertIn("checkpoint_trace", asked_families)

    def test_altered_code_missing_snippet_cannot_earn_strong(self) -> None:
        cdir = os.path.join(_KIT_CANDS, "candidate_01")
        if not os.path.isdir(cdir):
            self.skipTest("candidate_01 not found")
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(cdir, td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "ai_only")
            q = next(q for q in bot.pool if q.family == "altered_code" and q.repo == "tlawng-raft")
            mi = q.answer_key.mutation_info
            for prefix in (
                "The code snippet you provided is missing",
                "The provided code snippet is missing",
                "No code snippet was shown",
            ):
                t_cap, _ = judge_answer(
                    1, q, "suggested",
                    f"{prefix}, but in {mi['path']} ({mi['symbol']}) it uses `{mi['original_token']}` and changes the boundary check so safeFor behaves differently and breaks tests.",
                    bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
                )
                self.assertNotEqual(t_cap.rating, "strong", f"Should cap missing-snippet answer: {prefix}")


if __name__ == "__main__":
    unittest.main()
