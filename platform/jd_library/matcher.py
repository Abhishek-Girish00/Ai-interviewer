"""Deterministic TF-IDF job matcher mapping a resume profile/text to top 3 library jobs."""

import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence

from .library import list_jobs

_STOPWORDS = frozenset({
    "and", "the", "for", "with", "you", "can", "your", "have", "are", "from", "that", "this",
    "into", "what", "how", "using", "used", "built", "write", "wrote", "code", "work", "experience",
})


def _tokenize(text: str) -> List[str]:
    toks = re.findall(r"[a-z0-9][a-z0-9+#._-]{1,}", text.lower())
    return [t for t in toks if t not in _STOPWORDS and len(t) >= 2]


def _profile_to_tokens(profile_or_text: Any) -> List[str]:
    if isinstance(profile_or_text, str):
        return _tokenize(profile_or_text)
    if isinstance(profile_or_text, dict):
        parts: List[str] = []
        for p in profile_or_text.get("projects") or []:
            parts.append(str(p.get("title") or ""))
            parts.extend(str(x) for x in (p.get("technologies") or []))
            parts.extend(str(x) for x in (p.get("description_lines") or []))
        parts.extend(str(x) for x in (profile_or_text.get("technologies") or []))
        if profile_or_text.get("raw_text"):
            parts.append(str(profile_or_text["raw_text"]))
        return _tokenize(" ".join(parts))
    # ResumeProfile dataclass support
    parts_dc: List[str] = []
    for p in getattr(profile_or_text, "projects", []):
        parts_dc.append(str(getattr(p, "title", "")))
        parts_dc.extend(str(x) for x in getattr(p, "technologies", []))
        parts_dc.extend(str(x) for x in getattr(p, "description_lines", []))
    return _tokenize(" ".join(parts_dc))


def match_resume_to_jobs(
    resume_profile: Any,
    *,
    jobs: Optional[Sequence[Dict[str, Any]]] = None,
    top_k: int = 3,
) -> List[Dict[str, Any]]:
    """Score all library jobs deterministically using TF-IDF + matching term list."""
    catalog = list(jobs) if jobs is not None else list_jobs(include_markdown=True)
    if not catalog:
        return []

    query_toks = _profile_to_tokens(resume_profile)
    query_tf = Counter(query_toks)
    query_set = set(query_tf.keys())

    docs: List[List[str]] = []
    df: Counter[str] = Counter()
    for job in catalog:
        doc_text = " ".join([
            str(job.get("title") or ""),
            str(job.get("family") or ""),
            " ".join(str(t) for t in (job.get("technologies") or [])),
            str(job.get("markdown") or ""),
        ])
        dtoks = _tokenize(doc_text)
        docs.append(dtoks)
        for tok in set(dtoks):
            df[tok] += 1

    n_docs = len(catalog)
    scored: List[Dict[str, Any]] = []
    for job, dtoks in zip(catalog, docs):
        dtf = Counter(dtoks)
        tech_set = {str(t).lower() for t in (job.get("technologies") or [])}
        score = 0.0
        matched: Dict[str, float] = {}
        doc_len = max(1, len(dtoks))

        for tok in query_set & set(dtf.keys()):
            idf = math.log((n_docs + 1.0) / (df[tok] + 1.0)) + 1.0
            tf = dtf[tok] / doc_len
            q_boost = min(3.0, float(query_tf[tok]))
            tech_bonus = 2.0 if tok in tech_set else 1.0
            w = tf * idf * q_boost * tech_bonus
            score += w
            matched[tok] = w

        ranked_terms = [t for t, _ in sorted(matched.items(), key=lambda x: (-x[1], x[0]))[:10]]
        scored.append({
            "id": job["id"],
            "title": job["title"],
            "family": job["family"],
            "seniority": job["seniority"],
            "score": round(score, 6),
            "matched_terms": ranked_terms,
        })

    scored.sort(key=lambda r: (-float(r["score"]), str(r["id"])))
    return scored[:top_k]
