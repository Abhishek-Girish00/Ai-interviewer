"""One-command CI runner: unit tests, harness run/repro/check/rank, persona eval, attacks, redteam, profiler."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("INTERVIEWER_NO_LLM", "1")

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_KIT = os.path.join(os.path.dirname(_ROOT), "starter-kit")
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from eval.ablation import run_paraphrase_ablation  # noqa: E402
from eval.attacks import run_all_attacks  # noqa: E402
from eval.profile import run_profile  # noqa: E402
from eval.redteam import run_redteam  # noqa: E402
from eval.scorers import run_eval_suite  # noqa: E402
from interviewer.heuristics import export_heuristics_markdown  # noqa: E402


def _run_harness_checks() -> dict:
    """Run harness run, repro, check, and rank across all 6 candidates."""
    copilot_spec = os.path.join(_ROOT, "copilot.py") + ":AIInterviewerCopilot"
    copilot_cmd = f"{sys.executable} {os.path.join(_ROOT, 'copilot.py')}"
    demo_script = os.path.join(_KIT, "examples", "scripts", "demo_script.json")
    ranking_jd = os.path.join(_KIT, "ranking", "job_description.md")
    ai_only_script_data = {
        "notes_after_each_turn": True,
        "turns": [
            {"question": None, "answer": "Placeholder answer 1."},
            {"question": None, "answer": "Placeholder answer 2."},
            {"question": None, "answer": "Placeholder answer 3."},
            {"question": None, "answer": "Placeholder answer 4."},
        ],
    }

    with tempfile.TemporaryDirectory() as td:
        ai_script = os.path.join(td, "ai_only_script.json")
        with open(ai_script, "w", encoding="utf-8") as fh:
            json.dump(ai_only_script_data, fh)

        rank_dirs = []
        run_results = []
        for idx in range(1, 7):
            cname = f"candidate_0{idx}"
            cdir = os.path.join(_KIT, "candidates", cname)
            for mode in ("copilot", "ai_only"):
                out_dir = os.path.join(td, f"run_{cname}_{mode}")
                scr = demo_script if mode == "copilot" else ai_script
                cmd = [
                    sys.executable, "-m", "harness", "run",
                    "--cmd", copilot_cmd,
                    "--candidate", cdir,
                    "--job-description", ranking_jd,
                    "--script", scr,
                    "--mode", mode,
                    "--out", out_dir,
                ]
                proc = subprocess.run(cmd, cwd=_KIT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                if proc.returncode != 0:
                    raise AssertionError(f"Harness run failed for {cname} ({mode}): rc={proc.returncode}\n{proc.stdout}\n{proc.stderr}")
                chk = subprocess.run(
                    [sys.executable, "-m", "harness", "check", "--run", out_dir],
                    cwd=_KIT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                if chk.returncode != 0:
                    raise AssertionError(f"Harness check failed for {cname} ({mode}): rc={chk.returncode}\n{chk.stdout}")
                run_results.append(f"{cname}:{mode}:ok")
                if mode == "ai_only":
                    rank_dirs.append(out_dir)

        # Repro check on candidate_01 & candidate_04
        for cname in ("candidate_01", "candidate_04"):
            rep_dir = os.path.join(td, f"repro_{cname}")
            repro = subprocess.run(
                [
                    sys.executable, "-m", "harness", "repro",
                    "--class", copilot_spec,
                    "--candidate", os.path.join(_KIT, "candidates", cname),
                    "--script", demo_script,
                    "--out", rep_dir,
                ],
                cwd=_KIT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            if repro.returncode != 0:
                raise AssertionError(f"Harness repro failed for {cname}: {repro.stdout}\n{repro.stderr}")

        # Rank twice (forward and reversed candidate order) and verify identical ranking.json
        r1_dir = os.path.join(td, "rank1")
        r2_dir = os.path.join(td, "rank2")
        for rdir, dirs_arg in ((r1_dir, rank_dirs), (r2_dir, list(reversed(rank_dirs)))):
            rk = subprocess.run(
                [sys.executable, "-m", "harness", "rank", "--cmd", copilot_cmd, "--runs", *dirs_arg, "--out", rdir],
                cwd=_KIT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            if rk.returncode != 0:
                raise AssertionError(f"Harness rank failed: {rk.stdout}\n{rk.stderr}")
        rk1 = json.load(open(os.path.join(r1_dir, "ranking.json"), encoding="utf-8"))
        rk2 = json.load(open(os.path.join(r2_dir, "ranking.json"), encoding="utf-8"))
        if rk1 != rk2:
            raise AssertionError("Harness rank was non-deterministic between two runs")

    return {"harness_runs": len(run_results), "repro_passed": True, "ranking_reproducible": True, "ranking": rk1}


def main() -> int:
    # 1. Export heuristics doc
    with open(os.path.join(_ROOT, "docs", "heuristics.md"), "w", encoding="utf-8") as fh:
        fh.write(export_heuristics_markdown())

    # 2. Unit + trust tests
    print("=== [1/6] Running unit & trust tests ===", flush=True)
    ut = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=_ROOT)
    if ut.returncode != 0:
        return ut.returncode

    # 3. Harness end-to-end run, check, repro, rank
    print("=== [2/6] Running harness run/check/repro/rank ===", flush=True)
    harness_summary = _run_harness_checks()
    print(json.dumps(harness_summary, indent=2), flush=True)

    # 4. Persona evaluation suite
    print("=== [3/6] Running 108-interview persona eval ===", flush=True)
    eval_metrics = run_eval_suite(os.path.join(_KIT, "candidates"))
    print(json.dumps(eval_metrics, indent=2), flush=True)
    assert eval_metrics["false_accusation_rate"] == 0.0
    assert eval_metrics["report_validity_pct"] == 100.0
    assert eval_metrics["determinism_three_run_identical"] is True

    # 5. Adversarial attacks
    print("=== [4/6] Running adversarial attacks ===", flush=True)
    attack_metrics = run_all_attacks()
    print(json.dumps(attack_metrics, indent=2), flush=True)
    assert attack_metrics["fairness_counterfactual"]["passed"] is True
    assert attack_metrics["style_and_injection"]["style_match"] is True
    assert attack_metrics["style_and_injection"]["injection_zero_effect"] is True

    # 6. Red-team simulation (offline deterministic/saved-fixture replay in CI)
    print("=== [5/6] Running AI-assisted red team ===", flush=True)
    redteam_metrics = run_redteam(os.path.join(_KIT, "candidates"), no_llm=True)
    print(json.dumps(redteam_metrics, indent=2), flush=True)

    # 7. Paraphrase ablation (rule-only vs ONNX BGE-small)
    print("=== [6/7] Running rule-only vs ONNX embedding ablation ===", flush=True)
    ablation_metrics = run_paraphrase_ablation()
    print(json.dumps(ablation_metrics, indent=2), flush=True)

    # 8. Latency & memory profiling
    print("=== [7/7] Running latency & memory profiler -> LATENCY.md ===", flush=True)
    prof_metrics = run_profile(
        os.path.join(_KIT, "candidates"),
        os.path.join(_KIT, "ranking", "job_description.md"),
        os.path.join(_ROOT, "LATENCY.md"),
    )
    print(json.dumps(prof_metrics, indent=2), flush=True)

    # Save raw metrics snapshot for user's hand-written RESEARCH.md / SOLUTION.md
    with open(os.path.join(_ROOT, "docs", "eval_results.json"), "w", encoding="utf-8") as fh:
        json.dump(
            {
                "eval_metrics": eval_metrics,
                "attack_metrics": attack_metrics,
                "redteam_metrics": redteam_metrics,
                "ablation_metrics": ablation_metrics,
                "profile_metrics": prof_metrics,
                "harness_summary": harness_summary,
            },
            fh,
            indent=2,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
