"""3.6 Unseen multi-language candidate fixtures + 3.7 question-quality audit & lint tests."""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from typing import Dict, List

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from copilot import AIInterviewerCopilot  # noqa: E402
from interviewer.config import HARDENED_GIT_FLAGS  # noqa: E402

_KIT_CANDS = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates")


def _init_git_repo(repo_dir: str, files: Dict[str, str], commits: List[Dict]) -> None:
    os.makedirs(repo_dir, exist_ok=True)
    subprocess.run(["git", "-C", repo_dir, "init", "-b", "main"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for c_idx, c in enumerate(commits):
        for rel_p, content in c["files"].items():
            fp = os.path.join(repo_dir, rel_p)
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "w", encoding="utf-8") as fh:
                fh.write(content)
            subprocess.run(["git", *HARDENED_GIT_FLAGS, "-C", repo_dir, "add", rel_p], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        env = dict(os.environ)
        aname = c.get("author", "Kiran Rao")
        aemail = c.get("email", "kiran@example.org")
        ts = f"2026-09-0{c_idx + 1}T10:00:00Z"
        env.update({"GIT_AUTHOR_NAME": aname, "GIT_AUTHOR_EMAIL": aemail, "GIT_COMMITTER_NAME": aname, "GIT_COMMITTER_EMAIL": aemail, "GIT_AUTHOR_DATE": ts, "GIT_COMMITTER_DATE": ts})
        subprocess.run(["git", *HARDENED_GIT_FLAGS, "-C", repo_dir, "commit", "-m", c["msg"]], check=True, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _build_unseen_fixture(root: str) -> Dict:
    # Unseen Python SQLite WAL-inspired ledger + Go worker-pool queue repo
    py_repo = os.path.join(root, "sqlite-ledger")
    go_repo = os.path.join(root, "worker-queue")
    _init_git_repo(
        py_repo,
        {},
        [
            {
                "msg": "initial ledger schema with integer paise amounts",
                "files": {
                    "README.md": "# sqlite-ledger\nTiny SQLite double-entry ledger storing balances in integer paise.\n",
                    "ledger/db.py": (
                        "import sqlite3\n\nclass LedgerDB:\n    def __init__(self, dsn=':memory:'):\n"
                        "        self.conn = sqlite3.connect(dsn)\n"
                        "        self.conn.execute('CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY, account TEXT, paise INTEGER)')\n\n"
                        "    def post_transfer(self, src, dst, paise):\n"
                        "        if paise <= 0:\n"
                        "            raise ValueError('amount must be positive')\n"
                        "        with self.conn:\n"
                        "            self.conn.execute('INSERT INTO entries(account, paise) VALUES (?, ?)', (src, -paise))\n"
                        "            self.conn.execute('INSERT INTO entries(account, paise) VALUES (?, ?)', (dst, paise))\n"
                    ),
                },
            },
            {
                "msg": "use INTEGER paise instead of float dollars to avoid rounding drift",
                "files": {
                    "ledger/query.py": (
                        "def account_balance(conn, account):\n"
                        "    cur = conn.execute('SELECT COALESCE(SUM(paise), 0) FROM entries WHERE account = ?', (account,))\n"
                        "    return cur.fetchone()[0]\n"
                    ),
                    "tests/test_ledger.py": (
                        "import unittest\nfrom ledger.db import LedgerDB\nfrom ledger.query import account_balance\n\n"
                        "class LedgerTest(unittest.TestCase):\n"
                        "    def test_zero_sum_transfer(self):\n"
                        "        db = LedgerDB()\n"
                        "        db.post_transfer('alice', 'bob', 250)\n"
                        "        self.assertEqual(account_balance(db.conn, 'bob'), 250)\n"
                        "    def test_negative_rejected(self):\n"
                        "        db = LedgerDB()\n"
                        "        with self.assertRaises(ValueError):\n"
                        "            db.post_transfer('alice', 'bob', -10)\n"
                    ),
                },
            },
            {
                "msg": "fix negative paise guard in post_transfer causing credit inflation bug",
                "files": {
                    "ledger/db.py": (
                        "import sqlite3\n\nclass LedgerDB:\n    def __init__(self, dsn=':memory:'):\n"
                        "        self.conn = sqlite3.connect(dsn)\n"
                        "        self.conn.execute('CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY, account TEXT, paise INTEGER)')\n\n"
                        "    def post_transfer(self, src, dst, paise):\n"
                        "        if paise <= 0 or src == dst:\n"
                        "            raise ValueError('invalid transfer')\n"
                        "        with self.conn:\n"
                        "            self.conn.execute('INSERT INTO entries(account, paise) VALUES (?, ?)', (src, -paise))\n"
                        "            self.conn.execute('INSERT INTO entries(account, paise) VALUES (?, ?)', (dst, paise))\n"
                    ),
                },
            },
        ],
    )
    _init_git_repo(
        go_repo,
        {},
        [
            {
                "msg": "add bounded Go worker pool",
                "files": {
                    "README.md": "# worker-queue\nBounded Go channel job runner.\n",
                    "pool.go": "package queue\nfunc RunBatch(jobs []int, workers int) int {\n    return len(jobs) + workers\n}\n",
                },
            },
            {
                "msg": "fix deadlock when workers == 0 in RunBatch",
                "files": {
                    "pool.go": "package queue\nfunc RunBatch(jobs []int, workers int) int {\n    if workers <= 0 { workers = 1 }\n    return len(jobs) + workers\n}\n",
                },
            },
        ],
    )
    res_p = os.path.join(root, "resume.txt")
    with open(res_p, "w", encoding="utf-8") as fh:
        fh.write(
            "Kiran Rao\nkiran@example.org\nBengaluru\n\nSKILLS\nPython, SQLite, Go, Testing\n\n"
            "PROJECTS\nsqlite-ledger - Double-entry SQLite ledger\nhttps://gitforge.example/k/sqlite-ledger\n"
            "- Built atomic SQLite double-entry transfers in ledger/db.py using integer paise and SUM aggregation.\n"
            "- Added unittest assertions for zero-sum transfers and negative amount rejection.\n\n"
            "worker-queue - Bounded worker queue\nhttps://gitforge.example/k/worker-queue\n"
            "- Implemented bounded RunBatch job runner in Go with zero-worker guard.\n"
        )
    jd_p = os.path.join(root, "jd.md")
    with open(jd_p, "w", encoding="utf-8") as fh:
        fh.write(
            "## Requirements\n### Must have\n"
            "- SQLite and SQL: schema design and parameterized queries.\n"
            "- Python: clean data manipulation and testing.\n"
            "- Testing: unit tests for invariants and failure guards.\n"
            "### Nice to have\n"
            "- Go or concurrent worker pools.\n"
        )
    return {
        "resume": {"text_path": res_p, "pdf_path": res_p},
        "repos": [
            {"name": "sqlite-ledger", "path": py_repo, "url": "https://gitforge.example/k/sqlite-ledger"},
            {"name": "worker-queue", "path": go_repo, "url": "https://gitforge.example/k/worker-queue"},
        ],
        "job_description": {"path": jd_p},
        "build_results": [{"repo": "sqlite-ledger", "status": "success", "log": "Ran 2 tests OK", "run_output": "OK 2 tests"}],
    }


class TestUnseenCandidatesAndQuestionQuality(unittest.TestCase):
    def test_unseen_genuine_vs_generic_vs_copied(self):
        with tempfile.TemporaryDirectory() as td:
            inp = _build_unseen_fixture(td)

            # 1. Genuine unseen candidate citing real ledger/db.py, paise, post_transfer, sqlite3, RunBatch mechanisms
            b1 = AIInterviewerCopilot()
            br1 = b1.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "ai_only")
            self.assertNotIn("Kiran", str(br1))
            self.assertNotIn("Bengaluru", str(br1))
            for _ in range(10):
                s = b1.suggest()
                if not s.get("question"):
                    break
                qt = s["question"].lower()
                b1.asked(s["question"])
                if "which other file and function" in qt or "pass into that helper" in qt:
                    ans = "ledger/db.py LedgerDB.post_transfer calls ledger/query.py account_balance and rejects invalid or zero paise with ValueError before committing."
                elif "trace " in qt and "boundary input" in qt:
                    ans = "On empty or negative paise input, ledger/db.py raises ValueError on the first guard branch before touching the sqlite3 transaction."
                elif "actually use instead" in qt:
                    ans = "ledger/db.py persists entries in local sqlite3 with integer paise debit and credit rows inside a transaction, plus account_balance COALESCE SUM."
                elif "what role does" in qt or "rely on" in qt:
                    ans = "None — sqlite-ledger does not use Flask or Redis; LedgerDB in ledger/db.py uses local sqlite3."
                elif "pool.go" in qt or "runbatch" in qt:
                    ans = "pool.go RunBatch actually uses workers <= 0 not < 0; using < lets workers == 0 slip through, causing division by zero or hanging empty worker batch execution."
                elif "altered" in qt or "here is a version of" in qt:
                    ans = "Inside LedgerDB.post_transfer in ledger/db.py, negative/zero paise or src == dst raises ValueError before inserting debit -paise and credit +paise rows inside a transaction."
                elif "commit 2684a64f" in qt and "revisit" in qt:
                    ans = "If multi-currency FX conversion or decimal fractions of a paise were needed, we would revisit integer paise scaling across ledger/db.py and ledger/query.py."
                elif "commit 2684a64f" in qt or "alternative" in qt:
                    ans = "We chose INTEGER paise instead of float dollars in ledger/db.py and ledger/query.py to eliminate binary floating-point rounding drift in SUM balances."
                elif "test" in qt and "missing" in qt:
                    ans = "LedgerTest in tests/test_ledger.py verifies test_zero_sum_transfer (250 paise) and test_negative_rejected; concurrent multi-connection SQLite locking remains untested."
                elif "guard check" in qt or "removed" in qt or "breaks" in qt:
                    ans = "If ledger/db.py removes paise <= 0 or src == dst validation, self-transfers or negative transfers mint fake balance and break zero-sum accounting."
                elif "10x" in qt or "restarted" in qt:
                    ans = "Under 10x concurrent writes to ledger/db.py, sqlite3 file locking bottlenecks post_transfer, so we enable WAL mode while preserving zero-sum double-entry transactions."
                else:
                    ans = "sqlite-ledger uses LedgerDB in ledger/db.py with sqlite3 entries table storing integer paise, ledger/query.py account_balance using COALESCE SUM, and tests/test_ledger.py."
                b1.record(ans)
            r1 = b1.report()
            self.assertEqual(r1["verdict"], "Author")
            self.assertTrue(any(v["level"] is not None for v in r1["skills"].values()))

            # 2. Generic cheat on unseen fixture -> strictly Inconclusive with all null skills
            b2 = AIInterviewerCopilot()
            b2.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "ai_only")
            for _ in range(8):
                s = b2.suggest()
                if not s.get("question"):
                    break
                b2.asked(s["question"])
                b2.record("It uses clean modular architecture, validates input cleanly, stores data reliably, and has unit tests.")
            r2 = b2.report()
            self.assertEqual(r2["verdict"], "Inconclusive")
            self.assertTrue(all(v["level"] is None for v in r2["skills"].values()))

            # 3. Copied repo claiming nonexistent files and zero tests -> Not Author
            b3 = AIInterviewerCopilot()
            b3.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "ai_only")
            for turn_i in range(6):
                s = b3.suggest()
                if not s.get("question"):
                    break
                b3.asked(s["question"])
                b3.record(f"Everything runs in nonexistent_orm_{turn_i}.py and we skipped adding any unit tests.")
            r3 = b3.report()
            self.assertEqual(r3["verdict"], "Not Author")

    def test_question_quality_grammar_and_no_duplicates(self):
        # Verify generated questions have clean punctuation, no empty placeholders, and unique texts across 6-turn sequence
        with tempfile.TemporaryDirectory() as td:
            inp = _build_unseen_fixture(td)
            bot = AIInterviewerCopilot()
            bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
            seen_qs: List[str] = []
            for _ in range(8):
                sug = bot.suggest()
                qt = sug.get("question")
                if not qt:
                    break
                self.assertNotIn(qt, seen_qs, f"Duplicate question generated: {qt}")
                self.assertTrue(qt.endswith("?"), f"Question does not end with '?': {qt}")
                self.assertNotIn("None", qt)
                self.assertIsNone(re.search(r"when a request or input arrives\?$", qt))
                seen_qs.append(qt)
                bot.asked(qt)
                bot.record("vague placeholder response")
            self.assertGreaterEqual(len(seen_qs), 5)

    def test_brief_summary_no_duplicates_and_answer_key_hints_in_all_modes(self):
        with tempfile.TemporaryDirectory() as td:
            inp = _build_unseen_fixture(td)
            for mode in ("copilot", "ai_only"):
                bot = AIInterviewerCopilot()
                brief = bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], mode)
                lines = [ln.strip() for ln in brief["summary"].splitlines() if ln.strip()]
                self.assertEqual(len(lines), len(set(lines)), f"Duplicate summary lines in {mode}: {lines}")
                self.assertNotIn("build=", brief["summary"])
                self.assertNotIn("Relevance score", brief["summary"])
                sug = bot.suggest()
                self.assertIsNotNone(sug.get("question"))
                self.assertTrue(bool(sug.get("answer_key_hint")), f"Missing answer_key_hint in {mode} mode")


if __name__ == "__main__":
    unittest.main()
