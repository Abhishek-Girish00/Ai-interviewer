"""Job description vagueness checker and engine-format converter with cue-word provenance."""

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from .parse import parse_jd_markdown

_VAGUE_PHRASES = (
    "passionate",
    "rockstar",
    "ninja",
    "wizard",
    "fast-paced",
    "team player",
    "self-starter",
    "wear many hats",
    "hit the ground running",
    "synergy",
    "dynamic environment",
    "excellent communication",
)

_ACTIONABLE_VERBS_RE = re.compile(
    r"\b(?:build|built|design|designed|write|wrote|test|tested|debug|debugged|deploy|deployed|"
    r"query|queries|schema|api|http|rest|sql|git|python|java|node|go|react|vue|angular|rust|c\+\+|"
    r"docker|linux|android|ios|swift|kotlin|profile|measure|automate|implement|parse|validate|"
    r"monitor|secure|benchmark|index|cache|pipeline|etl|ci/cd|terraform|kubernetes)\b",
    re.IGNORECASE,
)


@dataclass
class CheckResult:
    valid: bool
    total: int
    must_have_count: int
    nice_to_have_count: int
    issues: List[str]
    parsed: Dict[str, Any]


def check_jd_markdown(markdown_text: str) -> CheckResult:
    """Validate that a JD parses cleanly to concrete, verifiable requirements."""
    parsed = parse_jd_markdown(markdown_text)
    items = parsed["requirements"]
    issues: List[str] = []

    if parsed["total"] == 0:
        issues.append(
            "Parsed 0 requirements: engine parser requires Markdown bullet lines ('- Requirement') under a Requirements / Must have / Nice to have section."
        )
    else:
        if parsed["must_have_count"] == 0:
            issues.append("No Must have requirements found; add a 'Must have:' heading above essential bullets.")
        vague_hits = 0
        short_hits = 0
        concrete_hits = 0
        for r in items:
            txt = r["text"].lower()
            if any(vp in txt for vp in _VAGUE_PHRASES) and not _ACTIONABLE_VERBS_RE.search(txt):
                vague_hits += 1
            if len(txt.split()) < 4:
                short_hits += 1
            if _ACTIONABLE_VERBS_RE.search(txt):
                concrete_hits += 1
        if concrete_hits == 0:
            issues.append(
                "Requirements are too vague: none mention concrete engineering tasks, artifacts, or verifiable technologies."
            )
        if vague_hits > 0:
            issues.append(
                f"{vague_hits} bullet(s) contain generic buzzwords without verifiable technical skills."
            )
        if short_hits == len(items):
            issues.append("All bullets are under 4 words; expand each into one concrete checkable expectation.")

    return CheckResult(
        valid=len(issues) == 0,
        total=parsed["total"],
        must_have_count=parsed["must_have_count"],
        nice_to_have_count=parsed["nice_to_have_count"],
        issues=issues,
        parsed=parsed,
    )


def convert_jd_to_engine_format(raw_text: str, title: str = "Converted Role") -> Dict[str, Any]:
    """Convert raw prose or mixed JD text into engine-parseable Markdown with per-bullet cue rules."""
    lines = [ln.strip() for ln in raw_text.replace("\r\n", "\n").split("\n") if ln.strip()]
    extracted_title = title
    must_bullets: List[Tuple[str, str]] = []
    nice_bullets: List[Tuple[str, str]] = []

    section_hint: str = "none"  # "must" | "nice" | "skip" | "none"
    candidates: List[Tuple[str, str]] = []

    for ln in lines:
        if ln.startswith("# ") and extracted_title == title:
            extracted_title = ln[2:].strip() or title
            continue
        is_bullet = bool(re.match(r"^(?:[-*\u2022]|\d+[.)])\s+", ln))
        low = ln.lower().lstrip("# ").rstrip(":").strip()
        if not is_bullet:
            if any(k in low for k in ("must have", "required", "essential", "mandatory")) and len(low.split()) <= 5:
                section_hint = "must"
                continue
            if any(k in low for k in ("nice to have", "preferred", "bonus", "good to have", "optional")) and len(low.split()) <= 6:
                section_hint = "nice"
                continue
            if any(k in low for k in ("what we offer", "benefits", "perks", "how to apply")) and len(low.split()) <= 5:
                section_hint = "skip"
                continue
        if section_hint == "skip":
            continue

        stripped = re.sub(r"^(?:[-*\u2022]|\d+[.)])\s*", "", ln).strip()
        if not stripped:
            continue
        # Split dense multi-sentence paragraphs cleanly into candidate lines when no bullets existed
        if len(stripped) > 140 and ". " in stripped and not ln.startswith(("-", "*", "•")):
            parts = [p.strip().rstrip(".") for p in stripped.split(". ") if len(p.strip()) >= 12]
            for p in parts:
                candidates.append((p, section_hint))
        else:
            candidates.append((stripped, section_hint))

    if not candidates:
        raise ValueError("Cannot convert empty job description text into requirements.")

    placed: List[Dict[str, str]] = []
    for txt, sec in candidates:
        low = txt.lower()
        if sec == "nice":
            nice_bullets.append((txt, "section_label_nice_to_have"))
            placed.append({"bullet": txt, "bucket": "nice_to_have", "cue_rule": "section_label_nice_to_have"})
        elif sec == "must":
            must_bullets.append((txt, "section_label_must_have"))
            placed.append({"bullet": txt, "bucket": "must_have", "cue_rule": "section_label_must_have"})
        elif any(cue in low for cue in ("nice to have", "preferred", "bonus", "plus", "optional")):
            nice_bullets.append((txt, "cue_word_nice_preferred"))
            placed.append({"bullet": txt, "bucket": "nice_to_have", "cue_rule": "cue_word_nice_preferred"})
        elif any(cue in low for cue in ("must", "required", "essential")):
            must_bullets.append((txt, "cue_word_must_required"))
            placed.append({"bullet": txt, "bucket": "must_have", "cue_rule": "cue_word_must_required"})
        else:
            must_bullets.append((txt, "default_requirement_must_have"))
            placed.append({"bullet": txt, "bucket": "must_have", "cue_rule": "default_requirement_must_have"})

    md_lines: List[str] = [f"# {extracted_title}", "", "## Requirements", ""]
    if must_bullets:
        md_lines.extend(["Must have:", ""])
        for b, _ in must_bullets:
            md_lines.append(f"- {b}")
        md_lines.append("")
    if nice_bullets:
        md_lines.extend(["Nice to have:", ""])
        for b, _ in nice_bullets:
            md_lines.append(f"- {b}")
        md_lines.append("")

    markdown_out = "\n".join(md_lines)
    reparsed = parse_jd_markdown(markdown_out)
    if reparsed["total"] == 0:
        raise ValueError("Converted output parsed to zero requirements.")

    return {
        "markdown": markdown_out,
        "placed_bullets": placed,
        "parsed": reparsed,
    }
