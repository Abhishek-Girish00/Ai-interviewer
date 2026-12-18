"""Normalizing repository link extractor with provenance and host allow-list."""

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

DEFAULT_ALLOWED_HOSTS: Tuple[str, ...] = (
    "github.com",
    "gitlab.com",
    "bitbucket.org",
    "gitforge.example",
)

_MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_SSH_URL_RE = re.compile(
    r"\b(?:git@|ssh://git@)([A-Za-z0-9.-]+)[:/]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?=$|[\s,;)>\]]|[.,](?:\s|$))"
)
_FULL_OR_BARE_HOST_RE = re.compile(
    r"(?:(?:https?|git)://)?(?:www\.)?([A-Za-z0-9.-]+\.[a-z]{2,})/([^\s<>)\]]+)",
    re.IGNORECASE,
)
_PROVIDER_MENTION_RE = re.compile(
    r"\b(github|gitlab|bitbucket)\b(?:\s*[:\-–—]?\s+|\s+repo(?:sitory)?\s*[:\-]?\s*)([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)

_HOST_PROVIDER_MAP: Dict[str, str] = {
    "github": "github.com",
    "gitlab": "gitlab.com",
    "bitbucket": "bitbucket.org",
}

_PUNCT_STRIP = ".,;:)>]'\"!?"


@dataclass(frozen=True)
class Link:
    normalized_url: str
    host: str
    owner: str
    repo: str
    raw_text: str
    source: str  # "text" | "pdf_annotation"
    line_number: Optional[int]
    rule: str


def _unwrap_broken_urls(text: str) -> str:
    """Rejoin URLs broken across a newline cleanly (e.g. https://github.com/owner/\nrepo or line-wrapped owner/repo-part)."""
    # Rejoin where previous line ends with / or - after a host
    lines = text.replace("\r\n", "\n").split("\n")
    out: List[str] = []
    i = 0
    while i < len(lines):
        cur = lines[i]
        if (
            i + 1 < len(lines)
            and re.search(r"(?:https?://|github\.com|gitlab\.com|bitbucket\.org)[^\s]*[/-]\s*$", cur, re.IGNORECASE)
        ):
            nxt = lines[i + 1].strip()
            if nxt and not nxt.startswith(("-", "*", "#")) and " " not in nxt:
                out.append(cur.rstrip() + nxt)
                i += 2
                continue
        out.append(cur)
        i += 1
    return "\n".join(out)


def _normalize_candidate(
    host: str,
    owner: str,
    repo: str,
    allowed: set[str],
) -> Optional[Tuple[str, str, str, str]]:
    h = host.lower().removeprefix("www.")
    if h not in allowed:
        return None
    o = owner.strip().strip("/")
    r = repo.strip().rstrip(_PUNCT_STRIP)
    if r.lower().endswith(".git"):
        r = r[:-4]
    if not o or not r:
        return None
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", o) or not re.fullmatch(r"[A-Za-z0-9_.-]+", r):
        return None
    if o in {"settings", "topics", "explore", "orgs", "users", "pricing", "features"}:
        return None
    return f"https://{h}/{o}/{r}", h, o, r


def extract_links(
    text: str,
    annotations: Sequence[str] = (),
    *,
    allowed_hosts: Sequence[str] = DEFAULT_ALLOWED_HOSTS,
) -> List[Link]:
    """Extract and normalize repository links from text and PDF URI annotations."""
    allowed = {h.lower().removeprefix("www.") for h in allowed_hosts}
    results: List[Link] = []
    seen_urls: set[str] = set()

    def record(norm: Optional[Tuple[str, str, str, str]], raw: str, src: str, line_no: Optional[int], rule: str) -> None:
        if norm is None:
            return
        url, h, o, r = norm
        if url in seen_urls:
            return
        seen_urls.add(url)
        results.append(
            Link(
                normalized_url=url,
                host=h,
                owner=o,
                repo=r,
                raw_text=raw,
                source=src,
                line_number=line_no,
                rule=rule,
            )
        )

    def scan_string(s: str, src: str, line_no: Optional[int]) -> None:
        # 1. Markdown links
        for m in _MD_LINK_RE.finditer(s):
            inner = m.group(1).strip().rstrip(_PUNCT_STRIP)
            hm = _FULL_OR_BARE_HOST_RE.search(inner)
            if hm:
                parts = [p for p in hm.group(2).split("/") if p]
                if len(parts) >= 2:
                    record(_normalize_candidate(hm.group(1), parts[0], parts[1], allowed), m.group(0), src, line_no, "markdown_link")

        # 2. SSH URLs
        for m in _SSH_URL_RE.finditer(s):
            record(_normalize_candidate(m.group(1), m.group(2), m.group(3), allowed), m.group(0), src, line_no, "ssh_url")

        # 3. http(s) / git:// / bare domain URLs (reducing sub-paths to repo root)
        for m in _FULL_OR_BARE_HOST_RE.finditer(s):
            host = m.group(1)
            path_tail = m.group(2).rstrip(_PUNCT_STRIP)
            parts = [p for p in path_tail.split("/") if p]
            if len(parts) >= 2:
                record(_normalize_candidate(host, parts[0], parts[1], allowed), m.group(0), src, line_no, "url_root")

        # 4. Bare owner/repo next to provider name (e.g., "GitHub: owner/repo")
        for m in _PROVIDER_MENTION_RE.finditer(s):
            prov = m.group(1).lower()
            host = _HOST_PROVIDER_MAP.get(prov, "")
            owner, repo = m.group(2), m.group(3)
            if "." in owner:
                continue
            record(_normalize_candidate(host, owner, repo, allowed), m.group(0), src, line_no, "provider_bare_repo")

    unwrapped = _unwrap_broken_urls(text)
    for idx, line in enumerate(unwrapped.split("\n"), 1):
        scan_string(line, "text", idx)

    for ann in annotations:
        scan_string(ann, "pdf_annotation", None)

    return results
