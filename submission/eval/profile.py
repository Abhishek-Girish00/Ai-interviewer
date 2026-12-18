"""Phase 11: Latency, memory (RSS), GPU VRAM (`nvidia-smi`), and rank-time profiler generating LATENCY.md."""

import json
import os
import platform
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from copilot import AIInterviewerCopilot  # noqa: E402
from eval.personas import persona_genuine_fluent  # noqa: E402
from eval.sim import simulate_interview  # noqa: E402


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, int(round((pct / 100.0) * (len(sorted_vals) - 1))))
    return round(sorted_vals[idx] * 1000.0, 2)


class _NvidiaSmiSampler:
    """Sample peak GPU VRAM via nvidia-smi when an NVIDIA GPU exists."""

    def __init__(self) -> None:
        self.available = shutil.which("nvidia-smi") is not None
        self.peak_mb: float = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        if self.available:
            self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                out = subprocess.check_output(
                    ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                    stdin=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=2,
                )
                for line in out.splitlines():
                    val = float(line.strip())
                    if val > self.peak_mb:
                        self.peak_mb = val
            except Exception:
                pass
            self._stop.wait(0.25)

    def stop(self) -> str:
        if not self.available:
            return "0 MB (no NVIDIA GPU detected)"
        self._stop.set()
        self._thread.join(timeout=2)
        return f"{round(self.peak_mb, 2)} MB"


def run_profile(candidates_root: str, ranking_jd_path: str, out_md_path: str) -> Dict[str, Any]:
    """Profile all 6 candidates in both modes + rank() and write LATENCY.md."""
    cand_dirs = sorted(
        os.path.join(candidates_root, d)
        for d in os.listdir(candidates_root)
        if os.path.isdir(os.path.join(candidates_root, d)) and d.startswith("candidate_")
    )

    per_run_rows: List[Dict[str, Any]] = []
    all_method_times: Dict[str, List[float]] = {
        "start": [], "suggest": [], "asked": [], "record": [], "notes": [], "report": []
    }
    reports_for_rank: List[Dict[str, Any]] = []
    backend_desc = "deterministic_rule_semantic"

    sampler = _NvidiaSmiSampler()
    sampler.start()

    try:
        with tempfile.TemporaryDirectory() as tmp_root:
            for cdir in cand_dirs:
                for mode in ("copilot", "ai_only"):
                    res = simulate_interview(cdir, persona_genuine_fluent, mode=mode, tmp_root=tmp_root)
                    all_method_times["start"].append(res["start_seconds"])
                    all_method_times["report"].append(res["report_seconds"])
                    for m in ("suggest", "asked", "record", "notes"):
                        all_method_times[m].extend(res["method_latencies"][m])
                    per_run_rows.append({
                        "candidate": res["candidate"],
                        "mode": mode,
                        "turns": res["turn_count"],
                        "start_ms": round(res["start_seconds"] * 1000.0, 2),
                        "suggest_max_ms": round(max(res["method_latencies"]["suggest"] or [0.0]) * 1000.0, 2),
                        "record_max_ms": round(max(res["method_latencies"]["record"] or [0.0]) * 1000.0, 2),
                        "report_ms": round(res["report_seconds"] * 1000.0, 2),
                    })
                    if mode == "ai_only":
                        reports_for_rank.append({"candidate": res["candidate"], "report": res["report"]})

            # Probe active model backend
            probe_bot = AIInterviewerCopilot()
            probe_bot.model.start_background_load()
            probe_bot.model.wait_ready(timeout=5.0)
            backend_desc = probe_bot.model.status()["backend"]

            rank_bot = AIInterviewerCopilot()
            t_rank0 = time.monotonic()
            _ = rank_bot.rank({"path": ranking_jd_path}, reports_for_rank)
            rank_ms = round((time.monotonic() - t_rank0) * 1000.0, 2)
    finally:
        vram_str = sampler.stop()

    raw_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_rss_mb = round(raw_rss / (1024.0 * 1024.0) if sys.platform == "darwin" else raw_rss / 1024.0, 2)

    method_stats: Dict[str, Dict[str, float]] = {}
    for m, vals in all_method_times.items():
        sv = sorted(vals)
        method_stats[m] = {
            "count": len(sv),
            "p50_ms": _percentile(sv, 50),
            "p95_ms": _percentile(sv, 95),
            "max_ms": round((sv[-1] * 1000.0) if sv else 0.0, 2),
        }

    extra_meta: List[str] = []
    img_mb = os.environ.get("DOCKER_IMAGE_SIZE_MB", "")
    eof_ms = os.environ.get("DOCKER_EOF_EXIT_MS", "")
    if img_mb:
        extra_meta.append(f"- **Docker image size**: `{img_mb} MB`")
    if eof_ms:
        extra_meta.append(f"- **Container EOF exit time**: `{eof_ms} ms` (limit: 10,000 ms)")

    lines = [
        "# Latency, Memory, and Efficiency Report",
        "",
        f"- **Platform**: `{sys.platform}` (`{platform.machine()}`, `{os.cpu_count() or 1}` CPU cores, `Python {sys.version.split()[0]}`)",
        *extra_meta,
        f"- **Model backend**: `{backend_desc}` (hash-pinned `Xenova/bge-small-en-v1.5` quantized ONNX on CPU when `INTERVIEWER_NO_MODEL!=1`)",
        f"- **Peak RSS**: `{peak_rss_mb} MB`",
        f"- **Peak VRAM**: `{vram_str}`",
        f"- **Stateless `rank()` (6 candidates)**: `{rank_ms} ms` (limit: 600,000 ms)",
        "",
        "## Per-Method Latency Percentiles (ms)",
        "",
        "| Method | Calls | p50 (ms) | p95 (ms) | max (ms) | Limit (ms) |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for m in ("start", "suggest", "asked", "record", "notes", "report"):
        st = method_stats[m]
        lim = 600000 if m == "start" else 20000
        lines.append(f"| `{m}` | {st['count']} | {st['p50_ms']} | {st['p95_ms']} | {st['max_ms']} | {lim} |")

    lines.extend([
        "",
        "## Per-Candidate Breakdown",
        "",
        "| Candidate | Mode | Turns | `start` (ms) | `suggest` max (ms) | `record` max (ms) | `report` (ms) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for row in per_run_rows:
        lines.append(
            f"| `{row['candidate']}` | `{row['mode']}` | {row['turns']} | {row['start_ms']} | {row['suggest_max_ms']} | {row['record_max_ms']} | {row['report_ms']} |"
        )

    with open(out_md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    return {
        "backend": backend_desc,
        "peak_rss_mb": peak_rss_mb,
        "peak_vram": vram_str,
        "rank_ms": rank_ms,
        "method_stats": method_stats,
    }


if __name__ == "__main__":
    kit_dir = os.path.join(os.path.dirname(_ROOT), "starter-kit")
    res = run_profile(
        os.path.join(kit_dir, "candidates"),
        os.path.join(kit_dir, "ranking", "job_description.md"),
        os.path.join(_ROOT, "LATENCY.md"),
    )
    print(json.dumps(res, indent=2))
