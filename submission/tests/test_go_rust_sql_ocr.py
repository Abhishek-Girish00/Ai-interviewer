"""Tests for Go, Rust, SQL structural extraction and offline OCR fallback."""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_ROOT, "src")
for _p in (_ROOT, _SRC):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from interviewer.ingest import _extract_pdf_fallback, _ocr_pdf_fallback  # noqa: E402
from interviewer.repo import analyze_repositories  # noqa: E402


def _init_git_repo(repo_dir: str, files: dict) -> None:
    os.makedirs(repo_dir, exist_ok=True)
    for rel, content in files.items():
        fp = os.path.join(repo_dir, rel)
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, "w", encoding="utf-8") as fh:
            fh.write(content)
    env = dict(os.environ)
    env.update(
        GIT_AUTHOR_NAME="Test",
        GIT_AUTHOR_EMAIL="test@example.invalid",
        GIT_COMMITTER_NAME="Test",
        GIT_COMMITTER_EMAIL="test@example.invalid",
    )
    subprocess.run(["git", "-C", repo_dir, "init", "-b", "main"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["git", "-C", repo_dir, "add", "."], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["git", "-C", repo_dir, "commit", "-m", "initial"], check=True, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class TestGoRustSqlAndOcr(unittest.TestCase):
    def test_go_rust_sql_symbols_extracted(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo_dir = os.path.join(td, "polyglot")
            _init_git_repo(
                repo_dir,
                {
                    "README.md": "# polyglot\n\nBackend service in Go, Rust, and SQL.\n",
                    "server.go": (
                        'package main\n'
                        'import "net/http"\n'
                        'type Store struct {\n'
                        '    limit int\n'
                        '}\n'
                        'func (s *Store) Save(id string) error {\n'
                        '    if s.limit > 0 {\n'
                        '        return validate(id)\n'
                        '    }\n'
                        '    return nil\n'
                        '}\n'
                    ),
                    "server_test.go": (
                        'package main\n'
                        'func TestSave(t *testing.T) {\n'
                        '    s := &Store{limit: 5}\n'
                        '    _ = s.Save("a")\n'
                        '}\n'
                    ),
                    "engine.rs": (
                        'use std::collections::HashMap;\n'
                        'pub struct Cache {\n'
                        '    map: HashMap<String, usize>,\n'
                        '}\n'
                        'impl Cache {\n'
                        '    pub fn insert(&mut self, k: String) {\n'
                        '        if self.map.len() < 10 {\n'
                        '            self.map.insert(k, 1);\n'
                        '        }\n'
                        '    }\n'
                        '}\n'
                        '#[test]\n'
                        'fn cache_inserts() {\n'
                        '    assert_eq!(1, 1);\n'
                        '}\n'
                    ),
                    "schema.sql": (
                        '-- Core schema\n'
                        'CREATE TABLE users (\n'
                        '    id INTEGER PRIMARY KEY,\n'
                        '    email TEXT NOT NULL UNIQUE\n'
                        ');\n'
                        'CREATE TABLE orders (\n'
                        '    id INTEGER PRIMARY KEY,\n'
                        '    user_id INTEGER REFERENCES users(id),\n'
                        '    total INTEGER CHECK (total >= 0)\n'
                        ');\n'
                        'CREATE INDEX idx_orders_user ON orders(user_id);\n'
                        'SELECT u.email, COUNT(*) FROM users u JOIN orders o ON o.user_id = u.id GROUP BY u.email;\n'
                    ),
                },
            )
            profiles, _, _, _ = analyze_repositories(
                [{"name": "polyglot", "path": repo_dir}], {}, {}, {"polyglot": "Polyglot"}
            )
            syms = profiles["polyglot"].symbols
            qualnames = {s.qualname for s in syms}
            self.assertIn("Store", qualnames)
            self.assertIn("Store.Save", qualnames)
            self.assertIn("TestSave", qualnames)
            self.assertIn("Cache", qualnames)
            self.assertIn("Cache.insert", qualnames)
            self.assertIn("cache_inserts", qualnames)
            self.assertIn("table:users", qualnames)
            self.assertIn("table:orders", qualnames)
            self.assertIn("index:idx_orders_user", qualnames)
            self.assertTrue(any(q.startswith("sql:query_L") for q in qualnames))
            # Check test flags
            by_q = {s.qualname: s for s in syms}
            self.assertTrue(by_q["TestSave"].is_test)
            self.assertTrue(by_q["cache_inserts"].is_test)
            self.assertFalse(by_q["Cache.insert"].is_test)

    def test_ocr_fallback_graceful_when_tesseract_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_pdf = os.path.join(td, "scan.pdf")
            with open(fake_pdf, "wb") as fh:
                fh.write(b"%PDF-1.4\n%%EOF\n")
            with mock.patch("shutil.which", return_value=None):
                self.assertEqual(_ocr_pdf_fallback(fake_pdf), "")

    def test_ocr_fallback_invoked_when_pdftotext_is_empty(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_pdf = os.path.join(td, "scan.pdf")
            with open(fake_pdf, "wb") as fh:
                fh.write(b"%PDF-1.4\n%%EOF\n")
            ocr_text = "PROJECTS\nBuilt a distributed cache in Go and Rust with PostgreSQL schema checks."
            with mock.patch("subprocess.check_output", return_value=b"   "), mock.patch(
                "interviewer.ingest._ocr_pdf_fallback", return_value=ocr_text
            ) as mocked_ocr:
                got = _extract_pdf_fallback(fake_pdf)
                self.assertEqual(got, ocr_text)
                mocked_ocr.assert_called_once_with(fake_pdf)


if __name__ == "__main__":
    unittest.main()
