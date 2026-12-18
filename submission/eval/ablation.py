"""Ablation comparing rule-only fast path vs pinned ONNX embedding model on paraphrased answers."""

import json
import os
import sys
import tempfile
import time
from typing import Any, Dict

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from copilot import AIInterviewerCopilot  # noqa: E402
from eval.sim import load_candidate_inputs  # noqa: E402


def run_paraphrase_ablation() -> Dict[str, Any]:
    """Compare rule-only vs ONNX BGE-small on heavy paraphrases using zero exact code identifiers."""
    kit_cands = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates")
    c03 = os.path.join(kit_cands, "candidate_03")

    results: Dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as td:
        inp = load_candidate_inputs(c03, td)
        for label, flag in (("rule_only", "1"), ("onnx_bge_small", "0")):
            os.environ["INTERVIEWER_NO_MODEL"] = flag
            bot = AIInterviewerCopilot()
            t0 = time.monotonic()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            start_ms = round((time.monotonic() - t0) * 1000.0, 2)

            # Test direct paraphrase against the reverted-cache design question
            q = next(x for x in bot.pool if x.family == "rejected_alternative")
            bot.last_suggestion = q
            bot.asked(q.text)
            ans = (
                "Keeping recent lookups buffered in RAM returned stale values after writes, "
                "so we backed out that optimization and kept database reads authoritative."
            )
            bot.record(ans)
            t = bot.turns[-1]
            results[label] = {
                "backend": bot.model.status()["backend"],
                "start_ms": start_ms,
                "question_family": q.family,
                "rating": t.rating,
                "match_stages": [c.match_stage for c in t.claims],
                "match_scores": [c.match_score for c in t.claims],
            }
    os.environ["INTERVIEWER_NO_MODEL"] = "0"
    return results


if __name__ == "__main__":
    print(json.dumps(run_paraphrase_ablation(), indent=2))
