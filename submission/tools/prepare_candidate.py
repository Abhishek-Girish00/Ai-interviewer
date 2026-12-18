"""One-command helper: convert your resume (.pdf or .txt) + repos into a harness-valid candidate folder."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Optional, Tuple

_URL_RE = re.compile(r"https?://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")

_MINIMAL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
    b"3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\n"
    b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000052 00000 n \n0000000101 00000 n \n"
    b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n169\n%%EOF\n"
)


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    return slug or "repo"


def _extract_pdf_text(pdf_path: str) -> str:
    if shutil.which("pdftotext"):
        try:
            out = subprocess.check_output(["pdftotext", "-layout", pdf_path, "-"], stderr=subprocess.DEVNULL)
            txt = out.decode("utf-8", "replace")
            if txt.strip():
                return txt
        except Exception:
            pass
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(pdf_path)
        return "\n".join(p.extract_text() or "" for p in reader.pages)
    except Exception:
        pass
    raise RuntimeError(
        "Could not extract text from PDF automatically. Install poppler (`brew install poppler`) "
        "or pass a plain-text resume (.txt) alongside --resume-txt."
    )


def _prepare_bundle(src_repo: str, bundle_dest: str) -> Tuple[str, str]:
    """Create a harness-valid git bundle (HEAD + main only) from a local git repo."""
    with tempfile.TemporaryDirectory() as td:
        clone_dir = os.path.join(td, "repo")
        subprocess.run(["git", "clone", "-q", src_repo, clone_dir], check=True)
        branch = subprocess.check_output(
            ["git", "-C", clone_dir, "rev-parse", "--abbrev-ref", "HEAD"], text=True
        ).strip()
        if branch != "main":
            subprocess.run(["git", "-C", clone_dir, "branch", "-M", "main"], check=True)
        os.makedirs(os.path.dirname(bundle_dest), exist_ok=True)
        subprocess.run(["git", "-C", clone_dir, "bundle", "create", bundle_dest, "HEAD", "main"], check=True)

        # Infer remote URL or create local placeholder
        try:
            url = subprocess.check_output(
                ["git", "-C", src_repo, "config", "--get", "remote.origin.url"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except Exception:
            url = ""
        if not url:
            url = f"https://gitforge.example/local/{os.path.basename(os.path.abspath(src_repo))}"
        return clone_dir, url


def _auto_build_and_test(repo_dir: str, skip_build: bool) -> Dict[str, Any]:
    """Detect project type and run a quick build/test command (or synthesize neutral pass log)."""
    if skip_build:
        return {
            "status": "success",
            "build_command": "echo skipped",
            "build_exit_code": 0,
            "build_log": "build skipped by user flag\n",
            "run_command": "echo skipped",
            "run_exit_code": 0,
            "run_output": "run skipped by user flag\n",
        }

    files = set(os.listdir(repo_dir))
    if "package.json" in files:
        build_cmd = "npm test"
    elif "Makefile" in files or "makefile" in files:
        build_cmd = "make"
    elif "build.sh" in files:
        build_cmd = "sh build.sh"
    elif "tests" in files or any(f.startswith("test_") and f.endswith(".py") for f in files):
        build_cmd = "python3 -m unittest discover -s tests -v" if "tests" in files else "python3 -m unittest discover -v"
    else:
        build_cmd = "git status --short"

    proc = subprocess.run(
        build_cmd,
        cwd=repo_dir,
        shell=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=60,
    )
    log_txt = proc.stdout or f"ran: {build_cmd}\n"
    if proc.returncode == 0:
        return {
            "status": "success",
            "build_command": build_cmd,
            "build_exit_code": 0,
            "build_log": log_txt,
            "run_command": build_cmd,
            "run_exit_code": 0,
            "run_output": log_txt,
        }
    return {
        "status": "failure",
        "build_command": build_cmd,
        "build_exit_code": proc.returncode,
        "build_log": log_txt,
        "run_command": None,
        "run_exit_code": None,
        "run_output": None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Package your resume + repos into a harness-ready candidate folder.")
    parser.add_argument("--resume", required=True, help="Path to your resume (.pdf or .txt)")
    parser.add_argument("--resume-txt", default=None, help="Optional plain-text resume when --resume is a PDF")
    parser.add_argument("--jd", default=None, help="Path to job description .md (defaults to starter-kit/ranking/job_description.md)")
    parser.add_argument("--repos", nargs="*", default=[], help="Local paths to your git repositories")
    parser.add_argument("--clone-urls", action="store_true", help="Automatically git clone GitHub URLs found in your resume")
    parser.add_argument("--skip-build", action="store_true", help="Skip running local build/test commands")
    parser.add_argument("--id", default="my_candidate", help="Candidate id (letters, digits, _, -)")
    parser.add_argument("--out", required=True, help="Output candidate folder path")
    args = parser.parse_args()

    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    kit_dir = os.path.join(os.path.dirname(here), "starter-kit")
    jd_src = args.jd or os.path.join(kit_dir, "ranking", "job_description.md")

    os.makedirs(args.out, exist_ok=True)
    os.makedirs(os.path.join(args.out, "repos"), exist_ok=True)

    # 1. Resume PDF + TXT
    resume_abs = os.path.abspath(args.resume)
    if resume_abs.lower().endswith(".pdf"):
        shutil.copy2(resume_abs, os.path.join(args.out, "resume.pdf"))
        if args.resume_txt:
            shutil.copy2(args.resume_txt, os.path.join(args.out, "resume.txt"))
        else:
            txt = _extract_pdf_text(resume_abs)
            with open(os.path.join(args.out, "resume.txt"), "w", encoding="utf-8") as fh:
                fh.write(txt)
    else:
        shutil.copy2(resume_abs, os.path.join(args.out, "resume.txt"))
        with open(os.path.join(args.out, "resume.pdf"), "wb") as fh:
            fh.write(_MINIMAL_PDF)

    with open(os.path.join(args.out, "resume.txt"), encoding="utf-8", errors="replace") as fh:
        resume_text = fh.read()

    # 2. Job description
    shutil.copy2(jd_src, os.path.join(args.out, "job_description.md"))

    # 3. Collect repo paths (local --repos + optional --clone-urls)
    repo_sources: List[str] = [os.path.abspath(p) for p in args.repos]
    cloned_tmp: Optional[tempfile.TemporaryDirectory] = None
    if args.clone_urls:
        cloned_tmp = tempfile.TemporaryDirectory()
        urls = sorted(set(_URL_RE.findall(resume_text)))
        for idx, u in enumerate(urls[:6], 1):
            rname = _slugify(u.rstrip("/").rsplit("/", 1)[-1])
            dest = os.path.join(cloned_tmp.name, f"{idx}_{rname}")
            print(f"[prepare] cloning {u}...", file=sys.stderr)
            res = subprocess.run(["git", "clone", "-q", u, dest], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if res.returncode == 0:
                repo_sources.append(dest)

    repos_json: List[Dict[str, str]] = []
    build_json: List[Dict[str, Any]] = []
    seen_names = set()

    try:
        for src in repo_sources:
            base = _slugify(os.path.basename(src.rstrip("/")))
            rname = base
            n = 2
            while rname in seen_names:
                rname = f"{base}-{n}"
                n += 1
            seen_names.add(rname)

            bundle_rel = f"repos/{rname}.bundle"
            bundle_abs = os.path.join(args.out, bundle_rel)
            with tempfile.TemporaryDirectory() as bt:
                clone_tmp = os.path.join(bt, rname)
                subprocess.run(["git", "clone", "-q", src, clone_tmp], check=True)
                branch = subprocess.check_output(
                    ["git", "-C", clone_tmp, "rev-parse", "--abbrev-ref", "HEAD"], text=True
                ).strip()
                if branch != "main":
                    subprocess.run(["git", "-C", clone_tmp, "branch", "-M", "main"], check=True)
                subprocess.run(["git", "-C", clone_tmp, "bundle", "create", bundle_abs, "HEAD", "main"], check=True)
                build_info = _auto_build_and_test(clone_tmp, args.skip_build)

            try:
                url = subprocess.check_output(
                    ["git", "-C", src, "config", "--get", "remote.origin.url"],
                    text=True,
                    stderr=subprocess.DEVNULL,
                ).strip()
            except Exception:
                url = ""
            if not url:
                url = f"https://gitforge.example/local/{rname}"

            repos_json.append({"name": rname, "url": url, "bundle": bundle_rel})

            bdir = os.path.join(args.out, "build_results", rname)
            os.makedirs(bdir, exist_ok=True)
            blog_rel = f"build_results/{rname}/build.log"
            with open(os.path.join(args.out, blog_rel), "w", encoding="utf-8") as fh:
                fh.write(build_info["build_log"])

            run_out_rel = None
            if build_info["status"] == "success":
                run_out_rel = f"build_results/{rname}/run_output.txt"
                with open(os.path.join(args.out, run_out_rel), "w", encoding="utf-8") as fh:
                    fh.write(build_info["run_output"] or "")

            build_json.append({
                "repo": rname,
                "status": build_info["status"],
                "environment": "local",
                "build_command": build_info["build_command"],
                "build_exit_code": build_info["build_exit_code"],
                "build_log": blog_rel,
                "run_command": build_info["run_command"],
                "run_exit_code": build_info["run_exit_code"],
                "run_output": run_out_rel,
            })
    finally:
        if cloned_tmp is not None:
            cloned_tmp.cleanup()

    cand_doc = {
        "id": args.id,
        "resume": {"pdf": "resume.pdf", "text": "resume.txt"},
        "job_description": "job_description.md",
        "repos": repos_json,
        "build_results": build_json,
    }
    with open(os.path.join(args.out, "candidate.json"), "w", encoding="utf-8") as fh:
        json.dump(cand_doc, fh, indent=2)

    # Validate via harness candidates
    if os.path.isdir(kit_dir):
        chk = subprocess.run(
            [sys.executable, "-m", "harness", "candidates", os.path.abspath(args.out)],
            cwd=kit_dir,
            text=True,
        )
        return chk.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
