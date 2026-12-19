"""Step 17 tests: neutral batch observations wording, evidence, and zero identity/verdict leaks."""

from __future__ import annotations

import sys
from pathlib import Path

PLATFORM_DIR = Path(__file__).resolve().parent.parent
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from screening.observations import detect_batch_observations  # noqa: E402


def test_detect_shared_url_head_and_tree_with_neutral_wording():
    cands = [
        {
            "candidate_id": "id1",
            "candidate_label": "Candidate 001",
            "identity": {"name": "Alice Secret"},
            "repos": [
                {
                    "name": "demo",
                    "url": "https://github.com/org/demo",
                    "head_sha": "abc123def4567890",
                    "tree_sha": "9998887776665554",
                }
            ],
        },
        {
            "candidate_id": "id2",
            "candidate_label": "Candidate 002",
            "identity": {"name": "Bob Secret"},
            "repos": [
                {
                    "name": "demo-fork",
                    "url": "https://github.com/org/demo/",
                    "head_sha": "abc123def4567890",
                    "tree_sha": "9998887776665554",
                }
            ],
        },
    ]
    obs = detect_batch_observations(cands)
    kinds = {o["kind"] for o in obs}
    assert kinds == {"shared_repository_url", "identical_commit_sha", "identical_file_tree"}

    blob = str(obs).lower()
    assert "identical content observed" in blob
    assert "alice" not in blob
    assert "bob" not in blob
    for forbidden in ("plagiar", "cheat", "guilty", "not author", "copied"):
        assert forbidden not in blob


def test_distinct_repos_yield_no_observations():
    cands = [
        {
            "candidate_label": "Candidate 001",
            "repos": [{"name": "a", "url": "https://github.com/u1/a", "head_sha": "111", "tree_sha": "aaa"}],
        },
        {
            "candidate_label": "Candidate 002",
            "repos": [{"name": "b", "url": "https://github.com/u2/b", "head_sha": "222", "tree_sha": "bbb"}],
        },
    ]
    assert detect_batch_observations(cands) == []
