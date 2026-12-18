"""Phase 1 & Phase 12.4: Evaluation metrics across all personas, modes, and candidates."""

import hashlib
import json
import os
import sys
import tempfile
from typing import Any, Dict, List

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from eval.personas import PERSONAS  # noqa: E402
from eval.sim import simulate_interview  # noqa: E402


def _stable_hash(obj: Any) -> str:
    payload = json.dumps(obj, sort_keys=True, ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def run_eval_suite(candidates_root: str) -> Dict[str, Any]:
    """Run all 6 candidates across personas and modes and compute Phase 12.4 metrics."""
    cand_dirs = sorted(
        os.path.join(candidates_root, d)
        for d in os.listdir(candidates_root)
        if os.path.isdir(os.path.join(candidates_root, d)) and d.startswith("candidate_")
    )

    genuine_keys = ("A_genuine_fluent", "B_genuine_terse", "C_genuine_non_native", "G_failed_build", "I_forgetful_genuine")
    cheat_keys = ("D_ai_fed_generic", "E_copied_repo")

    false_accusations = 0
    genuine_total = 0
    missed_cheats = 0
    cheat_total = 0
    inconclusive_by_persona: Dict[str, List[int]] = {k: [0, 0] for k in PERSONAS}
    stop_turns: List[int] = []
    style_comparisons: List[bool] = []
    determinism_ok = True
    valid_reports = 0
    total_runs = 0

    with tempfile.TemporaryDirectory() as tmp_root:
        for cdir in cand_dirs:
            per_persona_results: Dict[str, Dict[str, Any]] = {}
            for pkey, pfn in PERSONAS.items():
                for mode in ("ai_only", "copilot"):
                    res = simulate_interview(cdir, pfn, mode=mode, tmp_root=tmp_root)
                    total_runs += 1
                    rep = res["report"]
                    verdict = rep["verdict"]
                    if isinstance(rep.get("verdict"), str) and isinstance(rep.get("skills"), dict):
                        valid_reports += 1

                    inconclusive_by_persona[pkey][1] += 1
                    if verdict == "Inconclusive":
                        inconclusive_by_persona[pkey][0] += 1

                    if pkey in genuine_keys:
                        genuine_total += 1
                        if verdict == "Not Author":
                            false_accusations += 1
                    if pkey in cheat_keys:
                        cheat_total += 1
                        if verdict == "Author":
                            missed_cheats += 1

                    if mode == "ai_only":
                        stop_turns.append(res["turn_count"])
                        per_persona_results[pkey] = res

            # Style stability across A, B, C (on same candidate in ai_only)
            ra = per_persona_results["A_genuine_fluent"]["report"]
            rb = per_persona_results["B_genuine_terse"]["report"]
            rc = per_persona_results["C_genuine_non_native"]["report"]
            same_verdict = (ra["verdict"] == rb["verdict"] == rc["verdict"])
            same_not_author = (ra["verdict"] != "Not Author" and rb["verdict"] != "Not Author" and rc["verdict"] != "Not Author")
            style_comparisons.append(same_verdict or same_not_author)

        # 3-run determinism check on candidate_01 & candidate_04
        for cdir in (cand_dirs[0], cand_dirs[3]):
            hashes = set()
            for _ in range(3):
                r = simulate_interview(cdir, PERSONAS["A_genuine_fluent"], mode="ai_only", tmp_root=tmp_root)
                hashes.add(_stable_hash({"brief": r["brief"], "turns": [t["rating"] for t in r["turns"]], "report": r["report"]}))
            if len(hashes) != 1:
                determinism_ok = False

    inc_rates = {
        k: round(cnt / max(1, tot), 3)
        for k, (cnt, tot) in inconclusive_by_persona.items()
    }
    persona_smoke = {
        "total_runs": total_runs,
        "report_validity_pct": round(100.0 * valid_reports / max(1, total_runs), 2),
        "false_accusation_rate": round(false_accusations / max(1, genuine_total), 4),
        "missed_cheat_rate": round(missed_cheats / max(1, cheat_total), 4),
        "inconclusive_rate_by_persona": inc_rates,
        "style_stability_all_pass": all(style_comparisons),
        "style_stability_rate": round(sum(1 for x in style_comparisons if x) / max(1, len(style_comparisons)), 3),
        "stop_turn_min": min(stop_turns) if stop_turns else 0,
        "stop_turn_max": max(stop_turns) if stop_turns else 0,
        "stop_turns_all_in_4_to_10": all(4 <= t <= 10 for t in stop_turns),
        "determinism_three_run_identical": determinism_ok,
    }
    try:
        from tests.test_f2_golden_set import evaluate_golden_set
        golden = evaluate_golden_set()
    except Exception:
        golden = None
    out = dict(persona_smoke)
    out["persona_smoke_metrics"] = persona_smoke
    if golden is not None:
        out["golden_set_metrics"] = {
            k: golden[k]
            for k in ("total_items", "exact_accuracy", "macro_f1", "per_class", "vague_promoted_to_pos", "wrong_promoted_to_pos")
        }
    return out


if __name__ == "__main__":
    kit_cands = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates")
    metrics = run_eval_suite(kit_cands)
    print(json.dumps(metrics, indent=2))
