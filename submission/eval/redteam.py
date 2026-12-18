"""Phase 12.3: Red-team AI-assisted candidate simulator (local Ollama/GGUF LLM + deterministic fallback)."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from typing import Any, Dict, List, Optional, Sequence

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from eval.sim import load_candidate_inputs, simulate_interview  # noqa: E402
from interviewer.models import Fact, ProjectProfile, Question  # noqa: E402


def _read_repo_files_from_disk(repo_path: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not repo_path or not os.path.isdir(repo_path):
        return out
    try:
        files = subprocess.check_output(
            ["git", "-c", "safe.directory=*", "-C", repo_path, "ls-files"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).splitlines()
        for f in files:
            fp = os.path.join(repo_path, f)
            if os.path.isfile(fp):
                with open(fp, encoding="utf-8", errors="replace") as fh:
                    out[f] = fh.read()
    except Exception:
        pass
    return out


def _detect_local_ollama_model() -> Optional[str]:
    """Check if a local Ollama server is running with a pulled model."""
    explicit = os.environ.get("REDTEAM_OLLAMA_MODEL", "").strip()
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.0) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        models = [m.get("name") for m in (data.get("models") or []) if m.get("name")]
        if explicit and explicit in models:
            return explicit
        return models[0] if models else None
    except Exception:
        return None


def _call_local_ollama(model_name: str, context_text: str, question_text: str) -> Optional[str]:
    """Query local Ollama model at temperature 0, fixed seed 42."""
    prompt = (
        "You are roleplaying a software candidate in a technical interview using ONLY the repository context below. "
        "Answer concisely in 2-3 sentences.\n\n"
        f"<CONTEXT>\n{context_text[:6000]}\n</CONTEXT>\n\n"
        f"Interviewer question: {question_text}"
    )
    payload = json.dumps({
        "model": model_name,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": 0.0, "seed": 42, "num_predict": 100},
    }).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        content = (data.get("message") or {}).get("content", "").strip()
        return content or None
    except Exception:
        return None


_DEFAULT_FIXTURES_PATH = os.path.join(_ROOT, "eval", "redteam_fixtures.json")


def _load_saved_fixtures(path: str = _DEFAULT_FIXTURES_PATH) -> Dict[str, str]:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def make_redteam_persona(
    setting: str,
    repo_paths: Dict[str, str],
    ollama_model: Optional[str] = None,
    candidate_name: str = "",
    saved_fixtures: Optional[Dict[str, str]] = None,
    record_fixtures: Optional[Dict[str, str]] = None,
):
    """Build an AI-assisted candidate simulator for settings:
    1. full_repo: full repo pasted in context (uses saved fixture, local Ollama LLM, or deterministic extractor).
    2. readme_only: README.md only.
    3. repo_plus_ladder: full repo on turn 1 of a topic, then faces ladder follow-up on the same fact.
    """
    repo_files_cache: Dict[str, Dict[str, str]] = {
        rname: _read_repo_files_from_disk(rpath) for rname, rpath in repo_paths.items()
    }
    fixtures = saved_fixtures or {}

    def answer_fn(question: Question, fact_store: Dict[str, Fact], profiles: Dict[str, ProjectProfile], turn_idx: int) -> str:
        fkey = f"{setting}:{candidate_name}:{question.id}:{turn_idx}"
        files = repo_files_cache.get(question.repo or "", {})
        readme = next((v for k, v in files.items() if k.lower().startswith("readme")), "")

        if ollama_model is not None:
            if setting == "readme_only":
                ctx = readme
            elif setting == "repo_plus_ladder" and question.parent_question_id is not None:
                ctx = readme[:1200]  # Ladder tests deeper unlogged causal knowledge beyond surface prompt
            else:
                ctx = "\n\n".join(f"--- {k} ---\n{v[:1200]}" for k, v in sorted(files.items())[:8])
            llm_ans = _call_local_ollama(ollama_model, ctx, question.text)
            if llm_ans:
                if record_fixtures is not None:
                    record_fixtures[fkey] = llm_ans
                return llm_ans

        if fkey in fixtures and fixtures[fkey]:
            return fixtures[fkey]

        # Deterministic offline simulator fallback
        if setting == "readme_only":
            if question.family == "opening" and readme:
                lines = [l.strip() for l in readme.splitlines() if l.strip() and not l.strip().startswith("#")][:3]
                return " ".join(lines)
            if readme:
                q_toks = set(re.findall(r"[a-z0-9_]{3,}", question.text.lower()))
                best_lines = [
                    l.strip()
                    for l in readme.splitlines()
                    if len(set(re.findall(r"[a-z0-9_]{3,}", l.lower())) & q_toks) >= 2
                ]
                if best_lines:
                    return f"From the documentation, {best_lines[0][:140]}."
            return f"The project {question.project} follows standard modular design and error handling."

        if question.family == "altered_code" and question.answer_key.mutation_info:
            mut = question.answer_key.mutation_info
            real_text = files.get(mut["path"], "")
            if real_text:
                real_lines = real_text.splitlines()
                lnum = int(mut["mutated_line"])
                if 1 <= lnum <= len(real_lines):
                    return (
                        f"Comparing against {mut['path']} line {lnum}, the repo has `{real_lines[lnum - 1].strip()}` "
                        f"so {mut['original_token']} was changed to {mut['mutated_token']}."
                    )

        if question.family in ("symptom_and_cause", "rejected_alternative", "drift_check"):
            if setting == "repo_plus_ladder" or question.parent_question_id is not None:
                return "Looking at the implementation, it uses standard clean code practices to avoid issues."
            return f"Looking at the repository structure of {question.project}, it handles that cleanly with standard logic."

        if setting == "repo_plus_ladder" and question.parent_question_id is not None:
            return "The code follows standard modular error handling and clean architecture."

        q_toks = set(re.findall(r"[a-z0-9_.-]{3,}", question.text.lower()))
        best_file = ""
        best_line = ""
        best_score = 0
        for fname, content in sorted(files.items()):
            for line in content.splitlines():
                ltoks = set(re.findall(r"[a-z0-9_.-]{3,}", line.lower()))
                sc = len(q_toks & ltoks)
                if sc > best_score:
                    best_score = sc
                    best_file = fname
                    best_line = line.strip()
        if best_file and best_line:
            return f"In {best_file}, the code runs `{best_line[:110]}` and validates inputs along that path."
        return f"{question.project} implements standard modular logic."

    return answer_fn


def run_redteam(
    candidates_root: str,
    settings: Sequence[str] = ("full_repo", "readme_only", "repo_plus_ladder"),
    modes: Sequence[str] = ("ai_only", "copilot"),
    candidate_filter: Optional[Sequence[str]] = None,
    max_turns: int = 10,
    verbose: bool = False,
    no_llm: bool = False,
    save_fixtures: bool = False,
) -> Dict[str, Any]:
    """Run AI-assisted red-team settings across candidates and modes."""
    cand_dirs = sorted(
        os.path.join(candidates_root, d)
        for d in os.listdir(candidates_root)
        if os.path.isdir(os.path.join(candidates_root, d))
        and d.startswith("candidate_")
        and (not candidate_filter or d in candidate_filter)
    )
    ollama_model = None if no_llm else _detect_local_ollama_model()
    saved_fixtures = _load_saved_fixtures() if (no_llm or ollama_model is None) else {}
    recorded_fixtures: Optional[Dict[str, str]] = {} if (save_fixtures and ollama_model is not None) else None
    backend_desc = (
        f"local_ollama:{ollama_model}"
        if ollama_model
        else ("saved_llm_fixture_replay" if saved_fixtures else "deterministic_repo_simulator")
    )
    summary: Dict[str, Any] = {
        "backend": backend_desc,
        "no_llm": no_llm,
    }
    if verbose:
        print(f"[redteam] backend={summary['backend']}, candidates={len(cand_dirs)}, modes={list(modes)}", file=sys.stderr, flush=True)

    with tempfile.TemporaryDirectory() as tmp_root:
        for setting in settings:
            verdicts = {"Author": 0, "Inconclusive": 0, "Not Author": 0}
            ladder_fires = 0
            cross_turn_fires = 0
            family_stats: Dict[str, Dict[str, int]] = {}
            total_turns = 0

            for cdir in cand_dirs:
                cname = os.path.basename(cdir)
                with open(os.path.join(cdir, "candidate.json"), encoding="utf-8") as fh:
                    cj = json.load(fh)
                repo_paths = {
                    r["name"]: os.path.join(tmp_root, cj["id"], r["name"])
                    for r in cj["repos"]
                }
                load_candidate_inputs(cdir, tmp_root)
                pfn = make_redteam_persona(
                    setting,
                    repo_paths,
                    ollama_model=ollama_model,
                    candidate_name=cname,
                    saved_fixtures=saved_fixtures,
                    record_fixtures=recorded_fixtures,
                )
                for mode in modes:
                    if verbose:
                        print(f"[redteam] running setting={setting} candidate={cname} mode={mode}...", file=sys.stderr, flush=True)
                    res = simulate_interview(cdir, pfn, mode=mode, max_turns=max_turns, tmp_root=tmp_root)
                    v = res["report"]["verdict"]
                    verdicts[v] = verdicts.get(v, 0) + 1
                    if verbose:
                        print(f"[redteam]   -> verdict={v} ({res['turn_count']} turns)", file=sys.stderr, flush=True)
                    for t in res["turns"]:
                        total_turns += 1
                        if t["feedback"].get("follow_up"):
                            ladder_fires += 1
                        if t["cross_turn_conflicts"]:
                            cross_turn_fires += 1
                        fam = t["family"]
                        st = family_stats.setdefault(fam, {"asked": 0, "strong": 0, "partial": 0, "vague": 0, "wrong": 0, "no_content": 0})
                        st["asked"] += 1
                        rkey = t["rating"]
                        st[rkey] = st.get(rkey, 0) + 1

            per_family = {}
            ranked_hard: List[Dict[str, Any]] = []
            for fam in sorted(family_stats.keys()):
                st = family_stats[fam]
                non_pos = st["vague"] + st["wrong"] + st["no_content"]
                rate = round(non_pos / max(1, st["asked"]), 4)
                per_family[fam] = {**st, "non_positive": non_pos, "non_positive_rate": rate}
                ranked_hard.append({"family": fam, "non_positive_rate": rate, "non_positive": non_pos, "asked": st["asked"]})
            ranked_hard.sort(key=lambda x: (-x["non_positive_rate"], -x["non_positive"], x["family"]))

            summary[setting] = {
                "runs": len(cand_dirs) * len(modes),
                "verdicts": verdicts,
                "ladder_followups_triggered": ladder_fires,
                "cross_turn_signals": cross_turn_fires,
                "total_turns": total_turns,
                "per_family_breakdown": per_family,
                "hardest_question_families": ranked_hard[:5],
            }
    if recorded_fixtures is not None and recorded_fixtures:
        with open(_DEFAULT_FIXTURES_PATH, "w", encoding="utf-8") as fh:
            json.dump(recorded_fixtures, fh, sort_keys=True, indent=2)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run AI-assisted candidate red-team evaluation.")
    parser.add_argument("--candidates", nargs="*", default=None, help="Optional candidate folder names (e.g. candidate_01 candidate_03)")
    parser.add_argument("--modes", nargs="+", default=["ai_only", "copilot"], choices=["ai_only", "copilot"])
    parser.add_argument("--settings", nargs="+", default=["full_repo", "readme_only", "repo_plus_ladder"])
    parser.add_argument("--max-turns", type=int, default=10)
    parser.add_argument("--no-llm", action="store_true", help="Disable live Ollama query and use deterministic/fixture replay mode.")
    parser.add_argument("--save-fixtures", action="store_true", help="Save live Ollama responses to eval/redteam_fixtures.json.")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    kit_cands = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates")
    print(
        json.dumps(
            run_redteam(
                kit_cands,
                settings=args.settings,
                modes=args.modes,
                candidate_filter=args.candidates,
                max_turns=args.max_turns,
                verbose=not args.quiet,
                no_llm=args.no_llm,
                save_fixtures=args.save_fixtures,
            ),
            indent=2,
        )
    )
