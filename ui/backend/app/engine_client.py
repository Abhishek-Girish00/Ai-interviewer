"""Process-per-interview client for the unmodified AI Interviewer engine."""

import copy
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    CALL_TIMEOUT_S,
    DATA_DIR,
    EXIT_TIMEOUT_S,
    MAX_CONCURRENT_INTERVIEWS,
    PROJECT_ROOT,
    RANK_TIMEOUT_S,
    START_TIMEOUT_S,
    SUBMISSION_ROOT,
    WORKSPACES_DIR,
    write_ui_log,
)
from .db import get_conn, get_events


class EngineError(RuntimeError):
    """Raised when the engine process fails, crashes, or returns a protocol error."""


class EngineTimeoutError(EngineError):
    """Raised when an engine method exceeds its hard wall-clock timeout."""


class EngineProtocolError(EngineError):
    """Raised when the engine emits invalid JSON or violates protocol schema."""


_PATH_SCRUB_RE = re.compile(r"(/Users/[^\s\"':,]+|/private/[^\s\"':,]+)")


def _redact_stderr_line(line: str) -> str:
    text = line.rstrip("\r\n")
    text = text.replace(str(DATA_DIR), "<data>")
    text = text.replace(str(SUBMISSION_ROOT), "<engine>")
    text = text.replace(str(PROJECT_ROOT), "<project>")
    return _PATH_SCRUB_RE.sub("<path>", text)


def _translate_paths_for_docker(obj: Any, workspace_root: Path) -> Any:
    """Recursively map host paths under workspace_root to /data inside Docker."""
    ws_resolved = str(workspace_root.resolve())
    ws_raw = str(workspace_root)
    if isinstance(obj, dict):
        return {k: _translate_paths_for_docker(v, workspace_root) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_translate_paths_for_docker(v, workspace_root) for v in obj]
    if isinstance(obj, str):
        for prefix in (ws_resolved, ws_raw):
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


def _engine_python_executable() -> str:
    venv_py = SUBMISSION_ROOT / ".venv" / "bin" / "python"
    if venv_py.exists():
        return str(venv_py)
    return shutil.which("python3.11") or shutil.which("python3") or "python3"


def canonical_json_hash(obj: Any) -> str:
    encoded = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class EngineProcess:
    """Isolated single subprocess speaking JSON-lines to submission/copilot.py."""

    def __init__(
        self,
        *,
        interview_id: Optional[str] = None,
        engine_mode: str = "local",
        docker_image: str = "submission",
        workspace_root: Optional[Path] = None,
        no_model: bool = False,
        workers: int = 2,
        on_stderr: Optional[Any] = None,
    ) -> None:
        self.interview_id = interview_id
        self.engine_mode = engine_mode
        self.docker_image = docker_image
        self.workspace_root = workspace_root
        self.no_model = no_model
        self.workers = max(1, min(8, int(workers)))
        self._on_stderr = on_stderr

        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._stdout_q: "queue.Queue[Optional[str]]" = queue.Queue()
        self._stderr_tail: List[str] = []
        self._closed = False
        self._cancelled = False
        self.engine_version: Optional[str] = None
        self.schema_version: Optional[str] = None
        self.model_hash: Optional[str] = None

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
            threading.Thread(target=self._read_stdout_loop, daemon=True).start()
            threading.Thread(target=self._read_stderr_loop, daemon=True).start()

    def _build_command(self) -> Tuple[List[str], Dict[str, str], Optional[str]]:
        if self.engine_mode == "docker":
            if not self.workspace_root:
                raise EngineError("Docker engine mode requires an isolated workspace_root.")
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
        cmd = [_engine_python_executable(), str(SUBMISSION_ROOT / "copilot.py")]
        return cmd, env, str(SUBMISSION_ROOT)

    def _read_stdout_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        try:
            for line in self._proc.stdout:
                self._stdout_q.put(line)
        except Exception:
            pass
        finally:
            self._stdout_q.put(None)

    def _read_stderr_loop(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        try:
            for raw in self._proc.stderr:
                self._parse_stderr_metadata(raw)
                scrubbed = _redact_stderr_line(raw)
                if scrubbed:
                    self._stderr_tail.append(scrubbed)
                    if len(self._stderr_tail) > 100:
                        self._stderr_tail = self._stderr_tail[-100:]
                    if self._on_stderr is not None:
                        try:
                            self._on_stderr(scrubbed)
                        except Exception:
                            pass
        except Exception:
            pass

    def _parse_stderr_metadata(self, raw: str) -> None:
        stripped = raw.strip()
        if "SHA256" in stripped and self.model_hash is None:
            m = re.search(r"SHA256\s+([0-9a-fA-F]{12,64})", stripped)
            if m:
                self.model_hash = m.group(1)
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                obj = json.loads(stripped)
            except Exception:
                return
            if isinstance(obj, dict):
                if obj.get("version"):
                    self.engine_version = str(obj["version"])
                if obj.get("schema_version"):
                    self.schema_version = str(obj["schema_version"])
                if obj.get("model_hash"):
                    self.model_hash = str(obj["model_hash"])

    @property
    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and not self._closed

    @property
    def stderr_tail(self) -> List[str]:
        return list(self._stderr_tail[-25:])

    def cancel(self) -> None:
        self._cancelled = True
        self.force_kill()

    def call(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: Optional[float] = None) -> Tuple[Any, float]:
        """Serialize one JSON-line request and wait up to protocol timeout."""
        effective_timeout = timeout if timeout is not None else _method_timeout(method)
        with self._lock:
            if self._closed or self._cancelled:
                raise EngineError("Engine process was closed or cancelled.")
            if self._proc is None:
                self.start_process()
            assert self._proc is not None and self._proc.stdin is not None
            if self._proc.poll() is not None:
                raise EngineError(f"Engine exited prematurely with code {self._proc.returncode}")

            payload_params = copy.deepcopy(params or {})
            if self.engine_mode == "docker" and self.workspace_root is not None:
                payload_params = _translate_paths_for_docker(payload_params, self.workspace_root)

            req_line = json.dumps({"method": method, "params": payload_params}, ensure_ascii=True)
            t0 = time.monotonic()
            try:
                self._proc.stdin.write(req_line + "\n")
                self._proc.stdin.flush()
            except Exception as exc:
                self.force_kill()
                raise EngineError(f"Failed writing to engine stdin: {exc}") from exc

            try:
                raw_line = self._stdout_q.get(timeout=effective_timeout)
            except queue.Empty as exc:
                self.force_kill()
                raise EngineTimeoutError(
                    f"Engine method '{method}' timed out after {effective_timeout:.1f}s."
                ) from exc

            elapsed_ms = (time.monotonic() - t0) * 1000.0
            if self._cancelled:
                raise EngineError("Engine call cancelled by operator.")
            if raw_line is None:
                rc = self._proc.poll()
                tail = " | ".join(self._stderr_tail[-5:])
                raise EngineError(f"Engine closed stdout (exit={rc}). {tail}".strip())

            try:
                parsed = json.loads(raw_line)
            except Exception as exc:
                raise EngineProtocolError(f"Engine returned non-JSON stdout: {raw_line[:200]}") from exc

            if not isinstance(parsed, dict):
                raise EngineProtocolError("Engine stdout reply was not a JSON object.")
            if "error" in parsed and parsed["error"] is not None:
                err = parsed["error"]
                raise EngineError(f"Engine error in '{method}': {err}")
            if "result" not in parsed:
                raise EngineProtocolError(f"Engine reply missing 'result' key in '{method}'.")

            write_ui_log(
                "engine_call",
                interview_id=self.interview_id or "stateless",
                method=method,
                engine_mode=self.engine_mode,
                elapsed_ms=elapsed_ms,
            )
            return parsed["result"], elapsed_ms

    def close(self, graceful_timeout: float = EXIT_TIMEOUT_S) -> Optional[int]:
        """Close stdin to request clean engine exit; kill if it fails within EXIT_TIMEOUT_S."""
        with self._lock:
            self._closed = True
            proc = self._proc
            self._proc = None
        if proc is None:
            return None
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            return proc.wait(timeout=graceful_timeout)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                return proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                return proc.wait(timeout=2.0)

    def force_kill(self) -> None:
        proc = self._proc
        self._closed = True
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
            proc.wait(timeout=2.0)
        except Exception:
            pass


class EngineManager:
    """Manages active per-interview processes, concurrency cap, SSE listeners, and exact replay."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._processes: Dict[str, EngineProcess] = {}
        self._interview_locks: Dict[str, threading.RLock] = {}
        self._slots = threading.Semaphore(MAX_CONCURRENT_INTERVIEWS)
        self._held_slots: set[str] = set()
        self._subscribers: Dict[str, List[queue.Queue]] = {}

    def get_interview_lock(self, interview_id: str) -> threading.RLock:
        with self._lock:
            if interview_id not in self._interview_locks:
                self._interview_locks[interview_id] = threading.RLock()
            return self._interview_locks[interview_id]

    def subscribe(self, interview_id: str) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=200)
        with self._lock:
            self._subscribers.setdefault(interview_id, []).append(q)
        return q

    def unsubscribe(self, interview_id: str, q: queue.Queue) -> None:
        with self._lock:
            subs = self._subscribers.get(interview_id, [])
            if q in subs:
                subs.remove(q)

    def publish(self, interview_id: str, event_name: str, data: Dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers.get(interview_id, []))
        msg = {"event": event_name, "data": data}
        for q in subs:
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass

    def acquire_slot(self, interview_id: str, timeout: float = 2.0) -> None:
        with self._lock:
            if interview_id in self._held_slots:
                return
        ok = self._slots.acquire(timeout=timeout)
        if not ok:
            raise EngineError(
                f"Maximum concurrent active interviews ({MAX_CONCURRENT_INTERVIEWS}) reached. "
                "Finish or cancel an active interview first."
            )
        with self._lock:
            self._held_slots.add(interview_id)

    def release_slot(self, interview_id: str) -> None:
        with self._lock:
            if interview_id in self._held_slots:
                self._held_slots.remove(interview_id)
                self._slots.release()

    def create_process(
        self,
        interview_id: str,
        *,
        engine_mode: str,
        docker_image: str,
        workspace_root: Path,
        no_model: bool,
        workers: int,
    ) -> EngineProcess:
        self.acquire_slot(interview_id)
        existing = self.get_process(interview_id)
        if existing is not None:
            existing.force_kill()

        def on_stderr(line: str) -> None:
            self.publish(interview_id, "stderr", {"line": line, "ts": round(time.time(), 2)})

        proc = EngineProcess(
            interview_id=interview_id,
            engine_mode=engine_mode,
            docker_image=docker_image,
            workspace_root=workspace_root,
            no_model=no_model,
            workers=workers,
            on_stderr=on_stderr,
        )
        proc.start_process()
        with self._lock:
            self._processes[interview_id] = proc
        return proc

    def get_process(self, interview_id: str) -> Optional[EngineProcess]:
        with self._lock:
            return self._processes.get(interview_id)

    def close_interview(self, interview_id: str, graceful: bool = True) -> None:
        with self._lock:
            proc = self._processes.pop(interview_id, None)
        if proc is not None:
            if graceful:
                proc.close()
            else:
                proc.cancel()
        self.release_slot(interview_id)

    def shutdown_all(self) -> None:
        with self._lock:
            ids = list(self._processes.keys())
        for iid in ids:
            self.close_interview(iid, graceful=False)

    def ensure_live_process(
        self,
        interview_id: str,
        *,
        no_model: bool = False,
        workers: int = 2,
        docker_image: str = "submission",
    ) -> EngineProcess:
        """Return live engine process, or rebuild it cleanly by replaying recorded events."""
        proc = self.get_process(interview_id)
        if proc is not None and proc.is_alive:
            return proc

        with get_conn() as conn:
            row = conn.execute("SELECT * FROM interviews WHERE id = ?", (interview_id,)).fetchone()
            if row is None:
                raise EngineError(f"Interview '{interview_id}' not found.")
            events = get_events(conn, interview_id)
            start_params = json.loads(row["start_params_json"] or "{}")
            engine_mode = row["engine_mode"]

        if not events or events[0]["type"] != "start":
            raise EngineError(f"Interview '{interview_id}' has not completed start yet.")

        workspace_root = WORKSPACES_DIR / interview_id
        rebuilt = self.create_process(
            interview_id,
            engine_mode=engine_mode,
            docker_image=docker_image,
            workspace_root=workspace_root,
            no_model=no_model,
            workers=workers,
        )
        try:
            for ev in events:
                etype = ev["type"]
                if etype in ("start", "suggest", "asked", "record", "notes"):
                    rebuilt.call(etype, ev["request"])
        except Exception:
            self.close_interview(interview_id, graceful=False)
            raise
        return rebuilt

    def replay_interview(
        self,
        interview_id: str,
        *,
        no_model: bool = False,
        workers: int = 2,
        docker_image: str = "submission",
    ) -> Dict[str, Any]:
        """Replay recorded event log on a brand-new isolated engine process and check determinism."""
        with get_conn() as conn:
            row = conn.execute("SELECT * FROM interviews WHERE id = ?", (interview_id,)).fetchone()
            if row is None:
                raise EngineError(f"Interview '{interview_id}' not found.")
            events = get_events(conn, interview_id)
            engine_mode = row["engine_mode"]

        if not events:
            raise EngineError("No recorded events found for this interview.")

        workspace_root = WORKSPACES_DIR / interview_id
        proc = EngineProcess(
            interview_id=f"replay_{interview_id}",
            engine_mode=engine_mode,
            docker_image=docker_image,
            workspace_root=workspace_root,
            no_model=no_model,
            workers=workers,
        )
        diffs: List[Dict[str, Any]] = []
        replayed_replies: List[Dict[str, Any]] = []
        try:
            proc.start_process()
            for ev in events:
                etype = ev["type"]
                req = ev["request"]
                expected_reply = ev["reply"]
                actual_reply, elapsed_ms = proc.call(etype, req)
                replayed_replies.append({
                    "sequence_number": ev["sequence_number"],
                    "type": etype,
                    "elapsed_ms": round(elapsed_ms, 2),
                })
                exp_hash = canonical_json_hash(expected_reply)
                act_hash = canonical_json_hash(actual_reply)
                if exp_hash != act_hash:
                    diffs.append({
                        "sequence_number": ev["sequence_number"],
                        "type": etype,
                        "expected_hash": exp_hash,
                        "actual_hash": act_hash,
                        "expected": expected_reply,
                        "actual": actual_reply,
                    })
        finally:
            proc.close()

        transcript_events = [
            {"sequence_number": ev["sequence_number"], "type": ev["type"], "request": ev["request"], "reply": ev["reply"]}
            for ev in events
        ]
        checksum = canonical_json_hash(transcript_events)
        return {
            "interview_id": interview_id,
            "identical": len(diffs) == 0,
            "event_count": len(events),
            "diffs": diffs,
            "replay_checksum": checksum,
            "replayed_steps": replayed_replies,
        }

    def run_rank(
        self,
        *,
        job_description_path: Path,
        reports: List[Dict[str, Any]],
        engine_mode: str = "local",
        docker_image: str = "submission",
        no_model: bool = False,
        workers: int = 2,
    ) -> Tuple[Dict[str, Any], float]:
        """Run stateless rank(job_description, reports) in a dedicated clean engine process."""
        workspace_root = job_description_path.parent
        proc = EngineProcess(
            interview_id=f"rank_{int(time.time())}",
            engine_mode=engine_mode,
            docker_image=docker_image,
            workspace_root=workspace_root,
            no_model=no_model,
            workers=workers,
        )
        try:
            proc.start_process()
            result, elapsed_ms = proc.call(
                "rank",
                {"job_description": {"path": str(job_description_path)}, "reports": reports},
                timeout=RANK_TIMEOUT_S,
            )
            return result, elapsed_ms
        finally:
            proc.close()


engine_manager = EngineManager()
