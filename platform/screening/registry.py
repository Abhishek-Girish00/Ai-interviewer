"""Single-source registry for Interview Priority heuristics and markdown documentation export."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Tuple

MUST_HAVE_WEIGHT = 3.0
NICE_TO_HAVE_WEIGHT = 1.0
COVERAGE_COMPONENT_WEIGHT = 70.0
EVIDENCE_COMPONENT_WEIGHT = 30.0

EVIDENCE_VERIFIED_SHARE_WEIGHT = 0.40
EVIDENCE_TESTS_WEIGHT = 0.25
EVIDENCE_SUBSTANCE_WEIGHT = 0.20
EVIDENCE_INCREMENTAL_WEIGHT = 0.15

MAX_PROJECTS_FOR_EVIDENCE = 4
TEST_SATURATION_COUNT = 15.0
COMMIT_SATURATION_COUNT = 8.0
NON_INCREMENTAL_MULTI_COMMIT_FLOOR = 0.35

PLAUSIBLE_MISSING_COVERAGE_AVG = 0.55
PLAUSIBLE_MISSING_EVIDENCE_AVG = 0.55
PLAUSIBLE_UNVERIFIABLE_CLAIM_CREDIT = 0.50

TEAM_SHAPE_THRESHOLD = 2
BULK_FIRST_COMMIT_THRESHOLD = 0.90
LATE_DOCSTRING_THRESHOLD = 0.50


@dataclass(frozen=True)
class PriorityHeuristicDef:
    """Formal declaration of every tuning constant used in compute_priority."""

    name: str
    raw_signal: str
    value: str
    effect: str
    origin: str


PRIORITY_HEURISTICS: Tuple[PriorityHeuristicDef, ...] = (
    PriorityHeuristicDef(
        name="MUST_HAVE_WEIGHT",
        raw_signal="screening_signals.requirements[].must_have == True",
        value=str(MUST_HAVE_WEIGHT),
        effect="Weight multiplier per covered must-have job requirement in coverage numerator/denominator.",
        origin="Design choice aligned with engine relevance_weights (3x must-have vs 1x nice-to-have), not calibrated.",
    ),
    PriorityHeuristicDef(
        name="NICE_TO_HAVE_WEIGHT",
        raw_signal="screening_signals.requirements[].must_have == False",
        value=str(NICE_TO_HAVE_WEIGHT),
        effect="Weight multiplier per covered nice-to-have job requirement.",
        origin="Design choice aligned with engine relevance_weights, not calibrated.",
    ),
    PriorityHeuristicDef(
        name="COVERAGE_COMPONENT_WEIGHT",
        raw_signal="Weighted requirement coverage ratio [0, 1]",
        value=str(COVERAGE_COMPONENT_WEIGHT),
        effect="Maximum points (out of 100) contributed by job requirement coverage.",
        origin="Design choice prioritising job-requirement fit before secondary evidence signals, not calibrated.",
    ),
    PriorityHeuristicDef(
        name="EVIDENCE_COMPONENT_WEIGHT",
        raw_signal="Aggregate project evidence strength [0, 1]",
        value=str(EVIDENCE_COMPONENT_WEIGHT),
        effect="Maximum points (out of 100) contributed by project verification, tests, substance, and history.",
        origin="Design choice complementing coverage with code evidence depth, not calibrated.",
    ),
    PriorityHeuristicDef(
        name="EVIDENCE_SUBWEIGHTS",
        raw_signal="verified_share / tests / commits / incremental_shape",
        value=(
            f"{EVIDENCE_VERIFIED_SHARE_WEIGHT}/{EVIDENCE_TESTS_WEIGHT}/"
            f"{EVIDENCE_SUBSTANCE_WEIGHT}/{EVIDENCE_INCREMENTAL_WEIGHT}"
        ),
        effect="Split of the 30-point evidence strength component across verified claim share, test volume, commit count, and incremental commit history.",
        origin="Design choice favouring verified claim ratio while keeping test/commit saturation gentle, not calibrated.",
    ),
    PriorityHeuristicDef(
        name="MAX_PROJECTS_FOR_EVIDENCE",
        raw_signal="len(evaluated_projects)",
        value=str(MAX_PROJECTS_FOR_EVIDENCE),
        effect="Maximum number of requirement-covering projects averaged into evidence strength; non-covering unrelated projects do not dilute the score.",
        origin="Design choice preventing resume-padding or extra toy projects from changing scores, not calibrated.",
    ),
    PriorityHeuristicDef(
        name="TEST_SATURATION_COUNT",
        raw_signal="screening_signals.projects[].test_count",
        value=str(TEST_SATURATION_COUNT),
        effect="Number of tests achieving full credit (1.0) on the test evidence sub-score.",
        origin="Design choice matching small-to-medium portfolio repos (6-61 tests observed across starter-kit), not calibrated.",
    ),
    PriorityHeuristicDef(
        name="COMMIT_SATURATION_COUNT",
        raw_signal="screening_signals.projects[].commit_count",
        value=str(COMMIT_SATURATION_COUNT),
        effect="Number of commits achieving full credit (1.0) on the substance sub-score.",
        origin="Design choice based on starter-kit sample repos (6-21 commits), not calibrated.",
    ),
    PriorityHeuristicDef(
        name="NON_INCREMENTAL_MULTI_COMMIT_FLOOR",
        raw_signal="history_shape_flags.incremental_shape == False with commit_count > 1",
        value=str(NON_INCREMENTAL_MULTI_COMMIT_FLOOR),
        effect="Partial history sub-score when multiple commits exist without meeting engine incremental shape threshold.",
        origin="Conservative design choice avoiding binary cliff between 1 commit and incremental history, not calibrated.",
    ),
    PriorityHeuristicDef(
        name="PLAUSIBLE_MISSING_COVERAGE_AVG",
        raw_signal="Uncovered requirement when candidate has >= 1 missing repository (has_repo == False)",
        value=str(PLAUSIBLE_MISSING_COVERAGE_AVG),
        effect="Assumed coverage fraction in interval upper bound for uncovered requirements caused by missing/unfetched repos (counts as 0.0 in lower bound).",
        origin="Design choice producing wide uncertainty intervals when repositories are missing so candidates are never penalised as Not Author, not calibrated.",
    ),
    PriorityHeuristicDef(
        name="PLAUSIBLE_MISSING_EVIDENCE_AVG",
        raw_signal="Missing repository (has_repo == False) or empty project list",
        value=str(PLAUSIBLE_MISSING_EVIDENCE_AVG),
        effect="Assumed evidence strength in interval upper bound for missing repositories (counts as 0.0 in lower bound).",
        origin="Design choice keeping pre-interview uncertainty visible until human/live verification, not calibrated.",
    ),
    PriorityHeuristicDef(
        name="PLAUSIBLE_UNVERIFIABLE_CLAIM_CREDIT",
        raw_signal="screening_signals.projects[].unverifiable_claims",
        value=str(PLAUSIBLE_UNVERIFIABLE_CLAIM_CREDIT),
        effect="Upper-bound verified-share credit given to unverifiable claims (0.0 in lower bound).",
        origin="Design choice distinguishing uncheckable claims from contradicted claims, not calibrated.",
    ),
    PriorityHeuristicDef(
        name="TEAM_SHAPE_THRESHOLD",
        raw_signal="screening_signals.projects[].distinct_committers",
        value=str(TEAM_SHAPE_THRESHOLD),
        effect="Triggers 'team_shape' verification-need chip when distinct_committers >= threshold (never subtracted from fit).",
        origin="Design choice synced with engine heuristic team_shape (2+ committers), not calibrated.",
    ),
    PriorityHeuristicDef(
        name="BULK_FIRST_COMMIT_THRESHOLD",
        raw_signal="history_shape_flags.bulk_initial_commit / first_commit_share",
        value=str(BULK_FIRST_COMMIT_THRESHOLD),
        effect="Triggers 'bulk_first_commit' verification-need chip when initial commit >= 90% of diff (never subtracted from fit).",
        origin="Design choice synced with engine bulk_first_commit_share (0.90), not calibrated.",
    ),
    PriorityHeuristicDef(
        name="LATE_DOCSTRING_THRESHOLD",
        raw_signal="history_shape_flags.late_docstring_commit / late_docstring_commit_share",
        value=str(LATE_DOCSTRING_THRESHOLD),
        effect="Tracked in neutral observation context; surfaced as informational history context when triggered.",
        origin="Design choice synced with engine late_docstring_commit (0.50), not calibrated.",
    ),
    PriorityHeuristicDef(
        name="VERIFICATION_CHIPS_ZERO_PENALTY",
        raw_signal="contradicted_claims, overclaim_risk, team_shape, bulk_first_commit, untrusted_instruction, missing_repository, failed_build",
        value="0.0 subtraction",
        effect="Verification-need chips are attached beside scores and never subtracted from lower/upper/midpoint fit; failed builds tie-break ahead of identical passing builds.",
        origin="Playbook design requirement enforcing separation between pre-interview verification needs and fit.",
    ),
)


def render_priority_heuristics_markdown() -> str:
    lines = [
        "# Interview Priority Heuristics Registry",
        "",
        "Generated automatically from `platform/screening/registry.py`.",
        "Every heuristic and threshold below is a declared, deterministic design choice — never calibrated against protected attributes, identities, or upload metadata.",
        "",
        "| Name | Raw Signal | Threshold / Weight | Effect | Honest Origin |",
        "| --- | --- | --- | --- | --- |",
    ]
    for h in PRIORITY_HEURISTICS:
        row = f"| `{h.name}` | `{h.raw_signal}` | `{h.value}` | {h.effect} | {h.origin} |"
        lines.append(row)
    lines.extend(["", ""])
    return "\n".join(lines)


def export_priority_heuristics_markdown(output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_priority_heuristics_markdown(), encoding="utf-8")
    return output_path
