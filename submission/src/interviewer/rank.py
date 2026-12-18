"""Phase 9: Stateless, explainable, reproducible candidate ranking from reports and JD only."""

import os
from typing import Any, Dict, List, Optional

from .config import PLAUSIBLE_NULL_AVG, RANK_WEIGHT_DEPTH, RANK_WEIGHT_JOB_FIT, RANK_WEIGHT_OWNERSHIP
from .ingest import parse_job_description_markdown, read_utf8_text
from .models import Requirement
from .sanitize import safe_one_line


def _load_jd_text(job_description: Any) -> str:
    if isinstance(job_description, dict):
        path = job_description.get("path", "")
        if isinstance(path, str) and path and os.path.isfile(path):
            return read_utf8_text(path)
        if isinstance(job_description.get("text"), str):
            return job_description["text"]
    elif isinstance(job_description, str):
        if os.path.isfile(job_description):
            return read_utf8_text(job_description)
        return job_description
    return ""


def _valid_level(val: Any) -> Optional[int]:
    if isinstance(val, int) and not isinstance(val, bool) and 1 <= val <= 4:
        return val
    return None


def _score_candidate(
    candidate_id: str,
    report: Any,
    requirements: List[Requirement],
) -> Dict[str, Any]:
    """Tolerantly parse one report and compute [lower, upper] score interval and tie-breakers."""
    if not isinstance(report, dict) or not isinstance(report.get("skills"), dict) or "verdict" not in report:
        return {
            "candidate": candidate_id,
            "malformed": True,
            "not_author_explicit": False,
            "lower": -1.0,
            "upper": -1.0,
            "expected": -1.0,
            "must_have_cov": 0.0,
            "verified_ev_count": 0,
            "null_fields": ["report unreadable"],
            "summary_note": "report unreadable",
        }

    verdict = report.get("verdict")
    if verdict not in ("Author", "Not Author", "Inconclusive"):
        verdict = "Inconclusive"

    top_ev_raw = report.get("evidence")
    top_ev: List[Any] = top_ev_raw if isinstance(top_ev_raw, list) else []
    proj_raw = report.get("projects")
    proj_list: List[Any] = proj_raw if isinstance(proj_raw, list) else []
    skills_raw = report.get("skills")
    skills: Dict[str, Any] = skills_raw if isinstance(skills_raw, dict) else {}
    jf_raw = report.get("job_fit")
    jf_list: List[Any] = jf_raw if isinstance(jf_raw, list) else []
    must_raw = report.get("must_have_flags")
    must_flags: List[Any] = must_raw if isinstance(must_raw, list) else []

    # Map requirement weights from JD parser (must_have=3, nice_to_have=1)
    req_weight_by_text = {r.text.strip(): (3 if r.must_have else 1, r.must_have) for r in requirements}
    null_fields: List[str] = []

    # 1. Weighted job_fit term (0.55)
    jf_weight_total = 0.0
    jf_lower_sum = 0.0
    jf_upper_sum = 0.0
    must_have_covered = 0
    must_have_total = 0

    for idx, entry in enumerate(jf_list):
        if not isinstance(entry, dict):
            continue
        rtext = str(entry.get("requirement", "")).strip()
        if rtext in req_weight_by_text:
            w, is_must = req_weight_by_text[rtext]
        elif idx < len(must_flags) and isinstance(must_flags[idx], bool):
            is_must = must_flags[idx]
            w = 3 if is_must else 1
        else:
            is_must = True
            w = 1
        if is_must:
            must_have_total += 1
        lvl = _valid_level(entry.get("level"))
        jf_weight_total += w
        if lvl is not None:
            norm = lvl / 4.0
            jf_lower_sum += w * norm
            jf_upper_sum += w * norm
            if is_must:
                must_have_covered += 1
        else:
            jf_upper_sum += w * PLAUSIBLE_NULL_AVG

    if jf_weight_total > 0:
        jf_lower = jf_lower_sum / jf_weight_total
        jf_upper = jf_upper_sum / jf_weight_total
    else:
        jf_lower = 0.0
        jf_upper = PLAUSIBLE_NULL_AVG
        null_fields.append("job_fit empty")

    must_have_cov = (must_have_covered / must_have_total) if must_have_total > 0 else 0.0

    # 2. Verified ownership strength term (0.30)
    own_raw = skills.get("ownership")
    own_obj: Dict[str, Any] = own_raw if isinstance(own_raw, dict) else {}
    own_lvl = _valid_level(own_obj.get("level"))
    ost_raw = report.get("ownership_strength")
    own_strength_meta: Dict[str, Any] = ost_raw if isinstance(ost_raw, dict) else {}
    pos_sigs = own_strength_meta.get("positive_signals")
    concerns = own_strength_meta.get("concerns")

    if isinstance(pos_sigs, int) and isinstance(concerns, int):
        raw_own = max(0.0, min(1.0, (pos_sigs - concerns) / 3.0))
    else:
        # Derive cleanly from standard report fields if extra fields stripped
        base = 0.75 if verdict == "Author" else (0.30 if verdict == "Inconclusive" else 0.0)
        lvl_bonus = (own_lvl / 4.0) * 0.25 if own_lvl is not None else 0.0
        raw_own = max(0.0, min(1.0, base + lvl_bonus))

    if verdict == "Author":
        own_lower = max(0.5, raw_own)
        own_upper = max(own_lower, raw_own)
    elif verdict == "Inconclusive":
        own_lower = min(0.45, raw_own * 0.8)
        own_upper = max(own_lower, min(0.85, raw_own + 0.30))
        if own_lvl is None:
            null_fields.append("ownership null")
    else:
        own_lower = 0.0
        own_upper = 0.0

    # Explicit Not Author check: only sit strictly below Author/Inconclusive when explicit contradiction evidence exists
    has_explicit_contradiction = verdict == "Not Author" and (
        len(top_ev) > 0
        or any(
            isinstance(p, dict) and p.get("verdict") == "Not Author" and len(p.get("evidence") or []) > 0
            for p in proj_list
        )
    )

    # 3. Depth levels term (0.15): understanding + design_reasoning
    depth_lowers: List[float] = []
    depth_uppers: List[float] = []
    for dkey in ("understanding", "design_reasoning"):
        d_raw = skills.get(dkey)
        dobj: Dict[str, Any] = d_raw if isinstance(d_raw, dict) else {}
        dlvl = _valid_level(dobj.get("level"))
        if dlvl is not None:
            depth_lowers.append(dlvl / 4.0)
            depth_uppers.append(dlvl / 4.0)
        else:
            depth_lowers.append(0.0)
            depth_uppers.append(PLAUSIBLE_NULL_AVG)
            null_fields.append(f"{dkey} null")

    depth_lower = sum(depth_lowers) / 2.0
    depth_upper = sum(depth_uppers) / 2.0

    lower = RANK_WEIGHT_JOB_FIT * jf_lower + RANK_WEIGHT_OWNERSHIP * own_lower + RANK_WEIGHT_DEPTH * depth_lower
    upper = RANK_WEIGHT_JOB_FIT * jf_upper + RANK_WEIGHT_OWNERSHIP * own_upper + RANK_WEIGHT_DEPTH * depth_upper
    if has_explicit_contradiction:
        # Demote explicitly verified Not Author below Author and Inconclusive
        lower = max(0.0, lower * 0.25 - 0.5)
        upper = max(lower, upper * 0.25 - 0.2)
    expected = (lower + upper) / 2.0

    # Count verified evidence items (never count answer word length or resume length!)
    ev_items = len(top_ev)
    for dkey in ("ownership", "understanding", "design_reasoning"):
        d_item = skills.get(dkey)
        if isinstance(d_item, dict) and isinstance(d_item.get("evidence"), list):
            ev_items += len(d_item["evidence"])
    for jf in jf_list:
        if isinstance(jf, dict) and _valid_level(jf.get("level")) is not None and isinstance(jf.get("evidence"), list):
            ev_items += len(jf["evidence"])

    # Build grounded summary note
    author_projs = [
        str(p.get("name"))
        for p in proj_list
        if isinstance(p, dict) and p.get("verdict") == "Author"
    ]
    top_jf = [
        f"{str(e.get('requirement', '')).split(':', 1)[0]} L{e.get('level')}"
        for e in jf_list
        if isinstance(e, dict) and _valid_level(e.get("level")) is not None
    ]
    summary_bits = [f"verdict {verdict}"]
    if author_projs:
        summary_bits.append(f"Author on {', '.join(author_projs[:2])}")
    if top_jf:
        summary_bits.append("job_fit " + ", ".join(top_jf[:3]))
    else:
        summary_bits.append("job_fit levels unestablished")
    summary_bits.append(f"score {expected:.2f} [{lower:.2f}, {upper:.2f}]")

    return {
        "candidate": candidate_id,
        "malformed": False,
        "not_author_explicit": has_explicit_contradiction,
        "lower": round(lower, 6),
        "upper": round(upper, 6),
        "expected": round(expected, 6),
        "must_have_cov": round(must_have_cov, 4),
        "verified_ev_count": ev_items,
        "null_fields": null_fields,
        "summary_note": "; ".join(summary_bits),
    }


def rank_candidates(job_description: Any, reports: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Stateless, deterministic ranking of candidates from reports and job description only."""
    jd_text = _load_jd_text(job_description)
    requirements = parse_job_description_markdown(jd_text, fact_store=None)

    scored: List[Dict[str, Any]] = []
    for entry in reports:
        if not isinstance(entry, dict):
            continue
        cid = str(entry.get("candidate", "unknown"))
        rep = entry.get("report")
        scored.append(_score_candidate(cid, rep, requirements))

    # Sort deterministically:
    # 1. Valid reports before malformed
    # 2. Explicit Not Author below Author/Inconclusive
    # 3. Higher expected midpoint score
    # 4. Higher must-have coverage
    # 5. More verified evidence items
    # 6. Candidate id in sorted order
    scored.sort(
        key=lambda s: (
            1 if s["malformed"] else 0,
            1 if s["not_author_explicit"] else 0,
            -s["expected"],
            -s["must_have_cov"],
            -s["verified_ev_count"],
            s["candidate"],
        )
    )

    ranking_out: List[Dict[str, str]] = []
    for i, cur in enumerate(scored):
        if cur["malformed"]:
            ranking_out.append({"candidate": cur["candidate"], "reason": "report unreadable"})
            continue

        reason_parts = [cur["summary_note"]]
        # Check interval overlap with immediate neighbors
        overlaps: List[str] = []
        for nb_idx in (i - 1, i + 1):
            if 0 <= nb_idx < len(scored):
                nb = scored[nb_idx]
                if not nb["malformed"] and not cur["not_author_explicit"] and not nb["not_author_explicit"]:
                    if max(cur["lower"], nb["lower"]) <= min(cur["upper"], nb["upper"]):
                        shared_nulls = sorted(set(cur["null_fields"]) & set(nb["null_fields"]))
                        why = ", ".join(shared_nulls[:2]) if shared_nulls else "overlapping score intervals"
                        overlaps.append(f"order uncertain vs {nb['candidate']} because {why}")
        if overlaps:
            reason_parts.append("; ".join(overlaps))
        ranking_out.append({
            "candidate": cur["candidate"],
            "reason": safe_one_line("; ".join(reason_parts), 320),
        })

    return {"ranking": ranking_out}
