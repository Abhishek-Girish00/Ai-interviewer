"""Phase 2: Input ingestion, PII/education quarantine, JD parsing, build parsing, and repo matching."""

import hashlib
import os
import re
import subprocess
from typing import Any, Dict, List, Optional, Set, Tuple

from .config import GIT_COMMAND_TIMEOUT_S, hardened_git_cmd, is_safe_rel_path, resolve_default_git_ref, safe_read_host_file
from .models import BuildFactInfo, CleanInputs, Fact, Quarantine, Requirement, ResumeProject
from .sanitize import detect_injection_spans

_SECTION_HEADING = re.compile(r"^[A-Z][A-Z0-9 /&,.-]{2,45}:?$")
_BULLET_LINE = re.compile(r"^\s*(?:[-*\u2022\u25e6\u25aa\u25cf\u00b7\u2023\u2043])\s+(\S.*)$")
_CANONICAL_SECTION_ALIASES: Dict[str, str] = {
    "PROJECTS": "PROJECTS",
    "SELECTED PROJECTS": "PROJECTS",
    "TECHNICAL PROJECTS": "PROJECTS",
    "ACADEMIC PROJECTS": "PROJECTS",
    "PERSONAL PROJECTS": "PROJECTS",
    "KEY PROJECTS": "PROJECTS",
    "SOFTWARE PROJECTS": "PROJECTS",
    "ENGINEERING PROJECTS": "PROJECTS",
    "RESEARCH PROJECTS": "PROJECTS",
    "FEATURED PROJECTS": "PROJECTS",
    "NOTABLE PROJECTS": "PROJECTS",
    "OPEN SOURCE PROJECTS": "PROJECTS",
    "OPEN-SOURCE PROJECTS": "PROJECTS",
    "CAPSTONE PROJECTS": "PROJECTS",
    "PROJECTS & RESEARCH": "PROJECTS",
    "PROJECTS AND RESEARCH": "PROJECTS",
    "MAJOR PROJECTS": "PROJECTS",
    "SKILLS": "SKILLS",
    "TECHNICAL SKILLS": "SKILLS",
    "CORE SKILLS": "SKILLS",
    "KEY SKILLS": "SKILLS",
    "SKILLS & TECHNOLOGIES": "SKILLS",
    "SKILLS AND TECHNOLOGIES": "SKILLS",
    "SKILLS & TOOLS": "SKILLS",
    "LANGUAGES & TOOLS": "SKILLS",
    "TOOLS & TECHNOLOGIES": "SKILLS",
    "TECHNOLOGIES": "SKILLS",
    "TECH STACK": "SKILLS",
    "TECHNICAL STACK": "SKILLS",
    "SKILLS SUMMARY": "SKILLS",
    "PROGRAMMING LANGUAGES": "SKILLS",
    "EDUCATION": "EDUCATION",
    "ACADEMICS": "EDUCATION",
    "ACADEMIC BACKGROUND": "EDUCATION",
    "EDUCATION & CREDENTIALS": "EDUCATION",
    "EXPERIENCE": "EXPERIENCE",
    "WORK EXPERIENCE": "EXPERIENCE",
    "PROFESSIONAL EXPERIENCE": "EXPERIENCE",
    "INTERNSHIPS": "EXPERIENCE",
    "INTERNSHIP EXPERIENCE": "EXPERIENCE",
    "EMPLOYMENT": "EXPERIENCE",
    "SUMMARY": "SUMMARY",
    "PROFILE": "SUMMARY",
    "OBJECTIVE": "SUMMARY",
    "ABOUT": "SUMMARY",
    "CERTIFICATIONS": "CERTIFICATIONS",
    "CERTIFICATES": "CERTIFICATIONS",
    "ACHIEVEMENTS": "ACHIEVEMENTS",
    "HONORS": "ACHIEVEMENTS",
    "AWARDS": "ACHIEVEMENTS",
    "HONORS & AWARDS": "ACHIEVEMENTS",
    "PUBLICATIONS": "PUBLICATIONS",
    "COURSEWORK": "COURSEWORK",
    "RELEVANT COURSEWORK": "COURSEWORK",
    "TECHNICAL INTERESTS": "INTERESTS",
    "INTERESTS": "INTERESTS",
    "LANGUAGES": "LANGUAGES",
    "CONTACT": "CONTACT",
    "LINKS": "LINKS",
    "HACKATHONS": "ACTIVITIES",
    "ACTIVITIES": "ACTIVITIES",
    "VOLUNTEERING": "ACTIVITIES",
}
_SKILL_STOPWORDS: Set[str] = {
    "and", "or", "the", "for", "with", "from", "into", "via", "using", "based",
    "basic", "basics", "this", "semester", "other", "tools", "tool", "familiar",
    "experience", "proficient", "advanced", "intermediate", "beginner", "working",
    "knowledge", "concepts", "fundamentals", "exposure", "good", "strong", "etc",
    "frameworks", "libraries", "languages", "technologies", "skills", "coursework",
    "relevant", "core", "general", "various", "multiple", "systems", "system",
    "project", "projects", "results", "result", "report", "reports", "reporting",
    "analysis", "management", "simulation", "behavior", "decision", "support",
    "loop", "allocation", "locality", "optimization", "team", "members",
    "collaborative", "research", "hackathon", "benchmarking", "code", "file",
    "files", "app", "web", "mode", "used", "built", "wrote", "added", "made",
    "data", "time", "high", "low", "level", "new", "all", "one", "two", "per",
    "not", "but", "are", "was", "were", "has", "have", "can", "will", "also",
    "like", "such", "more", "some", "each", "both", "than", "then", "when",
}
_MD_HEADING = re.compile(r"^(#+)\s+(\S.*)$")
_TITLE_END = re.compile(r"\s+[-|\u2013\u2014]+(?:\s+|$)")
_URL_RE = re.compile(r"https?://\S+|[a-zA-Z0-9.-]+\.[a-z]{2,}/\S+")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_METRIC_RE = re.compile(
    r"\b\d+(?:[.,/]\d+)?\s*(?:%|x\b|ms\b|s\b|second|seconds|reads/sec|writes/sec|ops/sec|million|unit tests?|tests?|queries?)",
    re.IGNORECASE,
)
_SCOPE_PHRASES = (
    "complete backend",
    "built the",
    "from scratch",
    "end-to-end",
    "entire ",
    "100%",
    "deployed on",
    "every endpoint",
)
_ROLE_PHRASES = ("designed", "built", "wrote", "implemented", "added", "secured", "packaged", "benchmarked", "fixed")
_TECH_DICT = {
    "python", "java", "javascript", "typescript", "c++", "c++17", "c", "go", "rust", "sql",
    "sqlite", "sqlite3", "postgresql", "postgres", "mysql", "redis", "docker", "kubernetes",
    "http", "rest", "json", "jsonl", "csv", "html", "css", "canvas", "node", "node.js",
    "unittest", "junit", "argparse", "http.server", "jwt", "make", "cmake", "gdb", "valgrind",
    "posix", "git", "linux", "react", "flask", "fastapi", "django",
}
_ERROR_LINE_RE = re.compile(r"(?:error|fatal|no such file|cannot find|undefined reference)", re.IGNORECASE)
_PRONOUN_SCAN_RE = re.compile(r"\b(?:he|she|him|her|his|hers|himself|herself)\b", re.IGNORECASE)
_COLLEGE_STOPWORDS = {
    "institute", "technology", "engineering", "college", "university", "school",
    "higher", "secondary", "science", "valley", "hills", "memorial", "public",
    "academy", "vidyapith", "niketan", "b.tech", "computer", "semester", "cgpa",
    "class", "cbse", "expected", "after", "present", "bachelor", "master",
    "and", "for", "the", "with", "from", "into", "senior", "junior", "tech",
    "high", "xii", "diploma", "degree", "honours", "honors", "gpa", "out",
}


def read_utf8_text(path: str) -> str:
    """Read file bytes safely (rejecting symlinks and bounding size; UTF-8 replace)."""
    return safe_read_host_file(path).decode("utf-8", "replace")


def _sha1_short(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:12]


def _ocr_pdf_fallback(pdf_path: str, max_pages: int = 5) -> str:
    """Optional offline OCR fallback for scanned image-only PDFs using pdftoppm + tesseract."""
    import shutil
    import tempfile

    if not pdf_path or not os.path.isfile(pdf_path):
        return ""
    if shutil.which("pdftoppm") is None or shutil.which("tesseract") is None:
        return ""
    pages_txt: List[str] = []
    try:
        with tempfile.TemporaryDirectory() as td:
            prefix = os.path.join(td, "page")
            subprocess.run(
                ["pdftoppm", "-png", "-r", "150", "-f", "1", "-l", str(max_pages), pdf_path, prefix],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                check=False,
            )
            imgs = sorted(f for f in os.listdir(td) if f.endswith(".png"))[:max_pages]
            for img in imgs:
                ip = os.path.join(td, img)
                try:
                    out = subprocess.check_output(
                        ["tesseract", ip, "stdout", "--psm", "6"],
                        stdin=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=15,
                    )
                    txt = out.decode("utf-8", "replace").strip()
                    if txt:
                        pages_txt.append(txt)
                except Exception:
                    continue
    except Exception:
        return ""
    return "\n\n".join(pages_txt)


def _extract_pdf_fallback(pdf_path: str) -> str:
    """Fallback PDF text extractor when text_path is absent or empty (with optional offline OCR)."""
    if not pdf_path or not os.path.isfile(pdf_path):
        return ""
    best_txt = ""
    try:
        out = subprocess.check_output(
            ["pdftotext", "-layout", pdf_path, "-"],
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        txt = out.decode("utf-8", "replace")
        if len(re.sub(r"\s+", "", txt)) >= 40:
            return txt
        best_txt = txt
    except Exception:
        pass
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(pdf_path)
        ptxt = "\n".join(page.extract_text() or "" for page in reader.pages)
        if len(re.sub(r"\s+", "", ptxt)) >= 40:
            return ptxt
        if len(ptxt) > len(best_txt):
            best_txt = ptxt
    except Exception:
        pass
    ocr_txt = _ocr_pdf_fallback(pdf_path)
    if len(re.sub(r"\s+", "", ocr_txt)) > len(re.sub(r"\s+", "", best_txt)):
        return ocr_txt
    return best_txt


def _extract_pdf_uri_links(pdf_path: str) -> List[str]:
    """Safely extract repository URLs from PDF /URI hyperlink annotations (pure stdlib + optional pypdf)."""
    if not pdf_path or not os.path.isfile(pdf_path):
        return []
    raw_uris: List[str] = []
    # Optional pypdf pass when installed
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(pdf_path)
        for page in reader.pages[:20]:
            annots = page.get("/Annots") or []
            for ref in annots:
                try:
                    obj = ref.get_object()
                    act = obj.get("/A") or {}
                    uri = act.get("/URI")
                    if uri:
                        raw_uris.append(str(uri))
                except Exception:
                    continue
    except Exception:
        pass
    # Pure-stdlib fallback (works in minimal containers without pypdf)
    # Handles both inline /URI (...) AND indirect /URI N 0 R object references (Word/Google Docs/LaTeX).
    try:
        import zlib

        data = safe_read_host_file(pdf_path)
        uri_re = re.compile(rb"/URI\s*\(([^()]{8,300})\)")
        indirect_re = re.compile(rb"/URI\s+(\d+)\s+\d+\s+R\b")
        obj_str_re = re.compile(rb"(\d+)\s+\d+\s+obj\s*\(([^()]{8,300})\)\s*endobj")
        obj_hex_re = re.compile(rb"(\d+)\s+\d+\s+obj\s*<([0-9A-Fa-f]{16,600})>\s*endobj")

        def _scan_buf(buf: bytes) -> None:
            for m in uri_re.findall(buf):
                raw_uris.append(m.decode("latin-1", "replace"))
            indirect_ids = set(indirect_re.findall(buf))
            if indirect_ids:
                for oid, val in obj_str_re.findall(buf):
                    if oid in indirect_ids:
                        raw_uris.append(val.decode("latin-1", "replace"))
                for oid, hval in obj_hex_re.findall(buf):
                    if oid in indirect_ids:
                        try:
                            raw_uris.append(bytes.fromhex(hval.decode("ascii")).decode("utf-8", "replace"))
                        except Exception:
                            pass

        _scan_buf(data)
        # Scan bounded FlateDecode streams safely (cap decompressed bytes per stream)
        stream_re = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)
        for sm in stream_re.findall(data)[:64]:
            if len(sm) > 512 * 1024:
                continue
            try:
                dec = zlib.decompress(sm)
            except Exception:
                continue
            if len(dec) > 2 * 1024 * 1024:
                continue
            _scan_buf(dec)
    except Exception:
        pass

    repo_url_re = re.compile(
        r"^https?://(?:www\.)?(github\.com|gitlab\.com|bitbucket\.org|gitforge\.example)/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
        re.IGNORECASE,
    )
    cleaned: List[str] = []
    seen: Set[str] = set()
    for u in raw_uris:
        s = u.strip().replace("\\(", "(").replace("\\)", ")")
        m = repo_url_re.match(s)
        if not m:
            continue
        host, owner, repo = m.group(1).lower(), m.group(2), m.group(3)
        repo = repo[:-4] if repo.lower().endswith(".git") else repo
        if owner.lower() in {"explore", "topics", "settings", "features", "pricing", "marketplace", "orgs", "users"}:
            continue
        norm = f"https://{host}/{owner}/{repo}"
        if norm not in seen:
            seen.add(norm)
            cleaned.append(norm)
    return cleaned


def _attach_pdf_uri_links(projects: List[ResumeProject], pdf_uris: List[str]) -> None:
    """Deterministically attach extracted PDF /URI repo links to projects missing an inline link."""
    if not projects or not pdf_uris:
        return
    used: Set[str] = {p.link.lower() for p in projects if p.link}
    for proj in projects:
        if proj.link:
            continue
        p_norm = re.sub(r"[^a-z0-9]", "", proj.name.lower())
        p_toks = {w for w in re.findall(r"[a-z0-9]+", proj.name.lower()) if len(w) >= 3}
        best_url: Optional[str] = None
        best_score = 0
        for url in pdf_uris:
            if url.lower() in used:
                continue
            slug = url.rsplit("/", 1)[-1].lower()
            s_norm = re.sub(r"[^a-z0-9]", "", slug)
            s_toks = {w for w in re.findall(r"[a-z0-9]+", slug) if len(w) >= 3}
            score = 0
            if p_norm and s_norm and (s_norm in p_norm or p_norm in s_norm):
                score = 10 + len(p_toks & s_toks)
            elif p_toks and s_toks:
                score = len(p_toks & s_toks)
            if score > best_score:
                best_score = score
                best_url = url
        if best_url and best_score >= 1:
            proj.link = best_url
            used.add(best_url.lower())


def load_resume_text(resume: Dict[str, str]) -> str:
    """Read text_path first, falling back to pdf_path only if needed."""
    text_path = resume.get("text_path", "")
    if text_path and os.path.isfile(text_path):
        txt = read_utf8_text(text_path)
        if txt.strip():
            return txt
    return _extract_pdf_fallback(resume.get("pdf_path", ""))


def _resolve_section_heading(line: str) -> Optional[str]:
    """Return canonical uppercase section name if line is a resume section heading."""
    s = line.strip()
    if not s or len(s) > 50:
        return None
    norm = re.sub(r"\s+", " ", s.rstrip(":")).upper()
    if norm in _CANONICAL_SECTION_ALIASES:
        return _CANONICAL_SECTION_ALIASES[norm]
    return None


def parse_resume_sections(text: str) -> Tuple[List[str], Dict[str, List[str]]]:
    """Split resume into header block (before first known/uppercase heading) and canonical sections."""
    lines = [line.rstrip("\r") for line in text.split("\n")]
    header: List[str] = []
    sections: Dict[str, List[str]] = {}
    current_section: Optional[str] = None
    for line in lines:
        stripped = line.strip()
        canon = _resolve_section_heading(stripped)
        if canon is not None:
            current_section = canon
            sections.setdefault(current_section, [])
        elif current_section is not None and _SECTION_HEADING.fullmatch(stripped) and len(stripped.split()) <= 3:
            # Keep unknown short uppercase headings after the header as distinct sections
            # (never treat an ALL-CAPS candidate name at the top as a section heading!).
            # Also guard against standalone tech tokens like "C++" being misread as headings.
            if re.search(r"[A-Z]{3,}", stripped):
                current_section = stripped.rstrip(":").upper()
                sections.setdefault(current_section, [])
            else:
                sections[current_section].append(line)
        elif current_section is None:
            if stripped:
                header.append(line)
        else:
            sections[current_section].append(line)
    return header, sections


def build_quarantine(header: List[str], sections: Dict[str, List[str]], raw_text: str) -> Quarantine:
    """Move header PII, EDUCATION section, school names, and pronouns into Quarantine."""
    edu_lines = [ln for ln in sections.get("EDUCATION", []) if ln.strip()]
    pronouns = sorted(set(m.group(0).lower() for m in _PRONOUN_SCAN_RE.finditer(raw_text)))
    tokens: Set[str] = set()

    # Extract name parts, cities, emails from header
    for hline in header:
        for email in _EMAIL_RE.findall(hline):
            tokens.add(email.lower())
            local = email.split("@", 1)[0]
            for part in re.split(r"[._-]+", local):
                if len(part) >= 3:
                    tokens.add(part.lower())
        # Remove URLs before tokenizing header words
        no_url = _URL_RE.sub(" ", hline)
        no_email = _EMAIL_RE.sub(" ", no_url)
        for word in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", no_email):
            wl = word.lower()
            if wl not in {"http", "https", "example", "mailbox", "gitforge"}:
                tokens.add(wl)

    # Extract college/school/city names from EDUCATION
    for eline in edu_lines:
        for word in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", eline):
            wl = word.lower()
            if wl not in _COLLEGE_STOPWORDS and not wl.isdigit():
                tokens.add(wl)

    return Quarantine(
        header_lines=header,
        education_lines=edu_lines,
        pronouns_found=pronouns,
        blocklist_tokens=tuple(sorted(tokens)),
    )


def _extract_skills_tokens(sections: Dict[str, List[str]]) -> List[str]:
    skills_lines = sections.get("SKILLS", [])
    tokens: Set[str] = set()
    for line in skills_lines:
        # Remove label prefix like "Languages:"
        body = line.split(":", 1)[1] if ":" in line else line
        for part in re.split(r"[,;/()|]+", body):
            cleaned = part.strip(" .\t").lower()
            if cleaned and len(cleaned) >= 2 and cleaned not in _SKILL_STOPWORDS:
                tokens.add(cleaned)
                for w in cleaned.split():
                    if len(w) >= 2 and (w in _TECH_DICT or w not in _SKILL_STOPWORDS):
                        tokens.add(w)
    return sorted(tokens)


def _extract_projects_from_section(
    project_lines: List[str],
    skills_tokens: List[str],
    fact_store: Dict[str, Fact],
) -> Tuple[List[ResumeProject], List[Fact]]:
    """Parse 1..6+ projects from PROJECTS section lines."""
    # Identify project blocks: a title line followed by optional URL line and bullet lines.
    blocks: List[Tuple[str, Optional[str], List[str]]] = []
    i = 0
    n = len(project_lines)
    while i < n:
        line = project_lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        if _BULLET_LINE.match(line):
            # Orphan bullet attached to previous project if any
            if blocks:
                blocks[-1][2].append(stripped)
            i += 1
            continue
        # Title line (possibly containing URL on same line or next line)
        url_match = _URL_RE.search(stripped)
        url: Optional[str] = url_match.group(0) if url_match else None
        title_part = stripped[: url_match.start()].strip() if url_match else stripped
        i += 1
        if url is None and i < n:
            nxt = project_lines[i].strip()
            nxt_url = _URL_RE.search(nxt)
            if nxt_url and not _BULLET_LINE.match(project_lines[i]):
                url = nxt_url.group(0)
                i += 1
        raw_bullets: List[str] = []
        while i < n:
            cur = project_lines[i]
            cur_s = cur.strip()
            if not cur_s:
                # Blank line may end project or appear between bullets; peek next non-empty
                j = i + 1
                while j < n and not project_lines[j].strip():
                    j += 1
                if j < n and _BULLET_LINE.match(project_lines[j]):
                    i += 1
                    continue
                break
            if _BULLET_LINE.match(cur):
                raw_bullets.append(cur_s)
                i += 1
            elif raw_bullets and cur[:1] in (" ", "\t"):
                raw_bullets[-1] += " " + cur_s
                i += 1
            else:
                break
        name = _TITLE_END.split(title_part)[0].strip(" \t:(") or f"Project {len(blocks) + 1}"
        blocks.append((name, url, raw_bullets))

    # Merge 2-line project headers (e.g., "Title | GitHub" followed by subtitle line + bullets)
    merged_blocks: List[Tuple[str, Optional[str], List[str]]] = []
    bi = 0
    while bi < len(blocks):
        b_name, b_url, b_bullets = blocks[bi]
        if not b_bullets and bi + 1 < len(blocks) and blocks[bi + 1][2]:
            n_name, n_url, n_bullets = blocks[bi + 1]
            # Carry subtitle line into bullets only if it looks like tech/metadata, and preserve header title
            merged_bullets = list(n_bullets)
            if n_name and n_name != b_name:
                merged_bullets.insert(0, n_name)
            merged_blocks.append((b_name, b_url or n_url, merged_bullets))
            bi += 2
            continue
        merged_blocks.append((b_name, b_url, b_bullets))
        bi += 1
    blocks = merged_blocks

    projects: List[ResumeProject] = []
    resume_facts: List[Fact] = []
    skills_set = set(skills_tokens)
    for idx, (name, url, raw_bullets) in enumerate(blocks, 1):
        bullet_texts: List[str] = []
        bullet_fact_ids: List[str] = []
        techs: Set[str] = set()
        metrics: List[str] = []
        scopes: List[str] = []
        roles: List[str] = []

        for b_idx, raw_b in enumerate(raw_bullets, 1):
            m = _BULLET_LINE.match(raw_b)
            clean_b = m.group(1).strip() if m else raw_b.strip()
            fid = f"resume_p{idx}_b{b_idx}_{_sha1_short(raw_b)}"
            fact = Fact(
                id=fid,
                type="resume",
                exact_text=raw_b,
                source_hash=_sha1_short(raw_b),
                trust="trusted",
                meta={"project": name, "clean_text": clean_b},
            )
            fact_store[fid] = fact
            resume_facts.append(fact)
            bullet_texts.append(raw_b)
            bullet_fact_ids.append(fid)

            low = clean_b.lower()
            for tok in re.findall(r"[a-z0-9+#.-]+", low):
                t = tok.strip(".,;:()")
                if (t in _TECH_DICT or t in skills_set) and t not in _SKILL_STOPWORDS:
                    techs.add(t)
            for mm in _METRIC_RE.findall(clean_b):
                metrics.append(mm.strip())
            for sp in _SCOPE_PHRASES:
                if sp in low:
                    scopes.append(sp.strip())
            for rp in _ROLE_PHRASES:
                if re.search(r"\b" + re.escape(rp) + r"\b", low):
                    roles.append(rp)

        projects.append(
            ResumeProject(
                id=f"proj_{idx:02d}",
                name=name,
                link=url,
                bullets=bullet_texts,
                bullet_fact_ids=bullet_fact_ids,
                technologies=sorted(techs),
                metrics=metrics,
                scope_phrases=sorted(set(scopes)),
                role_phrases=sorted(set(roles)),
            )
        )
    return projects, resume_facts


def parse_job_description_markdown(
    jd_text: str, fact_store: Optional[Dict[str, Fact]] = None
) -> List[Requirement]:
    """Parse Markdown job description into concrete requirements with must_have rules."""
    lines = [ln.rstrip("\r") for ln in jd_text.split("\n")]
    current_heading = ""
    current_label: Optional[str] = None  # "must" | "nice" | "skip" | None
    in_requirements_section = False
    has_requirements_heading = any(
        (m := _MD_HEADING.fullmatch(ln.strip())) is not None
        and m.group(2).lower().startswith("requirements")
        for ln in lines
    )

    items: List[Tuple[str, Optional[str]]] = []  # (raw_bullet, label)
    wrapped = False

    for line in lines:
        stripped = line.strip()
        h = _MD_HEADING.fullmatch(stripped)
        if h is not None:
            current_heading = h.group(2).strip().lower()
            wrapped = False
            if "what we offer" in current_heading or "how to apply" in current_heading or "about" in current_heading:
                current_label = "skip"
                in_requirements_section = False
            elif current_heading.startswith("requirements"):
                in_requirements_section = True
                current_label = None
            elif "must have" in current_heading or "required" in current_heading:
                in_requirements_section = True
                current_label = "must"
            elif "nice to have" in current_heading or "preferred" in current_heading or "good to have" in current_heading:
                in_requirements_section = True
                current_label = "nice"
            else:
                if not has_requirements_heading:
                    current_label = None
                else:
                    in_requirements_section = False
                    current_label = "skip"
            continue

        low = stripped.lower()
        if re.match(r"^(?:must\s*have|required(?:\s+skills)?)\s*:\s*$", low):
            current_label = "must"
            wrapped = False
            continue
        if re.match(r"^(?:nice\s*to\s*have|preferred|good\s*to\s*have|bonus)\s*:\s*$", low):
            current_label = "nice"
            wrapped = False
            continue
        if re.match(r"^(?:what we offer|benefits|perks)\s*:\s*$", low):
            current_label = "skip"
            wrapped = False
            continue

        if current_label == "skip":
            wrapped = False
            continue
        if has_requirements_heading and not in_requirements_section and current_label not in ("must", "nice"):
            wrapped = False
            continue

        bm = _BULLET_LINE.match(line)
        if bm is not None:
            items.append((stripped, current_label))
            wrapped = True
        elif wrapped and line[:1] in (" ", "\t") and stripped:
            prev_raw, prev_lbl = items[-1]
            items[-1] = (prev_raw + " " + stripped, prev_lbl)
        else:
            wrapped = False

    reqs: List[Requirement] = []
    for idx, (raw_bullet, lbl) in enumerate(items, 1):
        bm = _BULLET_LINE.match(raw_bullet)
        clean_text = bm.group(1).strip() if bm else raw_bullet.strip()
        low = clean_text.lower()
        if lbl == "must":
            must_have = True
            rule = "section_label_must_have"
        elif lbl == "nice":
            must_have = False
            rule = "section_label_nice_to_have"
        else:
            if any(cue in low for cue in ("must", "required", "essential")):
                must_have = True
                rule = "cue_word_must_required"
            elif any(cue in low for cue in ("nice", "preferred", "bonus", "plus")):
                must_have = False
                rule = "cue_word_nice_preferred"
            else:
                must_have = True
                rule = "default_requirement_must_have"

        fid = f"jd_req_{idx:02d}_{_sha1_short(raw_bullet)}"
        if fact_store is not None:
            fact_store[fid] = Fact(
                id=fid,
                type="job_description",
                exact_text=raw_bullet,
                source_hash=_sha1_short(raw_bullet),
                trust="trusted",
            )
        kws = tuple(
            sorted(
                {
                    w
                    for w in re.findall(r"[a-z0-9+#.-]{2,}", low)
                    if w not in {"the", "and", "for", "with", "you", "can", "your", "have", "are", "from", "that", "this"}
                }
            )
        )
        reqs.append(
            Requirement(
                id=f"req_{idx:02d}",
                text=clean_text,
                raw_line=raw_bullet,
                must_have=must_have,
                weight=3 if must_have else 1,
                rule=rule,
                fact_id=fid,
                keywords=kws,
            )
        )
    return reqs


def _parse_build_results(
    build_results: List[Dict[str, Any]],
    fact_store: Dict[str, Fact],
) -> Dict[str, BuildFactInfo]:
    infos: Dict[str, BuildFactInfo] = {}
    for entry in build_results:
        repo = str(entry.get("repo", ""))
        status = str(entry.get("status", "unknown"))
        build_log_path = str(entry.get("build_log_path", ""))
        run_output_path = entry.get("run_output_path")
        run_command = entry.get("run_command")
        run_exit_code = entry.get("run_exit_code")
        build_log = read_utf8_text(build_log_path) if build_log_path and os.path.isfile(build_log_path) else ""
        error_quote: Optional[str] = None
        first_nonempty: Optional[str] = None
        for line in build_log.splitlines():
            s = line.strip()
            if not s:
                continue
            if first_nonempty is None:
                first_nonempty = s
            if status == "failure" and _ERROR_LINE_RE.search(s):
                error_quote = s[:200]
                break
        if status == "failure" and error_quote is None:
            error_quote = first_nonempty[:200] if first_nonempty else None
        quote_for_fact = error_quote if status == "failure" else (first_nonempty[:160] if first_nonempty else "")
        bfid = f"build_{repo}_{_sha1_short(quote_for_fact or status)}"
        fact_store[bfid] = Fact(
            id=bfid,
            type="build",
            repo=repo,
            exact_text=quote_for_fact or "",
            source_hash=_sha1_short(build_log),
            trust="trusted",
            meta={"status": status, "build_log": build_log, "run_output": ""},
        )

        # Parse test counts and runtime facts
        tests_total: Optional[int] = None
        tests_passed: Optional[int] = None
        test_names: List[str] = []
        run_numbers: List[str] = []
        run_fact_ids: List[str] = []

        combined_logs = [build_log]
        # Only read run output if run fields are non-null
        run_out_text = ""
        if run_output_path is not None and run_command is not None and os.path.isfile(str(run_output_path)):
            run_out_text = read_utf8_text(str(run_output_path))
            combined_logs.append(run_out_text)
            fact_store[bfid].meta["run_output"] = run_out_text

        for src_text in combined_logs:
            for line in src_text.splitlines():
                s = line.strip()
                if not s:
                    continue
                m_ran = re.search(r"\bRan\s+(\d+)\s+tests?\b", s)
                if m_ran:
                    tests_total = int(m_ran.group(1))
                    tests_passed = tests_total
                m_tap = re.match(r"^(ok|not ok)\s+(\d+)\s+-\s+(.+)$", s)
                if m_tap:
                    test_names.append(m_tap.group(3).strip())
                m_pass = re.match(r"^(PASS|FAIL)\s+([A-Za-z0-9_.$]+)", s)
                if m_pass:
                    test_names.append(m_pass.group(2).strip())
                m_ut = re.match(r"^(test_[A-Za-z0-9_]+)\s+\([^)]+\)\s+\.\.\.\s+(ok|FAIL)", s)
                if m_ut:
                    test_names.append(m_ut.group(1))
                m_ok_line = re.match(r"^ok\s+([^:]+:\s*.*)$", s)
                if m_ok_line:
                    test_names.append(m_ok_line.group(1).strip())

        if tests_total is None and test_names:
            # Count unique PASS/ok lines when no explicit "Ran N tests" summary
            tests_total = len(test_names)
            tests_passed = tests_total

        if run_out_text:
            for line in run_out_text.splitlines():
                s = line.strip()
                if not s:
                    continue
                nums = re.findall(r"\b\d+(?:\.\d+)?%?", s)
                if nums:
                    run_numbers.extend(nums[:5])
                if len(run_fact_ids) < 8 and (nums or "->" in s or ":" in s):
                    rfid = f"run_{repo}_{len(run_fact_ids) + 1}_{_sha1_short(s)}"
                    fact_store[rfid] = Fact(
                        id=rfid,
                        type="build",
                        repo=repo,
                        exact_text=s[:180],
                        source_hash=_sha1_short(s),
                        trust="trusted",
                        meta={"kind": "run_output_line"},
                    )
                    run_fact_ids.append(rfid)

        infos[repo] = BuildFactInfo(
            repo=repo,
            status=status,
            build_command=str(entry.get("build_command", "")),
            build_exit_code=int(entry.get("build_exit_code", 0)),
            build_log_path=build_log_path,
            run_command=run_command,
            run_exit_code=run_exit_code,
            run_output_path=run_output_path,
            error_quote=error_quote,
            build_fact_id=bfid,
            run_tests_total=tests_total,
            run_tests_passed=tests_passed,
            run_test_names=sorted(set(test_names)),
            run_numbers=run_numbers[:20],
            run_fact_ids=run_fact_ids,
        )
    return infos


def _repo_readme_title_and_keywords(repo_path: str) -> Tuple[str, Set[str]]:
    """Read README.md and manifest files from default branch via git for fallback repo matching."""
    title = ""
    kws: Set[str] = set()
    try:
        git_ref = resolve_default_git_ref(repo_path)
        listed = subprocess.check_output(
            hardened_git_cmd(repo_path, "ls-tree", "-r", "-z", git_ref),
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=GIT_COMMAND_TIMEOUT_S,
        )
        paths = []
        for entry in listed.split(b"\0"):
            if b"\t" in entry:
                mode_part, rel_b = entry.split(b"\t", 1)
                if not mode_part.startswith(b"100644") and not mode_part.startswith(b"100755"):
                    continue
                rel_p = rel_b.decode("utf-8", "replace")
                if is_safe_rel_path(rel_p):
                    paths.append(rel_p)
        for p in sorted(paths):
            pl = p.lower()
            if pl in ("readme.md", "readme.txt", "readme") or pl in ("package.json", "pyproject.toml", "makefile"):
                blob = subprocess.check_output(
                    hardened_git_cmd(repo_path, "cat-file", "blob", f"{git_ref}:{p}"),
                    stdin=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=GIT_COMMAND_TIMEOUT_S,
                ).decode("utf-8", "replace")
                if pl.startswith("readme") and not title:
                    for line in blob.splitlines():
                        s = line.strip().lstrip("#").strip()
                        if s:
                            title = s.lower()
                            break
                kws.update(re.findall(r"[a-z0-9]{3,}", blob.lower())[:80])
    except Exception:
        pass
    return title, kws


def match_projects_to_repos(
    projects: List[ResumeProject],
    repos: List[Dict[str, str]],
    build_infos: Dict[str, BuildFactInfo],
) -> Tuple[List[ResumeProject], List[str]]:
    """Deterministically match resume projects 1-to-1 to repos."""
    used_repos: Set[str] = set()
    repo_by_name = {r["name"]: r for r in repos}

    # Pass 1: exact URL match or last URL path segment == repo name
    for proj in projects:
        if proj.link:
            link_clean = proj.link.rstrip("/")
            last_seg = link_clean.rsplit("/", 1)[-1].lower()
            matched_repo: Optional[str] = None
            for r in sorted(repos, key=lambda x: x["name"]):
                if r["name"] in used_repos:
                    continue
                rurl = r.get("url", "").rstrip("/")
                if rurl and link_clean.lower() == rurl.lower():
                    matched_repo = r["name"]
                    break
                if last_seg == r["name"].lower():
                    matched_repo = r["name"]
                    break
            if matched_repo:
                proj.repo = matched_repo
                proj.build_status = build_infos[matched_repo].status if matched_repo in build_infos else "unknown"
                used_repos.add(matched_repo)

    # Pass 2: token similarity fallback (project name vs repo name, README title, manifest/README keywords)
    remaining_repos = [r for r in sorted(repos, key=lambda x: x["name"]) if r["name"] not in used_repos]
    if remaining_repos:
        repo_meta = {r["name"]: _repo_readme_title_and_keywords(r["path"]) for r in remaining_repos}
        for proj in projects:
            if proj.repo is not None:
                continue
            p_tokens = set(re.findall(r"[a-z0-9]{2,}", proj.name.lower()))
            b_tokens = set(re.findall(r"[a-z0-9]{3,}", " ".join(proj.bullets).lower()))
            scored: List[Tuple[float, str]] = []
            for r in remaining_repos:
                rname = r["name"]
                if rname in used_repos:
                    continue
                r_tokens = set(re.findall(r"[a-z0-9]{2,}", rname.lower()))
                rtitle, rkws = repo_meta[rname]
                title_tokens = set(re.findall(r"[a-z0-9]{2,}", rtitle))
                name_overlap = len(p_tokens & (r_tokens | title_tokens))
                kw_overlap = len(b_tokens & rkws)
                score = 3.0 * name_overlap + 0.25 * kw_overlap
                if score > 0:
                    scored.append((score, rname))
            if scored:
                scored.sort(key=lambda item: (-item[0], item[1]))
                best_repo = scored[0][1]
                proj.repo = best_repo
                proj.build_status = build_infos[best_repo].status if best_repo in build_infos else "unknown"
                used_repos.add(best_repo)

    unmatched_repos = sorted(rname for rname in repo_by_name if rname not in used_repos)
    return projects, unmatched_repos


def ingest_inputs(
    resume: Dict[str, str],
    repos: List[Dict[str, str]],
    job_description: Dict[str, str],
    build_results: List[Dict[str, Any]],
    mode: str,
) -> Tuple[CleanInputs, Quarantine, List[str]]:
    """Ingest all candidate inputs, isolate PII into Quarantine, and return CleanInputs."""
    fact_store: Dict[str, Fact] = {}
    resume_raw = load_resume_text(resume)
    header, sections = parse_resume_sections(resume_raw)
    quarantine = build_quarantine(header, sections, resume_raw)

    skills_tokens = _extract_skills_tokens(sections)
    proj_lines = sections.get("PROJECTS", [])
    projects, resume_facts = _extract_projects_from_section(proj_lines, skills_tokens, fact_store)
    _attach_pdf_uri_links(projects, _extract_pdf_uri_links(resume.get("pdf_path", "")))

    # Fallback if resume had no PROJECTS heading or 0 parsed projects
    if not projects and repos:
        for idx, r in enumerate(sorted(repos, key=lambda x: x["name"]), 1):
            projects.append(
                ResumeProject(
                    id=f"proj_{idx:02d}",
                    name=r["name"],
                    link=r.get("url"),
                    bullets=[],
                    bullet_fact_ids=[],
                    technologies=[],
                    metrics=[],
                    scope_phrases=[],
                    role_phrases=[],
                    repo=r["name"],
                )
            )

    jd_text = read_utf8_text(job_description["path"]) if job_description.get("path") else ""
    requirements = parse_job_description_markdown(jd_text, fact_store)
    build_infos = _parse_build_results(build_results, fact_store)

    # Check if resume text itself has injection attempts
    injection_fact_ids: List[str] = []
    for rf in resume_facts:
        if detect_injection_spans(rf.exact_text):
            rf_untrusted = Fact(
                id=rf.id,
                type=rf.type,
                exact_text=rf.exact_text,
                source_hash=rf.source_hash,
                trust="untrusted_instruction",
                meta=rf.meta,
            )
            fact_store[rf.id] = rf_untrusted
            injection_fact_ids.append(rf.id)

    matched_projects, unmatched_repos = match_projects_to_repos(projects, repos, build_infos)
    # Create synthetic ResumeProject entries for unmatched repos so they are never dropped from verification
    for idx, rname in enumerate(unmatched_repos, len(matched_projects) + 1):
        matched_projects.append(
            ResumeProject(
                id=f"proj_{idx:02d}",
                name=f"Unlisted repo: {rname}",
                link=None,
                bullets=[],
                bullet_fact_ids=[],
                technologies=[],
                metrics=[],
                scope_phrases=[],
                role_phrases=[],
                repo=rname,
                build_status=build_infos[rname].status if rname in build_infos else "unknown",
            )
        )

    clean = CleanInputs(
        mode=mode,
        resume_facts=resume_facts,
        resume_projects=matched_projects,
        skills_tokens=skills_tokens,
        requirements=requirements,
        repos=sorted(repos, key=lambda r: r["name"]),
        build_infos=build_infos,
        fact_store=fact_store,
        injection_fact_ids=injection_fact_ids,
    )
    return clean, quarantine, unmatched_repos
