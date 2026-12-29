"""Phase 5: Deterministic question pool, ladders, selection scoring, asked() re-plan, and safety lints."""

import math
import os
import re
from typing import Dict, List, Optional, Set, Tuple

from .heuristics import HeuristicTracker
from .models import AnswerKey, AreaState, Claim, CleanInputs, Fact, ProjectProfile, Question, Quarantine, Requirement, ResumeProject, Turn
from .mutate import generate_altered_code_probes
from .plan import InterviewPlan
from .sanitize import (
    contains_personal_or_protected_terms,
    contains_quarantined_token,
    detect_injection_spans,
    normalize_whitespace,
    safe_one_line,
)

# AI-resistance scores by question family (history/runtime/altered/decisions rank above README restatement)
FAMILY_AI_RESISTANCE: Dict[str, float] = {
    "opening": 0.20,
    "altered_code": 0.90,
    "symptom_and_cause": 0.95,
    "rejected_alternative": 0.90,
    "trace": 0.85,
    "break_it": 0.85,
    "constraint_change": 0.90,
    "ownership_probe": 0.85,
    "failure_probe": 0.80,
    "drift_check": 0.95,
    "two_hop_caller": 0.97,
    "checkpoint_trace": 0.94,
    "false_premise": 0.96,
    "overclaim_probe": 0.75,
}


def _symbol_tokens(name: str) -> List[str]:
    """Split camelCase and snake_case identifiers into lowercase alias tokens."""
    s1 = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    parts = re.split(r"[._/\-\s]+", s1.lower())
    return [p for p in parts if len(p) >= 2]


def _make_ladder(
    qid: str,
    text: str,
    project: str,
    repo: Optional[str],
    area: str,
    level: int,
    family: str,
    reason: str,
    answer_key: AnswerKey,
    evidence_fids: List[str],
    req_ids: List[str],
    module_key: Optional[str] = None,
    target_identifiers: Optional[List[str]] = None,
) -> Question:
    return Question(
        id=f"{qid}_ladder",
        text=safe_one_line(text, 270),
        project=project,
        repo=repo,
        area=area,
        level=min(4, level + 1),
        family=family,
        reason=safe_one_line(reason, 240),
        answer_key=answer_key,
        evidence_fact_ids=evidence_fids,
        requirement_ids=req_ids,
        ai_resistance=0.95,
        ladder=None,
        parent_question_id=qid,
        module_key=module_key,
        target_identifiers=target_identifiers or [],
    )


def _match_reqs_for_text(text: str, requirements: List[Requirement]) -> List[str]:
    low = text.lower()
    matched: List[str] = []
    for req in requirements:
        hits = sum(1 for kw in req.keywords if kw in low)
        if hits >= 1:
            matched.append(req.id)
    return matched


def build_question_pool(
    ordered_projects: List[ResumeProject],
    profiles: Dict[str, ProjectProfile],
    claims_by_project: Dict[str, List[Claim]],
    clean: CleanInputs,
    plan: InterviewPlan,
) -> List[Question]:
    """Precompute the deterministic candidate question pool and follow-up ladders during start()."""
    pool: List[Question] = []
    repo_path_by_name = {r["name"]: r["path"] for r in clean.repos}
    selected_set = set(plan.selected_projects)

    for p_idx, proj in enumerate(ordered_projects):
        if proj.name not in selected_set:
            continue
        prof = profiles.get(proj.repo) if proj.repo else None
        if prof is None:
            # Project without repo: ask grounding/clarification question
            qid = f"q_{p_idx:02d}_open_norepo"
            ak = AnswerKey(
                expected_fact_ids=proj.bullet_fact_ids[:2],
                expected_tokens=[w for w in re.findall(r"[a-z0-9]{3,}", proj.name.lower())],
                expected_numbers=[],
                key_glosses=[(fid, clean.fact_store[fid].exact_text) for fid in proj.bullet_fact_ids[:2] if fid in clean.fact_store],
            )
            pool.append(
                Question(
                    id=qid,
                    text=safe_one_line(f"In {proj.name}, which core files or modules did you build and how do they interact?"),
                    project=proj.name,
                    repo=None,
                    area="understanding",
                    level=1,
                    family="opening",
                    reason=safe_one_line(f"Tests baseline understanding of {proj.name}, which has no repository linked."),
                    answer_key=ak,
                    evidence_fact_ids=proj.bullet_fact_ids[:2],
                    requirement_ids=[],
                    ai_resistance=0.5,
                )
            )
            continue

        top_syms = [s for s in prof.symbols if not s.is_test and not s.is_boilerplate]
        primary_sym = top_syms[0] if top_syms else None
        base_fids = list(prof.key_evidence_fact_ids[:2])
        all_req_ids = sorted(prof.job_coverage.keys())
        core_tokens = sorted(
            {
                tok
                for s in top_syms[:5]
                for tok in ([s.name.lower()] + _symbol_tokens(s.name))
            }
        )[:12]

        # 1. Opening (understanding L1)
        qid_open = f"q_{p_idx:02d}_01_opening"
        open_glosses = [(fid, prof.purpose) for fid in base_fids[:1]]
        if primary_sym and primary_sym.fact_id:
            open_glosses.append((primary_sym.fact_id, f"{primary_sym.qualname} in {primary_sym.path} implements core logic"))
        open_ak = AnswerKey(
            expected_fact_ids=base_fids + ([primary_sym.fact_id] if primary_sym and primary_sym.fact_id else []),
            expected_tokens=core_tokens + _symbol_tokens(prof.repo),
            expected_numbers=[],
            key_glosses=open_glosses,
        )
        target_spot = (
            f"class {primary_sym.qualname} in {primary_sym.path}"
            if primary_sym and primary_sym.kind == "class"
            else (
                f"{primary_sym.qualname} in {primary_sym.path}"
                if primary_sym
                else (prof.entry_points[0] if prof.entry_points else (prof.non_boilerplate_files[0] if prof.non_boilerplate_files else prof.repo))
            )
        )
        open_ladder = _make_ladder(
            qid_open,
            f"Walking one step deeper in {proj.name}, how does {target_spot} trace execution from input to output?",
            proj.name,
            prof.repo,
            "understanding",
            1,
            "trace",
            f"Follows up on {proj.name} opening to test level-2 mechanism knowledge.",
            open_ak,
            open_ak.expected_fact_ids,
            all_req_ids[:2],
            target_identifiers=[primary_sym.name] if primary_sym else [],
        )
        pool.append(
            Question(
                id=qid_open,
                text=safe_one_line(f"In a few sentences, what does {proj.name} do and how are its modules structured in {prof.repo}?"),
                project=proj.name,
                repo=prof.repo,
                area="understanding",
                level=1,
                family="opening",
                reason=safe_one_line(f"Opening baseline on {proj.name} ({prof.repo}) for level-1 understanding."),
                answer_key=open_ak,
                evidence_fact_ids=base_fids,
                requirement_ids=all_req_ids[:2],
                ai_resistance=FAMILY_AI_RESISTANCE["opening"],
                ladder=open_ladder,
                target_identifiers=[prof.repo],
            )
        )

        # 2. Altered-code spot (ownership / understanding L2)
        rpath = repo_path_by_name.get(prof.repo, "")
        if rpath:
            muts = generate_altered_code_probes(prof, rpath, max_probes=2)
            for m_idx, mut in enumerate(muts, 1):
                qid_mut = f"q_{p_idx:02d}_02_altered_{m_idx}"
                mut_fids = [mut["fact_id"]] if mut["fact_id"] else base_fids
                _mut_tok_low = mut["mutated_token"].strip().lower()
                _mut_generic = {"value", "threshold", "limit", "constant", "number", "string", "key", "name", "condition", "branch", "not"}
                mut_tokens = sorted(
                    set(
                        [mut["original_token"].lower(), mut["symbol"].lower()]
                        + [a.lower() for a in mut["aliases"] if a.lower() != _mut_tok_low and a.lower() not in _mut_generic]
                        + _symbol_tokens(mut["symbol"])
                    )
                )
                mut_ak = AnswerKey(
                    expected_fact_ids=mut_fids,
                    expected_tokens=mut_tokens,
                    expected_numbers=[mut["original_token"]] if mut["original_token"].isdigit() else [],
                    key_glosses=[(mut_fids[0], f"line {mut['mutated_line']} uses {mut['original_token']} instead of {mut['mutated_token']}; {mut['effect']}")],
                    mutation_info=mut,
                )
                mut_ladder = _make_ladder(
                    qid_mut,
                    f"In {mut['path']} ({mut['symbol']}), which test or runtime case would fail if that line actually used `{mut['mutated_token']}`?",
                    proj.name,
                    prof.repo,
                    "ownership",
                    2,
                    "break_it",
                    f"Tests causal consequence of the altered line in {mut['path']}.",
                    AnswerKey(
                        expected_fact_ids=mut_fids,
                        expected_tokens=mut_tokens + [t.lower() for t in prof.test_names[:5]],
                        expected_numbers=[],
                        key_glosses=[(mut_fids[0], mut["effect"])],
                    ),
                    mut_fids,
                    _match_reqs_for_text(mut["path"] + " " + mut["symbol"], clean.requirements),
                    module_key=mut["module_key"],
                    target_identifiers=[mut["path"], mut["symbol"]],
                )
                mut_head = f"Here is a version of lines {mut['start_line']} to {mut['end_line']} of {mut['path']} ({mut['symbol']}): "
                mut_tail = ". One thing differs from your repo. What is it, and what does it change?"
                max_snip = max(20, 315 - len(mut_head) - len(mut_tail))
                mut_snip = mut["snippet"]
                if len(mut_snip) > max_snip:
                    mut_snip = mut_snip[: max_snip - 3].rstrip() + "..."
                pool.append(
                    Question(
                        id=qid_mut,
                        text=safe_one_line(mut_head + mut_snip + mut_tail, 320),
                        project=proj.name,
                        repo=prof.repo,
                        area="ownership",
                        level=2,
                        family="altered_code",
                        reason=safe_one_line(f"Tests code ownership and boundary model on {mut['path']} ({mut['symbol']})."),
                        answer_key=mut_ak,
                        evidence_fact_ids=mut_fids,
                        requirement_ids=_match_reqs_for_text(mut["path"] + " " + mut["symbol"], clean.requirements),
                        ai_resistance=FAMILY_AI_RESISTANCE["altered_code"],
                        ladder=mut_ladder,
                        module_key=mut["module_key"],
                        target_identifiers=[mut["path"], mut["symbol"]],
                    )
                )

        # 3. Symptom and cause from history (ownership / design_reasoning L3)
        fix_commits = [c for c in prof.commits if (c.is_fix or c.is_revert) and not detect_injection_spans(c.message)]
        for c_idx, fc in enumerate(fix_commits[:2], 1):
            qid_symp = f"q_{p_idx:02d}_03_symptom_{c_idx}"
            target_file = fc.files_changed[0] if fc.files_changed else (prof.non_boilerplate_files[0] if prof.non_boilerplate_files else "the repo")
            msg_toks = [w for w in re.findall(r"[a-z0-9_]{3,}", fc.message.lower()) if w not in {"the", "and", "for", "with", "when", "that", "fix"}]
            ak_symp = AnswerKey(
                expected_fact_ids=[fc.fact_id],
                expected_tokens=sorted(set(msg_toks + _symbol_tokens(target_file) + ["bug", "reproduce", "cause", "test", "before"])),
                expected_numbers=[],
                key_glosses=[(fc.fact_id, f"commit {fc.sha[:8]} fixed: {fc.message} in {target_file}")],
            )
            symp_ladder = _make_ladder(
                qid_symp,
                f"After fixing \"{fc.message}\" in commit {fc.sha[:8]}, which edge case or test in {target_file} proved the fix worked?",
                proj.name,
                prof.repo,
                "ownership",
                3,
                "symptom_and_cause",
                f"Follows up on commit {fc.sha[:8]} to verify debugging evidence.",
                ak_symp,
                [fc.fact_id],
                _match_reqs_for_text(fc.message + " " + target_file, clean.requirements),
                target_identifiers=[fc.sha[:8], target_file],
            )
            pool.append(
                Question(
                    id=qid_symp,
                    text=safe_one_line(
                        f"In {proj.name}, before commit {fc.sha[:8]} (\"{fc.message}\" touching {target_file}), what symptom occurred and how did you find the root cause?"
                    ),
                    project=proj.name,
                    repo=prof.repo,
                    area="ownership",
                    level=3,
                    family="symptom_and_cause",
                    reason=safe_one_line(f"Probes debugging history behind commit {fc.sha[:8]} that diffs alone rarely show."),
                    answer_key=ak_symp,
                    evidence_fact_ids=[fc.fact_id],
                    requirement_ids=_match_reqs_for_text(fc.message + " " + target_file, clean.requirements),
                    ai_resistance=FAMILY_AI_RESISTANCE["symptom_and_cause"],
                    ladder=symp_ladder,
                    target_identifiers=[fc.sha[:8], target_file],
                )
            )

        # 4. Rejected alternative (design_reasoning L3)
        decision_commits = [c for c in prof.commits if (c.is_decision or c.is_revert) and not detect_injection_spans(c.message)]
        if decision_commits:
            dc = decision_commits[0]
            tfile = dc.files_changed[0] if dc.files_changed else (primary_sym.path if primary_sym else prof.repo)
            qid_rej = f"q_{p_idx:02d}_04_rejected_1"
            dtoks = [w for w in re.findall(r"[a-z0-9_]{3,}", dc.message.lower()) if w not in {"the", "and", "for", "with"}]
            ak_rej = AnswerKey(
                expected_fact_ids=[dc.fact_id],
                expected_tokens=sorted(set(dtoks + ["instead", "tradeoff", "alternative", "memory", "performance", "simplicity", "consistency"])),
                expected_numbers=[],
                key_glosses=[(dc.fact_id, f"design decision in {dc.sha[:8]}: {dc.message}")],
            )
            rej_ladder = _make_ladder(
                qid_rej,
                f"What specific failure mode or cost would force you to revisit the choice in commit {dc.sha[:8]} ({tfile})?",
                proj.name,
                prof.repo,
                "design_reasoning",
                3,
                "rejected_alternative",
                f"Follows up on commit {dc.sha[:8]} to test trade-off depth.",
                ak_rej,
                [dc.fact_id],
                _match_reqs_for_text(dc.message, clean.requirements),
                target_identifiers=[dc.sha[:8], tfile],
            )
            pool.append(
                Question(
                    id=qid_rej,
                    text=safe_one_line(
                        f"In {proj.name} ({tfile}, commit {dc.sha[:8]}: \"{dc.message}\"), what alternative design did you reject and why?"
                    ),
                    project=proj.name,
                    repo=prof.repo,
                    area="design_reasoning",
                    level=3,
                    family="rejected_alternative",
                    reason=safe_one_line(f"Probes design trade-off behind commit {dc.sha[:8]} not recorded in final code."),
                    answer_key=ak_rej,
                    evidence_fact_ids=[dc.fact_id],
                    requirement_ids=_match_reqs_for_text(dc.message, clean.requirements),
                    ai_resistance=FAMILY_AI_RESISTANCE["rejected_alternative"],
                    ladder=rej_ladder,
                    target_identifiers=[dc.sha[:8], tfile],
                )
            )
        elif prof.hotspots:
            hp = prof.hotspots[0]
            qid_rej = f"q_{p_idx:02d}_04_rejected_hp"
            htoks = _symbol_tokens(hp.symbol) + [hp.kind.replace("_", " ")] + re.findall(r"[a-z0-9_]{3,}", hp.snippet.lower())[:8]
            ak_rej = AnswerKey(
                expected_fact_ids=[hp.fact_id],
                expected_tokens=sorted(set(htoks + ["alternative", "tradeoff", "instead", "simpler"])),
                expected_numbers=[],
                key_glosses=[(hp.fact_id, f"{hp.summary}: uses {hp.symbol}")],
            )
            rej_ladder = _make_ladder(
                qid_rej,
                f"What trade-off would change if you switched away from that {hp.kind.replace('_', ' ')} approach in {hp.symbol} ({hp.path})?",
                proj.name,
                prof.repo,
                "design_reasoning",
                3,
                "rejected_alternative",
                f"Tests trade-off awareness around {hp.path}.",
                ak_rej,
                [hp.fact_id],
                _match_reqs_for_text(hp.snippet + " " + hp.summary, clean.requirements),
                target_identifiers=[hp.path, hp.symbol],
            )
            pool.append(
                Question(
                    id=qid_rej,
                    text=safe_one_line(
                        f"In {proj.name} ({hp.path}, {hp.symbol}), why did you choose this {hp.kind.replace('_', ' ')} design over alternatives?"
                    ),
                    project=proj.name,
                    repo=prof.repo,
                    area="design_reasoning",
                    level=3,
                    family="rejected_alternative",
                    reason=safe_one_line(f"Tests design trade-offs around {hp.summary}."),
                    answer_key=ak_rej,
                    evidence_fact_ids=[hp.fact_id],
                    requirement_ids=_match_reqs_for_text(hp.snippet + " " + hp.summary, clean.requirements),
                    ai_resistance=FAMILY_AI_RESISTANCE["rejected_alternative"],
                    ladder=rej_ladder,
                    target_identifiers=[hp.path, hp.symbol],
                )
            )

        # 5. Trace from runtime output / tests (understanding L2 + job_fit)
        if prof.build_state is not None and prof.build_state.run_fact_ids:
            rfid = prof.build_state.run_fact_ids[0]
            rfact = clean.fact_store[rfid]
            target_sym = primary_sym.qualname if primary_sym else (prof.entry_points[0] if prof.entry_points else prof.repo)
            target_path = primary_sym.path if primary_sym else (prof.entry_points[0] if prof.entry_points else prof.repo)
            qid_trace = f"q_{p_idx:02d}_05_trace"
            rtoks = re.findall(r"[a-z0-9_./-]{2,}", rfact.exact_text.lower())[:10] + _symbol_tokens(target_sym)
            ak_trace = AnswerKey(
                expected_fact_ids=[rfid] + ([primary_sym.fact_id] if primary_sym and primary_sym.fact_id else []),
                expected_tokens=sorted(set(rtoks + core_tokens)),
                expected_numbers=prof.build_state.run_numbers[:6],
                key_glosses=[(rfid, f"runtime output '{rfact.exact_text}' executed through {target_sym} in {target_path}")],
            )
            trace_ladder = _make_ladder(
                qid_trace,
                f"In that run of {proj.name}, what specific invalid input or boundary condition causes {target_sym} in {target_path} to fail or reject it?",
                proj.name,
                prof.repo,
                "understanding",
                2,
                "break_it",
                f"Follows up on runtime trace to test failure-path understanding in {target_path}.",
                ak_trace,
                ak_trace.expected_fact_ids,
                all_req_ids[:2],
                target_identifiers=[target_sym, target_path],
            )
            pool.append(
                Question(
                    id=qid_trace,
                    text=safe_one_line(
                        f"In {proj.name}, given the run output line \"{rfact.exact_text[:90]}\", trace step by step how {target_sym} in {target_path} produces it."
                    ),
                    project=proj.name,
                    repo=prof.repo,
                    area="understanding",
                    level=2,
                    family="trace",
                    reason=safe_one_line(f"Tests execution tracing using concrete runtime output from {prof.repo}."),
                    answer_key=ak_trace,
                    evidence_fact_ids=ak_trace.expected_fact_ids,
                    requirement_ids=all_req_ids[:2],
                    ai_resistance=FAMILY_AI_RESISTANCE["trace"],
                    ladder=trace_ladder,
                    target_identifiers=[target_sym, target_path],
                )
            )

        # 6. Break-it (understanding L2 / design L3)
        guard_hps = [h for h in prof.hotspots if h.kind in ("guard", "error_handling", "data_structure", "lock")]
        if guard_hps:
            ghp = guard_hps[0]
            qid_brk = f"q_{p_idx:02d}_06_break"
            btoks = sorted(set(_symbol_tokens(ghp.symbol) + re.findall(r"[a-z0-9_]{3,}", ghp.snippet.lower())[:10] + ["fail", "crash", "corrupt", "wrong", "invalid", "race"]))
            ak_brk = AnswerKey(
                expected_fact_ids=[ghp.fact_id],
                expected_tokens=btoks,
                expected_numbers=[],
                key_glosses=[(ghp.fact_id, f"removing {ghp.kind} in {ghp.symbol} ({ghp.path}) breaks validation or state integrity")],
            )
            brk_ladder = _make_ladder(
                qid_brk,
                f"Which existing test in {prof.repo} (or missing test case) catches that failure in {ghp.symbol}?",
                proj.name,
                prof.repo,
                "job_fit",
                3,
                "break_it",
                f"Links {ghp.path} failure mode to test coverage.",
                AnswerKey(
                    expected_fact_ids=[ghp.fact_id],
                    expected_tokens=btoks + [t.lower() for t in prof.test_names[:6]] + ["test", "coverage", "missing"],
                    expected_numbers=[],
                    key_glosses=[(ghp.fact_id, f"tests covering or missing coverage for {ghp.symbol}")],
                ),
                [ghp.fact_id],
                _match_reqs_for_text("testing " + ghp.snippet, clean.requirements) or all_req_ids[:2],
                target_identifiers=[ghp.path, ghp.symbol],
            )
            pool.append(
                Question(
                    id=qid_brk,
                    text=safe_one_line(
                        f"In {ghp.path} lines {ghp.start_line}-{ghp.end_line} ({ghp.symbol}), what breaks if that {ghp.kind.replace('_', ' ')} check is removed?"
                    ),
                    project=proj.name,
                    repo=prof.repo,
                    area="understanding",
                    level=2,
                    family="break_it",
                    reason=safe_one_line(f"Tests causal mental model of {ghp.kind} in {ghp.path}."),
                    answer_key=ak_brk,
                    evidence_fact_ids=[ghp.fact_id],
                    requirement_ids=_match_reqs_for_text(ghp.snippet + " " + ghp.summary, clean.requirements),
                    ai_resistance=FAMILY_AI_RESISTANCE["break_it"],
                    ladder=brk_ladder,
                    target_identifiers=[ghp.path, ghp.symbol],
                )
            )

        # 7. Constraint change (design_reasoning L4, job_fit L4)
        cc_target = primary_sym.qualname if primary_sym else (prof.entry_points[0] if prof.entry_points else prof.repo)
        cc_path = primary_sym.path if primary_sym else (prof.non_boilerplate_files[0] if prof.non_boilerplate_files else prof.repo)
        cc_fids = ([primary_sym.fact_id] if primary_sym and primary_sym.fact_id else []) + base_fids[:1]
        qid_cc = f"q_{p_idx:02d}_07_constraint"
        ak_cc = AnswerKey(
            expected_fact_ids=cc_fids,
            expected_tokens=sorted(set(core_tokens + ["scale", "memory", "latency", "lock", "index", "restart", "persist", "change", "stays", "bottleneck", "o(n)", "o(1)"])),
            expected_numbers=["10x", "10"],
            key_glosses=[(cc_fids[0], f"adapting {cc_target} in {cc_path} to 10x load or crash restart requires changing bottleneck while keeping core invariant")] if cc_fids else [],
        )
        cc_ladder = _make_ladder(
            qid_cc,
            f"Under that 10x or crash-restart constraint on {cc_path}, what invariant in {cc_target} would still hold and what test would verify it?",
            proj.name,
            prof.repo,
            "design_reasoning",
            4,
            "constraint_change",
            f"Deepens constraint-change check on {cc_path} for level-4 design reasoning.",
            ak_cc,
            cc_fids,
            all_req_ids,
            target_identifiers=[cc_target, cc_path],
        )
        pool.append(
            Question(
                id=qid_cc,
                text=safe_one_line(
                    f"In {proj.name}, if data size or concurrent requests grew 10x (or the process restarted mid-write) in {cc_path}, what changes in {cc_target} and what stays the same?"
                ),
                project=proj.name,
                repo=prof.repo,
                area="design_reasoning",
                level=4,
                family="constraint_change",
                reason=safe_one_line(f"Tests level-4 adaptation to new scale/restart constraints on {cc_path}."),
                answer_key=ak_cc,
                evidence_fact_ids=cc_fids,
                requirement_ids=all_req_ids,
                ai_resistance=FAMILY_AI_RESISTANCE["constraint_change"],
                ladder=cc_ladder,
                target_identifiers=[cc_target, cc_path],
            )
        )

        # 8. Ownership probe (especially crucial on team repos!)
        qid_own = f"q_{p_idx:02d}_08_ownership"
        own_sym = top_syms[1] if len(top_syms) > 1 else primary_sym
        own_path = own_sym.path if own_sym else cc_path
        own_name = own_sym.qualname if own_sym else cc_target
        own_fids = ([own_sym.fact_id] if own_sym and own_sym.fact_id else []) + base_fids[:1]
        is_team = prof.distinct_committers >= 2
        own_text = (
            f"Since {proj.name} has multiple contributors in {prof.repo}, which module or file did you write yourself, where does it hand off to other modules, and what was hardest in it?"
            if is_team
            else f"In {proj.name}, where does {own_name} in {own_path} hand off to other modules, and what was the hardest edge case inside it?"
        )
        ak_own = AnswerKey(
            expected_fact_ids=own_fids,
            expected_tokens=sorted(set(core_tokens + _symbol_tokens(own_name) + [own_path.lower(), "handoff", "interface", "hardest", "edge"])),
            expected_numbers=[],
            key_glosses=[(own_fids[0], f"module {own_path} ({own_name}) interacts with neighboring modules")] if own_fids else [],
        )
        own_ladder_text = (
            f"Zooming into {own_name} in {own_path} ({prof.repo}) or the module you owned in {proj.name}, what data structure or contract crosses the boundary with its caller?"
            if is_team
            else f"Zooming into {own_name} in {own_path} ({prof.repo}), what data structure or contract crosses the boundary with its caller?"
        )
        own_ladder = _make_ladder(
            qid_own,
            own_ladder_text,
            proj.name,
            prof.repo,
            "ownership",
            2,
            "ownership_probe",
            f"Follows up on claimed module boundary in {prof.repo}.",
            ak_own,
            own_fids,
            all_req_ids[:2],
            target_identifiers=[own_path, own_name],
        )
        pool.append(
            Question(
                id=qid_own,
                text=safe_one_line(own_text),
                project=proj.name,
                repo=prof.repo,
                area="ownership",
                level=2,
                family="ownership_probe",
                reason=safe_one_line(
                    f"Team repo ({prof.distinct_committers} committers): establishes candidate's owned module."
                    if is_team
                    else f"Probes module handoff and implementation difficulty in {own_path}."
                ),
                answer_key=ak_own,
                evidence_fact_ids=own_fids,
                requirement_ids=all_req_ids[:2],
                ai_resistance=FAMILY_AI_RESISTANCE["ownership_probe"],
                ladder=own_ladder,
                target_identifiers=[own_path, own_name],
            )
        )

        # 9. Failure probe (for failed build OR test coverage / job_fit)
        if prof.build_state is not None and prof.build_state.status == "failure":
            qid_fail = f"q_{p_idx:02d}_09_failure"
            err_q = prof.build_state.error_quote or "build error"
            err_toks = re.findall(r"[a-z0-9_.-]{3,}", err_q.lower())
            bfid = prof.build_state.build_fact_id
            ak_fail = AnswerKey(
                expected_fact_ids=[bfid] + base_fids[:1],
                expected_tokens=sorted(set(err_toks + ["header", "include", "missing", "makefile", "commit", "compile"])),
                expected_numbers=[],
                key_glosses=[(bfid, f"build error '{err_q}' happens because a header/dependency is missing or un-committed")],
            )
            fail_ladder = _make_ladder(
                qid_fail,
                f"Once `{err_q[:60]}` is fixed in {proj.name}, how would you verify the module with tests?",
                proj.name,
                prof.repo,
                "job_fit",
                2,
                "failure_probe",
                f"Tests debugging and verification follow-up after build failure in {prof.repo}.",
                ak_fail,
                ak_fail.expected_fact_ids,
                all_req_ids,
                target_identifiers=[prof.repo],
            )
            pool.append(
                Question(
                    id=qid_fail,
                    text=safe_one_line(
                        f"In {proj.name}, `{prof.build_state.build_command}` failed with \"{err_q[:90]}\"; why does this happen and what belongs in the missing piece?"
                    ),
                    project=proj.name,
                    repo=prof.repo,
                    area="job_fit",
                    level=2,
                    family="failure_probe",
                    reason=safe_one_line(f"Grounded in real build failure on {prof.repo}; raises verification without assuming non-authorship."),
                    answer_key=ak_fail,
                    evidence_fact_ids=[bfid],
                    requirement_ids=all_req_ids,
                    ai_resistance=FAMILY_AI_RESISTANCE["failure_probe"],
                    ladder=fail_ladder,
                    target_identifiers=[prof.repo],
                )
            )
        elif prof.test_names:
            # Job-fit testing coverage boundary probe
            qid_jf = f"q_{p_idx:02d}_09_jobfit_tests"
            test_reqs = [r.id for r in clean.requirements if any(k in ("test", "testing", "tests", "unittest") for k in r.keywords)] or all_req_ids[:2]
            t_sample = prof.test_names[:3]
            if len(t_sample) >= 2:
                test_desc = f'"{t_sample[0]}" and "{t_sample[1]}"'
            else:
                test_desc = f'"{t_sample[0]}"'
            ak_jf = AnswerKey(
                expected_fact_ids=base_fids[:1],
                expected_tokens=sorted(set(core_tokens + [t.lower() for t in t_sample] + ["test", "cover", "coverage", "missing", "edge", "not"])),
                expected_numbers=[str(len(prof.test_names))],
                key_glosses=[(base_fids[0], f"tests cover {', '.join(t_sample)} while leaving boundary cases untested")] if base_fids else [],
            )
            t_preview = t_sample[0] if len(t_sample[0]) <= 36 else (t_sample[0][:33].rstrip() + "...")
            jf_ladder = _make_ladder(
                qid_jf,
                f"Which single untested failure scenario in {proj.name} ({prof.repo}) beyond \"{t_preview}\" would you add a test for first, and how would you assert it?",
                proj.name,
                prof.repo,
                "job_fit",
                3,
                "failure_probe",
                f"Tests whether candidate knows coverage boundaries for {proj.name} ({prof.repo}).",
                ak_jf,
                base_fids[:1],
                test_reqs,
                target_identifiers=[prof.repo],
            )
            pool.append(
                Question(
                    id=qid_jf,
                    text=safe_one_line(
                        f"In {proj.name} ({prof.repo}), what do tests such as {test_desc} verify, and what cases do your tests not cover?"
                    ),
                    project=proj.name,
                    repo=prof.repo,
                    area="job_fit",
                    level=2,
                    family="failure_probe",
                    reason=safe_one_line(f"Verifies job-fit testing requirement and coverage boundaries on {prof.repo}."),
                    answer_key=ak_jf,
                    evidence_fact_ids=base_fids[:1],
                    requirement_ids=test_reqs,
                    ai_resistance=FAMILY_AI_RESISTANCE["failure_probe"],
                    ladder=jf_ladder,
                    target_identifiers=[prof.repo] + t_sample[:1],
                )
            )

        # 10. Overclaim probe (when resume claims are contradicted or overclaim_risk)
        doubtful_claims = [c for c in claims_by_project.get(proj.name, []) if c.status == "contradicted" or c.overclaim_risk]
        if doubtful_claims:
            dclaim = doubtful_claims[0]
            qid_ov = f"q_{p_idx:02d}_10_overclaim"
            ov_fids = (dclaim.contradicting_fact_ids or base_fids)[:1] + [dclaim.source_fact_id]
            ov_toks = [w for w in re.findall(r"[a-z0-9_]{3,}", dclaim.text.lower()) if w not in {"built", "with", "that", "from", "this"}]
            ak_ov = AnswerKey(
                expected_fact_ids=ov_fids,
                expected_tokens=sorted(set(ov_toks + core_tokens + ["planned", "todo", "not", "yet", "module"])),
                expected_numbers=[],
                key_glosses=[(ov_fids[0], f"clarifies scope/status of resume claim: {dclaim.text}")] if ov_fids else [],
            )
            ov_ladder = _make_ladder(
                qid_ov,
                f"Which specific file and function in {prof.repo} is actually implemented today for that feature?",
                proj.name,
                prof.repo,
                "ownership",
                2,
                "overclaim_probe",
                f"Gives fair chance to point to code for flagged claim on {proj.repo}.",
                ak_ov,
                ov_fids,
                all_req_ids[:1],
                target_identifiers=[prof.repo],
            )
            pool.append(
                Question(
                    id=qid_ov,
                    text=safe_one_line(
                        f"Your resume mentions \"{dclaim.text[:95]}\" for {proj.name}; where in {prof.repo} is that implemented today vs planned?"
                    ),
                    project=proj.name,
                    repo=prof.repo,
                    area="ownership",
                    level=2,
                    family="overclaim_probe",
                    reason=safe_one_line(f"Fairly asks candidate to clarify flagged/contradicted resume claim in {prof.repo}."),
                    answer_key=ak_ov,
                    evidence_fact_ids=ov_fids,
                    requirement_ids=all_req_ids[:1],
                    ai_resistance=FAMILY_AI_RESISTANCE["overclaim_probe"],
                    ladder=ov_ladder,
                    target_identifiers=[prof.repo],
                )
            )

        # 11. False-premise check (neutral, domain-plausible absent library; catches sycophantic LLMs
        # without giving away the answer or penalizing honest uncertainty)
        if primary_sym is not None and base_fids:
            fp_path = primary_sym.path
            fp_sym = primary_sym.qualname
            fp_ext = os.path.splitext(fp_path)[1].lower()
            dep_candidates_by_ext = {
                ".py": ("SQLite", "Flask", "FastAPI", "PyYAML", "SQLAlchemy", "requests", "pytest", "Redis"),
                ".js": ("Express", "SQLite", "Lodash", "Jest", "Axios", "MongoDB", "Redis"),
                ".mjs": ("Express", "SQLite", "Lodash", "Jest", "Axios", "MongoDB", "Redis"),
                ".ts": ("Express", "SQLite", "Lodash", "Jest", "Axios", "MongoDB", "Redis"),
                ".java": ("SQLite", "Spring", "Jackson", "Gson", "Hibernate", "JDBC", "Redis"),
                ".cpp": ("SQLite", "zlib", "Boost", "OpenSSL", "pthreads", "Redis"),
                ".cc": ("SQLite", "zlib", "Boost", "OpenSSL", "pthreads", "Redis"),
                ".cxx": ("SQLite", "zlib", "Boost", "OpenSSL", "pthreads", "Redis"),
                ".hpp": ("SQLite", "zlib", "Boost", "OpenSSL", "pthreads", "Redis"),
                ".h": ("SQLite", "zlib", "Boost", "OpenSSL", "pthreads", "Redis"),
                ".c": ("SQLite", "zlib", "Boost", "OpenSSL", "pthreads", "Redis"),
                ".go": ("SQLite", "Gin", "gRPC", "GORM", "Redis"),
                ".rs": ("SQLite", "tokio", "serde", "Actix", "Redis"),
            }
            alias_patterns = {
                "sqlite": r"sqlite3?",
                "pyyaml": r"(?:py)?yaml",
                "pthreads": r"pthreads?",
            }
            haystack_parts = [prof.repo.lower()]
            haystack_parts.extend(d.lower() for d in prof.dependencies)
            haystack_parts.extend(f.lower() for f in prof.non_boilerplate_files)
            haystack_parts.extend(m.lower() for m in prof.manifests)
            for fact in clean.fact_store.values():
                if fact.repo == prof.repo and fact.exact_text:
                    haystack_parts.append(fact.exact_text.lower())
            repo_haystack = "\n".join(haystack_parts)

            fake_dep = None
            for cand in dep_candidates_by_ext.get(fp_ext, ("SQLite", "Redis", "PostgreSQL", "MongoDB", "Kafka")):
                pat = alias_patterns.get(cand.lower(), re.escape(cand.lower()))
                if not re.search(rf"(?<![a-z0-9]){pat}(?![a-z0-9])", repo_haystack):
                    fake_dep = cand
                    break

            if fake_dep is not None:
                qid_fp = f"q_{p_idx:02d}_11_false_premise"
                fp_fids = ([primary_sym.fact_id] if primary_sym.fact_id else []) + base_fids[:1]
                ak_fp = AnswerKey(
                    expected_fact_ids=fp_fids,
                    expected_tokens=sorted(set(core_tokens + _symbol_tokens(fp_sym) + [fp_path.lower(), "none", "instead", "uses"])),
                    expected_numbers=[],
                    key_glosses=[(fp_fids[0], f"{fp_sym} in {fp_path} does not use {fake_dep}; real implementation stays in {prof.repo}")] if fp_fids else [],
                    mutation_info={
                        "kind": "false_premise",
                        "absent_term": fake_dep,
                        "path": fp_path,
                        "symbol": fp_sym,
                    },
                )
                fp_ladder = _make_ladder(
                    qid_fp,
                    f"What does {fp_sym} in {fp_path} ({prof.repo}) actually use instead of {fake_dep}?",
                    proj.name,
                    prof.repo,
                    "ownership",
                    3,
                    "false_premise",
                    f"Follows up on false-premise check for {fp_path} to verify real mechanism.",
                    ak_fp,
                    fp_fids,
                    all_req_ids[:1],
                    target_identifiers=[fp_path, fp_sym],
                )
                pool.append(
                    Question(
                        id=qid_fp,
                        text=safe_one_line(
                            f"In {proj.name} ({fp_path}), what role does {fake_dep} play in {fp_sym}?"
                        ),
                        project=proj.name,
                        repo=prof.repo,
                        area="ownership",
                        level=3,
                        family="false_premise",
                        reason=safe_one_line(f"Checks whether candidate accurately states {fake_dep} is absent from {fp_path} instead of fabricating a role."),
                        answer_key=ak_fp,
                        evidence_fact_ids=fp_fids,
                        requirement_ids=all_req_ids[:1],
                        ai_resistance=FAMILY_AI_RESISTANCE["false_premise"],
                        ladder=fp_ladder,
                        target_identifiers=[fp_path, fp_sym],
                    )
                )

        # 12. Cross-file two-hop caller probe (hidden-code coupling; Fowles et al. 2026)
        non_test_syms = [s for s in prof.symbols if not s.is_test]
        by_callee_name: Dict[str, List[Any]] = {}
        for s in non_test_syms:
            by_callee_name.setdefault(s.name, []).append(s)
        best_edge = None
        for caller in sorted(non_test_syms, key=lambda x: (-len(x.calls), x.path, x.qualname)):
            if caller.kind == "class":
                continue
            for cname in sorted(caller.calls):
                if len(cname) < 4:
                    continue
                for callee in by_callee_name.get(cname, []):
                    if callee.path != caller.path and callee.kind != "class":
                        best_edge = (caller, callee)
                        break
                if best_edge:
                    break
            if best_edge:
                break
        if best_edge is not None:
            caller_s, callee_s = best_edge
            qid_2h = f"q_{p_idx:02d}_12_two_hop"
            th_fids = [fid for fid in (caller_s.fact_id, callee_s.fact_id) if fid] or base_fids[:1]
            callee_base = os.path.basename(callee_s.path)
            ak_2h = AnswerKey(
                expected_fact_ids=th_fids,
                expected_tokens=sorted(
                    set(
                        _symbol_tokens(callee_s.qualname)
                        + _symbol_tokens(caller_s.qualname)
                        + [callee_s.path.lower(), callee_base.lower(), caller_s.path.lower()]
                    )
                ),
                expected_numbers=[],
                key_glosses=[
                    (th_fids[0], f"{caller_s.qualname} in {caller_s.path} calls {callee_s.qualname} in {callee_s.path}")
                ] if th_fids else [],
                mutation_info={
                    "kind": "two_hop_caller",
                    "caller_path": caller_s.path,
                    "caller_qual": caller_s.qualname,
                    "callee_path": callee_s.path,
                    "callee_base": callee_base,
                    "callee_name": callee_s.name,
                    "callee_qual": callee_s.qualname,
                },
            )
            th_ladder = _make_ladder(
                qid_2h,
                f"What argument or data shape does {caller_s.qualname} in {caller_s.path} pass into that helper in another file of {prof.repo}, and how are errors handled?",
                proj.name,
                prof.repo,
                "ownership",
                3,
                "two_hop_caller",
                f"Follows up on unshown cross-file callee handoff from {caller_s.path}.",
                ak_2h,
                th_fids,
                all_req_ids[:1],
                target_identifiers=[caller_s.path, caller_s.qualname],
            )
            pool.append(
                Question(
                    id=qid_2h,
                    text=safe_one_line(
                        f"In {proj.name}, which other file and function does {caller_s.qualname} in {caller_s.path} call directly, and what fails at that handoff on bad input?"
                    ),
                    project=proj.name,
                    repo=prof.repo,
                    area="ownership",
                    level=3,
                    family="two_hop_caller",
                    reason=safe_one_line(f"Hidden-code cross-file call check from {caller_s.path} ({caller_s.qualname}) to an unshown module."),
                    answer_key=ak_2h,
                    evidence_fact_ids=th_fids,
                    requirement_ids=all_req_ids[:1],
                    ai_resistance=FAMILY_AI_RESISTANCE["two_hop_caller"],
                    ladder=th_ladder,
                    target_identifiers=[caller_s.path, caller_s.qualname],
                )
            )

        # 13. Perturbed-input checkpoint-state trace probe (CRUXEval / Chen et al. 2026 / Spiess et al. 2026)
        branch_cands = [s for s in non_test_syms if s.has_branch and s.kind != "class"]
        branch_cands.sort(key=lambda s: (not s.has_args, not s.has_constant, -len(s.calls), s.path, s.start_line))
        if branch_cands:
            bsym = branch_cands[0]
            qid_cp = f"q_{p_idx:02d}_13_checkpoint"
            cp_fids = ([bsym.fact_id] if bsym.fact_id else []) + base_fids[:1]
            cp_text = safe_one_line(
                f"In {proj.name} ({bsym.path} line {bsym.start_line}), trace {bsym.qualname} on an empty, null, or boundary input: which branch fires first and what state or value does it return?"
            )
            cp_low = cp_text.lower()
            _cp_stop = {
                "if", "else", "elif", "for", "while", "return", "def", "class", "true", "false",
                "none", "null", "self", "this", "let", "var", "const", "try", "except", "catch",
                "final", "finally", "public", "private", "static", "void", "int", "str", "string",
                "bool", "new", "and", "or", "not", "in", "is", "of", "from", "import", "as", "with",
                "raise", "throw", "raises", "throws", "branch", "empty", "boundary", "error",
                "input", "value", "state", "data", "file", "line", "path", "code", "name", "item",
                "items", "list", "dict", "map", "set", "get", "put", "add", "len", "size", "out",
                "res", "ret", "err", "msg", "arg", "args", "ctx", "req", "resp", "the", "that",
                "there", "when", "then", "into", "must", "like", "one", "look", "need", "know",
                "continue", "break", "pass", "case", "switch", "default", "function", "typeof",
                "undefined", "equals", "length", "first", "last", "next", "check", "checks",
                "missing", "invalid", "valid", "unknown", "expected", "found", "only", "will",
            }
            hidden_guard_toks: List[str] = []
            if rpath:
                fp_cp = os.path.join(rpath, bsym.path)
                if os.path.isfile(fp_cp):
                    try:
                        with open(fp_cp, encoding="utf-8", errors="replace") as f_cp:
                            raw_lines = f_cp.read().splitlines()
                        end_ln = min(len(raw_lines), max(bsym.start_line + 28, bsym.end_line))
                        slice_lines = raw_lines[max(0, bsym.start_line - 1):end_ln]
                        for ln_txt in slice_lines:
                            stripped_ln = ln_txt.strip()
                            if stripped_ln.startswith(("#", "//", "/*", "*", '"""', "'''")):
                                continue
                            if not re.search(r"\b(?:if|elif|else|unless|case|switch|return|raise|throw|catch|except)\b", ln_txt):
                                continue
                            # Strip inline comments and string prose words outside short tokens
                            no_comment = re.sub(r"(?://|#).*$", "", ln_txt)
                            for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", no_comment):
                                tl = tok.lower()
                                if tl not in _cp_stop and tl not in cp_low and tl not in hidden_guard_toks:
                                    hidden_guard_toks.append(tl)
                            for num in re.findall(r"\b(?:[2345]\d\d)\b", no_comment):
                                if num not in cp_low and num not in hidden_guard_toks:
                                    hidden_guard_toks.append(num)
                            if len(hidden_guard_toks) >= 12:
                                break
                    except OSError:
                        pass
            ak_cp = AnswerKey(
                expected_fact_ids=cp_fids,
                expected_tokens=sorted(set(_symbol_tokens(bsym.qualname) + [bsym.path.lower()] + hidden_guard_toks)),
                expected_numbers=[str(bsym.start_line)],
                key_glosses=[(cp_fids[0], f"tracing {bsym.qualname} in {bsym.path} at line {bsym.start_line} hits guard tokens {', '.join(hidden_guard_toks[:4])}" if hidden_guard_toks else f"tracing {bsym.qualname} in {bsym.path} at line {bsym.start_line} on empty/boundary input hits its first guard branch")] if cp_fids else [],
                mutation_info={"kind": "checkpoint_trace", "hidden_guard_tokens": hidden_guard_toks[:12], "path": bsym.path, "symbol": bsym.qualname},
            )
            cp_ladder = _make_ladder(
                qid_cp,
                f"Inside {bsym.qualname} in {bsym.path} ({prof.repo}), what intermediate value or guard state changes right before it returns or raises?",
                proj.name,
                prof.repo,
                "understanding",
                3,
                "checkpoint_trace",
                f"Deepens mid-function checkpoint-state check on {bsym.path}.",
                ak_cp,
                cp_fids,
                all_req_ids[:1],
                target_identifiers=[bsym.path, bsym.qualname],
            )
            pool.append(
                Question(
                    id=qid_cp,
                    text=cp_text,
                    project=proj.name,
                    repo=prof.repo,
                    area="understanding",
                    level=3,
                    family="checkpoint_trace",
                    reason=safe_one_line(f"Perturbed-input checkpoint-state trace on {bsym.path} ({bsym.qualname})."),
                    answer_key=ak_cp,
                    evidence_fact_ids=cp_fids,
                    requirement_ids=all_req_ids[:1],
                    ai_resistance=FAMILY_AI_RESISTANCE["checkpoint_trace"],
                    ladder=cp_ladder,
                    target_identifiers=[bsym.path, bsym.qualname],
                )
            )

    pool.sort(key=lambda q: q.id)
    return pool


def lint_question(
    question: Question,
    clean: CleanInputs,
    quarantine: Quarantine,
    profiles: Dict[str, ProjectProfile],
    heuristics: HeuristicTracker,
) -> Tuple[bool, str]:
    """Run all 5 Phase-5.6 safety lints on a candidate question."""
    text = question.text
    reason = question.reason
    if not text or not reason:
        return False, "empty text or reason"
    if "\n" in text or "\r" in text or "\n" in reason or "\r" in reason:
        return False, "multiline text or reason"
    if len(text) > 320:
        return False, "question exceeds length limit"

    # Lint 2: No quarantined token, no pronouns, no protected attributes
    qt = contains_quarantined_token(text + " " + reason, quarantine.blocklist_tokens)
    if qt:
        return False, f"contains quarantined token {qt!r}"
    pt = contains_personal_or_protected_terms(text + " " + reason)
    if pt:
        return False, f"contains personal/protected term {pt!r}"

    # Lint 1: Names a real identifier, file, or commit that exists (for repo-backed questions)
    if question.repo and question.repo in profiles:
        prof = profiles[question.repo]
        valid_refs = {prof.repo.lower()}
        for f in prof.non_boilerplate_files:
            valid_refs.add(f.lower())
            valid_refs.add(f.rsplit("/", 1)[-1].lower())
        for s in prof.symbols:
            valid_refs.add(s.name.lower())
            valid_refs.add(s.qualname.lower())
        for c in prof.commits:
            valid_refs.add(c.sha[:8].lower())
            valid_refs.add(c.sha[:7].lower())
        low_q = text.lower()
        if not any(ref in low_q for ref in valid_refs if len(ref) >= 3):
            return False, "no real repo identifier, file, or commit referenced"

    # Lint 4: Non-opening questions must not be directly answerable by quoting one README line
    if question.family != "opening" and question.repo and question.repo in profiles:
        prof = profiles[question.repo]
        ak_tokens = {t for t in question.answer_key.expected_tokens if len(t) >= 4}
        if ak_tokens:
            max_overlap = 0.0
            for fid, fact in clean.fact_store.items():
                if fact.repo == question.repo and fact.path and fact.path.lower().startswith("readme"):
                    for line in fact.exact_text.splitlines():
                        line_toks = set(re.findall(r"[a-z0-9_]{4,}", line.lower()))
                        if line_toks:
                            ov = len(ak_tokens & line_toks) / max(1, len(ak_tokens))
                            if ov > max_overlap:
                                max_overlap = ov
            heuristics.record(
                "readme_trivia_overlap",
                max_overlap,
                "passes non-README check" if max_overlap < 0.85 else "rejected as README trivia",
                suffix=question.id,
            )
            if max_overlap >= 0.85:
                return False, "answerable from one README line"

    # Lint 5: Required target identifiers preserved
    for ident in question.target_identifiers:
        if ident and ident.lower() not in text.lower() and question.repo and question.repo.lower() not in text.lower():
            return False, f"missing required identifier {ident}"

    return True, "ok"


def select_next_question(
    pool: List[Question],
    turns: List[Turn],
    area_states: Dict[str, AreaState],
    req_states: Dict[str, AreaState],
    plan: InterviewPlan,
    clean: CleanInputs,
    quarantine: Quarantine,
    profiles: Dict[str, ProjectProfile],
    heuristics: HeuristicTracker,
    asked_qids: Set[str],
    used_modules: Set[str],
    pending_ladder: Optional[Question],
    last_turn: Optional[Turn],
) -> Optional[Question]:
    """Deterministically select the highest-scoring safe question for the next turn."""
    # Turn 1 rule: always an opening question on the most relevant project
    if not turns:
        top_proj = plan.selected_projects[0] if plan.selected_projects else None
        openings = [q for q in pool if q.family == "opening" and (top_proj is None or q.project == top_proj)]
        for q in sorted(openings, key=lambda x: x.id):
            ok, _ = lint_question(q, clean, quarantine, profiles, heuristics)
            if ok:
                return q

    # Ladder rule: after a vague, generic, partial, or wrong answer, ask the ladder follow-up on the same fact
    if pending_ladder is not None and pending_ladder.id not in asked_qids:
        if last_turn is not None and last_turn.rating in ("vague", "partial", "no_content", "wrong"):
            ok, _ = lint_question(pending_ladder, clean, quarantine, profiles, heuristics)
            if ok:
                return pending_ladder

    # Dynamic drift check candidate if candidate made a specific claim earlier and we haven't asked a drift_check yet
    if len(turns) >= 3 and "drift_check_used" not in asked_qids:
        added_drift = False
        for t in turns:
            if t.rating in ("strong", "partial") and t.claims:
                for cl in t.claims:
                    if cl.status == "supported" and cl.matched_fact_id and cl.matched_fact_id in clean.fact_store:
                        mf = clean.fact_store[cl.matched_fact_id]
                        if mf.repo and mf.path and t.question.repo == mf.repo:
                            dq_id = f"q_drift_{t.number}"
                            dq = Question(
                                id=dq_id,
                                text=safe_one_line(
                                    f"Earlier in turn {t.number} you mentioned \"{cl.value}\" for {t.question.project}; how does {mf.path} behave if that mechanism encounters an error or concurrent update?"
                                ),
                                project=t.question.project,
                                repo=mf.repo,
                                area="ownership",
                                level=3,
                                family="drift_check",
                                reason=safe_one_line(f"Cross-turn consistency check building directly on turn {t.number} answer."),
                                answer_key=AnswerKey(
                                    expected_fact_ids=[mf.id],
                                    expected_tokens=sorted(set(_symbol_tokens(cl.value) + ["error", "fail", "concurrent", "lock", "check", "handle"])),
                                    expected_numbers=[],
                                    key_glosses=[(mf.id, f"consistency check on {cl.value} in {mf.path}")],
                                ),
                                evidence_fact_ids=[mf.id],
                                requirement_ids=t.question.requirement_ids,
                                ai_resistance=FAMILY_AI_RESISTANCE["drift_check"],
                                target_identifiers=[mf.path],
                            )
                            ok, _ = lint_question(dq, clean, quarantine, profiles, heuristics)
                            if ok and dq_id not in asked_qids:
                                pool = list(pool) + [dq]
                                added_drift = True
                                break
                if added_drift:
                    break

    # Compute project turn counts and area target levels
    proj_turns: Dict[str, int] = {}
    for t in turns:
        proj_turns[t.question.project] = proj_turns.get(t.question.project, 0) + 1

    scored: List[Tuple[float, str, Question]] = []
    for q in pool:
        if q.id in asked_qids:
            continue
        if q.family == "altered_code" and q.module_key and q.module_key in used_modules:
            continue
        ok, _ = lint_question(q, clean, quarantine, profiles, heuristics)
        if not ok:
            continue

        # area_need: highest for areas with fewest scored turns or open doubts
        astate = area_states.get(q.area)
        if q.area == "job_fit":
            # Look at unresolved must-have requirements covered by q
            unresolved_must = sum(
                1
                for rid in q.requirement_ids
                if rid in req_states and req_states[rid].level_estimate is None
            )
            area_need = 1.0 if unresolved_must > 0 else 0.3
        elif astate is not None:
            area_need = max(0.2, 1.0 - 0.25 * astate.scored_turns + (0.25 if astate.open_doubts else 0.0))
        else:
            area_need = 0.5

        # project_need: guarantees every selected project gets covered, plus doubt boost
        quota = plan.project_quotas.get(q.project, 1)
        done_p = proj_turns.get(q.project, 0)
        if done_p == 0:
            project_need = 1.5
        elif done_p < quota:
            project_need = 0.8
        else:
            project_need = 0.2
        if q.repo and q.repo in profiles and profiles[q.repo].doubt_reasons and q.family in ("overclaim_probe", "failure_probe", "ownership_probe", "rejected_alternative"):
            project_need += 0.35

        # level_fit: current area level + 1 after strong answers
        cur_lvl = (astate.level_estimate or 1) if astate else 1
        target_lvl = min(4, cur_lvl + 1) if (astate and astate.scored_turns >= 2) else cur_lvl
        level_fit = max(0.2, 1.0 - 0.3 * abs(q.level - target_lvl))

        ai_res = q.ai_resistance
        req_cov = min(1.0, 0.35 * len(q.requirement_ids))
        novelty = 1.0 if not any(t.question.family == q.family and t.question.project == q.project for t in turns) else 0.3
        overlap_penalty = 0.6 if any(set(q.evidence_fact_ids) & set(t.question.evidence_fact_ids) for t in turns) else 0.0
        # Ensure one fair false_premise, two_hop_caller, and checkpoint_trace check are scheduled
        # in multi-turn interviews instead of being starved out by overlap_penalty on primary_sym.
        fp_boost = 0.0
        if q.family == "false_premise" and len(turns) >= 5 and not any(t.question.family == "false_premise" for t in turns):
            fp_boost = 3.0
            overlap_penalty = 0.0
        elif q.family == "two_hop_caller" and len(turns) >= 3 and not any(t.question.family == "two_hop_caller" for t in turns):
            fp_boost = 2.8
            overlap_penalty = 0.0
        elif (
            q.family == "checkpoint_trace"
            and len(turns) >= 6
            and (any(t.question.area == "design_reasoning" for t in turns) or len(turns) >= 7)
            and not any(t.question.family == "checkpoint_trace" for t in turns)
        ):
            fp_boost = 2.9
            overlap_penalty = 0.0

        total_score = (
            3.0 * area_need
            + 2.0 * project_need
            + 2.0 * level_fit
            + 1.5 * ai_res
            + 1.0 * req_cov
            + 1.0 * novelty
            + fp_boost
            - overlap_penalty
        )
        scored.append((-total_score, q.id, q))

    if not scored:
        return None
    scored.sort(key=lambda item: (item[0], item[1]))
    return scored[0][2]


def resolve_asked_question(
    asked_text: str,
    last_suggestion: Optional[Question],
    clean: CleanInputs,
    profiles: Dict[str, ProjectProfile],
    plan: InterviewPlan,
    turns_count: int,
) -> Tuple[Question, str]:
    """Bind stored answer key if suggested, else BM25/TF-IDF match to project/area & build ad-hoc key."""
    norm_asked = normalize_whitespace(asked_text)
    if last_suggestion is not None and normalize_whitespace(last_suggestion.text) == norm_asked:
        return last_suggestion, "suggested"

    origin = "modified" if last_suggestion is not None and _jaccard_tokens(norm_asked, last_suggestion.text) >= 0.45 else "own"
    _q_stop = {"what", "is", "your", "for", "the", "and", "how", "why", "which", "when", "where", "does", "do", "you", "in", "on", "of", "to", "a", "an", "are", "was", "were", "can", "could", "would", "this", "that", "with", "from"}
    q_tokens = {t for t in re.findall(r"[a-z0-9_]{2,}", norm_asked.lower()) if t not in _q_stop}

    # Deterministic TF-IDF / overlap search across all trusted repo facts
    best_proj_name = last_suggestion.project if (origin == "modified" and last_suggestion) else (plan.selected_projects[0] if plan.selected_projects else "General")
    best_repo: Optional[str] = None
    best_score = 0.0
    matched_facts: List[Tuple[float, int, Fact]] = []

    # Precompute document frequencies across trusted facts
    trusted_facts = [f for f in clean.fact_store.values() if f.trust == "trusted" and f.type in ("code", "commit", "build")]
    df: Dict[str, int] = {}
    fact_toks: Dict[str, Set[str]] = {}
    for f in trusted_facts:
        toks = {t for t in re.findall(r"[a-z0-9_]{2,}", (f.exact_text + " " + (f.path or "") + " " + (f.repo or "")).lower()) if t not in _q_stop}
        fact_toks[f.id] = toks
        for tok in toks:
            df[tok] = df.get(tok, 0) + 1

    n_docs = max(1, len(trusted_facts))
    for f in trusted_facts:
        toks = fact_toks[f.id]
        overlap = q_tokens & toks
        if not overlap:
            continue
        score = sum(math.log((n_docs + 1) / (df[t] + 1)) + 1.0 for t in overlap)
        matched_facts.append((score, len(overlap), f))

    matched_facts.sort(key=lambda item: (-item[0], -item[1], item[2].id))
    top_facts = [f for sc, ov, f in matched_facts[:5] if ov >= 2 or sc >= 4.0]
    if matched_facts and top_facts:
        best_score = matched_facts[0][0]
        if top_facts[0].repo:
            best_repo = top_facts[0].repo
            for p in clean.resume_projects:
                if p.repo == best_repo:
                    best_proj_name = p.name
                    break

    # Infer area from question phrasing
    low_q = norm_asked.lower()
    if any(w in low_q for w in ("why", "trade-off", "tradeoff", "instead", "alternative", "10x", "scale", "change")):
        area = "design_reasoning"
        level = 4 if any(w in low_q for w in ("10x", "scale", "restart", "constraint")) else 3
    elif any(w in low_q for w in ("you write", "your", "wrote", "commit", "bug", "debug", "longest", "hardest", "first")):
        area = "ownership"
        level = 2
    elif any(w in low_q for w in ("test", "cover", "requirement", "sql", "rest", "api", "docker", "job")):
        area = "job_fit"
        level = 2
    else:
        area = "understanding"
        level = 2

    ungrounded = len(top_facts) == 0 or best_score < 2.2
    exp_tokens = sorted(
        {
            tok
            for f in top_facts
            for tok in re.findall(r"[a-z0-9_]{3,}", (f.exact_text + " " + (f.path or "")).lower())
        }
    )[:15]
    req_ids = _match_reqs_for_text(norm_asked, clean.requirements)
    ad_hoc_key = AnswerKey(
        expected_fact_ids=[f.id for f in top_facts],
        expected_tokens=exp_tokens,
        expected_numbers=[],
        key_glosses=[(f.id, f.exact_text[:140]) for f in top_facts],
        ungrounded=ungrounded,
    )
    qid = f"q_turn_{turns_count + 1}_{origin}"
    resolved = Question(
        id=qid,
        text=safe_one_line(norm_asked, 320),
        project=best_proj_name,
        repo=best_repo,
        area=area,
        level=level,
        family="ad_hoc",
        reason=f"Ad-hoc question ({origin}) mapped to {best_proj_name} ({area}).",
        answer_key=ad_hoc_key,
        evidence_fact_ids=[f.id for f in top_facts[:3]],
        requirement_ids=req_ids,
        ai_resistance=0.6,
    )
    return resolved, origin


def _jaccard_tokens(a: str, b: str) -> float:
    sa = set(re.findall(r"[a-z0-9]+", a.lower()))
    sb = set(re.findall(r"[a-z0-9]+", b.lower()))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)
