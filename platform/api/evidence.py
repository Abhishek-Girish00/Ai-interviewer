"""Server-side evidence resolution for code, commit, build, answer, resume, and job_description."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from extract.text import extract_resume_text
from fetch.store import HARDENED_GIT_FLAGS
from orchestrator.db import PlatformDB

_SHA_RE = re.compile(r"^[0-9a-fA-F]{4,40}$")


def _normalize_ws(text: str) -> str:
    return " ".join(text.split()).lower()


def _find_matching_line_numbers(lines: List[str], quote: Optional[str]) -> tuple[List[int], bool]:
    if not quote or not quote.strip():
        return [], True
    norm_quote = _normalize_ws(quote)
    matched: List[int] = []
    # 1. Single-line whitespace-insensitive match
    for idx, ln in enumerate(lines, 1):
        norm_ln = _normalize_ws(ln)
        if norm_quote and norm_ln and (norm_quote in norm_ln or (len(norm_ln) >= 6 and norm_ln in norm_quote)):
            matched.append(idx)
    if matched:
        return matched, True

    # 2. Multi-line sliding window (up to 6 lines) whitespace-insensitive match
    n = len(lines)
    for start in range(n):
        acc = ""
        for end in range(start, min(n, start + 6)):
            acc = f"{acc} {lines[end]}".strip()
            if norm_quote in _normalize_ws(acc):
                return list(range(start + 1, end + 2)), True
    return [], False


def _lookup_candidate_repo(db: PlatformDB, candidate_id: str, repo_name: str) -> Optional[Dict[str, Any]]:
    cand = db.get_candidate(candidate_id)
    if not cand:
        return None
    target = repo_name.strip().lower()
    for r in cand.get("repos") or []:
        if not r.get("matched") or not r.get("path"):
            continue
        rname = str(r.get("name") or "").lower()
        tail = str(r.get("url") or "").rstrip("/").rsplit("/", 1)[-1].lower()
        if target in (rname, tail):
            return dict(r)
    # Check project name mapping via brief or profile if repo_name passed as project title
    brief = cand.get("brief") or {}
    for p in brief.get("projects") or []:
        if str(p.get("name") or "").lower() == target and p.get("repo"):
            return _lookup_candidate_repo(db, candidate_id, str(p["repo"]))
    return None


def resolve_code_evidence(
    db: PlatformDB,
    *,
    candidate_id: str,
    repo: str,
    file_path: str,
    start_line: Optional[int] = None,
    end_line: Optional[int] = None,
    quote: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve code lines strictly at branch 'main' from server-side mirrored repo (no host paths exposed)."""
    repo_entry = _lookup_candidate_repo(db, candidate_id, repo)
    if not repo_entry:
        return {
            "kind": "code",
            "found": False,
            "quote_matched": False,
            "error_chip": f"Repository '{repo}' is not resolved for this candidate.",
            "lines": [],
        }

    rel_clean = file_path.strip().lstrip("/")
    if ".." in Path(rel_clean).parts:
        return {
            "kind": "code",
            "found": False,
            "quote_matched": False,
            "error_chip": "Invalid relative path inside repository.",
            "lines": [],
        }

    repo_root = Path(str(repo_entry["path"])).resolve()
    proc = subprocess.run(
        ["git", *HARDENED_GIT_FLAGS, "-C", str(repo_root), "show", f"main:{rel_clean}"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if proc.returncode != 0:
        return {
            "kind": "code",
            "found": False,
            "quote_matched": False,
            "repo": repo_entry["name"],
            "file": rel_clean,
            "branch": "main",
            "head_sha": repo_entry.get("head_sha"),
            "error_chip": f"File '{rel_clean}' could not be found on branch main.",
            "lines": [],
        }

    all_lines = proc.stdout.splitlines()
    quote_lines, quote_matched = _find_matching_line_numbers(all_lines, quote)

    highlight_set: set[int] = set(quote_lines)
    if start_line is not None and start_line >= 1:
        hi = end_line if (end_line is not None and end_line >= start_line) else start_line
        highlight_set.update(range(start_line, min(len(all_lines), hi) + 1))

    # Return a focused window around highlights if very large, else whole small file
    if len(all_lines) > 250 and highlight_set:
        lo = max(1, min(highlight_set) - 20)
        hi_w = min(len(all_lines), max(highlight_set) + 20)
    else:
        lo, hi_w = 1, len(all_lines)

    rendered = [
        {"line_number": idx, "text": all_lines[idx - 1], "highlighted": idx in highlight_set}
        for idx in range(lo, hi_w + 1)
    ]
    error_chip = None
    if quote and not quote_matched:
        error_chip = f"Quote could not be verified verbatim in '{rel_clean}' on main."

    return {
        "kind": "code",
        "found": True,
        "quote_matched": quote_matched,
        "error_chip": error_chip,
        "repo": repo_entry["name"],
        "file": rel_clean,
        "branch": "main",
        "head_sha": repo_entry.get("head_sha"),
        "total_lines": len(all_lines),
        "lines": rendered,
    }


def resolve_commit_evidence(
    db: PlatformDB,
    *,
    candidate_id: str,
    repo: str,
    commit_sha: Optional[str] = None,
    blind_mode: bool = True,
) -> Dict[str, Any]:
    """Resolve commit details and diff summary from mirrored repo (stripping author identity under blind mode)."""
    repo_entry = _lookup_candidate_repo(db, candidate_id, repo)
    if not repo_entry:
        return {
            "kind": "commit",
            "found": False,
            "error_chip": f"Repository '{repo}' is not resolved for this candidate.",
            "lines": [],
        }

    ref = (commit_sha or str(repo_entry.get("head_sha") or "main")).strip()
    if ref != "main" and not _SHA_RE.match(ref):
        return {
            "kind": "commit",
            "found": False,
            "error_chip": "Invalid commit SHA format.",
            "lines": [],
        }

    repo_root = Path(str(repo_entry["path"])).resolve()
    fmt = "%H%n%ci%n%s%n%b" if blind_mode else "%H%n%an <%ae>%n%ci%n%s%n%b"
    proc = subprocess.run(
        ["git", *HARDENED_GIT_FLAGS, "-C", str(repo_root), "show", "--stat", f"--format={fmt}", ref],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if proc.returncode != 0:
        return {
            "kind": "commit",
            "found": False,
            "error_chip": f"Commit '{ref}' could not be found in '{repo_entry['name']}'.",
            "lines": [],
        }
    lines = proc.stdout.splitlines()[:200]
    return {
        "kind": "commit",
        "found": True,
        "quote_matched": True,
        "error_chip": None,
        "repo": repo_entry["name"],
        "commit_sha": ref,
        "lines": [{"line_number": i + 1, "text": ln, "highlighted": False} for i, ln in enumerate(lines)],
    }


def resolve_build_evidence(
    db: PlatformDB,
    *,
    candidate_id: str,
    repo: str,
    quote: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve stored build/test output logs for a candidate without exposing host paths."""
    cand = db.get_candidate(candidate_id)
    if not cand:
        return {"kind": "build", "found": False, "error_chip": "Candidate not found.", "lines": []}
    build_res = cand.get("build_results") or {}
    repos_map = build_res.get("repos") or {}
    target_entry: Optional[Dict[str, Any]] = None
    for k, v in repos_map.items():
        if str(k).lower() == repo.strip().lower():
            target_entry = dict(v)
            break
    if target_entry is None:
        return {
            "kind": "build",
            "found": False,
            "error_chip": f"Build output for '{repo}' is unavailable (status unknown).",
            "lines": [],
        }

    text_chunks: List[str] = [
        f"repo: {target_entry.get('repo', repo)}",
        f"status: {target_entry.get('status', 'unknown')}",
        f"build_command: {target_entry.get('build_command') or '(none)'} (exit={target_entry.get('build_exit_code')})",
    ]
    if target_entry.get("run_command"):
        text_chunks.append(
            f"run_command: {target_entry.get('run_command')} (exit={target_entry.get('run_exit_code')})"
        )
    for label, path_key in (("BUILD LOG", "build_log_path"), ("RUN OUTPUT", "run_output_path")):
        pstr = target_entry.get(path_key)
        if pstr and Path(str(pstr)).is_file():
            text_chunks.append(f"--- {label} ---")
            text_chunks.extend(Path(str(pstr)).read_text(encoding="utf-8", errors="replace").splitlines()[-120:])

    if target_entry.get("log_excerpt"):
        text_chunks.extend(str(target_entry["log_excerpt"]).splitlines()[-120:])

    hl, matched = _find_matching_line_numbers(text_chunks, quote)
    hl_set = set(hl)
    return {
        "kind": "build",
        "found": True,
        "quote_matched": matched,
        "error_chip": None if matched else "Quote not found inside build/run output.",
        "repo": repo,
        "status": target_entry.get("status", "unknown"),
        "lines": [{"line_number": i + 1, "text": ln, "highlighted": (i + 1) in hl_set} for i, ln in enumerate(text_chunks)],
    }


def resolve_answer_evidence(
    db: PlatformDB,
    *,
    interview_id: str,
    turn: Optional[int] = None,
    quote: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve interview turn answer transcript server-side."""
    iv = db.get_interview(interview_id)
    if not iv:
        return {"kind": "answer", "found": False, "error_chip": "Interview session not found.", "lines": []}
    transcript = list(iv.get("transcript") or [])
    if not transcript:
        return {"kind": "answer", "found": False, "error_chip": "No recorded answers yet.", "lines": []}

    selected = [t for t in transcript if turn is None or int(t.get("turn", 0)) == turn]
    if not selected:
        return {"kind": "answer", "found": False, "error_chip": f"Turn {turn} not found in transcript.", "lines": []}

    lines: List[str] = []
    for t in selected:
        lines.append(f"Turn {t.get('turn')}: Q: {t.get('question', '')}")
        lines.append(f"A: {t.get('answer', '')}")
        if t.get("assessment"):
            lines.append(f"Assessment: {t.get('assessment')}")
        if t.get("follow_up"):
            lines.append(f"Suggested follow-up: {t.get('follow_up')}")

    hl, matched = _find_matching_line_numbers(lines, quote)
    hl_set = set(hl)
    return {
        "kind": "answer",
        "found": True,
        "quote_matched": matched,
        "error_chip": None if matched else "Quote could not be matched in transcript answer.",
        "interview_id": interview_id,
        "turn": turn,
        "lines": [{"line_number": i + 1, "text": ln, "highlighted": (i + 1) in hl_set} for i, ln in enumerate(lines)],
    }


def resolve_resume_evidence(
    db: PlatformDB,
    *,
    candidate_id: str,
    line: Optional[int] = None,
    quote: Optional[str] = None,
) -> Dict[str, Any]:
    upload = db.get_candidate_upload(candidate_id)
    if not upload:
        return {"kind": "resume", "found": False, "error_chip": "Candidate resume not found.", "lines": []}
    stored = Path(str(upload["stored_path"]))
    if not stored.is_file():
        return {"kind": "resume", "found": False, "error_chip": "Resume file is no longer retained.", "lines": []}
    ext = (
        extract_resume_text(pdf_path=stored)
        if upload["file_kind"] == "pdf"
        else extract_resume_text(text_path=stored)
    )
    all_lines = ext.text.splitlines()
    hl, matched = _find_matching_line_numbers(all_lines, quote)
    hl_set = set(hl)
    if line is not None and 1 <= line <= len(all_lines):
        hl_set.add(line)
    return {
        "kind": "resume",
        "found": True,
        "quote_matched": matched,
        "error_chip": None if matched else "Quote could not be matched in resume text.",
        "total_lines": len(all_lines),
        "lines": [{"line_number": i + 1, "text": ln, "highlighted": (i + 1) in hl_set} for i, ln in enumerate(all_lines)],
    }


def resolve_jd_evidence(
    db: PlatformDB,
    *,
    job_id: str,
    quote: Optional[str] = None,
) -> Dict[str, Any]:
    job = db.get_job(job_id)
    if not job:
        return {"kind": "job_description", "found": False, "error_chip": "Job description not found.", "lines": []}
    all_lines = str(job.get("markdown_text") or "").splitlines()
    hl, matched = _find_matching_line_numbers(all_lines, quote)
    hl_set = set(hl)
    return {
        "kind": "job_description",
        "found": True,
        "quote_matched": matched,
        "error_chip": None if matched else "Quote could not be matched in job description.",
        "job_id": job_id,
        "title": job.get("title"),
        "lines": [{"line_number": i + 1, "text": ln, "highlighted": (i + 1) in hl_set} for i, ln in enumerate(all_lines)],
    }
