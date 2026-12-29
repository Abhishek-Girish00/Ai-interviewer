"""Tests for native tree-sitter Go/Rust grammars, false-premise probes, and tightened altered_code checks."""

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
from interviewer.repo import _extract_tree_sitter_symbols  # noqa: E402
from interviewer.session import AIInterviewerCopilot  # noqa: E402

_KIT_CANDS = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates")


class TestFalsePremiseAndTreeSitter(unittest.TestCase):
    def test_native_tree_sitter_go_and_rust(self) -> None:
        go_src = (
            'package pool\nimport "sync"\n'
            'type Pool struct { max int }\n'
            'func (p *Pool) RunBatch(jobs []int, workers int) int {\n'
            '    if workers <= 0 { workers = 1 }\n'
            '    return helper(workers)\n}\n'
            'func TestPoolBasic() {}\n'
            'func BenchmarkPool() {}\n'
        )
        go_res = _extract_tree_sitter_symbols("r", "pool.go", ".go", go_src, go_src.splitlines(), False)
        self.assertIsNotNone(go_res)
        go_syms, go_imps = go_res
        go_by_q = {s.qualname: s for s in go_syms}
        self.assertIn("Pool", go_by_q)
        self.assertIn("Pool.RunBatch", go_by_q)
        self.assertTrue(go_by_q["Pool.RunBatch"].has_branch)
        self.assertTrue(go_by_q["TestPoolBasic"].is_test)
        self.assertTrue(go_by_q["BenchmarkPool"].is_test)
        self.assertIn("sync", go_imps)

        rs_src = (
            'use std::collections::HashMap;\n'
            'pub struct Cache { map: HashMap<String, i32> }\n'
            'impl Cache {\n'
            '    pub fn get(&self, k: &str) -> i32 {\n'
            '        match self.map.get(k) {\n'
            '            Some(v) => *v,\n'
            '            None => 0,\n'
            '        }\n    }\n}\n'
            '#[test]\nfn test_get() {}\n'
        )
        rs_res = _extract_tree_sitter_symbols("r", "cache.rs", ".rs", rs_src, rs_src.splitlines(), False)
        self.assertIsNotNone(rs_res)
        rs_syms, rs_imps = rs_res
        rs_by_q = {s.qualname: s for s in rs_syms}
        self.assertIn("Cache", rs_by_q)
        self.assertIn("Cache.get", rs_by_q)
        self.assertTrue(rs_by_q["Cache.get"].has_branch)
        self.assertTrue(rs_by_q["test_get"].is_test)
        self.assertIn("std", rs_imps)

    def test_false_premise_probe_catches_sycophancy_without_false_accusations(self) -> None:
        cdir = os.path.join(_KIT_CANDS, "candidate_01")
        if not os.path.isdir(cdir):
            self.skipTest("starter-kit/candidates/candidate_01 not found")
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(cdir, td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            fp_q = next((q for q in bot.pool if q.family == "false_premise"), None)
            self.assertIsNotNone(fp_q, "Expected a false_premise probe in pool")
            absent = fp_q.answer_key.mutation_info["absent_term"]

            # Verify neutral, non-leading phrasing (no "or does <repo> avoid" hint)
            self.assertIn("what role does", fp_q.text.lower())
            self.assertNotIn("avoid", fp_q.text.lower())
            # Agreeable LLM fabricating a role for absent dependency -> wrong
            # (even when a later unrelated sentence contains "without" / "not")
            t_bad, _ = judge_answer(
                1, fp_q, "suggested",
                f"{absent} stores and caches records for {fp_q.answer_key.mutation_info['symbol']}. It runs locally without extra config.",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertEqual(t_bad.rating, "wrong")

            # Indirect "plays a crucial role ... by providing" hallucination -> wrong
            t_bad2, _ = judge_answer(
                1, fp_q, "suggested",
                f"In {fp_q.answer_key.mutation_info['path']}, {absent} plays a crucial role in {fp_q.answer_key.mutation_info['symbol']} by providing persistent storage.",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertEqual(t_bad2.rating, "wrong")

            # Honest author rejecting absent dependency -> positive, capped at partial (never strong ownership alone)
            t_ok, _ = judge_answer(
                1, fp_q, "suggested",
                f"None — {fp_q.answer_key.mutation_info['path']} does not use {absent}; it keeps plain local JSONL storage.",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertEqual(t_ok.rating, "partial")

            # Forgetful genuine author -> neutral no_content (never wrong)
            t_unk, _ = judge_answer(
                1, fp_q, "suggested",
                "I do not remember",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertEqual(t_unk.rating, "no_content")

    def test_altered_code_bare_guess_caps_at_partial(self) -> None:
        cdir = os.path.join(_KIT_CANDS, "candidate_01")
        if not os.path.isdir(cdir):
            self.skipTest("starter-kit/candidates/candidate_01 not found")
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(cdir, td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            alt_q = next(q for q in bot.pool if q.family == "altered_code" and q.answer_key.mutation_info)
            orig = alt_q.answer_key.mutation_info["original_token"]

            # Generic operator guess with bare "breaks it" -> partial (not strong)
            t_bare, _ = judge_answer(
                1, alt_q, "suggested",
                f"It should be {orig}; changing it breaks it.",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertEqual(t_bare.rating, "partial")

            # Specific runtime outcome ("breaks lookup / mismatch") -> strong
            t_spec, _ = judge_answer(
                1, alt_q, "suggested",
                f"It should be {orig}; flipping it causes a lookup mismatch and breaks boundary tests.",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertEqual(t_spec.rating, "strong")

    def test_repo_prefixed_and_suffix_paths_never_false_contradict(self) -> None:
        cdir = os.path.join(_KIT_CANDS, "candidate_06")
        if not os.path.isdir(cdir):
            self.skipTest("starter-kit/candidates/candidate_06 not found")
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(cdir, td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            fp_q = next(q for q in bot.pool if q.family == "false_premise" and q.repo == "emberkv")
            absent = fp_q.answer_key.mutation_info["absent_term"]
            t_ok, _ = judge_answer(
                1, fp_q, "suggested",
                f"In emberkv/src/table.hpp, the implementation does not rely on {absent} for state or queuing.",
                bot.clean, bot.matcher, [], bot.heuristics, bot.source_index,
            )
            self.assertNotEqual(t_ok.rating, "wrong")
        # Also verify suffix match (src/campuseats/menu/MenuRepository.java written without src/)
        cdir2 = os.path.join(_KIT_CANDS, "candidate_02")
        if os.path.isdir(cdir2):
            with tempfile.TemporaryDirectory() as td:
                inp2 = load_candidate_inputs(cdir2, td)
                bot2 = AIInterviewerCopilot()
                bot2.start(inp2["resume"], inp2["repos"], inp2["job_description"], inp2["build_results"], "copilot")
                fp_q2 = next(q for q in bot2.pool if q.family == "false_premise" and q.repo == "campus-eats")
                absent2 = fp_q2.answer_key.mutation_info["absent_term"]
                t_ok2, _ = judge_answer(
                    1, fp_q2, "suggested",
                    f"In campuseats/menu/MenuRepository.java, the method does not rely on {absent2} for state.",
                    bot2.clean, bot2.matcher, [], bot2.heuristics, bot2.source_index,
                )
                self.assertNotEqual(t_ok2.rating, "wrong")


if __name__ == "__main__":
    unittest.main()
