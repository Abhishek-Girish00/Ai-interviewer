"""Quarantined display-only identity extraction & deterministic SHA-256 candidate labeling."""

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

PLATFORM_ROOT = Path(__file__).resolve().parents[1]
SUBMISSION_SRC = PLATFORM_ROOT.parent / "submission" / "src"
if str(SUBMISSION_SRC) not in sys.path:
    sys.path.insert(0, str(SUBMISSION_SRC))

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?\d[\d\s().-]{7,}\d)")
_KNOWN_SECTION_HEADINGS = {
    "EDUCATION",
    "PROJECTS",
    "SELECTED PROJECTS",
    "TECHNICAL PROJECTS",
    "ACADEMIC PROJECTS",
    "PERSONAL PROJECTS",
    "KEY PROJECTS",
    "SOFTWARE PROJECTS",
    "ENGINEERING PROJECTS",
    "SKILLS",
    "TECHNICAL SKILLS",
    "TECHNICAL INTERESTS",
    "SKILLS & TECHNOLOGIES",
    "CORE SKILLS",
    "KEY SKILLS",
    "EXPERIENCE",
    "WORK EXPERIENCE",
    "INTERNSHIPS",
    "SUMMARY",
    "OBJECTIVE",
    "PROFILE",
    "CERTIFICATIONS",
    "ACHIEVEMENTS",
    "AWARDS",
    "PUBLICATIONS",
    "RELEVANT COURSEWORK",
    "COURSEWORK",
    "LANGUAGES",
}


@dataclass(frozen=True)
class QuarantinedIdentity:
    name: Optional[str]
    email: Optional[str]
    phone: Optional[str]
    education_lines: List[str]
    blocklist_tokens: List[str]


def extract_identity(resume_text: str) -> QuarantinedIdentity:
    """Extract personal header metadata solely into isolated UI display structures (never engine inputs)."""
    from interviewer.ingest import build_quarantine, parse_resume_sections  # type: ignore

    header, sections = parse_resume_sections(resume_text)
    q = build_quarantine(header, sections, resume_text)

    email: Optional[str] = None
    phone: Optional[str] = None
    name: Optional[str] = None

    candidate_header = list(header)
    if not candidate_header:
        for ln in resume_text.splitlines():
            stripped = ln.strip()
            if not stripped:
                continue
            norm = re.sub(r"\s+", " ", stripped.rstrip(":")).upper()
            if norm in _KNOWN_SECTION_HEADINGS:
                break
            candidate_header.append(stripped)
            if len(candidate_header) >= 8:
                break

    for ln in candidate_header:
        if email is None:
            em = _EMAIL_RE.search(ln)
            if em:
                email = em.group(0)
        if phone is None:
            pm = _PHONE_RE.search(ln)
            if pm:
                phone = pm.group(0).strip()
        clean = _PHONE_RE.sub("", _EMAIL_RE.sub("", ln)).strip(" |,-•\t")
        if name is None and clean and "http" not in clean.lower() and "github" not in clean.lower() and len(clean.split()) <= 4:
            name = clean

    return QuarantinedIdentity(
        name=name,
        email=email,
        phone=phone,
        education_lines=list(q.education_lines),
        blocklist_tokens=list(q.blocklist_tokens),
    )


def assign_candidate_labels(resume_sha256s: Sequence[str]) -> Dict[str, str]:
    """Deterministically map unique resume SHA-256 hashes -> 'Candidate 001'.. ordered by hash, never file names."""
    ordered = sorted(set(resume_sha256s))
    return {sha: f"Candidate {idx:03d}" for idx, sha in enumerate(ordered, 1)}
