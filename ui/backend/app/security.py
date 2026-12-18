"""Upload security, magic-byte checks, safe zip extraction, hardened git validation, and input control."""

import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    BLOBS_DIR,
    GIT_TIMEOUT_S,
    HARDENED_GIT_FLAGS,
    MAX_CANDIDATE_TOTAL_BYTES,
    MAX_QUESTION_CHARS,
    MAX_TEXT_INPUT_CHARS,
    MAX_UPLOAD_FILE_BYTES,
    MAX_ZIP_FILES,
    MAX_ZIP_UNCOMPRESSED_BYTES,
    REPOS_DIR,
    ensure_data_dirs,
)

ALLOWED_EXTENSIONS: Dict[str, Tuple[str, ...]] = {
    "job_description": (".md", ".txt"),
    "resume_pdf": (".pdf",),
    "resume_text": (".txt", ".md"),
    "repo_archive": (".zip", ".bundle"),
    "build_log": (".log", ".txt"),
    "run_output": (".txt", ".log"),
    "build_results_json": (".json",),
    "build_config": (".json",),
    "script": (".json",),
}


class UploadValidationError(ValueError):
    """Raised cleanly with plain recruiter-facing messages when upload validation fails."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_magic_bytes(kind: str, filename: str, data: bytes) -> None:
    """Enforce extension allow-list and magic-byte / encoding validation."""
    ext = os.path.splitext(filename or "")[1].lower()
    allowed = ALLOWED_EXTENSIONS.get(kind, ())
    if ext not in allowed:
        raise UploadValidationError(
            f"Unsupported file type '{ext or 'none'}' for {kind}. Allowed: {', '.join(allowed)}."
        )
    if len(data) == 0 and kind not in ("build_log", "run_output"):
        raise UploadValidationError(f"Uploaded file '{filename}' is empty.")
    if len(data) > MAX_UPLOAD_FILE_BYTES:
        raise UploadValidationError(
            f"Uploaded file '{filename}' exceeds the {MAX_UPLOAD_FILE_BYTES // (1024 * 1024)} MB file size limit."
        )

    if kind == "resume_pdf":
        if not data.startswith(b"%PDF-"):
            raise UploadValidationError("Uploaded PDF does not start with valid '%PDF-' magic bytes.")
    elif ext == ".zip":
        if not (data.startswith(b"PK\x03\x04") or data.startswith(b"PK\x05\x06")):
            raise UploadValidationError("Uploaded .zip file does not have valid ZIP magic bytes.")
    elif ext == ".bundle":
        if not (data.startswith(b"# v2 git bundle\n") or data.startswith(b"# v3 git bundle\n")):
            raise UploadValidationError("Uploaded .bundle file is not a valid git bundle header.")
    elif kind in ("job_description", "resume_text", "build_log", "run_output", "build_results_json", "build_config", "script"):
        if b"\x00" in data:
            raise UploadValidationError(f"Text file '{filename}' contains NUL bytes and was rejected.")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise UploadValidationError(f"Text file '{filename}' must be valid UTF-8.")


def store_content_addressed_blob(kind: str, original_filename: str, data: bytes) -> Tuple[Path, str, int]:
    """Verify magic bytes and persist file read-only by SHA-256 content hash, never original filename."""
    ensure_data_dirs()
    verify_magic_bytes(kind, original_filename, data)
    digest = sha256_bytes(data)
    ext = os.path.splitext(original_filename)[1].lower()
    sub = BLOBS_DIR / kind
    sub.mkdir(parents=True, exist_ok=True)
    target = (sub / f"{digest}{ext}").resolve()
    if not target.exists():
        with open(target, "wb") as fh:
            fh.write(data)
        try:
            os.chmod(target, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        except OSError:
            pass
    return target, digest, len(data)


def make_tree_readonly(root: Path) -> None:
    """Set read-only file permissions on an ingested repository directory."""
    for dirpath, dirnames, filenames in os.walk(root):
        for fn in filenames:
            p = Path(dirpath) / fn
            try:
                if not os.path.islink(p):
                    os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
            except OSError:
                pass
        for dn in dirnames:
            dp = Path(dirpath) / dn
            try:
                os.chmod(dp, stat.S_IRUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP)
            except OSError:
                pass


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    """Safely extract zip while blocking traversal, symlinks, file-count floods, and zip bombs."""
    dest_resolved = dest_dir.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    try:
        zf = zipfile.ZipFile(zip_path, "r")
    except zipfile.BadZipFile:
        raise UploadValidationError("Invalid or corrupted ZIP archive.")

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_FILES:
            raise UploadValidationError(f"ZIP contains {len(infos)} entries, exceeding limit of {MAX_ZIP_FILES}.")
        total_uncompressed = 0
        for info in infos:
            name = info.filename
            if not name or name.startswith("/") or name.startswith("\\") or "\x00" in name:
                raise UploadValidationError(f"Unsafe path in ZIP archive: {name!r}")
            # Reject symlinks inside zip external attributes (S_IFLNK = 0o120000)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise UploadValidationError(f"Symlink entries are not allowed inside ZIP archives: {name}")
            parts = Path(name).parts
            if ".." in parts:
                raise UploadValidationError(f"Path traversal ('..') rejected in ZIP archive: {name}")

            if info.file_size > MAX_UPLOAD_FILE_BYTES:
                raise UploadValidationError(f"ZIP entry '{name}' exceeds max uncompressed file size.")
            if info.compress_size > 0 and info.file_size > 512 * 1024 and (info.file_size / info.compress_size) > 100:
                raise UploadValidationError(f"Suspected compression bomb rejected on entry '{name}'.")
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise UploadValidationError(
                    f"Total uncompressed ZIP size exceeds {MAX_ZIP_UNCOMPRESSED_BYTES // (1024 * 1024)} MB limit."
                )

            target = (dest_resolved / name).resolve()
            if target != dest_resolved and not str(target).startswith(str(dest_resolved) + os.sep):
                raise UploadValidationError(f"Path escape rejected in ZIP archive: {name}")

            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(target, "wb") as dst:
                    copied = 0
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        copied += len(chunk)
                        if copied > MAX_UPLOAD_FILE_BYTES:
                            raise UploadValidationError(f"Entry '{name}' exceeded advertised ZIP size.")
                        dst.write(chunk)


def run_hardened_git(repo_path: Path, *args: str, timeout: int = GIT_TIMEOUT_S) -> subprocess.CompletedProcess:
    """Invoke git cleanly with hooks, protocols, fsmonitor, pagers, and submodule recursion disabled."""
    cmd = ["git", *HARDENED_GIT_FLAGS, "-C", str(repo_path), *args]
    return subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )


def _find_git_root_in_extracted(extracted_dir: Path) -> Path:
    if (extracted_dir / ".git").exists():
        return extracted_dir
    subs = [p for p in extracted_dir.iterdir() if p.is_dir() and p.name != "__MACOSX"]
    if len(subs) == 1 and (subs[0] / ".git").exists():
        return subs[0]
    raise UploadValidationError("ZIP archive does not contain a '.git' repository directory at its root.")


def _validate_and_inspect_git_repo(repo_dir: Path, point_branch_to_main: Optional[str] = None) -> Dict[str, Any]:
    """Validate read-only git repository has a `main` branch and fits file/size limits."""
    # Check for symlinks leaving repo_dir on working tree
    repo_real = repo_dir.resolve()
    for root, dirs, files in os.walk(repo_real):
        for fn in files + dirs:
            fp = Path(root) / fn
            if fp.is_symlink():
                target = fp.resolve()
                if not str(target).startswith(str(repo_real) + os.sep):
                    raise UploadValidationError(f"Symlink pointing outside repository rejected: {fn}")

    chk = run_hardened_git(repo_dir, "rev-parse", "--is-inside-work-tree")
    if chk.returncode != 0:
        raise UploadValidationError("Folder is not a valid git repository.")

    if point_branch_to_main:
        # Optional explicit operator action: point local clone's `main` branch at chosen ref cleanly
        br = run_hardened_git(repo_dir, "branch", "-f", "main", point_branch_to_main)
        if br.returncode != 0:
            raise UploadValidationError(f"Could not create 'main' branch from '{point_branch_to_main}'.")

    has_main = run_hardened_git(repo_dir, "show-ref", "--verify", "refs/heads/main")
    if has_main.returncode != 0:
        # Detect available branches so the UI can show available branch names & one-click button
        refs_proc = run_hardened_git(repo_dir, "for-each-ref", "--format=%(refname:short)", "refs/heads/")
        branches = [b.strip() for b in refs_proc.stdout.decode("utf-8", "replace").splitlines() if b.strip()]
        raise UploadValidationError(
            f"Repository does not have a 'main' branch (found: {', '.join(branches) or 'none'}). "
            "Use the one-click branch remap option or push a 'main' branch."
        )

    # Ensure HEAD points at main cleanly
    run_hardened_git(repo_dir, "checkout", "-q", "main")

    # Inspect tree size and file count on main (no working tree leaks, ignore submodules)
    ls_proc = run_hardened_git(repo_dir, "ls-tree", "-r", "-l", "-z", "main")
    if ls_proc.returncode != 0:
        raise UploadValidationError("Failed to inspect 'main' branch file tree.")
    file_count = 0
    total_bytes = 0
    for entry in ls_proc.stdout.split(b"\0"):
        if not entry:
            continue
        meta, _, _path_b = entry.partition(b"\t")
        parts = meta.split()
        if len(parts) >= 4:
            mode = parts[0].decode("ascii", "replace")
            if mode == "120000":
                raise UploadValidationError("Repository contains git symlinks inside 'main' which are rejected for safety.")
            if mode in ("100644", "100755"):
                file_count += 1
                if parts[3].isdigit():
                    total_bytes += int(parts[3])
    if file_count > MAX_ZIP_FILES:
        raise UploadValidationError(f"Repository has {file_count} files on main, exceeding {MAX_ZIP_FILES} file limit.")
    if total_bytes > MAX_ZIP_UNCOMPRESSED_BYTES:
        raise UploadValidationError(
            f"Repository size ({total_bytes // (1024 * 1024)} MB) exceeds {MAX_ZIP_UNCOMPRESSED_BYTES // (1024 * 1024)} MB limit."
        )

    cnt_proc = run_hardened_git(repo_dir, "rev-list", "--count", "main")
    commit_count = int(cnt_proc.stdout.decode("utf-8", "replace").strip() or "0") if cnt_proc.returncode == 0 else 0
    url_proc = run_hardened_git(repo_dir, "config", "--get", "remote.origin.url")
    remote_url = url_proc.stdout.decode("utf-8", "replace").strip() if url_proc.returncode == 0 else ""

    return {
        "commit_count": commit_count,
        "file_count": file_count,
        "size_bytes": total_bytes,
        "remote_url": remote_url,
    }


def ingest_repository_source(
    source_kind: str,
    repo_name: str,
    raw_bytes: Optional[bytes] = None,
    original_filename: str = "",
    local_folder_path: Optional[str] = None,
    point_branch_to_main: Optional[str] = None,
) -> Dict[str, Any]:
    """Safely ingest a repo from zip bytes, git bundle bytes, or readable local folder into a read-only clone."""
    ensure_data_dirs()
    slug = re.sub(r"[^a-z0-9-]+", "-", repo_name.lower()).strip("-") or "repo"

    with tempfile.TemporaryDirectory() as td:
        tmp_work = Path(td)
        if source_kind == "bundle":
            assert raw_bytes is not None
            blob_path, digest, sz = store_content_addressed_blob("repo_archive", original_filename or f"{slug}.bundle", raw_bytes)
            dest = REPOS_DIR / f"{digest}_{slug}"
            if not dest.exists():
                clone_tmp = tmp_work / "clone"
                # Allow local file bundle clone cleanly without remote protocol
                proc = subprocess.run(
                    ["git", "-c", "core.hooksPath=/dev/null", "-c", "safe.directory=*", "clone", "--no-recurse-submodules", "-q", str(blob_path), str(clone_tmp)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
                )
                if proc.returncode != 0:
                    raise UploadValidationError(f"Could not clone git bundle '{original_filename}': invalid bundle.")
                subprocess.run(["git", "-C", str(clone_tmp), "remote", "remove", "origin"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                stats = _validate_and_inspect_git_repo(clone_tmp, point_branch_to_main=point_branch_to_main)
                shutil.move(str(clone_tmp), str(dest))
                make_tree_readonly(dest)
            else:
                stats = _validate_and_inspect_git_repo(dest, point_branch_to_main=point_branch_to_main)
            return {"repo_name": slug, "stored_path": str(dest.resolve()), "sha256": digest, "blob_size": sz, **stats}

        if source_kind == "zip":
            assert raw_bytes is not None
            blob_path, digest, sz = store_content_addressed_blob("repo_archive", original_filename or f"{slug}.zip", raw_bytes)
            dest = REPOS_DIR / f"{digest}_{slug}"
            if not dest.exists():
                ext_dir = tmp_work / "unzipped"
                safe_extract_zip(blob_path, ext_dir)
                git_root = _find_git_root_in_extracted(ext_dir)
                clone_tmp = tmp_work / "clean_clone"
                proc = subprocess.run(
                    ["git", "-c", "core.hooksPath=/dev/null", "-c", "safe.directory=*", "clone", "--no-recurse-submodules", "-q", str(git_root), str(clone_tmp)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
                )
                if proc.returncode != 0:
                    raise UploadValidationError("Extracted ZIP is not a readable git repository.")
                subprocess.run(["git", "-C", str(clone_tmp), "remote", "remove", "origin"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                stats = _validate_and_inspect_git_repo(clone_tmp, point_branch_to_main=point_branch_to_main)
                shutil.move(str(clone_tmp), str(dest))
                make_tree_readonly(dest)
            else:
                stats = _validate_and_inspect_git_repo(dest, point_branch_to_main=point_branch_to_main)
            return {"repo_name": slug, "stored_path": str(dest.resolve()), "sha256": digest, "blob_size": sz, **stats}

        if source_kind == "local_path":
            if not local_folder_path or not os.path.isdir(local_folder_path) or os.path.islink(local_folder_path):
                raise UploadValidationError("Local folder path does not exist, is a symlink, or cannot be read.")
            src_real = Path(local_folder_path).resolve()
            # Clone cleanly (removing remotes and hooks) into content-addressed store
            clone_tmp = tmp_work / "local_clone"
            proc = subprocess.run(
                ["git", "-c", "core.hooksPath=/dev/null", "-c", "safe.directory=*", "clone", "--no-recurse-submodules", "-q", str(src_real), str(clone_tmp)],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
            )
            if proc.returncode != 0:
                raise UploadValidationError("Selected local folder is not a readable git repository.")
            subprocess.run(["git", "-C", str(clone_tmp), "remote", "remove", "origin"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            stats = _validate_and_inspect_git_repo(clone_tmp, point_branch_to_main=point_branch_to_main)
            # Hash latest commit + repo name for deterministic read-only storage
            head_sha = run_hardened_git(clone_tmp, "rev-parse", "main").stdout.decode("utf-8", "replace").strip() or "0"
            digest = sha256_bytes(f"{src_real}:{head_sha}".encode("utf-8"))
            dest = REPOS_DIR / f"{digest[:24]}_{slug}"
            if dest.exists():
                shutil.rmtree(dest, ignore_errors=True)
            shutil.move(str(clone_tmp), str(dest))
            make_tree_readonly(dest)
            return {"repo_name": slug, "stored_path": str(dest.resolve()), "sha256": digest, "blob_size": stats["size_bytes"], **stats}

    raise UploadValidationError(f"Unsupported repository source kind: {source_kind}")


def sanitize_engine_text(text: str, *, single_line: bool = False, max_chars: Optional[int] = None) -> Tuple[str, bool, Optional[str]]:
    """Strip ONLY disallowed control chars and enforce max length without trimming spaces or rewriting words."""
    limit = max_chars if max_chars is not None else (MAX_QUESTION_CHARS if single_line else MAX_TEXT_INPUT_CHARS)
    cleaned = text.replace("\x00", "")
    # Strip ASCII C0 control characters except \t and (for multi-line answers) \n
    if single_line:
        cleaned = cleaned.replace("\r", " ").replace("\n", " ")
        cleaned = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", cleaned)
    else:
        cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
        cleaned = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", cleaned)

    reasons: List[str] = []
    if cleaned != (text.replace("\r\n", "\n").replace("\r", "\n") if not single_line else text):
        if "\x00" in text or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text):
            reasons.append("control characters stripped")
        if single_line and ("\n" in text or "\r" in text):
            reasons.append("line breaks collapsed to single line for protocol compliance")

    if len(cleaned) > limit:
        cleaned = cleaned[:limit]
        reasons.append(f"text truncated to {limit:,} characters")

    changed = cleaned != text
    return cleaned, changed, ("; ".join(reasons) if reasons else None)
