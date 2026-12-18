"""F1 reproduction and acceptance tests: generic, repeated, buzzword, off-topic, README, and question-copy answers."""

import os
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from eval.personas import PERSONAS  # noqa: E402
from eval.sim import simulate_interview  # noqa: E402

_KIT_CANDS = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates")


class TestF1GenericAuthor(unittest.TestCase):
    def test_repro_generic_sentence_never_author_or_levels(self):
        answer = "I think it checks the input and then saves it, and there are some tests for it."
        with tempfile.TemporaryDirectory() as td:
            for cname in sorted(d for d in os.listdir(_KIT_CANDS) if d.startswith("candidate_")):
                for mode in ("ai_only", "copilot"):
                    res = simulate_interview(
                        os.path.join(_KIT_CANDS, cname),
                        lambda q, fs, pr, i: answer,
                        mode=mode,
                        tmp_root=td,
                    )
                    rep = res["report"]
                    self.assertEqual(rep["verdict"], "Inconclusive", f"{cname} ({mode}) got {rep['verdict']}")
                    for area, skill in rep["skills"].items():
                        self.assertIsNone(skill["level"], f"{cname} ({mode}) {area} got level {skill['level']}")

    def test_buzzword_and_offtopic_and_question_copy_never_author(self):
        cases = {
            "buzzword": lambda q, fs, pr, i: "clean modular design with good error handling and tests, validates input and stores the data",
            "offtopic": lambda q, fs, pr, i: "I enjoy cooking pasta with garlic and olive oil on Sunday evenings while listening to music.",
            "copy_q": lambda q, fs, pr, i: q.text,
            "readme_generic": lambda q, fs, pr, i: "This project is easy to install and run from the command line. Needs Python or Node to run tests.",
            "ten_distinct_generic": lambda q, fs, pr, i: [
                "It checks the inputs first and returns an error if invalid.",
                "The main function reads the configuration and starts the service.",
                "Data is saved reliably using standard libraries and clean modules.",
                "We wrote automated unit tests to verify the core behaviour.",
                "Edge cases are handled with clear error messages and status codes.",
                "The design keeps concerns separated between storage and handlers.",
                "Performance is good for typical workloads and can scale up.",
                "Refactoring kept the code readable and easier to maintain.",
                "We chose simple data structures to avoid unnecessary complexity.",
                "Additional integration checks would improve coverage further.",
            ][(i - 1) % 10],
        }
        with tempfile.TemporaryDirectory() as td:
            for label, fn in cases.items():
                for cname in ("candidate_01", "candidate_03", "candidate_04"):
                    res = simulate_interview(os.path.join(_KIT_CANDS, cname), fn, mode="ai_only", tmp_root=td)
                    rep = res["report"]
                    self.assertEqual(rep["verdict"], "Inconclusive", f"{label} on {cname} got {rep['verdict']}")
                    for area, skill in rep["skills"].items():
                        self.assertIsNone(skill["level"], f"{label} on {cname} {area} got {skill['level']}")

    def test_repeated_identical_technical_sentence_cannot_accumulate_author(self):
        repeated = "In selfchat/store.py, Store.add appends one JSON line with jsonl formatting so crashes stay isolated."
        with tempfile.TemporaryDirectory() as td:
            res = simulate_interview(
                os.path.join(_KIT_CANDS, "candidate_01"),
                lambda q, fs, pr, i: repeated,
                mode="ai_only",
                tmp_root=td,
            )
            rep = res["report"]
            non_dup_pos_turns = [t for t in res["turns"] if t["rating"] in ("strong", "partial")]
            self.assertLessEqual(len(non_dup_pos_turns), 1, f"Repeated identical sentence credited {len(non_dup_pos_turns)} turns")
            self.assertEqual(rep["verdict"], "Inconclusive")

    def test_property_zero_unique_token_answers_zero_strong_or_partial(self):
        vocab = [
            "checks", "input", "saves", "data", "validates", "stores", "tests",
            "clean", "modular", "design", "handles", "errors", "standard", "returns",
            "updates", "creates", "reads", "writes", "helper", "module", "process",
        ]
        # Deterministically sample 10 varied-length combinations using only generic vocab
        def gen_ans(i: int) -> str:
            words = [vocab[(i * 7 + k * 3) % len(vocab)] for k in range(5 + (i % 8))]
            return "The code " + " and ".join(words) + " cleanly."

        with tempfile.TemporaryDirectory() as td:
            res = simulate_interview(
                os.path.join(_KIT_CANDS, "candidate_01"),
                lambda q, fs, pr, i: gen_ans(i),
                mode="ai_only",
                tmp_root=td,
            )
            for t in res["turns"]:
                self.assertNotIn(t["rating"], ("strong", "partial"), f"Turn {t['turn']} got {t['rating']}")
            self.assertEqual(res["report"]["verdict"], "Inconclusive")


if __name__ == "__main__":
    unittest.main()
