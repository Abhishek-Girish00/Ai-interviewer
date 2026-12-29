"""Single-source heuristics registry and per-candidate tracking."""

from dataclasses import dataclass
from typing import Any, Dict, List, Union


@dataclass(frozen=True)
class HeuristicDef:
    """Definition of a numeric threshold used in decision logic."""

    name: str
    raw_signal: str
    threshold: Union[int, float, str]
    effect_summary: str
    origin: str


HEURISTICS_REGISTRY: Dict[str, HeuristicDef] = {
    "bulk_first_commit_share": HeuristicDef(
        name="bulk_first_commit_share",
        raw_signal="first commit added lines divided by total added lines on main",
        threshold=0.90,
        effect_summary="flags single bulk commit shape and triggers design-decision probe; never decides verdict",
        origin="picked from observing 6 samples (candidate_05 sprint-board 0.997), not tuned for accuracy",
    ),
    "late_docstring_commit": HeuristicDef(
        name="late_docstring_commit",
        raw_signal="maximum share of comment/docstring-only lines added in a non-initial commit",
        threshold=0.50,
        effect_summary="records neutral history shape finding; never decides verdict",
        origin="picked from observing 6 samples (candidate_04 jotter-api), not tuned for accuracy",
    ),
    "team_shape": HeuristicDef(
        name="team_shape",
        raw_signal="distinct committer count on main (count only, no names)",
        threshold=2,
        effect_summary="marks team shape, tags full-project scope claims as overclaim_risk, and schedules claimed-part ownership probe",
        origin="conservative design choice: 2+ committers means code cannot be assumed solo-authored",
    ),
    "generic_overlap": HeuristicDef(
        name="generic_overlap",
        raw_signal="project-specific identifier/alias overlap ratio of an extracted claim",
        threshold=0.15,
        effect_summary="marks claim generic when below threshold and generic phrases match; favours vague over wrong",
        origin="design choice, not calibrated (to favour vague over wrong and protect terse/non-native authors)",
    ),
    "project_unique_specificity": HeuristicDef(
        name="project_unique_specificity",
        raw_signal="count of project-unique identifiers, file paths, commit SHAs, real numbers, or rare IDF domain tokens/phrases in claim",
        threshold=1,
        effect_summary="blocks any claim with zero project-unique tokens from becoming supported in Stage A or Stage B",
        origin="design choice, not calibrated (prevents generic engineering phrases from earning Author)",
    ),
    "semantic_match": HeuristicDef(
        name="semantic_match",
        raw_signal="Stage B semantic similarity between answer claim and answer-key gloss",
        threshold=0.38,
        effect_summary="promotes paraphrased claim to supported when cited fact exists; never creates contradictions",
        origin="design choice, not calibrated (empirically checked against hand-authored golden set; never tuned on synthetic personas)",
    ),
    "strong_answer_claims": HeuristicDef(
        name="strong_answer_claims",
        raw_signal="supported specific claims count and fraction of key items covered",
        threshold="2 claims and 0.60 key coverage",
        effect_summary="assigns strong turn rating when both thresholds are met on a grounded question",
        origin="conservative design choice requiring multiple grounded facts for strong rating",
    ),
    "llm_semantic_upgrade": HeuristicDef(
        name="llm_semantic_upgrade",
        raw_signal="deterministically supported fact count and unique non-prompt token count when optional local LLM flags strong alignment",
        threshold=">=1 supported fact and >=2 unique non-prompt tokens",
        effect_summary="lifts a partial rating to strong only when grounded repo facts already support the claim; never downgrades strong or invents contradictions",
        origin="conservative design choice keeping deterministic evidence checks authoritative over optional local LLM rubric hints",
    ),
    "author_evidence_gate": HeuristicDef(
        name="author_evidence_gate",
        raw_signal="fraction of vague/no_content turns and count of strong non-opening turns",
        threshold="vague_ratio < 0.50 (unless >=3 strong non-opening turns)",
        effect_summary="keeps verdict Inconclusive instead of Author when half or more turns stay vague/empty without broad verified depth",
        origin="conservative design choice, not calibrated: prevents README-only or lucky 1-2 turn hits from earning Author over mostly vague interviews",
    ),
    "altered_code_gate": HeuristicDef(
        name="altered_code_gate",
        raw_signal="vague/no_content altered_code turn without strong ownership-family turn (altered_code, ownership_probe, symptom_and_cause, drift_check)",
        threshold="no unrecovered altered_code miss",
        effect_summary="keeps verdict Inconclusive instead of Author when candidate misses an altered-code check with zero strong ownership-family evidence",
        origin="conservative design choice: failing a mutated-code check on core repo code should not be overridden by surface README/break_it/design answers alone",
    ),
    "level_credit": HeuristicDef(
        name="level_credit",
        raw_signal="strong answers (or strong+partial on distinct facts) at level L and scored turns in area",
        threshold=2,
        effect_summary="credits level L only with >=2 strong (or 1 strong + 1 partial on distinct facts) and >=2 scored turns",
        origin="conservative design choice to avoid single-turn over-rating",
    ),
    "stop_min_questions": HeuristicDef(
        name="stop_min_questions",
        raw_signal="total questions asked in interview",
        threshold=4,
        effect_summary="earliest turn at which ai_only mode may stop unless repo set is trivial",
        origin="design choice to ensure multi-project and ladder coverage before stopping",
    ),
    "relevance_weights": HeuristicDef(
        name="relevance_weights",
        raw_signal="job requirement weights (must_have vs nice_to_have)",
        threshold="3 vs 1",
        effect_summary="determines project relevance ordering and job_fit prioritization",
        origin="design choice weighting mandatory requirements 3x over nice-to-have",
    ),
    "rank_weights": HeuristicDef(
        name="rank_weights",
        raw_signal="weighted combination of job_fit, verified ownership strength, and depth levels",
        threshold="0.55 / 0.30 / 0.15",
        effect_summary="computes expected rank score and [lower, upper] uncertainty bounds",
        origin="design choice prioritizing role fit and verified ownership over raw depth",
    ),
    "interval_gap": HeuristicDef(
        name="interval_gap",
        raw_signal="overlap between adjacent candidates' [lower, upper] score intervals",
        threshold=0.0,
        effect_summary="marks adjacent pair as order uncertain when score intervals overlap",
        origin="conservative design choice so missing/null evidence surfaces rank uncertainty",
    ),
    "readme_trivia_overlap": HeuristicDef(
        name="readme_trivia_overlap",
        raw_signal="token overlap between question answer-key concepts and single README line",
        threshold=0.85,
        effect_summary="rejects non-opening questions answerable directly by quoting one README line",
        origin="design choice enforcing AI-resistant non-README question grounding",
    ),
}


class HeuristicTracker:
    """Collects every threshold comparison executed for a candidate report."""

    def __init__(self) -> None:
        self._entries: Dict[str, Dict[str, Any]] = {}

    def record(
        self,
        key: str,
        raw_value: Union[int, float, str],
        verdict: str,
        suffix: str = "",
        threshold_override: Union[int, float, str, None] = None,
    ) -> None:
        definition = HEURISTICS_REGISTRY[key]
        display_name = f"{definition.name}:{suffix}" if suffix else definition.name
        if isinstance(raw_value, float):
            raw_val: Union[int, float, str] = round(raw_value, 4)
        else:
            raw_val = raw_value
        threshold = definition.threshold if threshold_override is None else threshold_override
        self._entries[display_name] = {
            "name": display_name,
            "raw_value": raw_val,
            "threshold": threshold,
            "verdict": verdict,
            "source": definition.origin,
        }

    def export(self) -> List[Dict[str, Any]]:
        """Return deterministically sorted heuristic records."""
        return [self._entries[k] for k in sorted(self._entries)]


def export_heuristics_markdown() -> str:
    """Export the full heuristics registry table to Markdown for docs/heuristics.md."""
    lines = [
        "# Heuristics Registry",
        "",
        "Single-source table of every numeric threshold used by the interviewer and ranker.",
        "",
        "| Name | Raw Signal | Threshold | Effect | Origin |",
        "| --- | --- | --- | --- | --- |",
    ]
    for key in sorted(HEURISTICS_REGISTRY):
        h = HEURISTICS_REGISTRY[key]
        lines.append(
            f"| `{h.name}` | {h.raw_signal} | `{h.threshold}` | {h.effect_summary} | {h.origin} |"
        )
    return "\n".join(lines) + "\n"
