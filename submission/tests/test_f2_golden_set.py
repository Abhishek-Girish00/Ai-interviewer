"""F2 non-circular golden evaluation test & 5x5 confusion matrix."""

import glob
import json
import os
import sys
import tempfile
import unittest
from collections import Counter
from typing import Any, Dict, List

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from copilot import AIInterviewerCopilot  # noqa: E402
from eval.sim import load_candidate_inputs  # noqa: E402
from interviewer.judge import judge_answer  # noqa: E402

_KIT_CANDS = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates")
_GOLDEN_DIR = os.path.join(_ROOT, "eval", "golden")
_RATINGS = ("strong", "partial", "vague", "wrong", "no_content")


def evaluate_golden_set() -> Dict[str, Any]:
    """Evaluate all hand-authored golden answers against fresh single-turn question prompts."""
    files = sorted(glob.glob(os.path.join(_GOLDEN_DIR, "*.json")))
    matrix: Dict[str, Dict[str, int]] = {r: {c: 0 for c in _RATINGS} for r in _RATINGS}
    mismatches: List[Dict[str, str]] = []
    total = 0
    exact = 0

    with tempfile.TemporaryDirectory() as td:
        for fpath in files:
            with open(fpath, encoding="utf-8") as fh:
                payload = json.load(fh)
            cname = payload["candidate"]
            cdir = os.path.join(_KIT_CANDS, cname)
            inp = load_candidate_inputs(cdir, os.path.join(td, cname))

            # Build session once to get prepared question pool (matching actual suggestions)
            base_bot = AIInterviewerCopilot()
            base_bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            sess = base_bot
            assert sess.clean is not None and sess.matcher is not None

            # Map exact question text -> Question object by stepping through suggestions
            q_by_text: Dict[str, Any] = {}
            for _ in range(12):
                s = base_bot.suggest()
                if not s.get("question"):
                    break
                q_obj = sess.last_suggestion
                if q_obj is not None:
                    q_by_text[s["question"]] = q_obj
                base_bot.asked(s["question"])
                base_bot.record("stepping probe")

            for item in payload["items"]:
                total += 1
                q_obj = q_by_text[item["question"]]
                turn, _ = judge_answer(
                    1,
                    q_obj,
                    "suggested",
                    item["answer_text"],
                    sess.clean,
                    sess.matcher,
                    [],
                    sess.heuristics,
                    sess.source_index,
                )
                pred = turn.rating
                exp = item["expected_rating"]
                matrix[exp][pred] += 1
                if pred == exp:
                    exact += 1
                else:
                    mismatches.append(
                        {
                            "id": item["id"],
                            "expected": exp,
                            "predicted": pred,
                            "answer": item["answer_text"][:90],
                        }
                    )

    per_class: Dict[str, Dict[str, float]] = {}
    f1s: List[float] = []
    for cls in _RATINGS:
        tp = matrix[cls][cls]
        fp = sum(matrix[r][cls] for r in _RATINGS if r != cls)
        fn = sum(matrix[cls][c] for c in _RATINGS if c != cls)
        prec = tp / max(1, tp + fp)
        rec = tp / max(1, tp + fn)
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        per_class[cls] = {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4)}
        f1s.append(f1)

    return {
        "total_items": total,
        "exact_accuracy": round(exact / max(1, total), 4),
        "macro_f1": round(sum(f1s) / len(f1s), 4),
        "confusion_matrix": matrix,
        "per_class": per_class,
        "vague_promoted_to_pos": matrix["vague"]["strong"] + matrix["vague"]["partial"],
        "wrong_promoted_to_pos": matrix["wrong"]["strong"] + matrix["wrong"]["partial"],
        "mismatches": mismatches,
    }


class TestF2GoldenEvaluation(unittest.TestCase):
    def test_golden_set_size_and_confusion_matrix(self):
        res = evaluate_golden_set()
        self.assertGreaterEqual(res["total_items"], 80)
        # Never promote any vague or wrong golden answer to strong or partial
        self.assertEqual(res["vague_promoted_to_pos"], 0, f"Vague promoted: {res['mismatches']}")
        self.assertEqual(res["wrong_promoted_to_pos"], 0, f"Wrong promoted: {res['mismatches']}")
        # Require high accuracy and macro-F1 across all 5 rating classes
        self.assertGreaterEqual(res["macro_f1"], 0.85, f"Golden eval: {res}")
        self.assertGreaterEqual(res["exact_accuracy"], 0.85, f"Golden eval: {res}")


if __name__ == "__main__":
    unittest.main()
