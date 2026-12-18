"""JSON-lines stdin/stdout adapter with stdout write guard and safe exception fallbacks."""

import json
import sys
import time
import traceback
from typing import Any, Callable, Dict, TextIO

from .config import METHOD_TIME_BUDGET_S, START_TIME_BUDGET_S, log_structured_event

METHODS = ("start", "suggest", "asked", "record", "notes", "report", "rank")


class StdoutGuard:
    """Raises if anything other than the adapter writes directly to sys.stdout."""

    def __init__(self, real_stdout: TextIO) -> None:
        self._real = real_stdout
        self._in_adapter = False

    def write(self, data: str) -> int:
        if not self._in_adapter and data:
            print(f"[stdout-guard] blocked stray stdout write: {data[:120]!r}", file=sys.stderr)
            raise RuntimeError("Stray write to sys.stdout detected; logs must go to sys.stderr")
        return self._real.write(data)

    def flush(self) -> None:
        self._real.flush()

    def fileno(self) -> int:
        return self._real.fileno()

    def isatty(self) -> bool:
        return False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


def install_stdout_guard() -> StdoutGuard:
    """Install StdoutGuard onto sys.stdout if not already installed."""
    if isinstance(sys.stdout, StdoutGuard):
        return sys.stdout
    guard = StdoutGuard(sys.stdout)
    sys.stdout = guard  # type: ignore[assignment]
    return guard


def safe_fallback_reply(method: str, exc: Exception, context: Any = None) -> Dict[str, Any]:
    """Return a schema-valid safe fallback reply so a method exception never kills the run."""
    err_msg = f"{type(exc).__name__}: {exc}"
    if method == "start":
        return {
            "summary": f"Safe fallback brief: preparation hit an internal error ({err_msg}).",
            "projects": [],
            "plan": [],
        }
    if method == "suggest":
        return {
            "question": None,
            "reason": f"Safe fallback: suggestion failed ({err_msg}).",
        }
    if method == "asked":
        return {}
    if method == "record":
        return {
            "assessment": f"Safe fallback: answer recorded despite internal error ({err_msg}).",
            "follow_up": None,
        }
    if method == "notes":
        return {"verified": [], "contradicted": [], "unclear": []}
    if method == "report":
        reqs = []
        if context is not None and hasattr(context, "safe_job_fit_fallback"):
            reqs = context.safe_job_fit_fallback()
        return {
            "verdict": "Inconclusive",
            "evidence": [],
            "summary": f"Inconclusive due to internal error during report generation: {err_msg}.",
            "projects": [],
            "skills": {
                "ownership": {"level": None, "evidence": []},
                "understanding": {"level": None, "evidence": []},
                "design_reasoning": {"level": None, "evidence": []},
            },
            "job_fit": reqs,
            "heuristics": [],
        }
    if method == "rank":
        reports = []
        if isinstance(context, list):
            reports = context
        return {
            "ranking": [
                {"candidate": str(r.get("candidate", "unknown")), "reason": f"Safe fallback ranking ({err_msg})."}
                for r in reports
                if isinstance(r, dict)
            ]
        }
    return {}


def run_stdio_loop(copilot_factory: Callable[[], Any]) -> None:
    """Run the JSON-lines stdin/stdout protocol loop until stdin closes."""
    install_stdout_guard()
    copilot = copilot_factory()
    stdout_buf = sys.stdout._real.buffer if isinstance(sys.stdout, StdoutGuard) else sys.stdout.buffer

    for raw in sys.stdin.buffer:
        if not raw.strip():
            continue
        method = ""
        params: Dict[str, Any] = {}
        try:
            request = json.loads(raw.decode("utf-8", "replace"))
            method = str(request.get("method", ""))
            params = request.get("params") or {}
            if method not in METHODS:
                raise ValueError(f"unknown method {method!r}")
            fn = getattr(copilot, method)
            t_call0 = time.monotonic()
            try:
                result = fn(**params)
            except Exception as exc:
                traceback.print_exc(file=sys.stderr)
                ctx = params.get("reports") if method == "rank" else copilot
                result = safe_fallback_reply(method, exc, ctx)
            elapsed_s = time.monotonic() - t_call0
            budget = START_TIME_BUDGET_S if method == "start" else METHOD_TIME_BUDGET_S
            if elapsed_s > budget:
                log_structured_event("method_watchdog_slow", method=method, elapsed_ms=round(elapsed_s * 1000.0, 2), budget_ms=round(budget * 1000.0, 2))
            else:
                log_structured_event("rpc_call", method=method, elapsed_ms=round(elapsed_s * 1000.0, 2))
            reply = {"result": {} if result is None else result}
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            reply = {"result": safe_fallback_reply(method or "report", exc, params.get("reports"))}

        payload = json.dumps(reply, ensure_ascii=True).encode("ascii") + b"\n"
        if isinstance(sys.stdout, StdoutGuard):
            sys.stdout._in_adapter = True
        try:
            stdout_buf.write(payload)
            stdout_buf.flush()
        finally:
            if isinstance(sys.stdout, StdoutGuard):
                sys.stdout._in_adapter = False
