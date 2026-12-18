"""Read-only wrapper around the engine's exact job description Markdown parser."""

import hashlib
import sys
from pathlib import Path
from typing import Any, Dict, List

PLATFORM_ROOT = Path(__file__).resolve().parents[1]
SUBMISSION_SRC = PLATFORM_ROOT.parent / "submission" / "src"
if str(SUBMISSION_SRC) not in sys.path:
    sys.path.insert(0, str(SUBMISSION_SRC))


def parse_jd_markdown(markdown_text: str) -> Dict[str, Any]:
    """Parse job description Markdown using submission's parser (never reimplemented)."""
    from interviewer.ingest import parse_job_description_markdown  # type: ignore

    reqs = parse_job_description_markdown(markdown_text, fact_store=None)
    items: List[Dict[str, Any]] = [
        {
            "id": str(r.id),
            "text": str(r.text),
            "raw_line": str(r.raw_line),
            "must_have": bool(r.must_have),
            "weight": int(r.weight),
            "rule": str(r.rule),
            "keywords": list(r.keywords),
        }
        for r in reqs
    ]
    must_count = sum(1 for r in items if r["must_have"])
    nice_count = sum(1 for r in items if not r["must_have"])
    sha = hashlib.sha256(markdown_text.encode("utf-8")).hexdigest()
    return {
        "requirements": items,
        "total": len(items),
        "must_have_count": must_count,
        "nice_to_have_count": nice_count,
        "sha256": sha,
    }
