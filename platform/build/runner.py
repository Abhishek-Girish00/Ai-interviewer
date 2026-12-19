"""Container-only sandboxed build runner (never executes candidate code on the host)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from .detect import detect_language
from .results import write_build_result

DEFAULT_TIMEOUT_S = 60
DEFAULT_CPUS = "1.0"
DEFAULT_MEMORY = "512m"
DEFAULT_PIDS_LIMIT = "128"
NON_ROOT_UID_GID = "65534:65534"


def detect_container_runtime() -> Optional[str]:
    """Return 'docker' or 'podman' if installed and responding, otherwise None."""
    for candidate in ("docker", "podman"):
        binary = shutil.which(candidate)
        if not binary:
            continue
        try:
            proc = subprocess.run(
                [binary, "info"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            if proc.returncode == 0:
                return binary
        except Exception:
            continue
    return None


def build_sandbox_command(
    runtime_bin: str,
    repo_path: Path,
    image: str,
    shell_cmd: str,
    *,
    cpus: str = DEFAULT_CPUS,
    memory: str = DEFAULT_MEMORY,
    pids_limit: str = DEFAULT_PIDS_LIMIT,
) -> List[str]:
    """Construct locked-down offline container invocation (RO source mount -> tmp writable copy)."""
    wrapped = f"mkdir -p /tmp/work && cp -r /src/. /tmp/work/ && cd /tmp/work && {shell_cmd}"
    return [
        runtime_bin,
        "run",
        "--rm",
        "--network",
        "none",
        "--pull",
        "never",
        "--user",
        NON_ROOT_UID_GID,
        f"--cpus={cpus}",
        f"--memory={memory}",
        f"--pids-limit={pids_limit}",
        "-e",
        "HOME=/tmp",
        "-v",
        f"{repo_path.resolve()}:/src:ro",
        image,
        "sh",
        "-c",
        wrapped,
    ]


def run_sandboxed_build(
    *,
    repo_name: str,
    repo_path: Path,
    out_dir: Path,
    enabled: bool = False,
    runtime_bin: Optional[str] = None,
    image_override: Optional[str] = None,
    timeout_s: int = DEFAULT_TIMEOUT_S,
) -> Optional[Dict[str, Any]]:
    """Run build & test inside an isolated offline container; return None ('unknown') if unavailable/disabled."""
    if not enabled:
        return None
    rt = runtime_bin or detect_container_runtime()
    if not rt:
        # Strict safety guarantee: NEVER execute candidate code on the host.
        return None
    detected = detect_language(repo_path)
    if detected is None:
        return None

    image = image_override or detected.image
    b_cmd = build_sandbox_command(rt, repo_path, image, detected.build_command)
    try:
        b_proc = subprocess.run(
            b_cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        b_log = (b_proc.stdout or "") + ("\n" + b_proc.stderr if b_proc.stderr else "")
        b_rc = int(b_proc.returncode)
    except subprocess.TimeoutExpired:
        b_log = f"Sandboxed build timed out after {timeout_s}s."
        b_rc = 124

    if b_rc != 0:
        return write_build_result(
            out_dir=out_dir,
            repo_name=repo_name,
            environment=f"container:{image} (--network none, non-root)",
            build_command=detected.build_command,
            build_exit_code=b_rc,
            build_log_text=b_log,
        )

    r_cmd = build_sandbox_command(rt, repo_path, image, detected.run_command)
    try:
        r_proc = subprocess.run(
            r_cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        r_out = (r_proc.stdout or "") + ("\n" + r_proc.stderr if r_proc.stderr else "")
        r_rc = int(r_proc.returncode)
    except subprocess.TimeoutExpired:
        r_out = f"Sandboxed run timed out after {timeout_s}s."
        r_rc = 124

    return write_build_result(
        out_dir=out_dir,
        repo_name=repo_name,
        environment=f"container:{image} (--network none, non-root)",
        build_command=detected.build_command,
        build_exit_code=0,
        build_log_text=b_log,
        run_command=detected.run_command,
        run_exit_code=r_rc,
        run_output_text=r_out,
    )
