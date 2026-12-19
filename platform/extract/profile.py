"""PII-free ResumeProfile extraction with provenance, confidence, and manual override records."""

import pathlib
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from .links import Link, extract_links

PLATFORM_ROOT = pathlib.Path(__file__).resolve().parents[1]
SUBMISSION_SRC = PLATFORM_ROOT.parent / "submission" / "src"
if str(SUBMISSION_SRC) not in sys.path:
    sys.path.insert(0, str(SUBMISSION_SRC))


@dataclass(frozen=True)
class ProvenanceItem:
    value: str
    line_number: Optional[int]
    exact_text: str
    rule: str
    confidence: float


@dataclass
class ExtractedProject:
    title: str
    description_lines: List[ProvenanceItem]
    technologies: List[ProvenanceItem]
    metrics: List[ProvenanceItem]
    scope_phrases: List[ProvenanceItem]
    links: List[Link]
    provenance_line: Optional[int]
    exact_title_line: str


@dataclass
class ManualOverride:
    who: str
    when: float
    what_changed: str


@dataclass
class ResumeProfile:
    resume_sha256: str
    projects: List[ExtractedProject] = field(default_factory=list)
    skills_technologies: List[ProvenanceItem] = field(default_factory=list)
    unattached_links: List[Link] = field(default_factory=list)
    manual_override: bool = False
    overrides: List[ManualOverride] = field(default_factory=list)


def _find_line_number(lines: List[str], snippet: str) -> Optional[int]:
    s = snippet.strip()
    if not s:
        return None
    for idx, ln in enumerate(lines, 1):
        if s == ln.strip() or s in ln:
            return idx
    return None


_PROJECT_SECTION_ALIASES = (
    "PROJECTS",
    "SELECTED PROJECTS",
    "TECHNICAL PROJECTS",
    "ACADEMIC PROJECTS",
    "PERSONAL PROJECTS",
    "KEY PROJECTS",
    "SOFTWARE PROJECTS",
    "ENGINEERING PROJECTS",
    "RESEARCH PROJECTS",
)
_SKILL_SECTION_ALIASES = (
    "SKILLS",
    "TECHNICAL SKILLS",
    "SKILLS & TECHNOLOGIES",
    "CORE SKILLS",
    "KEY SKILLS",
    "LANGUAGES & TOOLS",
    "TECHNOLOGIES",
    "TOOLS & TECHNOLOGIES",
)
_BULLET_PREFIX_RE = re.compile(r"^(\s*)[•◦▪●·]\s+")


def _collect_section_lines(sections: Dict[str, List[str]], aliases: Sequence[str]) -> List[str]:
    out: List[str] = []
    alias_set = set(aliases)
    for key, lines in sections.items():
        if key.strip().upper().rstrip(":") in alias_set:
            out.extend(lines)
    return out


def _normalize_project_bullets(lines: Sequence[str]) -> List[str]:
    return [_BULLET_PREFIX_RE.sub(r"\1- ", ln) for ln in lines]


def _extract_fallback_projects(project_lines: Sequence[str], skills_tokens: Sequence[str]) -> List[Dict[str, Any]]:
    """Fallback parser for real-world PDFs with 'Title | GitHub' headings and bullet descriptions."""
    blocks: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    for raw in project_lines:
        stripped = raw.strip()
        if not stripped:
            continue
        is_bullet = bool(re.match(r"^[-*•◦▪●·]\s+", stripped))
        if is_bullet:
            body = re.sub(r"^[-*•◦▪●·]\s+", "", stripped).strip()
            if current is not None and body:
                current["bullets"].append(body)
            continue
        # Treat pipe-terminated '| GitHub' lines or standalone project titles as a new project block
        if current is None or re.search(r"\|\s*(github|gitlab|bitbucket|repo|code)\b", stripped, re.I):
            title = re.sub(r"\s*\|\s*(github|gitlab|bitbucket|repo|code)\b.*$", "", stripped, flags=re.I).strip(" -–—|")
            if title:
                current = {"name": title, "bullets": [], "technologies": [], "raw_header": stripped}
                blocks.append(current)
        elif "|" in stripped and len(stripped) <= 100 and current is not None and not current["bullets"]:
            # Subtitle / tech stack line directly below project title (e.g. "C++ | Memory management")
            current["bullets"].append(stripped)
        elif current is not None:
            current["bullets"].append(stripped)
    skill_lower = {s.lower() for s in skills_tokens if len(s) >= 2}
    for blk in blocks:
        haystack = " ".join([blk["name"], *blk["bullets"]]).lower()
        found: List[str] = []
        for sk in sorted(skill_lower):
            if sk in {"c++", "c#"}:
                if sk in haystack:
                    found.append(sk)
            elif re.search(rf"\b{re.escape(sk)}\b", haystack):
                found.append(sk)
        blk["technologies"] = found
    return blocks


def extract_resume_profile(
    resume_text: str,
    *,
    resume_sha256: str,
    annotations: Sequence[str] = (),
) -> ResumeProfile:
    """Build deterministic PII-free ResumeProfile reusing read-only engine section/project parsers."""
    from interviewer import ingest  # type: ignore

    raw_lines = [ln.rstrip("\r") for ln in resume_text.split("\n")]
    _header, sections = ingest.parse_resume_sections(resume_text)
    skill_lines = _collect_section_lines(sections, _SKILL_SECTION_ALIASES)
    if skill_lines and "SKILLS" not in sections:
        sections_for_skills = {**sections, "SKILLS": skill_lines}
    else:
        sections_for_skills = sections
    skills_tokens = ingest._extract_skills_tokens(sections_for_skills)
    fact_store: Dict[str, Any] = {}
    project_lines = _normalize_project_bullets(_collect_section_lines(sections, _PROJECT_SECTION_ALIASES))
    raw_projects, _ = ingest._extract_projects_from_section(project_lines, skills_tokens, fact_store)

    all_links = extract_links(resume_text, annotations=annotations)
    links_by_url = {lnk.normalized_url: lnk for lnk in all_links}

    skills_items: List[ProvenanceItem] = []
    for sln in skill_lines:
        lno = _find_line_number(raw_lines, sln)
        body = sln.split(":", 1)[1] if ":" in sln else sln
        for part in re.split(r"[,;/()]+", body):
            tok = part.strip().lower()
            if tok and len(tok) >= 2:
                skills_items.append(
                    ProvenanceItem(value=tok, line_number=lno, exact_text=sln.strip(), rule="skills_section_token", confidence=0.95)
                )

    used_urls: set[str] = set()
    extracted_projects: List[ExtractedProject] = []

    if not raw_projects and project_lines:
        for blk in _extract_fallback_projects(project_lines, skills_tokens):
            t_line = _find_line_number(raw_lines, blk["raw_header"]) or _find_line_number(raw_lines, blk["name"])
            desc_items = [
                ProvenanceItem(
                    value=b,
                    line_number=_find_line_number(raw_lines, b),
                    exact_text=b,
                    rule="fallback_project_bullet",
                    confidence=0.80,
                )
                for b in blk["bullets"]
            ]
            tech_items = [
                ProvenanceItem(
                    value=t,
                    line_number=t_line,
                    exact_text=blk["name"],
                    rule="skills_dict_match",
                    confidence=0.80,
                )
                for t in blk["technologies"]
            ]
            fb_links: List[Link] = []
            norm_name = re.sub(r"[^a-z0-9]", "", blk["name"].lower())
            for url, lnk in links_by_url.items():
                if url in used_urls:
                    continue
                norm_repo = re.sub(r"[^a-z0-9]", "", lnk.repo.lower())
                if norm_repo and (norm_repo in norm_name or norm_name in norm_repo):
                    fb_links.append(lnk)
                    used_urls.add(url)
            extracted_projects.append(
                ExtractedProject(
                    title=blk["name"],
                    description_lines=desc_items,
                    technologies=tech_items,
                    metrics=[],
                    scope_phrases=[],
                    links=fb_links,
                    provenance_line=t_line,
                    exact_title_line=blk["raw_header"],
                )
            )

    for rp in raw_projects:
        t_line = _find_line_number(raw_lines, rp.name)
        desc_items = [
            ProvenanceItem(
                value=b,
                line_number=_find_line_number(raw_lines, b),
                exact_text=b,
                rule="engine_project_bullet",
                confidence=0.95,
            )
            for b in rp.bullets
        ]
        tech_items = [
            ProvenanceItem(
                value=t,
                line_number=t_line,
                exact_text=rp.name,
                rule="engine_tech_dict",
                confidence=0.90,
            )
            for t in rp.technologies
        ]
        metric_items = [
            ProvenanceItem(
                value=m,
                line_number=_find_line_number(raw_lines, m),
                exact_text=m,
                rule="engine_metric_regex",
                confidence=0.85,
            )
            for m in rp.metrics
        ]
        scope_items = [
            ProvenanceItem(
                value=sp,
                line_number=_find_line_number(raw_lines, sp),
                exact_text=sp,
                rule="engine_scope_phrase",
                confidence=0.85,
            )
            for sp in rp.scope_phrases
        ]

        proj_links: List[Link] = []
        if rp.link:
            matched_links = extract_links(rp.link)
            for ml in matched_links:
                proj_links.append(ml)
                used_urls.add(ml.normalized_url)
        # Also match links residing on lines right around project block
        block_end = (desc_items[-1].line_number or t_line or 0) if desc_items else (t_line or 0)
        for url, lnk in links_by_url.items():
            if url in used_urls:
                continue
            if lnk.line_number is not None and t_line is not None and t_line <= lnk.line_number <= block_end + 1:
                proj_links.append(lnk)
                used_urls.add(url)
            elif re.sub(r"[^a-z0-9]", "", rp.name.lower()) in re.sub(r"[^a-z0-9]", "", lnk.repo.lower()):
                proj_links.append(lnk)
                used_urls.add(url)

        extracted_projects.append(
            ExtractedProject(
                title=rp.name,
                description_lines=desc_items,
                technologies=tech_items,
                metrics=metric_items,
                scope_phrases=scope_items,
                links=proj_links,
                provenance_line=t_line,
                exact_title_line=rp.name,
            )
        )

    # Merge 2-line project headers (e.g., "Title | GitHub" followed by subtitle/tech line with bullets)
    merged_projects: List[ExtractedProject] = []
    i = 0
    while i < len(extracted_projects):
        cur = extracted_projects[i]
        if (
            not cur.description_lines
            and not cur.technologies
            and i + 1 < len(extracted_projects)
            and extracted_projects[i + 1].description_lines
        ):
            nxt = extracted_projects[i + 1]
            combined_links = list(cur.links)
            for lnk in nxt.links:
                if lnk not in combined_links:
                    combined_links.append(lnk)
            merged_projects.append(
                ExtractedProject(
                    title=cur.title,
                    description_lines=list(nxt.description_lines),
                    technologies=list(nxt.technologies),
                    metrics=list(nxt.metrics),
                    scope_phrases=list(nxt.scope_phrases),
                    links=combined_links,
                    provenance_line=cur.provenance_line,
                    exact_title_line=cur.exact_title_line,
                )
            )
            i += 2
            continue
        merged_projects.append(cur)
        i += 1
    extracted_projects = merged_projects

    unattached = [lnk for lnk in all_links if lnk.normalized_url not in used_urls]
    return ResumeProfile(
        resume_sha256=resume_sha256,
        projects=extracted_projects,
        skills_technologies=skills_items,
        unattached_links=unattached,
    )


def apply_manual_override(
    profile: ResumeProfile,
    *,
    who: str,
    what_changed: str,
    project_index: Optional[int] = None,
    new_link: Optional[str] = None,
    new_title: Optional[str] = None,
) -> ResumeProfile:
    """Apply an auditable manual override to a ResumeProfile and mark manual_override=True."""
    if project_index is not None and 0 <= project_index < len(profile.projects):
        proj = profile.projects[project_index]
        if new_title:
            proj.title = new_title
        if new_link:
            parsed = extract_links(new_link)
            for lnk in parsed:
                if lnk not in proj.links:
                    proj.links.append(lnk)
    profile.manual_override = True
    profile.overrides.append(ManualOverride(who=who, when=time.time(), what_changed=what_changed))
    return profile
