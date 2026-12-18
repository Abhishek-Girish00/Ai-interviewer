"""Job description parsing, resume PDF extraction, project matching, build options, and workspace staging."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    SANDBOX_BUILD_CPUS,
    SANDBOX_BUILD_MEMORY,
    SANDBOX_BUILD_TIMEOUT_S,
    STARTER_KIT_ROOT,
    SUBMISSION_ROOT,
    WORKSPACES_DIR,
)
from .security import UploadValidationError, make_tree_readonly, run_hardened_git, sanitize_engine_text

_ENGINE_SRC = str(SUBMISSION_ROOT / "src")
if _ENGINE_SRC not in sys.path:
    sys.path.insert(0, _ENGINE_SRC)


def _import_engine_ingest():
    from interviewer import ingest  # type: ignore
    return ingest


def parse_jd_requirements(jd_text: str) -> Dict[str, Any]:
    """Parse JD markdown using the exact read-only engine parser for zero drift."""
    ingest = _import_engine_ingest()
    fact_store: Dict[str, Any] = {}
    reqs = ingest.parse_job_description_markdown(jd_text, fact_store)
    items = [
        {
            "id": r.id,
            "title": getattr(r, "text", getattr(r, "raw_line", r.id))[:80],
            "description": getattr(r, "text", getattr(r, "raw_line", "")),
            "must_have": bool(r.must_have),
            "extraction_rule": getattr(r, "rule", "parsed"),
        }
        for r in reqs
    ]
    must_count = sum(1 for r in items if r["must_have"])
    nice_count = sum(1 for r in items if not r["must_have"])
    return {
        "requirements": items,
        "total": len(items),
        "must_have_count": must_count,
        "nice_to_have_count": nice_count,
    }


def extract_resume_pdf_text(pdf_path: Path) -> Dict[str, Any]:
    """Extract readable text from a resume PDF (pdftotext first, pypdf fallback)."""
    if not pdf_path.is_file():
        raise UploadValidationError("Resume PDF file was not found.")
    warning: Optional[str] = None
    text = ""
    extractor = "none"

    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            out = subprocess.check_output(
                [pdftotext_bin, "-layout", str(pdf_path), "-"],
                stdin=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
            txt = out.decode("utf-8", "replace")
            if txt.strip():
                text = txt
                extractor = "pdftotext"
        except Exception as exc:
            warning = f"pdftotext failed ({exc}); fell back to pypdf."

    page_count = 0
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(pdf_path))
        page_count = len(reader.pages)
        if not text.strip():
            pages_txt = [p.extract_text() or "" for p in reader.pages]
            candidate_txt = "\n".join(pages_txt)
            if candidate_txt.strip():
                text = candidate_txt
                extractor = "pypdf"
    except Exception as exc:
        if not text.strip():
            warning = f"PDF text extraction yielded no text ({exc}); paste or edit text manually."

    if not text.strip() and warning is None:
        warning = "Uploaded PDF had no extractable text (possibly scanned image). Edit or paste text below."

    clean_text, modified, _ = sanitize_engine_text(text)
    if modified and warning is None:
        warning = "Control characters were stripped from extracted PDF text."

    return {
        "text": clean_text,
        "extractor": extractor,
        "page_count": page_count,
        "warning": warning,
    }


def analyze_resume_preview(resume_text: str) -> Dict[str, Any]:
    """Extract project names/URLs/claims & header block using read-only engine parsing."""
    ingest = _import_engine_ingest()
    header, sections = ingest.parse_resume_sections(resume_text)
    skills = ingest._extract_skills_tokens(sections)
    fact_store: Dict[str, Any] = {}
    project_lines = sections.get("PROJECTS", [])
    projects, _ = ingest._extract_projects_from_section(project_lines, skills, fact_store)
    edu_lines = [ln for ln in sections.get("EDUCATION", []) if ln.strip()]
    return {
        "header_line_count": len(header),
        "header_preview": header[:5],
        "education_line_count": len(edu_lines),
        "projects": [
            {
                "name": p.name,
                "url_or_repo_hint": p.link,
                "claims": list(p.bullets),
            }
            for p in projects
        ],
    }


def _norm_token(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def match_projects_to_repos(
    resume_projects: List[Dict[str, Any]],
    uploaded_repos: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Auto-match extracted resume project links/titles to uploaded repository folders."""
    matched: List[Dict[str, Any]] = []
    used_repo_ids: set[str] = set()

    for proj in resume_projects:
        name = str(proj.get("name") or "")
        hint = str(proj.get("url_or_repo_hint") or "")
        hint_slug = hint.rstrip("/").split("/")[-1] if hint else ""
        candidates = [_norm_token(hint_slug), _norm_token(name)]

        found_repo = None
        for repo in uploaded_repos:
            rname = str(repo.get("repo_name") or "")
            if _norm_token(rname) in candidates and _norm_token(rname):
                found_repo = repo
                break
        if found_repo is None:
            for repo in uploaded_repos:
                rname_norm = _norm_token(str(repo.get("repo_name") or ""))
                if rname_norm and any(rname_norm in c or c in rname_norm for c in candidates if c):
                    found_repo = repo
                    break

        if found_repo:
            used_repo_ids.add(str(found_repo["upload_id"]))
            matched.append({
                "name": name or found_repo["repo_name"],
                "upload_id": found_repo["upload_id"],
                "repo_name": found_repo["repo_name"],
                "branch": "main",
                "default_branch": found_repo.get("default_branch", "main"),
                "readme": "",
                "claims": list(proj.get("claims") or []),
                "matched_automatically": True,
                "url_hint": hint,
            })
        else:
            matched.append({
                "name": name,
                "upload_id": None,
                "repo_name": None,
                "branch": "main",
                "default_branch": None,
                "readme": "",
                "claims": list(proj.get("claims") or []),
                "matched_automatically": False,
                "url_hint": hint,
            })

    # Include any extra uploaded repos not referenced on resume so operator can map them manually.
    for repo in uploaded_repos:
        if str(repo["upload_id"]) not in used_repo_ids:
            matched.append({
                "name": repo["repo_name"],
                "upload_id": repo["upload_id"],
                "repo_name": repo["repo_name"],
                "branch": "main",
                "default_branch": repo.get("default_branch", "main"),
                "readme": "",
                "claims": [],
                "matched_automatically": False,
                "url_hint": None,
            })
    return matched


def run_isolated_sandbox_build(repo_path: Path, command: str) -> Dict[str, Any]:
    """Optional, off-by-default container build runner (--network none, capped CPU/RAM/time)."""
    docker_bin = shutil.which("docker")
    if not docker_bin:
        raise UploadValidationError("Docker binary is not installed; cannot run isolated container build.")
    clean_cmd, _, _ = sanitize_engine_text(command, single_line=True, max_chars=500)
    if not clean_cmd.strip():
        raise UploadValidationError("Build command cannot be empty.")

    with tempfile.TemporaryDirectory(prefix="ai_iv_build_") as tmpdir:
        tmp_repo = Path(tmpdir) / "repo"
        shutil.copytree(repo_path, tmp_repo, symlinks=False)
        cmd = [
            docker_bin,
            "run",
            "--rm",
            "--network",
            "none",
            "--pull",
            "never",
            f"--cpus={SANDBOX_BUILD_CPUS}",
            f"--memory={SANDBOX_BUILD_MEMORY}",
            "-v",
            f"{tmp_repo.resolve()}:/work:rw",
            "-w",
            "/work",
            "submission",
            "sh",
            "-c",
            clean_cmd,
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=SANDBOX_BUILD_TIMEOUT_S,
            )
            return {
                "command": clean_cmd,
                "status": "success" if proc.returncode == 0 else "failure",
                "exit_code": int(proc.returncode),
                "build_log_text": (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else ""),
                "run_output_text": proc.stdout or "",
            }
        except subprocess.TimeoutExpired:
            return {
                "command": clean_cmd,
                "status": "failure",
                "exit_code": 124,
                "build_log_text": f"Isolated container build timed out after {SANDBOX_BUILD_TIMEOUT_S}s.",
                "run_output_text": "",
            }


def _copy_repo_to_workspace(src_repo: Path, dst_repo: Path) -> None:
    if dst_repo.exists():
        shutil.rmtree(dst_repo, ignore_errors=True)
    shutil.copytree(src_repo, dst_repo, symlinks=False)
    # Verify hardened git status cleanly inside staged copy
    run_hardened_git(dst_repo, "rev-parse", "--verify", "HEAD")


def prepare_interview_workspace(
    *,
    interview_id: str,
    jd_text: str,
    resume_text: str,
    resume_pdf_src: Optional[Path],
    projects_input: List[Dict[str, Any]],
    build_results_input: List[Dict[str, Any]],
    mode: str,
    repo_lookup: Dict[str, Path],
) -> Tuple[Path, Dict[str, Any], List[str]]:
    """Stage self-contained read-only workspace containing zero identity metadata."""
    ws = (WORKSPACES_DIR / interview_id).resolve()
    if ws.exists():
        shutil.rmtree(ws, ignore_errors=True)
    (ws / "repos").mkdir(parents=True, exist_ok=True)
    (ws / "build_logs").mkdir(parents=True, exist_ok=True)

    notices: List[str] = []
    clean_jd, jd_mod, _ = sanitize_engine_text(jd_text)
    if jd_mod:
        notices.append("Job description control characters stripped before engine intake.")
    clean_res, res_mod, res_trunc = sanitize_engine_text(resume_text)
    if res_mod:
        notices.append("Resume text control characters stripped before engine intake.")
    if res_trunc:
        notices.append(res_trunc)

    jd_path = ws / "job_description.md"
    jd_path.write_text(clean_jd, encoding="utf-8")

    res_txt_path = ws / "resume.txt"
    res_txt_path.write_text(clean_res, encoding="utf-8")

    resume_spec: Dict[str, str] = {"text_path": str(res_txt_path)}
    if resume_pdf_src and resume_pdf_src.is_file():
        res_pdf_path = ws / "resume.pdf"
        shutil.copy2(resume_pdf_src, res_pdf_path)
        resume_spec["pdf_path"] = str(res_pdf_path)

    staged_repos: List[Dict[str, Any]] = []
    for p in projects_input:
        upload_id = p.get("upload_id")
        if not upload_id or upload_id not in repo_lookup:
            if p.get("repo_path_override"):
                rpath = Path(p["repo_path_override"])
            else:
                notices.append(f"Project '{p.get('name', 'unnamed')}' has no uploaded repo and cannot be analyzed as code.")
                continue
        else:
            rpath = repo_lookup[upload_id]

        safe_rname = re.sub(r"[^a-zA-Z0-9_.-]+", "-", str(p.get("repo_name") or rpath.name)).strip("-") or "repo"
        dst_repo = ws / "repos" / safe_rname
        if dst_repo.exists():
            safe_rname = f"{safe_rname}_{len(staged_repos)+1}"
            dst_repo = ws / "repos" / safe_rname
        _copy_repo_to_workspace(rpath, dst_repo)

        staged_repos.append({
            "name": safe_rname,
            "url": str(p.get("url") or p.get("url_hint") or ""),
            "path": str(dst_repo),
        })

    staged_builds: List[Dict[str, Any]] = []
    for idx, b in enumerate(build_results_input):
        if b.get("skipped"):
            notices.append(f"Build checks skipped for repo '{b.get('repo', 'unknown')}'; build_status will be 'unknown'.")
            continue
        repo_ref = str(b.get("repo") or "").strip()
        if not repo_ref:
            continue
        status = str(b.get("status") or "").lower()
        if status not in ("success", "failure"):
            notices.append(f"Skipped non-schema build status '{status}' for '{repo_ref}'; schema only accepts success/failure.")
            continue
        b_log = ws / "build_logs" / f"{idx:02d}_build.log"
        r_log = ws / "build_logs" / f"{idx:02d}_run.log"
        if b.get("build_log_path") and Path(str(b["build_log_path"])).is_file():
            shutil.copy2(Path(str(b["build_log_path"])), b_log)
        else:
            b_log.write_text(str(b.get("build_log_text") or ""), encoding="utf-8")
        if b.get("run_output_path") and Path(str(b["run_output_path"])).is_file():
            shutil.copy2(Path(str(b["run_output_path"])), r_log)
        else:
            r_log.write_text(str(b.get("run_output_text") or ""), encoding="utf-8")

        exit_val = int(
            b["exit_code"]
            if b.get("exit_code") is not None
            else (b["build_exit_code"] if b.get("build_exit_code") is not None else (0 if status == "success" else 1))
        )
        cmd_val = str(b.get("build_command") or b.get("command") or "")
        staged_builds.append({
            "repo": repo_ref,
            "status": status,
            "environment": str(b.get("environment") or "local"),
            "build_command": cmd_val,
            "build_exit_code": exit_val,
            "build_log_path": str(b_log),
            "run_command": str(b.get("run_command") or cmd_val),
            "run_exit_code": int(b.get("run_exit_code") if b.get("run_exit_code") is not None else exit_val),
            "run_output_path": str(r_log),
        })

    make_tree_readonly(ws / "repos")

    start_params: Dict[str, Any] = {
        "resume": resume_spec,
        "repos": staged_repos,
        "job_description": {"path": str(jd_path)},
        "build_results": staged_builds,
        "mode": mode,
    }
    return ws, start_params, notices
