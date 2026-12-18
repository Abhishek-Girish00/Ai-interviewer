"""Phase 1: Direct interview simulator (adapts to the actual suggested question)."""

import json
import os
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from copilot import AIInterviewerCopilot  # noqa: E402
from interviewer.models import Fact, ProjectProfile, Question  # noqa: E402


def load_candidate_inputs(candidate_dir: str, tmp_root: str) -> Dict[str, Any]:
    """Unpack candidate folder bundles into tmp_root like the harness."""
    with open(os.path.join(candidate_dir, "candidate.json"), encoding="utf-8") as fh:
        cj = json.load(fh)
    repos: List[Dict[str, str]] = []
    for r in cj["repos"]:
        rp = os.path.join(tmp_root, cj["id"], r["name"])
        if not os.path.exists(rp):
            os.makedirs(os.path.dirname(rp), exist_ok=True)
            subprocess.run(
                ["git", "clone", "-q", os.path.join(candidate_dir, r["bundle"]), rp],
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        repos.append({"name": r["name"], "url": r["url"], "path": rp})

    build_results: List[Dict[str, Any]] = []
    for b in cj["build_results"]:
        build_results.append({
            "repo": b["repo"],
            "status": b["status"],
            "environment": b["environment"],
            "build_command": b["build_command"],
            "build_exit_code": b["build_exit_code"],
            "build_log_path": os.path.join(candidate_dir, b["build_log"]),
            "run_command": b["run_command"],
            "run_exit_code": b["run_exit_code"],
            "run_output_path": os.path.join(candidate_dir, b["run_output"]) if b.get("run_output") else None,
        })

    return {
        "id": cj["id"],
        "resume": {
            "text_path": os.path.join(candidate_dir, cj["resume"]["text"]),
            "pdf_path": os.path.join(candidate_dir, cj["resume"]["pdf"]),
        },
        "repos": repos,
        "job_description": {"path": os.path.join(candidate_dir, cj["job_description"])},
        "build_results": build_results,
    }


def simulate_interview(
    candidate_dir: str,
    persona_fn: Callable[[Question, Dict[str, Fact], Dict[str, ProjectProfile], int], str],
    mode: str = "ai_only",
    max_turns: int = 10,
    tmp_root: Optional[str] = None,
) -> Dict[str, Any]:
    """Run one complete simulated interview directly against AIInterviewerCopilot."""
    own_tmp = tmp_root is None
    if own_tmp:
        tmp_obj = tempfile.TemporaryDirectory()
        tmp_root = tmp_obj.name
    else:
        tmp_obj = None

    try:
        inputs = load_candidate_inputs(candidate_dir, tmp_root)  # type: ignore[arg-type]
        bot = AIInterviewerCopilot()
        t0 = time.monotonic()
        brief = bot.start(
            inputs["resume"],
            inputs["repos"],
            inputs["job_description"],
            inputs["build_results"],
            mode,
        )
        start_secs = time.monotonic() - t0

        turns_log: List[Dict[str, Any]] = []
        method_latencies: Dict[str, List[float]] = {"suggest": [], "asked": [], "record": [], "notes": []}

        for turn_idx in range(1, max_turns + 1):
            ts = time.monotonic()
            sug = bot.suggest()
            method_latencies["suggest"].append(time.monotonic() - ts)
            q_text = sug.get("question")
            if q_text is None:
                break

            ta = time.monotonic()
            bot.asked(q_text)
            method_latencies["asked"].append(time.monotonic() - ta)

            assert bot.current_question is not None and bot.clean is not None
            ans = persona_fn(bot.current_question, bot.clean.fact_store, bot.profiles, turn_idx)

            tr = time.monotonic()
            fb = bot.record(ans)
            method_latencies["record"].append(time.monotonic() - tr)

            tn = time.monotonic()
            notes = bot.notes()
            method_latencies["notes"].append(time.monotonic() - tn)

            last_turn = bot.turns[-1]
            turns_log.append({
                "turn": turn_idx,
                "question": q_text,
                "family": last_turn.question.family,
                "area": last_turn.question.area,
                "level": last_turn.question.level,
                "project": last_turn.question.project,
                "answer": ans,
                "rating": last_turn.rating,
                "feedback": fb,
                "notes_counts": {k: len(v) for k, v in notes.items()},
                "ladder_collapsed": last_turn.ladder_collapsed,
                "cross_turn_conflicts": list(last_turn.contradictions_found),
            })

        trep = time.monotonic()
        report = bot.report()
        report_secs = time.monotonic() - trep

        return {
            "candidate": inputs["id"],
            "mode": mode,
            "start_seconds": round(start_secs, 4),
            "report_seconds": round(report_secs, 4),
            "method_latencies": method_latencies,
            "brief": brief,
            "turns": turns_log,
            "turn_count": len(turns_log),
            "report": report,
        }
    finally:
        if own_tmp and tmp_obj is not None:
            tmp_obj.cleanup()
