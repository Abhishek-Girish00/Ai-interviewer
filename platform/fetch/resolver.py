"""Offline-first repository resolver with configurable network gate and strict 2-signal profile discovery."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Callable, Optional, Sequence, Union

from .store import RepoStore, StoredRepo, parse_normalized_url

NAME_SIMILARITY_THRESHOLD = 0.78
MIN_TECH_OVERLAP = 1


@dataclass(frozen=True)
class ResolveSettings:
    network_fetch_enabled: bool = False  # strictly off by default
    enable_profile_discovery: bool = False


@dataclass(frozen=True)
class ResolvedRepo:
    name: str
    url: str
    path: str
    head_sha: str
    original_branch: str
    provenance: str  # "local_mirror" | "network_fetch" | "matched via profile"


@dataclass(frozen=True)
class NotFound:
    reason: str
    link: str


def _norm_slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _name_similarity(a: str, b: str) -> float:
    na, nb = _norm_slug(a), _norm_slug(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def resolve(
    link: str,
    settings: ResolveSettings,
    store: RepoStore,
    *,
    network_cloner: Optional[Callable[[str, RepoStore], StoredRepo]] = None,
) -> Union[ResolvedRepo, NotFound]:
    """Resolve a repository URL cleanly: 1) local mirror, 2) network fetch if enabled, 3) NotFound."""
    try:
        host, owner, repo = parse_normalized_url(link)
    except ValueError as exc:
        return NotFound(reason=str(exc), link=link)

    norm_url = f"https://{host}/{owner}/{repo}"
    cached = store.lookup_url(norm_url)
    if cached is not None:
        return ResolvedRepo(
            name=cached.repo,
            url=cached.normalized_url,
            path=cached.path,
            head_sha=cached.head_sha,
            original_branch=cached.original_branch,
            provenance="local_mirror",
        )

    if not settings.network_fetch_enabled:
        return NotFound(
            reason=f"Repository '{norm_url}' not found in local mirror and network fetching is disabled.",
            link=norm_url,
        )

    if network_cloner is None:
        return NotFound(reason=f"Network fetch enabled but no cloner configured for '{norm_url}'.", link=norm_url)

    try:
        cloned = network_cloner(norm_url, store)
        return ResolvedRepo(
            name=cloned.repo,
            url=cloned.normalized_url,
            path=cloned.path,
            head_sha=cloned.head_sha,
            original_branch=cloned.original_branch,
            provenance="network_fetch",
        )
    except Exception as exc:
        return NotFound(reason=f"Fetch failed for '{norm_url}': {exc}", link=norm_url)


def discover_repo_via_profile(
    *,
    project_title: str,
    project_technologies: Sequence[str],
    store: RepoStore,
    owner_hint: Optional[str] = None,
) -> Union[ResolvedRepo, NotFound]:
    """Strict 2-signal profile discovery: requires strong name similarity AND README/dep tech overlap."""
    req_techs = {t.lower().strip() for t in project_technologies if t and len(t.strip()) >= 2}
    if not req_techs:
        return NotFound(
            reason=f"Profile discovery skipped for '{project_title}': zero technical overlap tokens available.",
            link="",
        )

    best: Optional[tuple[float, StoredRepo]] = None
    for cand in store.list_all():
        if owner_hint and cand.owner.lower() != owner_hint.lower():
            continue
        name_sim = max(
            _name_similarity(project_title, cand.repo),
            _name_similarity(project_title, cand.readme_title) if cand.readme_title else 0.0,
        )
        if name_sim < NAME_SIMILARITY_THRESHOLD:
            continue
        overlap = req_techs & set(cand.tech_tokens)
        if len(overlap) < MIN_TECH_OVERLAP:
            continue
        score = name_sim + 0.05 * len(overlap)
        if best is None or score > best[0]:
            best = (score, cand)

    if best is None:
        return NotFound(
            reason=f"No repository in store satisfied both name similarity (>= {NAME_SIMILARITY_THRESHOLD}) and technology overlap (>= {MIN_TECH_OVERLAP}) for '{project_title}'.",
            link="",
        )

    chosen = best[1]
    return ResolvedRepo(
        name=chosen.repo,
        url=chosen.normalized_url,
        path=chosen.path,
        head_sha=chosen.head_sha,
        original_branch=chosen.original_branch,
        provenance="matched via profile",
    )
