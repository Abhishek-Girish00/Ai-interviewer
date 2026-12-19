"""Phase 14 Optional Bonus: Vagueness detector, public GitHub sourcing, and repository verification.

This module is strictly separate from the offline interview and ranking runtime path.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_ROOT, "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from interviewer.ingest import parse_job_description_markdown  # noqa: E402

CONCRETE_SKILLS = {
    "python", "java", "javascript", "typescript", "c++", "c++17", "c", "go", "rust",
    "sql", "sqlite", "postgresql", "postgres", "mysql", "redis", "docker", "kubernetes",
    "git", "linux", "make", "cmake", "rest", "http", "graphql", "grpc", "json", "csv",
    "unittest", "pytest", "junit", "react", "node", "node.js", "fastapi", "flask", "django",
}

SENIORITY_CUES = {"intern", "internship", "junior", "mid", "senior", "staff", "lead", "principal", "entry"}
DOMAIN_CUES = {
    "backend", "frontend", "full-stack", "fullstack", "systems", "storage", "database",
    "etl", "data", "ml", "platform", "distributed", "api", "cli", "infrastructure", "testing",
}

VAGUENESS_MIN_SIGNALS = 4


@dataclass
class VaguenessResult:
    """Result of JD vagueness detection and requirement extraction."""

    is_vague: bool
    reason: str
    concrete_signal_count: int
    signals_found: Dict[str, List[str]]
    must_have: List[Dict[str, str]] = field(default_factory=list)
    good_to_have: List[Dict[str, str]] = field(default_factory=list)


def analyze_jd_vagueness(jd_markdown: str) -> VaguenessResult:
    """Count concrete requirements (skills/tools, seniority, domain); refuse below threshold."""
    low = jd_markdown.lower()
    tokens = set(re.findall(r"[a-z0-9+#.-]{1,}", low))

    skills_found = sorted(t for t in tokens if t in CONCRETE_SKILLS)
    seniority_found = sorted(t for t in tokens if t in SENIORITY_CUES)
    domain_found = sorted(t for t in tokens if t in DOMAIN_CUES)

    total_signals = len(skills_found) + (1 if seniority_found else 0) + min(2, len(domain_found))
    signals_dict = {
        "skills_tools": skills_found,
        "seniority": seniority_found,
        "domain": domain_found,
    }

    if total_signals < VAGUENESS_MIN_SIGNALS or len(skills_found) == 0:
        return VaguenessResult(
            is_vague=True,
            reason=(
                f"Job description is too vague ({total_signals} concrete signal(s) found; "
                f"threshold is {VAGUENESS_MIN_SIGNALS} with at least 1 named skill/tool). "
                "Specify concrete languages, tools, domain, and role level."
            ),
            concrete_signal_count=total_signals,
            signals_found=signals_dict,
        )

    reqs = parse_job_description_markdown(jd_markdown, fact_store=None)
    must_have: List[Dict[str, str]] = []
    good_to_have: List[Dict[str, str]] = []
    for r in reqs:
        entry = {"id": r.id, "requirement": r.text, "rule": r.rule}
        if r.must_have:
            must_have.append(entry)
        else:
            good_to_have.append(entry)

    if not must_have and not good_to_have:
        return VaguenessResult(
            is_vague=True,
            reason="Job description contains no bulleted concrete requirements to verify candidates against.",
            concrete_signal_count=total_signals,
            signals_found=signals_dict,
        )

    return VaguenessResult(
        is_vague=False,
        reason=f"Accepted: {total_signals} concrete signals ({len(must_have)} must-have, {len(good_to_have)} good-to-have).",
        concrete_signal_count=total_signals,
        signals_found=signals_dict,
        must_have=must_have,
        good_to_have=good_to_have,
    )


def _default_http_get_json(url: str, headers: Dict[str, str]) -> Tuple[Any, Dict[str, str]]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
        resp_headers = {k.lower(): v for k, v in resp.headers.items()}
        return data, resp_headers


def source_and_verify_candidates(
    jd_markdown: str,
    max_users: int = 5,
    http_get_json: Optional[Callable[[str, Dict[str, str]], Tuple[Any, Dict[str, str]]]] = None,
) -> Dict[str, Any]:
    """Run vagueness check, query public GitHub REST API within rate limits, and verify repos."""
    vagueness = analyze_jd_vagueness(jd_markdown)
    if vagueness.is_vague:
        return {
            "status": "refused_vague_jd",
            "reason": vagueness.reason,
            "signals": vagueness.signals_found,
            "verified_candidates": [],
        }

    fetcher = http_get_json or _default_http_get_json
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ai-interviewer-sourcing-bonus/1.0",
    }

    all_skills = vagueness.signals_found["skills_tools"]
    target_keywords: Set[str] = set(all_skills) | set(vagueness.signals_found["domain"])
    for mh in vagueness.must_have:
        target_keywords.update(w for w in re.findall(r"[a-z0-9]{3,}", mh["requirement"].lower()))

    lang_allow = {"python", "java", "javascript", "typescript", "c++", "c", "go", "rust"}
    lang_terms = [f"language:{s}" for s in all_skills if s in lang_allow][:2]
    other_terms = [s for s in all_skills if s not in lang_allow][:1]
    query_parts = [*lang_terms, *other_terms, "type:user", "repos:>2"]
    query = " ".join(query_parts)
    search_url = "https://api.github.com/search/users?q=" + urllib.parse.quote(query) + f"&per_page={max_users}"

    try:
        search_data, resp_headers = fetcher(search_url, headers)
    except urllib.error.HTTPError as exc:
        return {
            "status": "rate_limited_or_http_error",
            "reason": f"GitHub API returned HTTP {exc.code}.",
            "verified_candidates": [],
        }
    except Exception as exc:
        return {
            "status": "network_error",
            "reason": f"Public API request failed: {exc}",
            "verified_candidates": [],
        }

    remaining = int(resp_headers.get("x-ratelimit-remaining", "10") or "10")
    verified_candidates: List[Dict[str, Any]] = []

    for user in (search_data.get("items") or [])[:max_users]:
        if remaining <= 1:
            break
        login = str(user.get("login", "")).strip()
        profile_url = str(user.get("html_url", "")).strip()
        if not login or not profile_url:
            continue

        repos_url = f"https://api.github.com/users/{urllib.parse.quote(login)}/repos?sort=updated&per_page=10"
        try:
            repos_data, r_headers = fetcher(repos_url, headers)
            remaining = int(r_headers.get("x-ratelimit-remaining", str(remaining - 1)) or "0")
        except Exception:
            continue

        if not isinstance(repos_data, list):
            continue

        matching_repos: List[Dict[str, Any]] = []
        signals: List[str] = []
        for repo in repos_data:
            if not isinstance(repo, dict) or repo.get("fork"):
                continue
            lang = str(repo.get("language") or "").lower()
            topics = [str(t).lower() for t in (repo.get("topics") or [])]
            desc = str(repo.get("description") or "").lower()
            repo_url = str(repo.get("html_url") or "")
            repo_name = str(repo.get("name") or "")

            matched_here: List[str] = []
            if lang and lang in target_keywords:
                matched_here.append(f"language:{lang}")
            for t in topics:
                if t in target_keywords:
                    matched_here.append(f"topic:{t}")
            for kw in sorted(target_keywords):
                if len(kw) >= 3 and kw in desc:
                    matched_here.append(f"desc:{kw}")

            if matched_here and repo_url:
                matching_repos.append({
                    "name": repo_name,
                    "url": repo_url,
                    "signals": sorted(set(matched_here)),
                })
                signals.extend(matched_here)

        unique_signals = sorted(set(signals))
        if len(unique_signals) >= 2 and matching_repos:
            verified_candidates.append({
                "handle": login,
                "profile_url": profile_url,
                "verified_signals": unique_signals,
                "matching_repos": matching_repos[:3],
            })

    return {
        "status": "ok",
        "must_have": vagueness.must_have,
        "good_to_have": vagueness.good_to_have,
        "verified_candidates": verified_candidates,
        "terms_note": "Queried official public GitHub REST API endpoints only; no private user data stored.",
    }
