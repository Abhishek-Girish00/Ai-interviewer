"""Harness validation bridge, simulated candidate answer drivers, and JSON/MD/HTML exporters."""

import html
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import APP_VERSION, STARTER_KIT_ROOT
from .security import sanitize_engine_text

_HARNESS_PARENT = str(STARTER_KIT_ROOT)
if _HARNESS_PARENT not in sys.path:
    sys.path.insert(0, _HARNESS_PARENT)


class _UiReference:
    """Adapter implementing starter-kit/harness/reference.py Reference against staged workspace files."""

    def __init__(self, start_params: Dict[str, Any]) -> None:
        self._repos: Dict[str, Path] = {}
        for p in (start_params.get("repos") or []) + (start_params.get("projects") or []):
            name = str(p.get("name") or "")
            rp = Path(str(p.get("path") or p.get("repo") or ""))
            if name and rp.is_dir():
                self._repos[name] = rp
            if rp.is_dir():
                self._repos[rp.name] = rp
        self.repo_names = sorted(self._repos.keys())

        self._build_texts: Dict[str, List[str]] = {}
        for b in start_params.get("build_results") or []:
            rname = str(b.get("repo") or "")
            texts: List[str] = []
            for key in ("build_log_path", "build_log", "run_output_path", "run_output"):
                val = b.get(key)
                if val and Path(str(val)).is_file():
                    texts.append(Path(str(val)).read_text(encoding="utf-8", errors="replace"))
            if rname:
                self._build_texts.setdefault(rname, []).extend(texts)

        resume_spec = start_params.get("resume") or {}
        self._resume_text = ""
        if resume_spec.get("text_path") and Path(str(resume_spec["text_path"])).is_file():
            self._resume_text = Path(str(resume_spec["text_path"])).read_text(encoding="utf-8", errors="replace")

        jd_val = start_params.get("job_description")
        jd_path = str(jd_val.get("path") if isinstance(jd_val, dict) else (jd_val or ""))
        self._jd_text = Path(jd_path).read_text(encoding="utf-8", errors="replace") if jd_path and Path(jd_path).is_file() else ""

    def resume_text(self) -> str:
        return self._resume_text

    def job_description_text(self) -> str:
        return self._jd_text

    def build_texts(self, repo: str) -> List[str]:
        return list(self._build_texts.get(repo, []))

    def line_count(self, repo: str, path: str):
        from .security import run_hardened_git

        rp = self._repos.get(repo)
        if rp is None:
            return None, f"unknown repo '{repo}'"
        listed = run_hardened_git(rp, "ls-tree", "-z", "main", "--", path)
        entries = [e for e in listed.stdout.split(b"\0") if e]
        ep = path.encode("utf-8")
        match = None
        for entry in entries:
            meta, _tab, name = entry.partition(b"\t")
            if name == ep:
                match = meta.split(b" ")
        if listed.returncode != 0 or match is None:
            return None, "there is no such file on the branch main"
        mode = match[0].decode("ascii", "replace")
        if mode not in ("100644", "100755"):
            return None, "it is not a regular file"
        blob = run_hardened_git(rp, "cat-file", "blob", "main:" + path)
        if blob.returncode != 0:
            return None, "git could not read the file"
        lines = blob.stdout.split(b"\n")
        if lines and lines[-1] == b"":
            lines.pop()
        return len(lines), None

    def commit_problem(self, repo: str, commit: str) -> Optional[str]:
        from harness.reference import is_commit_id  # type: ignore
        from .security import run_hardened_git

        rp = self._repos.get(repo)
        if rp is None:
            return f"unknown repo '{repo}'"
        if not is_commit_id(commit):
            return "not a valid commit id"
        chk = run_hardened_git(rp, "cat-file", "-t", commit)
        if chk.returncode != 0 or chk.stdout.decode("ascii", "replace").strip() != "commit":
            return "commit not found in repository"
        anc = run_hardened_git(rp, "merge-base", "--is-ancestor", commit, "main")
        if anc.returncode != 0:
            return "commit is not reachable from main"
        return None


def validate_interview_transcript(
    *,
    start_params: Dict[str, Any],
    brief: Optional[Dict[str, Any]],
    turns: List[Dict[str, Any]],
    notes: Optional[Dict[str, Any]],
    report: Dict[str, Any],
    events: Optional[List[Dict[str, Any]]] = None,
) -> List[str]:
    """Validate protocol calls & report against the starter-kit Reference and validate_transcript."""
    try:
        from harness.validate import validate_transcript  # type: ignore
    except Exception as exc:
        return [f"Harness validator unavailable: {exc}"]

    calls: List[Dict[str, Any]] = []
    if events:
        for ev in events:
            calls.append({
                "method": ev["type"],
                "params": ev["request"],
                "result": ev["reply"],
            })
    else:
        calls.append({"method": "start", "params": start_params, "result": brief or {}})
        for t in turns:
            calls.append({"method": "asked", "params": {"question": t.get("question", "")}, "result": {}})
            calls.append({"method": "record", "params": {"candidate_answer": t.get("answer", "")}, "result": t.get("feedback") or {}})
        if notes is not None:
            calls.append({"method": "notes", "params": {}, "result": notes})
        calls.append({"method": "report", "params": {}, "result": report})

    try:
        ref = _UiReference(start_params)
        problems, _warnings = validate_transcript({"calls": calls}, ref)
        return [str(p) for p in problems]
    except Exception as exc:
        return [f"Validation check raised error: {exc}"]


def validate_ranking_output(ranking: Dict[str, Any], candidate_ids: List[str]) -> List[str]:
    """Validate rank output against starter-kit/harness/validate.py validate_ranking."""
    try:
        from harness.validate import validate_ranking  # type: ignore

        return list(validate_ranking(ranking, candidate_ids))
    except Exception as exc:
        return [f"Ranking validator error: {exc}"]


def build_turn_script_from_events(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Build ordered interview turns from recorded protocol events."""
    turns: List[Dict[str, Any]] = []
    pending_q: Optional[Dict[str, Any]] = None
    last_suggestion: Optional[Dict[str, Any]] = None
    last_notes: Optional[Dict[str, Any]] = None

    for ev in events:
        etype = ev["type"]
        if etype == "suggest":
            last_suggestion = ev["reply"]
        elif etype == "asked":
            req = ev["request"]
            pending_q = {
                "question_id": req.get("question_id"),
                "question": req.get("question") or req.get("question_text") or "",
                "origin": ev.get("origin") or "suggested",
                "suggested": last_suggestion,
            }
        elif etype == "record":
            req = ev["request"]
            turn_entry = {
                "turn": len(turns) + 1,
                "question_id": req.get("question_id") or (pending_q or {}).get("question_id"),
                "question": (pending_q or {}).get("question") or req.get("question") or req.get("question_text") or "",
                "origin": (pending_q or {}).get("origin") or ev.get("origin") or "suggested",
                "answer": req.get("candidate_answer") or req.get("raw_answer") or "",
                "feedback": ev["reply"],
                "notes": last_notes,
            }
            turns.append(turn_entry)
            pending_q = None
        elif etype == "notes":
            last_notes = ev["reply"]
            if turns and turns[-1]["notes"] is None:
                turns[-1]["notes"] = ev["reply"]
    return turns


def generate_simulated_answer(
    *,
    driver: str,
    question: str,
    turn_idx: int,
    answer_key_hint: Optional[str] = None,
    script_answers: Optional[List[str]] = None,
    persona: str = "fluent",
    ollama_enabled: bool = False,
    ollama_model: str = "qwen2.5:3b",
) -> str:
    """Generate a clearly labelled simulated candidate answer without modifying engine internals."""
    if driver == "script":
        if script_answers and turn_idx < len(script_answers):
            raw = str(script_answers[turn_idx])
        else:
            raw = f"Simulated script fallback answer for turn {turn_idx + 1}."
        clean, _, _ = sanitize_engine_text(raw)
        return clean

    if driver == "ollama":
        if not ollama_enabled:
            raise RuntimeError("Local Ollama simulator is disabled in Settings (off by default).")
        prompt = (
            "You are playing the role of a software engineering candidate in a technical interview. "
            "Answer the following question concisely in 3-4 sentences using concrete details.\n\n"
            f"Question: {question}"
        )
        body = json.dumps({"model": ollama_model, "prompt": prompt, "stream": False}).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        clean, _, _ = sanitize_engine_text(str(data.get("response") or ""))
        return clean or "I implemented this module directly and verified edge cases with unit tests."

    # Deterministic persona simulator using public suggestion output / hint
    hint = (answer_key_hint or "").strip()
    if persona == "copy_question":
        return question
    if persona == "empty":
        return ""
    if persona == "bluffer":
        return (
            "Yes, I designed the complete architecture from scratch using distributed Redis clusters, "
            "JWT microservices, and Kubernetes orchestration achieving 99.9% throughput improvement."
        )
    if persona == "terse":
        return hint[:140] if hint else "Implemented core logic in main module; unit tests check edge cases."
    if persona == "non_native":
        base = hint[:180] if hint else "Main module handle request, parse data and validate before save."
        return f"Actually I write this part myself: {base}. Error is handled and test case check boundary."
    # Default: fluent grounded simulated candidate using hint if exposed
    if hint:
        return (
            f"In that implementation, {hint}. Specifically, I structured input parsing, invariant validation, "
            "and error paths separately so failures stay predictable and covered by tests."
        )
    return (
        f"In this module (turn {turn_idx + 1}), input is validated at the boundary, transformed deterministically, "
        "and covered by automated unit tests."
    )


def export_report_markdown(
    *,
    interview: Dict[str, Any],
    candidate_label: str,
    report: Dict[str, Any],
    replay_checksum: str,
    turns: List[Dict[str, Any]],
) -> str:
    """Export complete interview report as structured Markdown."""
    lines: List[str] = [
        f"# Interview Report — {candidate_label}",
        "",
        f"- **Interview ID:** `{interview['id']}`",
        f"- **Mode:** `{interview['mode']}`",
        f"- **Verdict:** **{report.get('verdict', 'Unknown')}**",
        f"- **Engine Version:** `{interview.get('engine_version') or 'unknown'}`",
        f"- **Model Hash:** `{interview.get('model_hash') or 'none'}`",
        f"- **Replay Checksum:** `{replay_checksum}`",
        f"- **UI Version:** `{APP_VERSION}`",
        "",
        "## Summary",
        "",
        str(report.get("summary") or ""),
        "",
    ]

    trust_findings = report.get("trust_findings") or []
    if trust_findings:
        lines.extend(["## Trust Findings (Isolated from Scoring)", ""])
        for tf in trust_findings:
            lines.append(f"- {tf}")
        lines.append("")

    skills_raw = report.get("skills")
    if isinstance(skills_raw, dict):
        lines.extend(["## Skills", "", "| Skill | Level | Evidence Count |", "|---|---:|---:|"])
        for sname, sdata in skills_raw.items():
            lvl = (sdata or {}).get("level")
            lvl_txt = str(lvl) if lvl is not None else "Not established"
            lines.append(f"| {sname} | {lvl_txt} | {len((sdata or {}).get('evidence') or [])} |")
        lines.append("")
    elif isinstance(skills_raw, list) and skills_raw:
        lines.extend(["## Skills", "", "| Skill | Level | Evidence Count |", "|---|---:|---:|"])
        for sk in skills_raw:
            lvl = sk.get("level")
            lvl_txt = str(lvl) if lvl is not None else "Not established"
            lines.append(f"| {sk.get('name')} | {lvl_txt} | {len(sk.get('evidence') or [])} |")
        lines.append("")

    if report.get("job_fit"):
        lines.extend(["## Job Fit", "", "| Requirement | Level | Evidence Count |", "|---|---:|---:|"])
        for jf in report["job_fit"]:
            lvl = jf.get("level")
            lvl_txt = str(lvl) if lvl is not None else "Not established"
            lines.append(f"| {jf.get('requirement')} | {lvl_txt} | {len(jf.get('evidence') or [])} |")
        lines.append("")

    if report.get("projects"):
        lines.extend(["## Projects", ""])
        for pr in report["projects"]:
            lines.append(f"- **{pr.get('name')}** (`{pr.get('repo')}`): **{pr.get('verdict')}**")
        lines.append("")

    if turns:
        lines.extend(["## Transcript Excerpt", ""])
        for t in turns:
            lines.append(f"### Turn {t['turn']} ({t.get('origin', 'suggested')})")
            lines.append(f"**Q:** {t['question']}")
            lines.append("")
            lines.append(f"**A:** {t['answer']}")
            lines.append("")

    return "\n".join(lines)


def export_report_printable_html(
    *,
    interview: Dict[str, Any],
    candidate_label: str,
    report: Dict[str, Any],
    replay_checksum: str,
    turns: List[Dict[str, Any]],
) -> str:
    """Self-contained printable HTML document (user can Save as PDF with zero network calls)."""
    esc = html.escape
    skills_raw = report.get("skills")
    if isinstance(skills_raw, dict):
        skills_rows = "".join(
            f"<tr><td>{esc(str(sname))}</td>"
            f"<td>{esc(str((sdata or {}).get('level')) if (sdata or {}).get('level') is not None else 'Not established')}</td>"
            f"<td>{len((sdata or {}).get('evidence') or [])}</td></tr>"
            for sname, sdata in skills_raw.items()
        )
    else:
        skills_rows = "".join(
            f"<tr><td>{esc(str(s.get('name')))}</td>"
            f"<td>{esc(str(s['level']) if s.get('level') is not None else 'Not established')}</td>"
            f"<td>{len(s.get('evidence') or [])}</td></tr>"
            for s in (skills_raw or [])
        )
    job_rows = "".join(
        f"<tr><td>{esc(str(j.get('requirement')))}</td>"
        f"<td>{esc(str(j['level']) if j.get('level') is not None else 'Not established')}</td>"
        f"<td>{len(j.get('evidence') or [])}</td></tr>"
        for j in (report.get("job_fit") or [])
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Report — {esc(candidate_label)}</title>
<style>
body {{ font-family: system-ui, -apple-system, sans-serif; color: #111827; max-width: 860px; margin: 24px auto; line-height: 1.5; }}
h1, h2 {{ border-bottom: 1px solid #e5e7eb; padding-bottom: 4px; }}
.meta {{ background: #f8fafc; padding: 12px 16px; border: 1px solid #e2e8f0; border-radius: 6px; font-size: 13px; }}
table {{ width: 100%; border-collapse: collapse; margin: 12px 0; }}
th, td {{ text-align: left; padding: 8px; border-bottom: 1px solid #e5e7eb; font-size: 14px; }}
@media print {{ .no-print {{ display: none; }} }}
</style>
</head>
<body>
<button class="no-print" onclick="window.print()">Print / Save PDF</button>
<h1>Interview Report — {esc(candidate_label)}</h1>
<div class="meta">
  <strong>Verdict:</strong> {esc(str(report.get('verdict')))} |
  <strong>Mode:</strong> {esc(str(interview.get('mode')))} |
  <strong>Engine:</strong> {esc(str(interview.get('engine_version') or 'unknown'))} |
  <strong>Replay Checksum:</strong> <code>{esc(replay_checksum)}</code>
</div>
<h2>Summary</h2>
<p>{esc(str(report.get('summary') or ''))}</p>
<h2>Skills</h2>
<table><thead><tr><th>Skill</th><th>Level</th><th>Evidence</th></tr></thead><tbody>{skills_rows}</tbody></table>
<h2>Job Fit</h2>
<table><thead><tr><th>Requirement</th><th>Level</th><th>Evidence</th></tr></thead><tbody>{job_rows}</tbody></table>
<h2>Turns ({len(turns)})</h2>
{"".join(f"<p><strong>Q{t['turn']}:</strong> {esc(str(t['question']))}<br><strong>A:</strong> {esc(str(t['answer']))}</p>" for t in turns)}
</body>
</html>"""
