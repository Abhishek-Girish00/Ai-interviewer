"""Tests for optional bonus vague-JD detector and public GitHub candidate sourcing API."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Tuple

from fastapi.testclient import TestClient

PLATFORM_DIR = Path(__file__).resolve().parent.parent
SUBMISSION_DIR = PLATFORM_DIR.parent / "submission"
for p in (PLATFORM_DIR, SUBMISSION_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from api.main import create_app  # noqa: E402
from bonus.sourcing import source_and_verify_candidates  # type: ignore[import-not-found]  # noqa: E402

VAGUE_JD = "We need a rockstar engineer who learns fast and ships great products."
CONCRETE_JD = """# Junior Backend Engineer (Python)

## Must have
- Python: build HTTP APIs using FastAPI
- SQL: relational schemas in PostgreSQL or SQLite
- Testing: automated unit tests with pytest

## Nice to have
- Docker: local container workflows
"""


def test_bonus_analyze_jd_refuses_vague_and_accepts_concrete(tmp_path: Path):
    client = TestClient(create_app(data_dir=tmp_path, seed_samples=True))

    r_vague = client.post("/api/bonus/analyze-jd", json={"jd_markdown": VAGUE_JD})
    assert r_vague.status_code == 200
    d_vague = r_vague.json()
    assert d_vague["is_vague"] is True
    assert "too vague" in d_vague["reason"].lower()

    r_ok = client.post("/api/bonus/analyze-jd", json={"jd_markdown": CONCRETE_JD})
    assert r_ok.status_code == 200
    d_ok = r_ok.json()
    assert d_ok["is_vague"] is False
    assert len(d_ok["must_have"]) >= 2
    assert "python" in d_ok["signals_found"]["skills_tools"]


def test_bonus_source_requires_explicit_network_opt_in(tmp_path: Path):
    client = TestClient(create_app(data_dir=tmp_path, seed_samples=True))
    res = client.post("/api/bonus/source", json={"jd_markdown": CONCRETE_JD, "allow_network": False})
    assert res.status_code == 400
    assert "allow_network" in res.json()["detail"].lower()


def test_bonus_source_query_uses_language_qualifier_and_filters_forks():
    seen_urls: list[str] = []

    def fake_get(url: str, _headers: Dict[str, str]) -> Tuple[Any, Dict[str, str]]:
        seen_urls.append(url)
        if "/search/users" in url:
            return {"items": [{"login": "dev_one", "html_url": "https://github.com/dev_one"}]}, {"x-ratelimit-remaining": "9"}
        if "/users/dev_one/repos" in url:
            return [
                {
                    "name": "forked-demo",
                    "fork": True,
                    "language": "Python",
                    "topics": ["docker"],
                    "description": "backend api postgresql",
                    "html_url": "https://github.com/dev_one/forked-demo",
                },
                {
                    "name": "orders-api",
                    "fork": False,
                    "language": "Python",
                    "topics": ["docker", "fastapi"],
                    "description": "Backend REST API with PostgreSQL and pytest",
                    "html_url": "https://github.com/dev_one/orders-api",
                },
            ], {"x-ratelimit-remaining": "8"}
        raise AssertionError(f"Unexpected URL: {url}")

    res = source_and_verify_candidates(CONCRETE_JD, max_users=3, http_get_json=fake_get)
    assert res["status"] == "ok"
    assert "language%3A" in seen_urls[0]
    assert len(res["verified_candidates"]) == 1
    cand = res["verified_candidates"][0]
    assert cand["handle"] == "dev_one"
    assert [r["name"] for r in cand["matching_repos"]] == ["orders-api"]
    assert "language:python" in cand["verified_signals"]
