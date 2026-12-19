"""Engine-format build result writer with deterministic truncation and failed-build null run fields."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

MAX_LOG_BYTES = 64 * 1024
_HEAD_BYTES = 32 * 1024
_TAIL_BYTES = 28 * 1024


def truncate_log_deterministic(raw: str, max_bytes: int = MAX_LOG_BYTES) -> str:
    """Deterministically keep head + tail when logs exceed max_bytes."""
    data = raw.encode("utf-8", errors="replace")
    if len(data) <= max_bytes:
        return raw
    head = data[:_HEAD_BYTES].decode("utf-8", errors="ignore")
    tail = data[-_TAIL_BYTES:].decode("utf-8", errors="ignore")
    dropped = len(data) - len(head.encode("utf-8")) - len(tail.encode("utf-8"))
    return f"{head}\n\n[... truncated {dropped} bytes deterministically ...]\n\n{tail}"


def write_build_result(
    *,
    out_dir: Path,
    repo_name: str,
    environment: str,
    build_command: str,
    build_exit_code: int,
    build_log_text: str,
    run_command: Optional[str] = None,
    run_exit_code: Optional[int] = None,
    run_output_text: Optional[str] = None,
) -> Dict[str, Any]:
    """Write logs deterministically and emit engine start() build_results contract."""
    repo_out = out_dir / repo_name
    repo_out.mkdir(parents=True, exist_ok=True)

    b_log_path = repo_out / "build.log"
    b_log_path.write_text(truncate_log_deterministic(build_log_text), encoding="utf-8")

    succeeded = build_exit_code == 0
    if not succeeded:
        # Mirror candidate_06: failed build MUST set run fields to None
        return {
            "repo": repo_name,
            "status": "failure",
            "environment": environment,
            "build_command": build_command,
            "build_exit_code": int(build_exit_code),
            "build_log_path": str(b_log_path.resolve()),
            "run_command": None,
            "run_exit_code": None,
            "run_output_path": None,
        }

    r_out_path = repo_out / "run_output.txt"
    r_out_path.write_text(truncate_log_deterministic(run_output_text or ""), encoding="utf-8")
    return {
        "repo": repo_name,
        "status": "success",
        "environment": environment,
        "build_command": build_command,
        "build_exit_code": 0,
        "build_log_path": str(b_log_path.resolve()),
        "run_command": run_command,
        "run_exit_code": int(run_exit_code if run_exit_code is not None else 0),
        "run_output_path": str(r_out_path.resolve()),
    }
