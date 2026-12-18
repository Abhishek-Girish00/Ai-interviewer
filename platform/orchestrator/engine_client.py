"""Process-per-interview engine client speaking JSON lines with timeouts, locks, crash recovery, and replay."""

import copy
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .events import EventStore, canonical_hash

PLATFORM_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PLATFORM_ROOT.parent
SUBMISSION_ROOT = PROJECT_ROOT / "submission"

START_TIMEOUT_S = 600.0
RANK_TIMEOUT_S = 600.0
CALL_TIMEOUT_S = 20.0
EXIT_TIMEOUT_S = 10.0

_PATH_SCRUB_RE = re.compile(r"(/Users/[^\s\"':,]+|/private/[^\s\"':,]+)")
_SENSITIVE_LOG_KEYS = frozenset({
    "name", "real_name", "email", "college", "school", "location",
    "candidate_answer", "raw_answer", "answer", "resume", "resume_text",
    "portal_token", "token", "question_text",
})


class EngineError(RuntimeError):
    """Raised on engine subprocess failure, invalid JSON, or explicit error reply."""


class EngineTimeoutError(EngineError):
    """Raised when an engine method exceeds its protocol time budget."""


def redact_stderr(line: str) -> str:
    txt = line.rstrip("\r\n")
    txt = txt.replace(str(PLATFORM_ROOT), "<platform>")
    txt = txt.replace(str(SUBMISSION_ROOT), "<engine>")
    txt = txt.replace(str(PROJECT_ROOT), "<root>")
    return _PATH_SCRUB_RE.sub("<path>", txt)


def format_safe_log(event: str, **fields: Any) -> str:
    payload: Dict[str, Any] = {"ts": round(time.time(), 3), "event": event}
    for key in sorted(fields.keys()):
        if key.lower() in _SENSITIVE_LOG_KEYS:
            continue
        val = fields[key]
        if isinstance(val, (str, int, float, bool)) or val is None:
            payload[key] = round(val, 4) if isinstance(val, float) else val
        else:
            payload[key] = str(val)[:180]
    return json.dumps(payload, sort_keys=True, ensure_ascii=True)


def _translate_paths_for_docker(obj: Any, workspace_root: Path) -> Any:
    ws_res = str(workspace_root.resolve())
    ws_raw = str(workspace_root)
    if isinstance(obj, dict):
        return {k: _translate_paths_for_docker(v, workspace_root) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_translate_paths_for_docker(v, workspace_root) for v in obj]
    if isinstance(obj, str):
        for prefix in (ws_res, ws_raw):
            if obj == prefix:
                return "/data"
            if obj.startswith(prefix + os.sep):
                rel = obj[len(prefix) + len(os.sep):].replace(os.sep, "/")
                return f"/data/{rel}"
        return obj
    return obj


def _method_timeout(method: str) -> float:
    if method == "start":
        return START_TIMEOUT_S
    if method == "rank":
        return RANK_TIMEOUT_S
    return CALL_TIMEOUT_S


def _python_exe() -> str:
    plat_py = PLATFORM_ROOT / ".venv" / "bin" / "python"
    if plat_py.is_file():
        return str(plat_py)
    sub_py = SUBMISSION_ROOT / ".venv" / "bin" / "python"
    if sub_py.is_file():
        return str(sub_py)
    return shutil.which("python3.11") or sys.executable


class EngineProcess:
    """Single isolated subprocess per interview speaking JSON lines on stdin/stdout."""

    def __init__(
        self,
        *,
        interview_id: Optional[str] = None,
        engine_mode: str = "local",
        docker_image: str = "submission",
        workspace_root: Optional[Path] = None,
        no_model: bool = False,
        workers: int = 2,
        on_log: Optional[Callable[[str], None]] = None,
        cmd_override: Optional[List[str]] = None,
    ) -> None:
        self.interview_id = interview_id or "stateless"
        self.engine_mode = engine_mode
        self.docker_image = docker_image
        self.workspace_root = workspace_root
        self.no_model = no_model
        self.workers = max(1, min(8, int(workers)))
        self._on_log = on_log
        self._cmd_override = cmd_override

        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._stdout_q: "queue.Queue[Optional[str]]" = queue.Queue()
        self._stderr_tail: List[str] = []
        self._closed = False
        self.exit_code: Optional[int] = None
        self.exit_duration_s: Optional[float] = None
        self.engine_version: Optional[str] = None
        self.model_hash: Optional[str] = None

    def _build_command(self) -> Tuple[List[str], Dict[str, str], Optional[str]]:
        if self._cmd_override is not None:
            env = dict(os.environ)
            env["PYTHONHASHSEED"] = "0"
            return list(self._cmd_override), env, None

        if self.engine_mode == "docker":
            if self.workspace_root is None:
                raise EngineError("Docker mode requires workspace_root mount.")
            cmd = [
                "docker",
                "run",
                "--rm",
                "-i",
                "--network",
                "none",
                "--pull",
                "never",
                "-v",
                f"{self.workspace_root.resolve()}:/data:ro",
                "-e",
                "PYTHONHASHSEED=0",
                "-e",
                f"INTERVIEWER_NO_MODEL={'1' if self.no_model else '0'}",
                "-e",
                f"INTERVIEWER_WORKERS={self.workers}",
                self.docker_image,
            ]
            return cmd, dict(os.environ), str(self.workspace_root)

        env = dict(os.environ)
        env["PYTHONHASHSEED"] = "0"
        env["INTERVIEWER_NO_MODEL"] = "1" if self.no_model else "0"
        env["INTERVIEWER_WORKERS"] = str(self.workers)
        cmd = [_python_exe(), str(SUBMISSION_ROOT / "copilot.py")]
        return cmd, env, str(SUBMISSION_ROOT)

    def start_process(self) -> None:
        with self._lock:
            if self._proc is not None or self._closed:
                return
            cmd, env, cwd = self._build_command()
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                cwd=cwd,
                env=env,
            )
            threading.Thread(target=self._read_stdout, daemon=True).start()
            threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        try:
            for line in self._proc.stdout:
                self._stdout_q.put(line)
        except Exception:
            pass
        finally:
            self._stdout_q.put(None)

    def _read_stderr(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        try:
            for raw in self._proc.stderr:
                s = raw.strip()
                if "SHA256" in s and self.model_hash is None:
                    m = re.search(r"SHA256\s+([0-9a-fA-F]{12,64})", s)
                    if m:
                        self.model_hash = m.group(1)
                if s.startswith("{") and s.endswith("}"):
                    try:
                        obj = json.loads(s)
                        if isinstance(obj, dict) and obj.get("version"):
                            self.engine_version = str(obj["version"])
                    except Exception:
                        pass
                scrubbed = redact_stderr(raw)
                if scrubbed:
                    self._stderr_tail.append(scrubbed)
                    if len(self._stderr_tail) > 100:
                        self._stderr_tail = self._stderr_tail[-100:]
        except Exception:
            pass

    @property
    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and not self._closed

    def call(
        self,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        timeout: Optional[float] = None,
    ) -> Tuple[Dict[str, Any], float]:
        eff_timeout = timeout if timeout is not None else _method_timeout(method)
        with self._lock:
            if self._closed:
                raise EngineError("Engine process has already been closed.")
            if self._proc is None:
                self.start_process()
            assert self._proc is not None and self._proc.stdin is not None
            if self._proc.poll() is not None:
                raise EngineError(f"Engine process exited early (code={self._proc.returncode}).")

            req_params = copy.deepcopy(params or {})
            if self.engine_mode == "docker" and self.workspace_root is not None:
                req_params = _translate_paths_for_docker(req_params, self.workspace_root)

            line = json.dumps({"method": method, "params": req_params}, ensure_ascii=True)
            t0 = time.monotonic()
            try:
                self._proc.stdin.write(line + "\n")
                self._proc.stdin.flush()
            except Exception as exc:
                self.kill()
                raise EngineError(f"Failed writing to engine stdin: {exc}") from exc

            try:
                raw_reply = self._stdout_q.get(timeout=eff_timeout)
            except queue.Empty as exc:
                self.kill()
                raise EngineTimeoutError(
                    f"Engine method '{method}' exceeded timeout of {eff_timeout:.2f}s."
                ) from exc

            elapsed_ms = (time.monotonic() - t0) * 1000.0
            if raw_reply is None:
                rc = self._proc.poll()
                tail = " | ".join(self._stderr_tail[-5:])
                raise EngineError(f"Engine closed stdout unexpectedly (exit={rc}): {tail}".strip())

            try:
                parsed = json.loads(raw_reply)
            except Exception as exc:
                raise EngineError(f"Engine emitted non-JSON output: {raw_reply[:200]}") from exc

            if not isinstance(parsed, dict):
                raise EngineError("Engine reply must be a JSON object.")
            if parsed.get("error") is not None:
                raise EngineError(f"Engine error on '{method}': {parsed['error']}")
            if "result" not in parsed:
                raise EngineError(f"Engine reply missing 'result' on '{method}'.")

            if self._on_log is not None:
                self._on_log(
                    format_safe_log(
                        "engine_rpc",
                        interview_id=self.interview_id,
                        method=method,
                        elapsed_ms=elapsed_ms,
                    )
                )

            res = parsed["result"]
            if not isinstance(res, dict):
                raise EngineError(f"Engine result on '{method}' is not an object.")
            return res, elapsed_ms

    def close(self, timeout: float = EXIT_TIMEOUT_S) -> int:
        with self._lock:
            self._closed = True
            proc = self._proc
            self._proc = None
        if proc is None:
            return 0
        t0 = time.monotonic()
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            rc = proc.wait(timeout=timeout)
            self.exit_code = rc
            self.exit_duration_s = round(time.monotonic() - t0, 4)
            return rc
        except subprocess.TimeoutExpired as exc:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2.0)
            self.exit_code = -9
            self.exit_duration_s = round(time.monotonic() - t0, 4)
            raise EngineTimeoutError(
                f"Engine did not exit within {timeout:.1f}s after closing stdin."
            ) from exc

    def kill(self) -> None:
        with self._lock:
            self._closed = True
            proc = self._proc
            self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.kill()
            self.exit_code = proc.wait(timeout=2.0)
        except Exception:
            pass


class EngineCoordinator:
    """High-level per-interview process manager backed by EventStore for recovery & exact replay."""

    def __init__(self, event_store: EventStore, *, no_model: bool = False, workers: int = 2) -> None:
        self.events = event_store
        self.no_model = no_model
        self.workers = workers
        self._lock = threading.RLock()
        self._procs: Dict[str, EngineProcess] = {}
        self._iv_locks: Dict[str, threading.RLock] = {}
        self.logs: List[str] = []

    def _log(self, msg: str) -> None:
        with self._lock:
            self.logs.append(msg)

    def _get_iv_lock(self, interview_id: str) -> threading.RLock:
        with self._lock:
            if interview_id not in self._iv_locks:
                self._iv_locks[interview_id] = threading.RLock()
            return self._iv_locks[interview_id]

    def call_method(
        self,
        interview_id: str,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        origin: str = "engine",
        workspace_root: Optional[Path] = None,
        engine_mode: str = "local",
    ) -> Dict[str, Any]:
        iv_lock = self._get_iv_lock(interview_id)
        with iv_lock:
            proc = self._procs.get(interview_id)
            if proc is None or not proc.is_alive:
                if method == "start":
                    proc = EngineProcess(
                        interview_id=interview_id,
                        engine_mode=engine_mode,
                        workspace_root=workspace_root,
                        no_model=self.no_model,
                        workers=self.workers,
                        on_log=self._log,
                    )
                    proc.start_process()
                    self._procs[interview_id] = proc
                else:
                    proc = self.recover_process(
                        interview_id,
                        workspace_root=workspace_root,
                        engine_mode=engine_mode,
                    )

            reply, elapsed_ms = proc.call(method, params or {})
            self.events.append(interview_id, method, params or {}, reply, elapsed_ms, origin=origin)
            if method == "report":
                proc.close(timeout=EXIT_TIMEOUT_S)
                self._procs.pop(interview_id, None)
            return reply

    def recover_process(
        self,
        interview_id: str,
        *,
        workspace_root: Optional[Path] = None,
        engine_mode: str = "local",
    ) -> EngineProcess:
        """Rebuild live process state by replaying previously persisted events from SQLite."""
        history = self.events.list_events(interview_id)
        if not history or history[0]["method"] != "start":
            raise EngineError(f"Cannot recover '{interview_id}': missing initial start event.")

        existing = self._procs.pop(interview_id, None)
        if existing is not None:
            existing.kill()

        proc = EngineProcess(
            interview_id=interview_id,
            engine_mode=engine_mode,
            workspace_root=workspace_root,
            no_model=self.no_model,
            workers=self.workers,
            on_log=self._log,
        )
        proc.start_process()
        for ev in history:
            if ev["method"] in ("start", "suggest", "asked", "record", "notes"):
                proc.call(ev["method"], ev["request"])
        self._procs[interview_id] = proc
        return proc

    def kill_interview(self, interview_id: str) -> None:
        with self._lock:
            proc = self._procs.pop(interview_id, None)
        if proc is not None:
            proc.kill()

    def close_interview(self, interview_id: str) -> None:
        """Gracefully close an idle engine subprocess while retaining its EventStore history for replay."""
        with self._lock:
            proc = self._procs.pop(interview_id, None)
        if proc is not None:
            proc.close(timeout=EXIT_TIMEOUT_S)

    def run_rank(
        self,
        *,
        job_description: Dict[str, str],
        reports: List[Dict[str, Any]],
        workspace_root: Optional[Path] = None,
        engine_mode: str = "local",
    ) -> Dict[str, Any]:
        proc = EngineProcess(
            interview_id=f"rank_{int(time.time())}",
            engine_mode=engine_mode,
            workspace_root=workspace_root,
            no_model=self.no_model,
            workers=self.workers,
            on_log=self._log,
        )
        try:
            proc.start_process()
            reply, _ = proc.call("rank", {"job_description": job_description, "reports": reports})
            return reply
        finally:
            proc.close(timeout=EXIT_TIMEOUT_S)

    def replay(self, interview_id: str) -> Dict[str, Any]:
        """Rebuild a clean engine process from stored events and verify every reply matches identically."""
        history = self.events.list_events(interview_id)
        if not history:
            raise EngineError(f"No events stored for '{interview_id}'.")

        proc = EngineProcess(
            interview_id=f"replay_{interview_id}",
            no_model=self.no_model,
            workers=self.workers,
            on_log=self._log,
        )
        diffs: List[Dict[str, Any]] = []
        try:
            proc.start_process()
            for ev in history:
                actual, _ = proc.call(ev["method"], ev["request"])
                exp_h = canonical_hash(ev["reply"])
                act_h = canonical_hash(actual)
                if exp_h != act_h:
                    diffs.append({
                        "sequence_number": ev["sequence_number"],
                        "method": ev["method"],
                        "expected_hash": exp_h,
                        "actual_hash": act_h,
                    })
        finally:
            proc.close(timeout=EXIT_TIMEOUT_S)

        return {
            "interview_id": interview_id,
            "status": "identical" if not diffs else "diverged",
            "identical": len(diffs) == 0,
            "event_count": len(history),
            "diffs": diffs,
            "checksum": canonical_hash(history),
        }
