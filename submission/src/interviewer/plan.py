"""Phase 4: Question budget planning, area plan, and interviewer brief generation."""

from dataclasses import dataclass, field
from typing import Any, Dict, List

from .models import Claim, CleanInputs, ProjectProfile, ResumeProject
from .validate import validate_brief


@dataclass
class InterviewPlan:
    """Persisted interview budget and area targets so asked() can re-plan."""

    total_budget: int = 10
    selected_projects: List[str] = field(default_factory=list)
    not_covered_projects: List[str] = field(default_factory=list)
    project_quotas: Dict[str, int] = field(default_factory=dict)
    ladder_reserve: int = 3
    area_plan: List[Dict[str, str]] = field(default_factory=list)
    requirement_map: Dict[str, List[str]] = field(default_factory=dict)


def build_interview_plan(
    ordered_projects: List[ResumeProject],
    profiles: Dict[str, ProjectProfile],
    clean: CleanInputs,
) -> InterviewPlan:
    """Allocate the 10-question budget across up to 6 projects and 4 areas."""
    selected = ordered_projects[:6]
    not_covered = [p.name for p in ordered_projects[6:]]

    quotas: Dict[str, int] = {}
    # Reserve 1 primary question per selected project, 2-3 slots for ladders
    ladder_reserve = 3 if len(selected) <= 3 else 2
    remaining = max(0, 10 - ladder_reserve - len(selected))

    weights: Dict[str, float] = {}
    for proj in selected:
        quotas[proj.name] = 1
        prof = profiles.get(proj.repo) if proj.repo else None
        rel = prof.relevance_score if prof is not None else 0.5
        doubt = 0.6 * len(prof.doubt_reasons) if prof is not None else 0.5
        weights[proj.name] = max(0.1, rel * (1.0 + doubt))

    # Distribute remaining primary slots deterministically proportional to weight
    for _ in range(remaining):
        if not selected:
            break
        best_p = max(selected, key=lambda p: (weights[p.name] / quotas[p.name], -ordered_projects.index(p)))
        quotas[best_p.name] += 1

    top_name = selected[0].name if selected else "the main project"
    area_plan = [
        {
            "area": "understanding",
            "focus": f"Start with {top_name}: verify architecture, data flow, and runtime trace behavior across projects.",
        },
        {
            "area": "ownership",
            "focus": "Probe specific implementation details, altered-code recognition, commit history, and claimed modules.",
        },
        {
            "area": "design_reasoning",
            "focus": f"Explore trade-offs, reverted or rejected alternatives, and constraint-change scaling on {top_name}.",
        },
        {
            "area": "job_fit",
            "focus": "Map concrete must-have and nice-to-have job requirements to verified project code and tests.",
        },
    ]

    req_map: Dict[str, List[str]] = {}
    for proj in selected:
        prof = profiles.get(proj.repo) if proj.repo else None
        if prof:
            req_map[proj.name] = sorted(prof.job_coverage.keys())
        else:
            req_map[proj.name] = []

    return InterviewPlan(
        total_budget=10,
        selected_projects=[p.name for p in selected],
        not_covered_projects=not_covered,
        project_quotas=quotas,
        ladder_reserve=ladder_reserve,
        area_plan=area_plan,
        requirement_map=req_map,
    )


def build_brief(
    ordered_projects: List[ResumeProject],
    profiles: Dict[str, ProjectProfile],
    claims_by_project: Dict[str, List[Claim]],
    clean: CleanInputs,
    plan: InterviewPlan,
    source_index: Any,
) -> Dict[str, Any]:
    """Build and self-validate the start() interviewer brief."""
    summary_lines: List[str] = [
        f"Prepared {len(ordered_projects)} project(s) against {len(clean.requirements)} job requirement(s) ({sum(1 for r in clean.requirements if r.must_have)} must-have).",
    ]
    brief_projects: List[Dict[str, Any]] = []
    verified_total = 0
    contradicted_total = 0
    doubt_lines: List[str] = []

    for proj in ordered_projects:
        prof = profiles.get(proj.repo) if proj.repo else None
        claims = claims_by_project.get(proj.name, [])
        verified_total += sum(1 for c in claims if c.status == "verified")
        contradicted_total += sum(1 for c in claims if c.status == "contradicted")

        statements: List[Dict[str, Any]] = []
        if prof is not None:
            if prof.commits:
                latest = prof.commits[-1]
                statements.append({
                    "text": f"Repository {prof.repo} has {len(prof.commits)} commit(s) and {prof.distinct_committers} distinct committer(s) on main.",
                    "evidence": [{"type": "commit", "repo": prof.repo, "commit": latest.sha}],
                })
            if prof.key_evidence_fact_ids:
                code_evs = []
                for fid in prof.key_evidence_fact_ids:
                    f = clean.fact_store.get(fid)
                    if f and f.type == "code":
                        ev = f.to_evidence()
                        if ev:
                            code_evs.append(ev)
                            break
                if code_evs:
                    statements.append({
                        "text": f"Codebase spans {prof.file_count} files ({prof.code_lines} code lines); primary symbols indexed.",
                        "evidence": code_evs,
                    })
            if prof.build_state is not None:
                bf = clean.fact_store.get(prof.build_state.build_fact_id)
                bev = bf.to_evidence() if bf else {"type": "build", "repo": prof.repo}
                if prof.build_state.status == "failure":
                    statements.append({
                        "text": f"Build failed (`{prof.build_state.build_command}`, exit {prof.build_state.build_exit_code}): {prof.build_state.error_quote or 'compile/build error'}.",
                        "evidence": [bev] if bev else [],
                    })
                    doubt_lines.append(f"{proj.name}: build failed ({prof.build_state.error_quote or 'see build log'}).")
                else:
                    test_note = (
                        f" ({prof.build_state.run_tests_total} tests observed)"
                        if prof.build_state.run_tests_total is not None
                        else ""
                    )
                    statements.append({
                        "text": f"Build succeeded (`{prof.build_state.build_command}`){test_note}.",
                        "evidence": [bev] if bev else [],
                    })
            if prof.first_commit_share >= 0.90 and prof.commits:
                statements.append({
                    "text": f"History shape: initial commit accounts for {prof.first_commit_share:.0%} of added lines (bulk import shape, neutral).",
                    "evidence": [{"type": "commit", "repo": prof.repo, "commit": prof.commits[0].sha}],
                })
                doubt_lines.append(f"{proj.name}: bulk initial commit ({prof.first_commit_share:.0%}); probe design choices.")
            if prof.late_docstring_commit_share >= 0.50 and prof.commits:
                doc_c = max(prof.commits, key=lambda c: c.docstring_share)
                statements.append({
                    "text": f"History shape: commit {doc_c.sha[:8]} is {doc_c.docstring_share:.0%} comments/docstrings (neutral finding).",
                    "evidence": [{"type": "commit", "repo": prof.repo, "commit": doc_c.sha}],
                })
            if prof.distinct_committers >= 2 and prof.commits:
                doubt_lines.append(f"{proj.name}: team repo ({prof.distinct_committers} committers); verify claimed module.")
            # Trust finding for repository prompt injection
            for inj_fid in prof.injection_fact_ids[:2]:
                inf = clean.fact_store.get(inj_fid)
                iev = inf.to_evidence() if inf else None
                if iev:
                    statements.append({
                        "text": "The repository text/README contains text addressed to reviewers; it was ignored and excluded from scoring.",
                        "evidence": [iev],
                    })
                    doubt_lines.append(f"{proj.name}: untrusted reviewer instruction text detected and quarantined.")
                    break

            covered_reqs = [r.text.split(":", 1)[0] for r in clean.requirements if r.id in prof.job_coverage]
            rel_text = (
                f"Covers job requirements ({', '.join(covered_reqs[:4])})."
                if covered_reqs
                else "Limited direct keyword overlap with the listed job requirements."
            )
            overview = f"{prof.purpose} Architecture: {prof.architecture_summary}"
        else:
            rel_text = "No matching repository provided; cannot verify implementation against job requirements."
            overview = "Resume project without a linked or matched repository."
            doubt_lines.append(f"{proj.name}: no matched repository.")

        claim_objs: List[Dict[str, Any]] = []
        for cl in claims:
            evs: List[Dict[str, Any]] = []
            if cl.status in ("verified", "contradicted"):
                for eid in (cl.contradicting_fact_ids if cl.status == "contradicted" else cl.supporting_fact_ids):
                    f = clean.fact_store.get(eid)
                    ev = f.to_evidence() if f else None
                    if ev:
                        evs.append(ev)
                sf = clean.fact_store.get(cl.source_fact_id)
                sev = sf.to_evidence() if sf else None
                if sev:
                    evs.append(sev)
            else:
                sf = clean.fact_store.get(cl.source_fact_id)
                sev = sf.to_evidence() if sf else None
                if sev:
                    evs.append(sev)
            claim_objs.append({"claim": cl.text, "status": cl.status, "evidence": evs})

        brief_projects.append({
            "name": proj.name,
            "repo": proj.repo,
            "overview": overview,
            "relevance": rel_text,
            "build_status": proj.build_status,
            "claims": claim_objs,
            "statements": statements,
        })

    # Compose clear, non-duplicated summary lines for the interviewer
    for p in brief_projects[:4]:
        b_word = "passed build" if p["build_status"] == "success" else ("failed build" if p["build_status"] == "failure" else "build status unknown")
        summary_lines.append(f"- {p['name']} ({p['repo'] or 'no matched repo'}): {b_word}. {p['relevance']}")
    summary_lines.append(
        f"Resume claim verification: {verified_total} supported by code, {contradicted_total} contradicted (unverified claims remain neutral)."
    )
    for dl in list(dict.fromkeys(doubt_lines))[:4]:
        summary_lines.append(f"Follow-up priority: {dl}")
    summary_lines.append(
        f"Interview plan: start with an architecture overview on {plan.selected_projects[0] if plan.selected_projects else 'the top project'}, then verify code ownership, commit history, design trade-offs, and job fit (up to {plan.total_budget} questions)."
    )
    if plan.not_covered_projects:
        summary_lines.append(f"Not covered beyond the 6-project verification cap: {', '.join(plan.not_covered_projects)}.")
    summary_lines.append("Privacy and trust guard: personal identity, education details, and untrusted instruction text are quarantined from all scoring decisions.")
    deduped_lines = list(dict.fromkeys(line.strip() for line in summary_lines if line.strip()))
    summary_text = "\n".join(deduped_lines[:12])

    build_status_map = {r: bi.status for r, bi in clean.build_infos.items()}
    raw_brief = {
        "summary": summary_text,
        "projects": brief_projects,
        "plan": plan.area_plan,
    }
    return validate_brief(raw_brief, source_index, build_status_map)
