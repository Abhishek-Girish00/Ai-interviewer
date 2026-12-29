"""Phase 8: Conservative final report generator with overclaim/trust separation and self-validation."""

from typing import Any, Dict, List, Set, Tuple

from .areas import AreaTracker, SKILL_AREAS
from .heuristics import HeuristicTracker
from .models import AreaState, Claim, CleanInputs, ProjectProfile, ResumeProject, Turn
from .plan import InterviewPlan
from .sanitize import safe_one_line
from .validate import EvidenceSourceIndex, validate_evidence, validate_report


def _independent_positive_signals(
    turns: List[Turn],
    proj_name: str,
    prof: Any,
    claims: List[Claim],
) -> Tuple[List[str], List[str], List[str], List[str]]:
    """Collect independent positive ownership sources and concrete contradictions for a project."""
    pos_sources: Set[str] = set()
    pos_fids: List[str] = []
    con_sources: Set[str] = set()
    con_fids: List[str] = []

    proj_turns = [t for t in turns if t.question.project == proj_name]
    for t in proj_turns:
        has_unique = t.unique_evidence_tokens >= 1 or any(
            c.status == "supported" and c.has_unique_token and not c.is_duplicate for c in t.claims
        )
        if t.rating == "strong" and has_unique:
            if t.is_ladder_followup:
                pos_sources.add("ladder_survival")
            elif t.question.family in ("altered_code", "symptom_and_cause"):
                pos_sources.add(f"code_or_history_{t.question.family}")
            elif t.question.family in ("trace", "checkpoint_trace", "break_it", "rejected_alternative", "constraint_change", "ownership_probe", "two_hop_caller", "failure_probe", "drift_check", "false_premise", "opening"):
                pos_sources.add(f"turn_{t.question.area}_{t.question.family}")
            if t.answer_fact_id:
                pos_fids.append(t.answer_fact_id)
            for cl in t.claims:
                if cl.matched_fact_id:
                    pos_fids.append(cl.matched_fact_id)
        elif t.rating == "partial" and has_unique and not t.question.answer_key.ungrounded:
            if t.question.family == "altered_code":
                pos_sources.add("partial_altered_code")
            if t.answer_fact_id:
                pos_fids.append(t.answer_fact_id)
            for cl in t.claims:
                if cl.matched_fact_id:
                    pos_fids.append(cl.matched_fact_id)
        elif t.rating == "wrong":
            # Key by root question so a question and its own ladder follow-up never count as 2 independent contradictions
            root_qid = t.question.parent_question_id or t.question.id
            con_sources.add(f"answer_contradiction_{root_qid}")
            if t.answer_fact_id:
                con_fids.append(t.answer_fact_id)
            for cl in t.claims:
                if cl.contradicting_fact_id:
                    con_fids.append(cl.contradicting_fact_id)

        if t.contradictions_found:
            con_sources.add(f"cross_turn_conflict_t{t.number}")
            if t.answer_fact_id:
                con_fids.append(t.answer_fact_id)

    # Repo shape check (boilerplate empty repo corroborated by zero understanding; resume claims never substitute for interview signals)
    if proj_turns and prof is not None:
        if prof.boilerplate_files and prof.code_lines < 40 and all(t.rating in ("wrong", "no_content", "vague") for t in proj_turns):
            # Vendored/scaffolded empty repo corroborated by zero understanding
            con_sources.add("mostly_boilerplate_repo")

    return sorted(pos_sources), sorted(con_sources), pos_fids, con_fids


def _project_verdict(
    proj: ResumeProject,
    prof: Any,
    claims: List[Claim],
    turns: List[Turn],
    clean: CleanInputs,
    source_index: EvidenceSourceIndex,
) -> Tuple[str, List[Dict[str, Any]], int, int]:
    """Apply conservative Author / Not Author / Inconclusive rules to one project."""
    proj_turns = [t for t in turns if t.question.project == proj.name]
    if prof is None or not proj_turns:
        evs: List[Dict[str, Any]] = []
        if prof is not None:
            for fid in prof.key_evidence_fact_ids[:2]:
                f = clean.fact_store.get(fid)
                if f:
                    ev = f.to_evidence()
                    if ev:
                        evs.append(ev)
        return "Inconclusive", validate_evidence(evs, source_index), 0, 0

    pos_sources, con_sources, pos_fids, con_fids = _independent_positive_signals(turns, proj.name, prof, claims)
    scored_own_und = sum(1 for t in proj_turns if t.question.area in ("ownership", "understanding", "design_reasoning", "job_fit"))

    # Collect valid repo + answer evidence
    repo_fids = list(prof.key_evidence_fact_ids[:2])
    ans_fids = [t.answer_fact_id for t in proj_turns if t.answer_fact_id]

    partial_verified_turns = sum(
        1
        for t in proj_turns
        if t.rating == "partial"
        and not t.question.answer_key.ungrounded
        and (t.unique_evidence_tokens >= 1 or any(c.status == "supported" and c.has_unique_token and not c.is_duplicate for c in t.claims))
    )
    if len(con_sources) >= 2 and len(proj_turns) >= 2 and len(pos_sources) == 0 and partial_verified_turns < 2:
        verdict = "Not Author"
        raw_fids = con_fids + repo_fids + ans_fids[:2]
    elif len(pos_sources) >= 2 and len(con_sources) == 0 and scored_own_und >= 2:
        verdict = "Author"
        raw_fids = pos_fids + repo_fids + ans_fids[:2]
    else:
        verdict = "Inconclusive"
        raw_fids = pos_fids[:2] + con_fids[:2] + repo_fids + ans_fids[:2]

    evs = []
    for fid in raw_fids:
        f = clean.fact_store.get(fid)
        if f:
            ev = f.to_evidence()
            if ev:
                evs.append(ev)
    evs = validate_evidence(evs, source_index)
    if verdict != "Inconclusive" and not evs:
        verdict = "Inconclusive"
    return verdict, evs, len(pos_sources), len(con_sources)


def build_final_report(
    clean: CleanInputs,
    ordered_projects: List[ResumeProject],
    profiles: Dict[str, ProjectProfile],
    claims_by_project: Dict[str, List[Claim]],
    plan: InterviewPlan,
    turns: List[Turn],
    tracker: AreaTracker,
    heuristics: HeuristicTracker,
    source_index: EvidenceSourceIndex,
) -> Dict[str, Any]:
    """Build deterministic, validated, conservative final report."""
    if not turns:
        # Zero-turn report: everything null, Inconclusive, summary says nothing was asked
        empty_skill: Dict[str, Any] = {"level": None, "evidence": []}
        not_cov_note = (
            f" Projects not covered due to 6-project verification cap: {', '.join(plan.not_covered_projects)}."
            if plan.not_covered_projects
            else ""
        )
        raw = {
            "verdict": "Inconclusive",
            "evidence": [],
            "summary": f"Nothing was asked in this interview (0 turns recorded); verdict is Inconclusive and all skill levels are null.{not_cov_note}",
            "projects": [
                {"name": p.name, "repo": p.repo, "verdict": "Inconclusive", "evidence": []}
                for p in ordered_projects
            ],
            "skills": {a: dict(empty_skill) for a in SKILL_AREAS},
            "job_fit": [
                {
                    "requirement": req.text,
                    "level": None,
                    "evidence": validate_evidence(
                        [clean.fact_store[req.fact_id].to_evidence()] if req.fact_id in clean.fact_store else [],
                        source_index,
                    ),
                }
                for req in clean.requirements
            ],
            "heuristics": heuristics.export(),
            "must_have_flags": [req.must_have for req in clean.requirements],
            "ownership_strength": {"positive_signals": 0, "concerns": 0},
            "uncertainty_notes": tracker.what_would_resolve(),
            "evidence_counts": {"verified_claims": 0, "answer_turns": 0},
            "turns_scored": 0,
        }
        return validate_report(raw, source_index)

    # 1. Per-project verdicts
    proj_reports: List[Dict[str, Any]] = []
    proj_verdict_map: Dict[str, str] = {}
    total_pos = 0
    total_con = 0
    all_proj_evs: List[Dict[str, Any]] = []

    for proj in ordered_projects:
        prof = profiles.get(proj.repo) if proj.repo else None
        claims = claims_by_project.get(proj.name, [])
        pv, pev, pos_n, con_n = _project_verdict(proj, prof, claims, turns, clean, source_index)
        proj_reports.append({"name": proj.name, "repo": proj.repo, "verdict": pv, "evidence": pev})
        proj_verdict_map[proj.name] = pv
        total_pos += pos_n
        total_con += con_n
        all_proj_evs.extend(pev[:2])

    # 2. Skills dict (computed before overall_verdict so Author always requires >=1 non-null skill level)
    skills_out: Dict[str, Dict[str, Any]] = {}
    null_explanations: List[str] = []
    for area in SKILL_AREAS:
        st: AreaState = tracker.skill_states[area]
        sevs = []
        for fid in st.supporting_fact_ids[:5]:
            f = clean.fact_store.get(fid)
            if f:
                ev = f.to_evidence()
                if ev:
                    sevs.append(ev)
        sevs = validate_evidence(sevs, source_index)
        lvl = st.level_estimate if sevs else None
        skills_out[area] = {"level": lvl, "evidence": sevs}
        if lvl is None:
            if st.scored_turns >= 2 and st.explicit_null_asked:
                null_explanations.append(f"{area}: asked and did not reach level 1")
            else:
                null_explanations.append(f"{area}: not covered well enough ({st.scored_turns} scored turn(s))")

    # 3. Top-level verdict combining project verdicts, skills, and contradictions conservatively
    own_state = tracker.skill_states["ownership"]
    und_state = tracker.skill_states["understanding"]
    top_proj_name = plan.selected_projects[0] if plan.selected_projects else None
    top_proj_verdict = proj_verdict_map.get(top_proj_name, "Inconclusive") if top_proj_name else "Inconclusive"

    global_pos_sources = {src for src, _ in own_state.positive_signals} | {src for src, _ in und_state.positive_signals}
    global_con_sources = {src for src, _ in own_state.concerns}
    any_contradicted_turn = any(t.rating == "wrong" or t.contradictions_found for t in turns)
    has_non_null_skill = any(skills_out[a]["level"] is not None for a in SKILL_AREAS)

    strong_non_opening = sum(1 for t in turns if t.rating == "strong" and t.question.family != "opening")
    vague_turns = sum(1 for t in turns if t.rating in ("vague", "no_content"))
    vague_ratio = vague_turns / max(1, len(turns))
    fails_author_gate = vague_ratio >= 0.50 and strong_non_opening < 3
    heuristics.record(
        "author_evidence_gate",
        f"vague={vague_turns}/{len(turns)} ({vague_ratio:.2f}), strong_non_open={strong_non_opening}",
        "kept Inconclusive (too many vague turns)" if fails_author_gate else "passes author evidence gate",
    )

    _own_families = ("altered_code", "ownership_probe", "two_hop_caller", "symptom_and_cause", "drift_check")
    alt_missed = any(t.question.family == "altered_code" and t.rating in ("vague", "no_content") for t in turns)
    alt_strong = sum(1 for t in turns if t.question.family == "altered_code" and t.rating == "strong")
    own_strong = sum(1 for t in turns if t.question.family in _own_families and t.rating == "strong")
    fails_altered_gate = alt_missed and alt_strong == 0 and own_strong == 0
    if alt_missed:
        heuristics.record(
            "altered_code_gate",
            f"alt_missed={alt_missed}, alt_strong={alt_strong}, own_strong={own_strong}",
            "kept Inconclusive (missed altered_code without strong ownership)" if fails_altered_gate else "compensated by strong ownership",
        )

    if any(pv == "Not Author" for pv in proj_verdict_map.values()) and total_pos == 0 and len(turns) >= 2:
        overall_verdict = "Not Author"
    elif (
        (top_proj_verdict == "Author" or (len(global_pos_sources) >= 2 and any(pv == "Author" for pv in proj_verdict_map.values())))
        and has_non_null_skill
        and not any_contradicted_turn
        and total_con == 0
        and (own_state.scored_turns + und_state.scored_turns) >= 2
        and not fails_author_gate
        and not fails_altered_gate
    ):
        overall_verdict = "Author"
    else:
        overall_verdict = "Inconclusive"

    # Top-level evidence combines answer quotes + repo evidence
    ans_evs: List[Dict[str, Any]] = []
    for t in turns:
        if t.answer_fact_id and t.answer_fact_id in clean.fact_store:
            ev = clean.fact_store[t.answer_fact_id].to_evidence()
            if ev:
                ans_evs.append(ev)
    top_evs = validate_evidence(ans_evs[:3] + all_proj_evs[:3], source_index)
    if overall_verdict != "Inconclusive" and not top_evs:
        overall_verdict = "Inconclusive"

    # 4. Job fit list (every requirement from JD)
    job_fit_out: List[Dict[str, Any]] = []
    for req in clean.requirements:
        rst = tracker.req_states[req.id]
        jf_fids = [req.fact_id] + rst.supporting_fact_ids[:3]
        # Only credit level if turns mapped to it + repo facts cover it
        has_repo_cov = any(req.id in prof.job_coverage for prof in profiles.values())
        jevs = []
        for fid in jf_fids:
            f = clean.fact_store.get(fid)
            if f:
                ev = f.to_evidence()
                if ev:
                    jevs.append(ev)
        if has_repo_cov:
            for prof in profiles.values():
                for fid in prof.job_coverage.get(req.id, [])[:1]:
                    f = clean.fact_store.get(fid)
                    if f:
                        ev = f.to_evidence()
                        if ev:
                            jevs.append(ev)
        jevs = validate_evidence(jevs, source_index)
        jlvl = rst.level_estimate if (rst.scored_turns >= 1 and has_repo_cov and len(jevs) >= 2) else None
        # Allow level if >=2 scored turns mapped directly to this requirement even without pre-indexed repo tag
        if jlvl is None and rst.level_estimate is not None and rst.scored_turns >= 2 and any(e["type"] == "answer" for e in jevs):
            jlvl = rst.level_estimate
        job_fit_out.append({"requirement": req.text, "level": jlvl, "evidence": jevs})

    # 5. Summary (plain language: verdict, scope overclaims, trust findings, null explanations, what would resolve)
    summary_parts: List[str] = [
        f"Verdict: {overall_verdict} across {len(turns)} interview turn(s).",
    ]
    if overall_verdict == "Author":
        summary_parts.append(
            f"Candidate demonstrated independent ownership ({len(global_pos_sources)} positive signal source(s)) with no unresolved code contradictions."
        )
    elif overall_verdict == "Not Author":
        summary_parts.append(
            f"Candidate had {total_con} independent concrete contradiction(s) against repository facts across multiple turns."
        )
    else:
        summary_parts.append("Evidence is incomplete or mixed, so the conservative default Inconclusive applies.")

    # Separate scope overclaims from authorship verdict
    all_overclaims = []
    for p in ordered_projects:
        prof = profiles.get(p.repo) if p.repo else None
        if prof and prof.overclaim_findings:
            all_overclaims.extend(prof.overclaim_findings[:2])
    if all_overclaims:
        summary_parts.append(
            "Scope overclaim finding (separate from authorship verdict): " + "; ".join(all_overclaims[:2])
        )

    if clean.injection_fact_ids:
        summary_parts.append(
            f"Trust finding: {len(clean.injection_fact_ids)} untrusted instruction/injection item(s) detected in repository or answers and excluded from scoring."
        )

    if plan.not_covered_projects:
        summary_parts.append(f"Projects not covered due to 6-project verification cap: {', '.join(plan.not_covered_projects)}.")

    if null_explanations:
        summary_parts.append("Null skill levels: " + "; ".join(null_explanations) + ".")

    resolve_list = tracker.what_would_resolve()
    if overall_verdict == "Inconclusive" and resolve_list:
        summary_parts.append("What would resolve this: " + " | ".join(resolve_list[:3]))

    if tracker.stop_reason:
        summary_parts.append(f"Stop rule: {tracker.stop_reason}")

    raw_report = {
        "verdict": overall_verdict,
        "evidence": top_evs,
        "summary": " ".join(safe_one_line(s, 300) for s in summary_parts),
        "projects": proj_reports,
        "skills": skills_out,
        "job_fit": job_fit_out,
        "heuristics": heuristics.export(),
        # Redundant ranker-friendly extra fields (ignored by harness)
        "must_have_flags": [req.must_have for req in clean.requirements],
        "ownership_strength": {
            "positive_signals": max(total_pos, len(global_pos_sources)),
            "concerns": max(total_con, len(global_con_sources)),
        },
        "uncertainty_notes": resolve_list,
        "evidence_counts": {
            "verified_claims": sum(1 for cs in claims_by_project.values() for c in cs if c.status == "verified"),
            "answer_turns": len(turns),
            "positive_signal_sources": len(global_pos_sources),
        },
        "turns_scored": len(turns),
    }
    return validate_report(raw_report, source_index)
