"""Server-side evidence drawer resolver (zero host filesystem paths exposed or accepted from browser)."""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import STARTER_KIT_ROOT, WORKSPACES_DIR
from .db import get_conn, get_events
from .security import UploadValidationError, run_hardened_git


_SHA_RE = re.compile(r"^[0-9a-fA-F]{4,40}$")
_WS_RE = re.compile(r"\s+")


def _norm_ws(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


def _safe_child_path(root: Path, rel: str) -> Path:
    if not rel or "\x00" in rel or Path(rel).is_absolute():
        raise UploadValidationError("Invalid relative file path in evidence reference.")
    root_res = root.resolve()
    target = (root_res / rel).resolve()
    if target != root_res and not str(target).startswith(str(root_res) + "/"):
        raise UploadValidationError("Evidence file path escapes repository boundary.")
    if target.is_symlink():
        raise UploadValidationError("Symlinks cannot be opened as evidence.")
    return target


def _load_interview_context(interview_id: str) -> Tuple[Path, Dict[str, Any], List[Dict[str, Any]]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM interviews WHERE id = ?", (interview_id,)).fetchone()
        if row is None:
            raise UploadValidationError(f"Interview '{interview_id}' not found.")
        events = get_events(conn, interview_id)
        start_params = json.loads(row["start_params_json"] or "{}")
    ws = (WORKSPACES_DIR / interview_id).resolve()
    return ws, start_params, events


def _resolve_repo_dir(ws: Path, start_params: Dict[str, Any], repo_hint: Optional[str]) -> Optional[Path]:
    repos_dir = ws / "repos"
    repos_list = (start_params.get("repos") or []) + (start_params.get("projects") or [])
    if repo_hint:
        for p in repos_list:
            rp = str(p.get("path") or p.get("repo") or "")
            if p.get("name") == repo_hint or Path(rp).name == repo_hint:
                cand = Path(rp)
                if cand.is_dir():
                    return cand
                alt = repos_dir / Path(rp).name
                if alt.is_dir():
                    return alt
        direct = repos_dir / Path(repo_hint).name
        if direct.is_dir():
            return direct
    for p in repos_list:
        rp = str(p.get("path") or p.get("repo") or "")
        cand = Path(rp)
        if cand.is_dir():
            return cand
    if repos_dir.is_dir():
        for child in sorted(repos_dir.iterdir()):
            if child.is_dir():
                return child
    return None


def _find_highlight_span(text: str, quote: Optional[str]) -> Tuple[bool, Optional[int], Optional[int], str]:
    """Check literal then whitespace-normalized quote match matching harness/reference.py."""
    if not quote:
        return True, None, None, "exact"
    idx = text.find(quote)
    if idx >= 0:
        return True, idx, idx + len(quote), "exact"

    q_norm = _norm_ws(quote)
    if not q_norm:
        return False, None, None, "missing"

    # Build character-to-normalized-index map so UI can highlight the exact raw span
    norm_chars: List[str] = []
    orig_positions: List[int] = []
    in_ws = True
    for i, ch in enumerate(text):
        if ch.isspace():
            if not in_ws and norm_chars:
                norm_chars.append(" ")
                orig_positions.append(i)
            in_ws = True
        else:
            norm_chars.append(ch)
            orig_positions.append(i)
            in_ws = False
    norm_str = "".join(norm_chars).strip()
    if norm_str and q_norm in norm_str:
        # Handle leading space strip offset if any
        raw_norm = "".join(norm_chars)
        pos = raw_norm.find(q_norm)
        if pos >= 0:
            start_orig = orig_positions[pos]
            end_pos = min(pos + len(q_norm) - 1, len(orig_positions) - 1)
            end_orig = orig_positions[end_pos] + 1
            return True, start_orig, end_orig, "whitespace_normalized"
        return True, None, None, "whitespace_normalized"

    return False, None, None, "missing"


def resolve_evidence(
    *,
    interview_id: str,
    kind: str,
    repo: Optional[str] = None,
    file: Optional[str] = None,
    lines: Optional[List[int]] = None,
    sha: Optional[str] = None,
    quote: Optional[str] = None,
    turn: Optional[int] = None,
) -> Dict[str, Any]:
    """Resolve an engine evidence reference safely into displayable content."""
    ws, start_params, events = _load_interview_context(interview_id)

    if kind == "code":
        repo_dir = _resolve_repo_dir(ws, start_params, repo)
        if repo_dir is None:
            return {
                "kind": "code",
                "ok": False,
                "error_chip": "Repository is not staged on disk for this interview.",
                "content": "",
            }
        rel = (file or "").strip()
        try:
            target = _safe_child_path(repo_dir, rel)
        except UploadValidationError as exc:
            return {"kind": "code", "ok": False, "error_chip": str(exc), "content": ""}

        raw_text = ""
        source_used = "working_tree"
        if target.is_file():
            raw_text = target.read_text(encoding="utf-8", errors="replace")
        else:
            # Try reading from git main/HEAD in case file is tracked cleanly on branch
            try:
                proc = run_hardened_git(repo_dir, "show", f"HEAD:{rel}")
                raw_text = proc.stdout.decode("utf-8", "replace")
                source_used = "HEAD"
            except Exception:
                return {
                    "kind": "code",
                    "ok": False,
                    "repo": repo_dir.name,
                    "file": rel,
                    "error_chip": f"File '{rel}' not found in repository '{repo_dir.name}'.",
                    "content": "",
                }

        all_lines = raw_text.splitlines()
        total_lines = len(all_lines)
        start_line = 1
        end_line = min(total_lines, 120)
        warning: Optional[str] = None
        if lines and len(lines) >= 1:
            req_start = int(lines[0])
            req_end = int(lines[-1]) if len(lines) > 1 else req_start
            if req_start < 1 or req_end > total_lines:
                warning = f"Requested lines {req_start}-{req_end} exceed file length ({total_lines} lines)."
            start_line = max(1, req_start - 5)
            end_line = min(total_lines, req_end + 5)
            hl_start, hl_end = max(1, req_start), min(total_lines, req_end)
        else:
            hl_start, hl_end = 1, min(total_lines, 1)

        numbered = [
            {
                "line": ln_num,
                "text": all_lines[ln_num - 1],
                "highlighted": hl_start <= ln_num <= hl_end,
            }
            for ln_num in range(start_line, end_line + 1)
        ]
        excerpt = "\n".join(all_lines[start_line - 1 : end_line])
        quote_ok = True
        if quote and total_lines > 0:
            q_ok, _, _, _ = _find_highlight_span(raw_text, quote)
            quote_ok = q_ok
            if not q_ok and warning is None:
                warning = "Cited code snippet does not match exact file contents."

        return {
            "kind": "code",
            "ok": True,
            "repo": repo_dir.name,
            "file": rel,
            "source": source_used,
            "total_lines": total_lines,
            "highlight_start": hl_start,
            "highlight_end": hl_end,
            "lines": numbered,
            "content": excerpt,
            "quote_found": quote_ok,
            "error_chip": warning,
        }

    if kind == "commit":
        repo_dir = _resolve_repo_dir(ws, start_params, repo)
        if repo_dir is None:
            return {"kind": "commit", "ok": False, "error_chip": "Repository not available.", "content": ""}
        commit_sha = (sha or "").strip()
        if not _SHA_RE.fullmatch(commit_sha):
            return {"kind": "commit", "ok": False, "error_chip": "Invalid commit SHA format.", "content": ""}
        try:
            proc = run_hardened_git(repo_dir, "show", "--stat", "--patch", "--no-color", commit_sha)
            stdout_str = proc.stdout.decode("utf-8", "replace")
            out = stdout_str[:60_000]
            truncated = len(stdout_str) > 60_000
            return {
                "kind": "commit",
                "ok": True,
                "repo": repo_dir.name,
                "sha": commit_sha,
                "content": out,
                "truncated": truncated,
            }
        except Exception as exc:
            return {
                "kind": "commit",
                "ok": False,
                "repo": repo_dir.name,
                "sha": commit_sha,
                "error_chip": f"Commit lookup failed: {exc}",
                "content": "",
            }

    if kind == "build":
        builds = start_params.get("build_results") or []
        chosen = None
        for b in builds:
            if not repo or b.get("repo") == repo or Path(str(b.get("repo") or "")).name == Path(repo or "").name:
                chosen = b
                break
        if chosen is None and builds:
            chosen = builds[0]
        if chosen is None:
            return {"kind": "build", "ok": False, "error_chip": "No build log recorded for this interview.", "content": ""}

        parts: List[str] = []
        for label, keys in (("build_log", ("build_log_path", "build_log")), ("run_output", ("run_output_path", "run_output"))):
            p_val = next((chosen.get(k) for k in keys if chosen.get(k)), None)
            p = Path(str(p_val or ""))
            if p.is_file():
                parts.append(f"=== {label} ===\n" + p.read_text(encoding="utf-8", errors="replace")[:30_000])
        full_text = "\n\n".join(parts)
        q_ok, q_start, q_end, match_mode = _find_highlight_span(full_text, quote)
        return {
            "kind": "build",
            "ok": True,
            "repo": repo or chosen.get("repo"),
            "command": chosen.get("build_command") or chosen.get("command"),
            "status": chosen.get("status"),
            "exit_code": chosen.get("build_exit_code") if chosen.get("build_exit_code") is not None else chosen.get("exit_code"),
            "content": full_text,
            "quote": quote,
            "quote_found": q_ok,
            "match_mode": match_mode,
            "highlight_start": q_start,
            "highlight_end": q_end,
            "error_chip": None if q_ok else "Build log excerpt does not contain exact quote.",
        }

    if kind == "answer":
        turns: List[Dict[str, Any]] = []
        turn_idx = 0
        for ev in events:
            if ev["type"] == "record":
                turn_idx += 1
                raw_ans = str(ev["request"].get("candidate_answer") or ev["request"].get("raw_answer") or "")
                turns.append({"turn": turn_idx, "text": raw_ans})
        target_turn = None
        if turn is not None:
            for t in turns:
                if t["turn"] == turn:
                    target_turn = t
                    break
        elif quote:
            for t in turns:
                ok, _, _, _ = _find_highlight_span(t["text"], quote)
                if ok:
                    target_turn = t
                    break
        if target_turn is None and turns:
            target_turn = turns[0]
        if target_turn is None:
            return {"kind": "answer", "ok": False, "error_chip": "No recorded candidate answer for this turn.", "content": ""}
        q_ok, q_start, q_end, match_mode = _find_highlight_span(target_turn["text"], quote)
        return {
            "kind": "answer",
            "ok": True,
            "turn": target_turn["turn"],
            "content": target_turn["text"],
            "quote": quote,
            "quote_found": q_ok,
            "match_mode": match_mode,
            "highlight_start": q_start,
            "highlight_end": q_end,
            "error_chip": None if q_ok else "Quote not found in transcript turn.",
        }

    if kind in ("resume", "job_description"):
        fname = "resume.txt" if kind == "resume" else "job_description.md"
        doc_path = ws / fname
        if not doc_path.is_file():
            return {"kind": kind, "ok": False, "error_chip": f"Source document '{fname}' not found.", "content": ""}
        text = doc_path.read_text(encoding="utf-8", errors="replace")
        q_ok, q_start, q_end, match_mode = _find_highlight_span(text, quote)
        return {
            "kind": kind,
            "ok": True,
            "content": text,
            "quote": quote,
            "quote_found": q_ok,
            "match_mode": match_mode,
            "highlight_start": q_start,
            "highlight_end": q_end,
            "error_chip": (
                None
                if q_ok
                else f"Quote not found verbatim or whitespace-normalized in {fname}; inspect highlighted context carefully."
            ),
        }

    raise UploadValidationError(f"Unsupported evidence kind: {kind}")
