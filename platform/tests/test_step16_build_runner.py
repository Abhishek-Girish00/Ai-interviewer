"""Step 16 tests: language detection, failed-build null run fields, truncation, and sandbox canaries."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PLATFORM_DIR = Path(__file__).resolve().parent.parent
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from build.detect import detect_language  # noqa: E402
from build.results import MAX_LOG_BYTES, truncate_log_deterministic, write_build_result  # noqa: E402
from build.runner import build_sandbox_command, detect_container_runtime, run_sandboxed_build  # noqa: E402


def test_detect_all_supported_languages(tmp_path: Path):
    fixtures = {
        "python": ("pyproject.toml", "[project]\nname='x'\n"),
        "node": ("package.json", "{}\n"),
        "java": ("pom.xml", "<project/>\n"),
        "cpp": ("CMakeLists.txt", "cmake_minimum_required(VERSION 3.20)\n"),
        "c": ("Makefile", "all:\n\tgcc main.c\n"),
        "go": ("go.mod", "module example.com/x\n"),
        "rust": ("Cargo.toml", "[package]\nname='x'\n"),
    }
    for lang, (fname, content) in fixtures.items():
        d = tmp_path / lang
        d.mkdir()
        (d / fname).write_text(content, encoding="utf-8")
        if lang == "c":
            (d / "main.c").write_text("int main(){return 0;}\n", encoding="utf-8")
        det = detect_language(d)
        assert det is not None and det.language == lang


def test_failed_build_matches_candidate_06_null_run_fields_and_truncates(tmp_path: Path):
    big = "A" * (MAX_LOG_BYTES + 2048) + "TAIL_MARKER"
    t1 = truncate_log_deterministic(big)
    t2 = truncate_log_deterministic(big)
    assert t1 == t2
    assert "truncated" in t1
    assert "TAIL_MARKER" in t1

    res = write_build_result(
        out_dir=tmp_path / "out",
        repo_name="broken-cpp",
        environment="container:gcc:13",
        build_command="cmake --build build",
        build_exit_code=2,
        build_log_text="fatal error: missing header",
        run_command="./app",
        run_exit_code=0,
        run_output_text="should be dropped",
    )
    assert res["status"] == "failure"
    assert res["build_exit_code"] == 2
    assert res["run_command"] is None
    assert res["run_exit_code"] is None
    assert res["run_output_path"] is None


def test_disabled_or_missing_runtime_never_runs_on_host(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("open('pwned', 'w').write('bad')\n", encoding="utf-8")
    assert run_sandboxed_build(repo_name="repo", repo_path=repo, out_dir=tmp_path / "out", enabled=False) is None
    assert not (repo / "pwned").exists()

    cmd = build_sandbox_command("docker", repo, "python:3.11-slim", "python3 -m compileall -q .")
    assert "--network" in cmd and "none" in cmd
    assert "--user" in cmd and "65534:65534" in cmd
    assert f"{repo.resolve()}:/src:ro" in cmd
    assert "--cpus=1.0" in cmd
    assert "--memory=512m" in cmd


def test_container_canary_if_docker_available(tmp_path: Path):
    rt = detect_container_runtime()
    if not rt:
        # Honest skip when Docker daemon is unavailable in sandbox
        return
    # Verify offline & host-read isolation if submission image exists
    chk = subprocess.run([rt, "image", "inspect", "submission"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if chk.returncode != 0:
        return
    secret = tmp_path / "host_secret.txt"
    secret.write_text("TOP_SECRET_VALUE", encoding="utf-8")
    repo = tmp_path / "canary"
    repo.mkdir()
    (repo / "test_canary.py").write_text(
        f"import os, socket\nassert not os.path.exists({str(secret)!r})\ntry:\n    socket.create_connection(('1.1.1.1', 443), timeout=1)\n    raise SystemExit(99)\nexcept OSError:\n    pass\n",
        encoding="utf-8",
    )
    cmd = build_sandbox_command(rt, repo, "submission", "python3 test_canary.py")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0
