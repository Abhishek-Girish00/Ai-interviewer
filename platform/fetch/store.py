"""Content-addressed read-only repository store (repo_store/<host>/<owner>/<repo>@<head_sha>) with index."""

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlparse

HARDENED_GIT_FLAGS = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "protocol.allow=never",
    "-c", "core.fsmonitor=false",
    "-c", "core.symlinks=false",
    "-c", "core.pager=cat",
    "-c", "safe.directory=*",
)

_TECH_WORDS_RE = re.compile(r"[a-z0-9][a-z0-9+#._-]{1,}", re.IGNORECASE)


@dataclass(frozen=True)
class StoredRepo:
    normalized_url: str
    host: str
    owner: str
    repo: str
    head_sha: str
    original_branch: str
    path: str
    readme_title: str
    tech_tokens: List[str]


def _make_tree_readonly(root: Path) -> None:
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            p = Path(dirpath) / fn
            if not p.is_symlink():
                try:
                    os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
                except OSError:
                    pass
    for dirpath, _dirnames, _filenames in os.walk(root, topdown=False):
        try:
            os.chmod(dirpath, stat.S_IRUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
        except OSError:
            pass


def make_tree_writable(root: Path) -> None:
    """Restore owner write bits cleanly if tearing down temporary test stores."""
    for dirpath, _dirnames, _filenames in os.walk(root):
        try:
            os.chmod(dirpath, 0o755)
        except OSError:
            pass
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            try:
                os.chmod(Path(dirpath) / fn, 0o644)
            except OSError:
                pass


def parse_normalized_url(url: str) -> tuple[str, str, str]:
    parsed = urlparse(url if "://" in url else f"https://{url}")
    host = (parsed.netloc or "gitforge.example").lower().removeprefix("www.")
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(parts) < 2:
        raise ValueError(f"Repository URL must contain owner/repo: {url}")
    owner = parts[0]
    repo = parts[1].removesuffix(".git")
    return host, owner, repo


def _extract_repo_signals(repo_dir: Path) -> tuple[str, List[str]]:
    readme_title = ""
    tokens: set[str] = set()
    for cand in ("README.md", "readme.md", "README.txt", "README"):
        rp = repo_dir / cand
        if rp.is_file() and not rp.is_symlink():
            txt = rp.read_text(encoding="utf-8", errors="replace")[:8000]
            for ln in txt.splitlines():
                if ln.strip():
                    readme_title = ln.strip().lstrip("# ").strip()
                    break
            tokens.update(m.group(0).lower() for m in _TECH_WORDS_RE.finditer(txt))
            break
    for manifest in ("package.json", "requirements.txt", "pyproject.toml", "go.mod", "Cargo.toml", "pom.xml", "CMakeLists.txt", "Makefile"):
        mp = repo_dir / manifest
        if mp.is_file() and not mp.is_symlink():
            mtxt = mp.read_text(encoding="utf-8", errors="replace")[:8000]
            tokens.update(m.group(0).lower() for m in _TECH_WORDS_RE.finditer(mtxt))
    # Also include extensions seen on tracked files
    for p in repo_dir.rglob("*"):
        if ".git" in p.parts:
            continue
        if p.is_file() and p.suffix:
            ext = p.suffix.lower()
            ext_map = {
                ".py": "python", ".js": "javascript", ".ts": "typescript",
                ".java": "java", ".go": "go", ".rs": "rust",
                ".cpp": "c++", ".c": "c", ".sql": "sql", ".html": "html",
            }
            if ext in ext_map:
                tokens.add(ext_map[ext])
    return readme_title, sorted(tokens)[:200]


class RepoStore:
    """Offline-first content-addressed repository store on local disk."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_path = self.root / "index.json"
        if not self.index_path.is_file():
            self.index_path.write_text(json.dumps({"repos": []}, indent=2), encoding="utf-8")

    def _load_index(self) -> List[Dict[str, Any]]:
        data = json.loads(self.index_path.read_text(encoding="utf-8"))
        return list(data.get("repos") or [])

    def _save_index(self, rows: List[Dict[str, Any]]) -> None:
        self.index_path.write_text(json.dumps({"repos": rows}, sort_keys=True, indent=2), encoding="utf-8")

    def _normalize_repo_dir(self, repo_dir: Path) -> tuple[str, str]:
        subprocess.run(["git", *HARDENED_GIT_FLAGS, "-C", str(repo_dir), "remote", "remove", "origin"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        head_ref = subprocess.run(["git", *HARDENED_GIT_FLAGS, "-C", str(repo_dir), "symbolic-ref", "--short", "HEAD"], capture_output=True, text=True, check=False)
        orig_branch = head_ref.stdout.strip() or "main"
        has_main = subprocess.run(["git", *HARDENED_GIT_FLAGS, "-C", str(repo_dir), "show-ref", "--verify", "refs/heads/main"], capture_output=True, check=False)
        if has_main.returncode != 0:
            subprocess.run(["git", *HARDENED_GIT_FLAGS, "-C", str(repo_dir), "branch", "-f", "main", "HEAD"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["git", *HARDENED_GIT_FLAGS, "-C", str(repo_dir), "checkout", "-q", "main"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Strip tags cleanly
        tags_proc = subprocess.run(["git", *HARDENED_GIT_FLAGS, "-C", str(repo_dir), "tag", "-l"], capture_output=True, text=True, check=False)
        for tag in tags_proc.stdout.splitlines():
            if tag.strip():
                subprocess.run(["git", *HARDENED_GIT_FLAGS, "-C", str(repo_dir), "tag", "-d", tag.strip()], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sha_proc = subprocess.run(["git", *HARDENED_GIT_FLAGS, "-C", str(repo_dir), "rev-parse", "main"], capture_output=True, text=True, check=True)
        return orig_branch, sha_proc.stdout.strip()

    def store_working_clone(self, src_clone: Path, url: str) -> StoredRepo:
        """Normalize a clean local clone into <host>/<owner>/<repo>@<head_sha> with read-only permissions."""
        host, owner, repo = parse_normalized_url(url)
        norm_url = f"https://{host}/{owner}/{repo}"
        orig_branch, head_sha = self._normalize_repo_dir(src_clone)
        dest = self.root / host / owner / f"{repo}@{head_sha}"
        readme_title, tech_tokens = _extract_repo_signals(src_clone)

        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src_clone), str(dest))
            _make_tree_readonly(dest)

        entry = StoredRepo(
            normalized_url=norm_url,
            host=host,
            owner=owner,
            repo=repo,
            head_sha=head_sha,
            original_branch=orig_branch,
            path=str(dest),
            readme_title=readme_title,
            tech_tokens=tech_tokens,
        )
        rows = self._load_index()
        rows = [r for r in rows if not (r.get("normalized_url") == norm_url and r.get("head_sha") == head_sha)]
        rows.append(asdict(entry))
        rows.sort(key=lambda r: (str(r.get("normalized_url")), str(r.get("head_sha"))))
        self._save_index(rows)
        return entry

    def seed_bundle(self, bundle_path: Path, url: str) -> StoredRepo:
        """Clone a local git bundle safely and store it in the offline mirror."""
        with tempfile.TemporaryDirectory() as td:
            clone_dir = Path(td) / "clone"
            proc = subprocess.run(
                ["git", "-c", "core.hooksPath=/dev/null", "-c", "safe.directory=*", "clone", "--no-recurse-submodules", "-q", str(bundle_path), str(clone_dir)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"Failed to clone bundle '{bundle_path}': {proc.stderr}")
            return self.store_working_clone(clone_dir, url)

    def lookup_url(self, url: str) -> Optional[StoredRepo]:
        host, owner, repo = parse_normalized_url(url)
        norm_url = f"https://{host}/{owner}/{repo}"
        for r in self._load_index():
            if r.get("normalized_url") == norm_url and Path(str(r.get("path", ""))).is_dir():
                return StoredRepo(**r)
        return None

    def list_all(self) -> List[StoredRepo]:
        return [StoredRepo(**r) for r in self._load_index() if Path(str(r.get("path", ""))).is_dir()]


def seed_sample_bundles(store: RepoStore, starter_kit_dir: Path, sample_ids: Sequence[int] = (1, 2, 3, 4, 5, 6)) -> List[StoredRepo]:
    """Load starter-kit candidate git bundles into the offline mirror cleanly."""
    seeded: List[StoredRepo] = []
    for i in sample_ids:
        cdir = starter_kit_dir / "candidates" / f"candidate_{i:02d}"
        cj = json.loads((cdir / "candidate.json").read_text(encoding="utf-8"))
        for r in cj.get("repos") or []:
            bfile = cdir / str(r["bundle"])
            if bfile.is_file():
                seeded.append(store.seed_bundle(bfile, str(r["url"])))
    return seeded
