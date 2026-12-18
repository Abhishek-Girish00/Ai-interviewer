"""F8 per-module unit & Hypothesis property tests + 3.1/3.2 hardening & 3.3 log PII tests."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from hypothesis import given, settings, strategies as st

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from copilot import AIInterviewerCopilot  # noqa: E402
from eval.sim import load_candidate_inputs  # noqa: E402
from interviewer.adapter import StdoutGuard, run_stdio_loop  # noqa: E402
from interviewer.config import (  # noqa: E402
    HARDENED_GIT_FLAGS,
    MAX_FILE_BYTES,
    SCHEMA_VERSION,
    __version__,
    hardened_git_cmd,
    is_safe_rel_path,
    log_structured_event,
    safe_read_host_file,
)
from interviewer.heuristics import export_heuristics_markdown  # noqa: E402
from interviewer.ingest import _repo_readme_title_and_keywords  # noqa: E402
from interviewer.model import LocalModelWrapper  # noqa: E402
from interviewer.repo import analyze_repositories  # noqa: E402
from interviewer.sanitize import edit_distance_le1, normalize_for_fairness  # noqa: E402
from interviewer.validate import EvidenceSourceIndex, validate_evidence  # noqa: E402

_KIT_CANDS = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates")


class TestHypothesisProperties(unittest.TestCase):
    @settings(max_examples=60)
    @given(st.text(max_size=120))
    def test_normalize_for_fairness_idempotent(self, txt: str):
        once = normalize_for_fairness(txt)
        twice = normalize_for_fairness(once)
        self.assertEqual(once, twice)

    @settings(max_examples=60)
    @given(st.text(min_size=0, max_size=30), st.text(min_size=0, max_size=30))
    def test_edit_distance_le1_symmetric_and_reflexive(self, a: str, b: str):
        self.assertTrue(edit_distance_le1(a, a))
        self.assertEqual(edit_distance_le1(a, b), edit_distance_le1(b, a))

    @settings(max_examples=60)
    @given(st.text(min_size=1, max_size=40))
    def test_is_safe_rel_path_rejects_traversal_and_nul(self, tail: str):
        self.assertFalse(is_safe_rel_path("/" + tail))
        self.assertFalse(is_safe_rel_path("../" + tail))
        self.assertFalse(is_safe_rel_path(tail + "\0x"))

    @settings(max_examples=50)
    @given(st.integers(min_value=1, max_value=100), st.integers(min_value=1, max_value=100))
    def test_validate_evidence_rejects_inverted_lines(self, a: int, b: int):
        idx = EvidenceSourceIndex(repo_line_counts={("r", "a.py"): 100})
        item = {"type": "code", "repo": "r", "path": "a.py", "start_line": max(a, b) + 1, "end_line": min(a, b)}
        self.assertEqual(validate_evidence([item], idx), [])


class TestSecurityAndLimits31(unittest.TestCase):
    def test_hardened_git_cmd_flags(self):
        cmd = hardened_git_cmd("/tmp/repo", "log")
        self.assertEqual(cmd[0], "git")
        for flag in ("core.hooksPath=/dev/null", "safe.directory=*", "protocol.allow=never", "core.fsmonitor=false", "core.pager=cat"):
            self.assertIn(flag, cmd)

    def test_symlink_and_traversal_rejected_and_size_capped(self):
        with tempfile.TemporaryDirectory() as td:
            real_f = os.path.join(td, "real.txt")
            with open(real_f, "wb") as fh:
                fh.write(b"A" * (MAX_FILE_BYTES + 2048))
            capped = safe_read_host_file(real_f, allowed_root=td)
            self.assertEqual(len(capped), MAX_FILE_BYTES)

            link_f = os.path.join(td, "sym.txt")
            os.symlink(real_f, link_f)
            with self.assertRaises(ValueError):
                safe_read_host_file(link_f, allowed_root=td)

            with self.assertRaises(ValueError):
                safe_read_host_file(real_f, allowed_root=os.path.join(td, "other"))

    def test_repo_git_helper_failure_isolation_and_deadline_degradation(self):
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(os.path.join(_KIT_CANDS, "candidate_01"), td)
            bad_repos = list(inp["repos"]) + [{"name": "corrupt-repo", "path": os.path.join(td, "does_not_exist"), "url": ""}]
            facts = {}
            profiles, _, _, _ = analyze_repositories(bad_repos, {}, facts, {r["name"]: r["name"] for r in bad_repos})
            self.assertIn("selfchat", profiles)
            self.assertIn("corrupt-repo", profiles)
            self.assertGreater(profiles["selfchat"].code_lines, 100)
            self.assertEqual(profiles["corrupt-repo"].code_lines, 0)

            # Force 0-second start budget -> graceful degradation without crashing
            prev_budget = os.environ.get("INTERVIEWER_START_BUDGET_S")
            os.environ["INTERVIEWER_START_BUDGET_S"] = "0.0"
            try:
                bot = AIInterviewerCopilot()
                brief = bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "ai_only")
                self.assertIn("summary", brief)
                rep = bot.report()
                self.assertEqual(rep["verdict"], "Inconclusive")
            finally:
                if prev_budget is None:
                    os.environ.pop("INTERVIEWER_START_BUDGET_S", None)
                else:
                    os.environ["INTERVIEWER_START_BUDGET_S"] = prev_budget

    def test_corrupt_onnx_model_degrades_safely(self):
        src_model = os.path.join(_ROOT, "models", "bge-small-en-v1.5")
        with tempfile.TemporaryDirectory() as td:
            bad_model_dir = os.path.join(td, "bge")
            shutil.copytree(src_model, bad_model_dir)
            # Corrupt ONNX artifact bytes
            with open(os.path.join(bad_model_dir, "onnx", "model_quantized.onnx"), "ab") as fh:
                fh.write(b"CORRUPT")
            prev = os.environ.get("INTERVIEWER_EMBED_DIR")
            os.environ["INTERVIEWER_EMBED_DIR"] = bad_model_dir
            try:
                wrapper = LocalModelWrapper()
                wrapper.start_background_load()
                wrapper.wait_ready(timeout=5.0)
                self.assertTrue(wrapper.ready)
                self.assertEqual(wrapper.backend_name, "deterministic_rule_semantic")
                self.assertIsNone(wrapper.encode(["test sentence"]))
            finally:
                if prev is None:
                    os.environ.pop("INTERVIEWER_EMBED_DIR", None)
                else:
                    os.environ["INTERVIEWER_EMBED_DIR"] = prev


class TestRpcFuzzAndLogging32_33(unittest.TestCase):
    def test_legal_and_illegal_rpc_call_order_fuzz(self):
        # Run mixed out-of-order and malformed JSON lines through adapter.run_stdio_loop
        copilot_py = os.path.join(_ROOT, "copilot.py")
        jd_path = os.path.join(os.path.dirname(_ROOT), "starter-kit", "ranking", "job_description.md")
        lines = [
            "not valid json{{{",
            json.dumps({"method": "unknown_rpc", "params": {}}),
            json.dumps({"method": "suggest", "params": {}}),       # before start()
            json.dumps({"method": "asked", "params": {"question": "hi"}}),
            json.dumps({"method": "record", "params": {"candidate_answer": "hello"}}),
            json.dumps({"method": "notes", "params": {}}),
            json.dumps({"method": "report", "params": {}}),        # before start() -> safe fallback
            json.dumps({"method": "rank", "params": {"job_description": {"path": jd_path}, "reports": [{"candidate": "x", "report": {}}]}}),
        ]
        stdin_data = "\n".join(lines) + "\n"
        proc = subprocess.run(
            [sys.executable, copilot_py],
            input=stdin_data.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0)
        replies = [json.loads(ln) for ln in proc.stdout.decode("utf-8").splitlines() if ln.strip()]
        self.assertEqual(len(replies), len(lines))
        # Every reply must have "result" dict without crashing
        for r in replies:
            self.assertIn("result", r)
        # report fallback returns conservative Inconclusive
        self.assertEqual(replies[6]["result"]["verdict"], "Inconclusive")

    def test_structured_stderr_logs_zero_pii_and_markdown_export(self):
        copilot_py = os.path.join(_ROOT, "copilot.py")
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(os.path.join(_KIT_CANDS, "candidate_01"), td)
            secret_ans = "super_secret_answer_xyz_tok selfchat/store.py"
            start_params = {
                "resume": inp["resume"],
                "repos": inp["repos"],
                "job_description": inp["job_description"],
                "build_results": inp["build_results"],
                "mode": "ai_only",
            }
            reqs = [
                {"method": "start", "params": start_params},
                {"method": "suggest", "params": {}},
                {"method": "asked", "params": {"question": "What does selfchat do?"}},
                {"method": "record", "params": {"candidate_answer": secret_ans}},
                {"method": "notes", "params": {}},
                {"method": "report", "params": {}},
            ]
            stdin_data = "\n".join(json.dumps(r) for r in reqs) + "\n"
            proc = subprocess.run(
                [sys.executable, copilot_py],
                input=stdin_data.encode("utf-8"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0)
            stderr_txt = proc.stderr.decode("utf-8", "replace")
            # Zero PII / raw answer text in stderr
            for banned in ("Lalrinpuii", "Chhangte", "Aizawl", "Reiek", "super_secret_answer_xyz_tok"):
                self.assertNotIn(banned, stderr_txt)
            json_events = []
            for ln in stderr_txt.splitlines():
                if ln.startswith("{"):
                    ev = json.loads(ln)
                    self.assertEqual(ev["version"], __version__)
                    self.assertEqual(ev["schema_version"], SCHEMA_VERSION)
                    json_events.append(ev["event"])
            self.assertIn("start_complete", json_events)
            self.assertIn("turn_recorded", json_events)
            self.assertIn("report_built", json_events)

        # Also test _repo_readme_title_and_keywords and export_heuristics_markdown directly
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(os.path.join(_KIT_CANDS, "candidate_01"), td)
            title, kws = _repo_readme_title_and_keywords(inp["repos"][0]["path"])
            self.assertTrue(bool(title or kws))
        md = export_heuristics_markdown()
        self.assertIn("project_unique_specificity", md)

    def test_log_structured_event_drops_sensitive_keys(self):
        buf = io.StringIO()
        prev = sys.stderr
        sys.stderr = buf
        try:
            log_structured_event("unit_probe", raw_answer="SECRET", email="a@b.com", turn=1)
        finally:
            sys.stderr = prev
        parsed = json.loads(buf.getvalue().strip())
        self.assertEqual(parsed["turn"], 1)
        self.assertNotIn("raw_answer", parsed)
        self.assertNotIn("email", parsed)


if __name__ == "__main__":
    unittest.main()
