"""Pure deterministic Interview Priority scorer operating strictly on PII-free screening signals."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from screening.registry import (
    COMMIT_SATURATION_COUNT,
    COVERAGE_COMPONENT_WEIGHT,
    EVIDENCE_COMPONENT_WEIGHT,
    EVIDENCE_INCREMENTAL_WEIGHT,
    EVIDENCE_SUBSTANCE_WEIGHT,
    EVIDENCE_TESTS_WEIGHT,
    EVIDENCE_VERIFIED_SHARE_WEIGHT,
    MAX_PROJECTS_FOR_EVIDENCE,
    MUST_HAVE_WEIGHT,
    NICE_TO_HAVE_WEIGHT,
    NON_INCREMENTAL_MULTI_COMMIT_FLOOR,
    PLAUSIBLE_MISSING_COVERAGE_AVG,
    PLAUSIBLE_MISSING_EVIDENCE_AVG,
    PLAUSIBLE_UNVERIFIABLE_CLAIM_CREDIT,
    TEAM_SHAPE_THRESHOLD,
    TEST_SATURATION_COUNT,
)


@dataclass(frozen=True)
class VerificationChip:
    code: str
    label: str
    severity: str
    detail: str
    project: Optional[str] = None
    field_ref: str = ""


@dataclass(frozen=True)
class PriorityEntry:
    candidate_id: str
    candidate_label: str
    score_lower: float
    score_upper: float
    midpoint: float
    coverage_lower: float
    coverage_upper: float
    evidence_lower: float
    evidence_upper: float
    must_have_covered: int
    must_have_total: int
    nice_to_have_covered: int
    nice_to_have_total: int
    verified_evidence_count: int
    has_missing_repo: bool
    has_failed_build: bool
    verification_chips: List[VerificationChip] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)
    order_uncertain_reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "candidate_label": self.candidate_label,
            "score_lower": self.score_lower,
            "score_upper": self.score_upper,
            "midpoint": self.midpoint,
            "coverage_lower": self.coverage_lower,
            "coverage_upper": self.coverage_upper,
            "evidence_lower": self.evidence_lower,
            "evidence_upper": self.evidence_upper,
            "must_have_covered": self.must_have_covered,
            "must_have_total": self.must_have_total,
            "nice_to_have_covered": self.nice_to_have_covered,
            "nice_to_have_total": self.nice_to_have_total,
            "verified_evidence_count": self.verified_evidence_count,
            "has_missing_repo": self.has_missing_repo,
            "has_failed_build": self.has_failed_build,
            "verification_chips": [asdict(c) for c in self.verification_chips],
            "reasons": list(self.reasons),
            "order_uncertain_reasons": list(self.order_uncertain_reasons),
        }


def _collect_chips(projects: Sequence[Dict[str, Any]]) -> tuple[List[VerificationChip], bool, bool]:
    chips: List[VerificationChip] = []
    has_missing_repo = False
    has_failed_build = False

    if not projects:
        has_missing_repo = True
        chips.append(
            VerificationChip(
                code="missing_repository",
                label="Missing repository",
                severity="verify",
                detail="No repository matched for verification.",
                project=None,
                field_ref="screening_signals.projects",
            )
        )
        return chips, has_missing_repo, has_failed_build

    for p in projects:
        pname = str(p.get("project") or p.get("repo") or "project")
        if not p.get("has_repo", False):
            has_missing_repo = True
            chips.append(
                VerificationChip(
                    code="missing_repository",
                    label="Missing repository",
                    severity="verify",
                    detail=f"{pname}: repository unresolved or unavailable locally.",
                    project=pname,
                    field_ref=f"projects[{pname}].has_repo",
                )
            )
        if p.get("build_status") == "failure":
            has_failed_build = True
            chips.append(
                VerificationChip(
                    code="failed_build",
                    label="Failed build",
                    severity="verify",
                    detail=f"{pname}: build_status is failure (not subtracted from fit).",
                    project=pname,
                    field_ref=f"projects[{pname}].build_status",
                )
            )
        if int(p.get("contradicted_claims", 0)) > 0:
            c_cnt = int(p["contradicted_claims"])
            chips.append(
                VerificationChip(
                    code="contradicted_claims",
                    label="Contradicted claim",
                    severity="verify",
                    detail=f"{pname}: {c_cnt} resume claim(s) contradicted by code/tests.",
                    project=pname,
                    field_ref=f"projects[{pname}].contradicted_claims",
                )
            )
        oc = p.get("overclaim_risk_flags") or {}
        if bool(oc.get("has_overclaim_risk")):
            chips.append(
                VerificationChip(
                    code="overclaim_risk",
                    label="Overclaim risk",
                    severity="verify",
                    detail=f"{pname}: overclaim_risk flagged for interview clarification.",
                    project=pname,
                    field_ref=f"projects[{pname}].overclaim_risk_flags",
                )
            )
        dc = int(p.get("distinct_committers", 0))
        if p.get("has_repo", False) and dc >= TEAM_SHAPE_THRESHOLD:
            chips.append(
                VerificationChip(
                    code="team_shape",
                    label="Multi-author repo",
                    severity="verify",
                    detail=f"{pname}: distinct_committers={dc} >= {TEAM_SHAPE_THRESHOLD}.",
                    project=pname,
                    field_ref=f"projects[{pname}].distinct_committers",
                )
            )
        hist = p.get("history_shape_flags") or {}
        if bool(hist.get("bulk_initial_commit")):
            share = float(hist.get("first_commit_share", 0.0))
            chips.append(
                VerificationChip(
                    code="bulk_first_commit",
                    label="Bulk first commit",
                    severity="verify",
                    detail=f"{pname}: first_commit_share={share:.2f}.",
                    project=pname,
                    field_ref=f"projects[{pname}].history_shape_flags.bulk_initial_commit",
                )
            )
        if bool(p.get("untrusted_instruction_flag")):
            chips.append(
                VerificationChip(
                    code="untrusted_instruction",
                    label="Quarantined prompt text",
                    severity="verify",
                    detail=f"{pname}: untrusted instruction text detected and quarantined.",
                    project=pname,
                    field_ref=f"projects[{pname}].untrusted_instruction_flag",
                )
            )

    return chips, has_missing_repo, has_failed_build


def _project_evidence_bounds(proj: Dict[str, Any]) -> tuple[float, float]:
    """Return (lower, upper) in [0, 1] for a single project's evidence strength."""
    if not proj.get("has_repo", False):
        return 0.0, PLAUSIBLE_MISSING_EVIDENCE_AVG

    verified = max(0, int(proj.get("verified_claims", 0)))
    contradicted = max(0, int(proj.get("contradicted_claims", 0)))
    unverifiable = max(0, int(proj.get("unverifiable_claims", 0)))
    total_claims = verified + contradicted + unverifiable
    if total_claims == 0:
        v_low = 0.0
        v_high = PLAUSIBLE_UNVERIFIABLE_CLAIM_CREDIT
    else:
        v_low = verified / total_claims
        v_high = (verified + PLAUSIBLE_UNVERIFIABLE_CLAIM_CREDIT * unverifiable) / total_claims

    test_count = max(0, int(proj.get("test_count", 0)))
    tests_score = min(1.0, test_count / TEST_SATURATION_COUNT)

    commit_count = max(0, int(proj.get("commit_count", 0)))
    substance_score = min(1.0, commit_count / COMMIT_SATURATION_COUNT)

    hist = proj.get("history_shape_flags") or {}
    if bool(hist.get("incremental_shape")):
        inc_score = 1.0
    elif commit_count > 1:
        inc_score = NON_INCREMENTAL_MULTI_COMMIT_FLOOR
    else:
        inc_score = 0.0

    fixed_part = (
        EVIDENCE_TESTS_WEIGHT * tests_score
        + EVIDENCE_SUBSTANCE_WEIGHT * substance_score
        + EVIDENCE_INCREMENTAL_WEIGHT * inc_score
    )
    low = EVIDENCE_VERIFIED_SHARE_WEIGHT * v_low + fixed_part
    high = EVIDENCE_VERIFIED_SHARE_WEIGHT * v_high + fixed_part
    return round(low, 6), round(high, 6)


def compute_priority(
    signals: Dict[str, Any],
    requirements: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    candidate_id: str = "candidate",
    candidate_label: str = "Candidate",
) -> PriorityEntry:
    """Pure deterministic Interview Priority scorer over PII-free screening signals and job requirements."""
    raw_reqs = list(signals.get("requirements") or [])
    if not raw_reqs and requirements:
        raw_reqs = [
            {
                "id": r.get("id", f"req_{i + 1:02d}"),
                "exact_text": r.get("text", ""),
                "must_have": bool(r.get("must_have", True)),
                "covering_project": None,
                "covering_projects": [],
                "evidence_count": 0,
            }
            for i, r in enumerate(requirements)
        ]
    sig_reqs: List[Dict[str, Any]] = [
        r
        if isinstance(r, dict)
        else {
            "id": f"req_{i + 1:02d}",
            "exact_text": str(r),
            "must_have": True,
            "covering_project": None,
            "covering_projects": [],
            "evidence_count": 0,
        }
        for i, r in enumerate(raw_reqs)
    ]

    projects = list(signals.get("projects") or [])
    chips, has_missing_repo, has_failed_build = _collect_chips(projects)

    # Map projects covering >= 1 requirement so unrelated extra projects never dilute score
    covered_project_names: set[str] = set()
    must_total = 0
    must_cov = 0
    nice_total = 0
    nice_cov = 0
    req_ev_count = 0

    total_weight = 0.0
    cov_low_sum = 0.0
    cov_high_sum = 0.0

    for req in sig_reqs:
        is_must = bool(req.get("must_have", True))
        w = MUST_HAVE_WEIGHT if is_must else NICE_TO_HAVE_WEIGHT
        total_weight += w
        if is_must:
            must_total += 1
        else:
            nice_total += 1

        ev = max(0, int(req.get("evidence_count", 0)))
        cov_list = list(req.get("covering_projects") or [])
        if not cov_list and req.get("covering_project"):
            cov_list = [str(req["covering_project"])]
        for cn in cov_list:
            if cn:
                covered_project_names.add(str(cn))

        is_covered = ev > 0 and len(cov_list) > 0
        if is_covered:
            req_ev_count += ev
            if is_must:
                must_cov += 1
            else:
                nice_cov += 1
            cov_low_sum += w
            cov_high_sum += w
        elif has_missing_repo:
            # Missing repository cannot rule out coverage -> counts 0 in lower, plausible average in upper
            cov_high_sum += w * PLAUSIBLE_MISSING_COVERAGE_AVG

    if total_weight > 0.0:
        cov_low_ratio = cov_low_sum / total_weight
        cov_high_ratio = cov_high_sum / total_weight
    else:
        cov_low_ratio = 0.0
        cov_high_ratio = PLAUSIBLE_MISSING_COVERAGE_AVG if has_missing_repo else 0.0

    cov_lower = round(cov_low_ratio * COVERAGE_COMPONENT_WEIGHT, 2)
    cov_upper = round(cov_high_ratio * COVERAGE_COMPONENT_WEIGHT, 2)

    # Select up to MAX_PROJECTS_FOR_EVIDENCE relevant projects deterministically (covering first, stable signal order)
    covering_projs = [
        p
        for p in projects
        if str(p.get("project") or "") in covered_project_names
        or str(p.get("repo") or "") in covered_project_names
    ]
    if covering_projs:
        eval_projects = covering_projs[:MAX_PROJECTS_FOR_EVIDENCE]
    else:
        # No requirement covered -> evaluate projects with repos or missing repos (capped) cleanly
        eval_projects = projects[:MAX_PROJECTS_FOR_EVIDENCE]

    if eval_projects:
        bounds = [_project_evidence_bounds(p) for p in eval_projects]
        ev_low_ratio = sum(b[0] for b in bounds) / len(bounds)
        ev_high_ratio = sum(b[1] for b in bounds) / len(bounds)
    else:
        ev_low_ratio = 0.0
        ev_high_ratio = PLAUSIBLE_MISSING_EVIDENCE_AVG if has_missing_repo else 0.0

    ev_lower = round(ev_low_ratio * EVIDENCE_COMPONENT_WEIGHT, 2)
    ev_upper = round(ev_high_ratio * EVIDENCE_COMPONENT_WEIGHT, 2)

    score_lower = round(cov_lower + ev_lower, 2)
    score_upper = round(cov_upper + ev_upper, 2)
    midpoint = round((score_lower + score_upper) / 2.0, 2)

    verified_claims_sum = sum(max(0, int(p.get("verified_claims", 0))) for p in eval_projects)
    verified_evidence_count = req_ev_count + verified_claims_sum

    reasons: List[str] = [
        (
            f"requirements: {must_cov}/{must_total} must-have and {nice_cov}/{nice_total} "
            f"nice-to-have covered (evidence_count={req_ev_count})"
        )
    ]
    for p in eval_projects:
        pname = str(p.get("project") or p.get("repo") or "project")
        reasons.append(
            f"projects[{pname}]: verified_claims={int(p.get('verified_claims', 0))}, "
            f"test_count={int(p.get('test_count', 0))}, "
            f"commit_count={int(p.get('commit_count', 0))}, "
            f"build_status={p.get('build_status', 'unknown')}"
        )
    if not eval_projects:
        reasons.append("screening_signals.projects: empty (no project repositories matched; wide interval assigned)")
    if chips:
        chip_codes = ", ".join(dict.fromkeys(c.code for c in chips))
        reasons.append(f"verification_chips: [{chip_codes}] shown beside score (never subtracted from fit)")

    return PriorityEntry(
        candidate_id=candidate_id,
        candidate_label=candidate_label,
        score_lower=score_lower,
        score_upper=score_upper,
        midpoint=midpoint,
        coverage_lower=cov_lower,
        coverage_upper=cov_upper,
        evidence_lower=ev_lower,
        evidence_upper=ev_upper,
        must_have_covered=must_cov,
        must_have_total=must_total,
        nice_to_have_covered=nice_cov,
        nice_to_have_total=nice_total,
        verified_evidence_count=verified_evidence_count,
        has_missing_repo=has_missing_repo,
        has_failed_build=has_failed_build,
        verification_chips=chips,
        reasons=reasons,
        order_uncertain_reasons=[],
    )


def rank_priority_entries(entries: Sequence[PriorityEntry]) -> List[PriorityEntry]:
    """Deterministically order PriorityEntry items and mark adjacent interval overlaps."""
    ordered = sorted(
        entries,
        key=lambda e: (
            -round(e.midpoint, 4),
            -e.must_have_covered,
            -e.verified_evidence_count,
            -int(e.has_failed_build),  # failed build never ranks below an otherwise identical passing build
            e.candidate_id,
        ),
    )

    notes_by_idx: List[List[str]] = [[] for _ in ordered]
    for i in range(len(ordered) - 1):
        a = ordered[i]
        b = ordered[i + 1]
        intervals_overlap = a.score_lower <= b.score_upper and b.score_lower <= a.score_upper
        has_uncertainty_width = (a.score_upper > a.score_lower) or (b.score_upper > b.score_lower)
        if intervals_overlap and has_uncertainty_width:
            why_parts: List[str] = []
            if a.has_missing_repo or b.has_missing_repo:
                why_parts.append("missing repository evidence")
            else:
                why_parts.append("unverifiable claim spread")
            why = " / ".join(why_parts)
            notes_by_idx[i].append(
                f"order uncertain because [{a.score_lower:.2f}, {a.score_upper:.2f}] overlaps "
                f"{b.candidate_label} [{b.score_lower:.2f}, {b.score_upper:.2f}] ({why})"
            )
            notes_by_idx[i + 1].append(
                f"order uncertain because [{b.score_lower:.2f}, {b.score_upper:.2f}] overlaps "
                f"{a.candidate_label} [{a.score_lower:.2f}, {a.score_upper:.2f}] ({why})"
            )

    return [
        PriorityEntry(
            candidate_id=e.candidate_id,
            candidate_label=e.candidate_label,
            score_lower=e.score_lower,
            score_upper=e.score_upper,
            midpoint=e.midpoint,
            coverage_lower=e.coverage_lower,
            coverage_upper=e.coverage_upper,
            evidence_lower=e.evidence_lower,
            evidence_upper=e.evidence_upper,
            must_have_covered=e.must_have_covered,
            must_have_total=e.must_have_total,
            nice_to_have_covered=e.nice_to_have_covered,
            nice_to_have_total=e.nice_to_have_total,
            verified_evidence_count=e.verified_evidence_count,
            has_missing_repo=e.has_missing_repo,
            has_failed_build=e.has_failed_build,
            verification_chips=list(e.verification_chips),
            reasons=list(e.reasons),
            order_uncertain_reasons=notes_by_idx[idx],
        )
        for idx, e in enumerate(ordered)
    ]
