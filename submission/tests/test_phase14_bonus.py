"""Tests for Phase 14 Optional Bonus: vagueness detector, public sourcing, and verification."""

import os
import sys
import unittest

SUBMISSION_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SUBMISSION_ROOT)
sys.path.insert(0, os.path.join(SUBMISSION_ROOT, "src"))

from bonus.sourcing import analyze_jd_vagueness, source_and_verify_candidates  # noqa: E402


class TestPhase14Bonus(unittest.TestCase):
    def test_vague_jd_refused(self):
        vague = """# Rockstars Wanted
We want smart people who code fast and care about quality.
"""
        res = analyze_jd_vagueness(vague)
        self.assertTrue(res.is_vague)
        self.assertIn("too vague", res.reason.lower())

        out = source_and_verify_candidates(vague)
        self.assertEqual(out["status"], "refused_vague_jd")
        self.assertEqual(out["verified_candidates"], [])

    def test_concrete_jd_extracts_must_and_good_and_verifies_mocked_github(self):
        concrete = """# Backend Software Engineering Intern
Must have:
- Python: build REST APIs and automated unittest suites.
- SQLite or PostgreSQL schema design.
Nice to have:
- Docker container packaging.
"""
        vag = analyze_jd_vagueness(concrete)
        self.assertFalse(vag.is_vague)
        self.assertEqual(len(vag.must_have), 2)
        self.assertEqual(len(vag.good_to_have), 1)
        self.assertEqual(vag.must_have[0]["rule"], "section_label_must_have")
        self.assertEqual(vag.good_to_have[0]["rule"], "section_label_nice_to_have")

        def mock_fetch(url, _headers):
            if "/search/users" in url:
                return (
                    {
                        "items": [
                            {"login": "verified-dev", "html_url": "https://github.com/verified-dev"},
                            {"login": "unverified-dev", "html_url": "https://github.com/unverified-dev"},
                        ]
                    },
                    {"x-ratelimit-remaining": "50"},
                )
            if "/users/verified-dev/repos" in url:
                return (
                    [
                        {
                            "name": "rest-notes",
                            "html_url": "https://github.com/verified-dev/rest-notes",
                            "fork": False,
                            "language": "Python",
                            "topics": ["rest", "sqlite", "docker"],
                            "description": "Python REST API with SQLite storage",
                        },
                        {
                            "name": "forked-demo",
                            "html_url": "https://github.com/verified-dev/forked-demo",
                            "fork": True,
                            "language": "Python",
                            "topics": ["python"],
                            "description": "Fork should be skipped",
                        },
                    ],
                    {"x-ratelimit-remaining": "49"},
                )
            return (
                [
                    {
                        "name": "empty-repo",
                        "html_url": "https://github.com/unverified-dev/empty-repo",
                        "fork": False,
                        "language": "HTML",
                        "topics": [],
                        "description": "Static page",
                    }
                ],
                {"x-ratelimit-remaining": "48"},
            )

        res = source_and_verify_candidates(concrete, max_users=2, http_get_json=mock_fetch)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(len(res["verified_candidates"]), 1)
        cand = res["verified_candidates"][0]
        self.assertEqual(cand["handle"], "verified-dev")
        self.assertIn("language:python", cand["verified_signals"])
        self.assertIn("topic:sqlite", cand["verified_signals"])
        self.assertEqual(cand["matching_repos"][0]["name"], "rest-notes")


if __name__ == "__main__":
    unittest.main()
