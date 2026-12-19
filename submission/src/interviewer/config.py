"""Centralized configuration, version metadata, resource/safety limits, and safe I/O helpers."""

import json
import os
import sys
from typing import Any, List, Optional, Tuple

__version__ = "1.0.0"
SCHEMA_VERSION = "1.0"

# Git execution safety flags & timeouts
HARDENED_GIT_FLAGS: Tuple[str, ...] = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "safe.directory=*",
    "-c", "protocol.allow=never",
    "-c", "core.fsmonitor=false",
    "-c", "core.pager=cat",
)
GIT_COMMAND_TIMEOUT_S = 10

# Resource caps per repository and interview session
MAX_FILES_PER_REPO = 5000
MAX_FILE_BYTES = 2 * 1024 * 1024  # 2 MiB per file
MAX_TOTAL_REPO_BYTES = 50 * 1024 * 1024  # 50 MiB cumulative per repository
MAX_PROJECTS_CAP = 6
MAX_TURNS_CAP = 10

# Execution time budgets (under harness limits: start <= 600s, methods <= 20s)
START_TIME_BUDGET_S = 480.0
METHOD_TIME_BUDGET_S = 15.0

# Threshold constants used by interviewer, verifier, and ranker
SEMANTIC_MATCH_THRESHOLD = 0.38
GENERIC_OVERLAP_THRESHOLD = 0.15
STRONG_KEY_COV_THRESHOLD = 0.45
STRONG_DISTINCT_FIDS_COV = 0.55
STRONG_MIN_UNIQUE_TOKENS = 4
BGE_COSINE_LOW = 0.64
BGE_COSINE_HIGH = 0.82
BGE_COSINE_SCALE = 0.85

BULK_FIRST_COMMIT_SHARE = 0.90
LATE_DOCSTRING_SHARE = 0.50
TEAM_SHAPE_THRESHOLD = 2
README_TRIVIA_THRESHOLD = 0.85

RANK_WEIGHT_JOB_FIT = 0.55
RANK_WEIGHT_OWNERSHIP = 0.30
RANK_WEIGHT_DEPTH = 0.15
PLAUSIBLE_NULL_AVG = 0.35

_SENSITIVE_LOG_KEYS = frozenset(
    {"raw_answer", "answer", "resume", "resume_text", "name", "email", "college", "school", "committer", "author_name"}
)


def hardened_git_cmd(repo_path: str, *args: str) -> List[str]:
    """Build a hardened git command disabling hooks, protocols, fsmonitor, and pagers."""
    return ["git", *HARDENED_GIT_FLAGS, "-C", repo_path, *args]


def resolve_default_git_ref(repo_path: str) -> str:
    """Resolve the repository's default branch ref (preferring main, then master, then HEAD)."""
    import subprocess

    for ref in ("refs/heads/main", "refs/heads/master"):
        try:
            res = subprocess.run(
                hardened_git_cmd(repo_path, "show-ref", "--verify", "--quiet", ref),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=GIT_COMMAND_TIMEOUT_S,
            )
            if res.returncode == 0:
                return ref.rsplit("/", 1)[-1]
        except Exception:
            continue
    return "HEAD"


def is_safe_rel_path(rel_path: str) -> bool:
    """Return True if a repository-relative path has no traversal, absolute prefix, or NUL bytes."""
    if not rel_path or "\0" in rel_path or rel_path.startswith("/") or "\\" in rel_path:
        return False
    parts = rel_path.split("/")
    return not any(seg in ("", ".", "..") for seg in parts)


def safe_read_host_file(
    path: str,
    allowed_root: Optional[str] = None,
    max_bytes: int = MAX_FILE_BYTES,
) -> bytes:
    """Read a host file while rejecting symlinks, directory escapes, and oversized files."""
    if not isinstance(path, str) or not path or "\0" in path:
        raise ValueError("invalid path")
    if os.path.islink(path):
        raise ValueError(f"symlink rejected: {path}")
    real_p = os.path.realpath(path)
    if allowed_root is not None:
        real_root = os.path.realpath(allowed_root)
        if real_p != real_root and not real_p.startswith(real_root + os.sep):
            raise ValueError(f"path traversal rejected outside root: {path}")
    with open(real_p, "rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        return data[:max_bytes]
    return data


def log_structured_event(event: str, **fields: Any) -> None:
    """Emit one deterministic non-PII structured JSON log line to stderr."""
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "version": __version__,
        "event": event,
    }
    for k in sorted(fields.keys()):
        if k.lower() in _SENSITIVE_LOG_KEYS:
            continue
        v = fields[k]
        if isinstance(v, (str, int, float, bool)) or v is None:
            payload[k] = round(v, 4) if isinstance(v, float) else v
        else:
            payload[k] = str(v)[:160]
    print(json.dumps(payload, sort_keys=True, ensure_ascii=True), file=sys.stderr, flush=True)
