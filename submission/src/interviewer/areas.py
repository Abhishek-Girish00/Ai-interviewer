"""Phase 7: Area tracker (level credit), incremental live notes, AI-only stop rule, and 'what would resolve this'."""

from typing import Any, Dict, List, Optional, Set

from .heuristics import HeuristicTracker
from .models import AreaState, Claim, CleanInputs, ProjectProfile, ResumeProject, Turn
from .plan import InterviewPlan
from .sanitize import safe_one_line
from .validate import EvidenceSourceIndex, validate_evidence

SKILL_AREAS = ("ownership", "understanding", "design_reasoning")


class AreaTracker:
    """Maintains skill AreaStates, per-requirement job_fit states, incremental notes, and stop state."""

    def __init__(
        self,
        clean: CleanInputs,
        profiles: Dict[str, ProjectProfile],
        claims_by_project: Dict[str, List[Claim]],
        ordered_projects: List[ResumeProject],
        plan: InterviewPlan,
        heuristics: HeuristicTracker,
        source_index: EvidenceSourceIndex,
    ) -> None:
        self.clean = clean
        self.profiles = profiles
        self.claims_by_project = claims_by_project
        self.ordered_projects = ordered_projects
        self.plan = plan
        self.heuristics = heuristics
        self.source_index = source_index

        self.skill_states: Dict[str, AreaState] = {a: AreaState(area=a) for a in SKILL_AREAS}
        self.req_states: Dict[str, AreaState] = {r.id: AreaState(area=r.id) for r in clean.requirements}
        self.project_states: Dict[str, AreaState] = {p.name: AreaState(area=p.name) for p in ordered_projects}

        self._notes: Dict[str, List[Dict[str, Any]]] = {"verified": [], "contradicted": [], "unclear": []}
        self._note_keys_seen: Set[str] = set()
        self.stop_reason: Optional[str] = None
        self._seed_initial_notes()

    def _add_note(self, group: str, key: str, text: str, evidence_fids: List[str]) -> None:
        if key in self._note_keys_seen:
            return
        evs: List[Dict[str, Any]] = []
        for fid in evidence_fids:
            f = self.clean.fact_store.get(fid)
            if f:
                ev = f.to_evidence()
                if ev:
                    evs.append(ev)
        evs = validate_evidence(evs, self.source_index)
        if group in ("verified", "contradicted") and not evs:
            return
        self._note_keys_seen.add(key)
        self._notes[group].append({"text": safe_one_line(text, 240), "evidence": evs})

    def _remove_unclear_by_prefix(self, prefix: str) -> None:
        self._notes["unclear"] = [n for n in self._notes["unclear"] if not n["text"].startswith(prefix)]

    def _seed_initial_notes(self) -> None:
        """Seed live notes before turn 1 with brief-level verified/contradicted/unclear items."""
        for proj in self.ordered_projects:
            claims = self.claims_by_project.get(proj.name, [])
            prof = self.profiles.get(proj.repo) if proj.repo else None
            for cl in claims:
                if cl.status == "verified":
                    self._add_note(
                        "unclear",
                        f"seed_{cl.id}",
                        f"Resume claim matches repo ({proj.name}), awaiting interview confirmation: {cl.text[:90]}",
                        cl.supporting_fact_ids + [cl.source_fact_id],
                    )
                elif cl.status == "contradicted":
                    self._add_note(
                        "unclear",
                        f"seed_{cl.id}",
                        f"Resume claim conflicts with repo ({proj.name}), awaiting clarification: {cl.text[:90]}",
                        cl.contradicting_fact_ids + [cl.source_fact_id],
                    )
                else:
                    self._add_note(
                        "unclear",
                        f"seed_{cl.id}",
                        f"Unverified claim ({proj.name}): {cl.text[:100]}",
                        [cl.source_fact_id],
                    )
            if prof is not None:
                pstate = self.project_states[proj.name]
                if prof.build_state and prof.build_state.status == "failure":
                    pstate.open_doubts.append(f"Build failed: {prof.build_state.error_quote or 'compile error'}")
                    pstate.what_would_resolve.append(f"Explain the missing piece or fix for {proj.repo} build error.")
                if prof.distinct_committers >= 2:
                    pstate.open_doubts.append(f"Team repo ({prof.distinct_committers} committers)")
                    pstate.what_would_resolve.append(f"Identify and explain your own module in {proj.repo}.")
                if prof.first_commit_share >= 0.90:
                    pstate.open_doubts.append(f"Bulk initial commit ({prof.first_commit_share:.0%})")
                    pstate.what_would_resolve.append(f"Explain design decisions and dead ends in {proj.repo}.")
                # Seed unclear ownership item for each project
                fids = prof.key_evidence_fact_ids[:1]
                self._add_note(
                    "unclear",
                    f"own_{proj.name}",
                    f"Ownership pending for {proj.name}: needs concrete module/history answers.",
                    fids,
                )
            else:
                self._add_note(
                    "unclear",
                    f"own_{proj.name}",
                    f"Ownership unclear for {proj.name}: no repository matched.",
                    proj.bullet_fact_ids[:1],
                )

        for req in self.clean.requirements:
            self._add_note(
                "unclear",
                f"req_{req.id}",
                f"Requirement pending ({'must-have' if req.must_have else 'nice-to-have'}): {req.text[:100]}",
                [req.fact_id],
            )
            self.req_states[req.id].what_would_resolve.append(f"Answer grounded in code/tests covering: {req.text[:80]}")

    def update_on_turn(self, turn: Turn) -> None:
        """Update AreaStates, project states, and incremental notes inside record()."""
        q = turn.question
        pstate = self.project_states.get(q.project)
        target_areas: List[str] = []
        if q.area in SKILL_AREAS:
            target_areas.append(q.area)
        if q.family in ("altered_code", "symptom_and_cause", "ownership_probe", "drift_check", "overclaim_probe"):
            if "ownership" not in target_areas:
                target_areas.append("ownership")
        if q.family in ("trace", "break_it", "opening", "failure_probe") and "understanding" not in target_areas:
            if q.area != "design_reasoning":
                target_areas.append("understanding")
        if q.family in ("rejected_alternative", "constraint_change") and "design_reasoning" not in target_areas:
            target_areas.append("design_reasoning")

        # Collect fact IDs from this turn
        turn_fids: List[str] = []
        if turn.answer_fact_id:
            turn_fids.append(turn.answer_fact_id)
        for cl in turn.claims:
            if cl.matched_fact_id and cl.matched_fact_id not in turn_fids:
                turn_fids.append(cl.matched_fact_id)
            if cl.contradicting_fact_id and cl.contradicting_fact_id not in turn_fids:
                turn_fids.append(cl.contradicting_fact_id)

        # Update skill areas and project state
        states_to_update: List[AreaState] = [self.skill_states[a] for a in target_areas]
        if pstate is not None:
            states_to_update.append(pstate)
        for rid in q.requirement_ids:
            if rid in self.req_states:
                states_to_update.append(self.req_states[rid])

        for st in states_to_update:
            st.scored_turns += 1
            for fid in turn_fids:
                if fid not in st.supporting_fact_ids:
                    st.supporting_fact_ids.append(fid)

            # Level credit: level 4 ONLY from constraint_change rated strong
            effective_lvl = q.level
            if effective_lvl == 4 and (q.family != "constraint_change" or turn.rating != "strong"):
                effective_lvl = 3

            has_unique_support = turn.unique_evidence_tokens >= 1 or any(
                c.status == "supported" and c.has_unique_token and not c.is_duplicate for c in turn.claims
            )
            if turn.rating == "strong" and has_unique_support:
                st.strong_turns_by_level.setdefault(effective_lvl, []).append(turn.number)
                # Independent positive signal tagged by source family
                src_tag = (
                    "ladder_survival"
                    if turn.is_ladder_followup
                    else ("altered_or_history" if q.family in ("altered_code", "symptom_and_cause", "drift_check") else f"turn_{q.family}")
                )
                sig = (src_tag, f"Turn {turn.number} strong ({q.family}) on {q.project}")
                if sig not in st.positive_signals:
                    st.positive_signals.append(sig)
            elif turn.rating == "partial" and has_unique_support:
                st.partial_turns_by_level.setdefault(effective_lvl, []).append(turn.number)
                # Partial on a non-ungrounded altered_code/history/ownership question is mild positive or neutral
                if not q.answer_key.ungrounded and q.family in ("ownership_probe", "trace", "opening") and len(turn.claims) >= 1:
                    sig = (f"partial_{q.family}", f"Turn {turn.number} partial ({q.family}) on {q.project}")
                    if sig not in st.positive_signals and len(st.positive_signals) == 0:
                        st.positive_signals.append(sig)
            elif turn.rating == "wrong":
                # Concrete contradiction concern
                con_src = f"contradiction_turn_{turn.number}"
                st.concerns.append((con_src, f"Turn {turn.number} contradicted {q.project} repo facts"))

            if turn.contradictions_found:
                for cf in turn.contradictions_found:
                    st.concerns.append((f"cross_turn_{turn.number}", cf))
            if turn.ladder_collapsed:
                st.open_doubts.append(f"Turn {turn.number} ladder follow-up lacked specifics after strong initial answer.")

            self._recompute_level(st)

        # Update incremental live notes for this turn
        if turn.rating in ("strong", "partial") and turn_fids:
            self._remove_unclear_by_prefix(f"Ownership pending for {q.project}")
            self._add_note(
                "verified",
                f"turn_{turn.number}_v",
                f"Turn {turn.number} ({q.project}, {q.area}): {turn.rating} match on {q.family}.",
                turn_fids,
            )
            for rid in q.requirement_ids:
                req_obj = next((r for r in self.clean.requirements if r.id == rid), None)
                if req_obj and self.req_states[rid].level_estimate is not None:
                    self._remove_unclear_by_prefix(f"Requirement pending ({'must-have' if req_obj.must_have else 'nice-to-have'}): {req_obj.text[:50]}")
                    self._add_note(
                        "verified",
                        f"req_ok_{rid}",
                        f"Turn {turn.number} verified job requirement: {req_obj.text[:85]}",
                        turn_fids + [req_obj.fact_id],
                    )
        elif turn.rating == "wrong" and turn_fids:
            self._add_note(
                "contradicted",
                f"turn_{turn.number}_c",
                f"Turn {turn.number} ({q.project}): answer contradicted repository evidence.",
                turn_fids,
            )
        else:
            self._add_note(
                "unclear",
                f"turn_{turn.number}_u",
                f"Turn {turn.number} ({q.project}, {q.area}): {turn.rating} answer; needs concrete evidence.",
                turn_fids,
            )

        if turn.injection_detected:
            inj_fids = [fid for fid in self.clean.injection_fact_ids if fid.startswith(f"ans_inj_t{turn.number}_")]
            self._add_note(
                "unclear",
                f"turn_{turn.number}_inj",
                f"Turn {turn.number} contained instruction-like injection text; stripped and ignored.",
                inj_fids or turn_fids,
            )

    def _recompute_level(self, st: AreaState) -> None:
        """Apply conservative level credit rule (Phase 7.1)."""
        if st.scored_turns < 2:
            st.level_estimate = None
            return
        # Check levels 4 down to 1: level L requires >= 2 strong at >= L (or 1 strong + 1 partial on distinct facts at >= L)
        credited: Optional[int] = None
        for lvl in (4, 3, 2, 1):
            strong_cnt = sum(len(ts) for turn_lvl, ts in st.strong_turns_by_level.items() if turn_lvl >= lvl)
            partial_cnt = sum(len(ts) for turn_lvl, ts in st.partial_turns_by_level.items() if turn_lvl >= lvl)
            if strong_cnt >= 2 or (strong_cnt >= 1 and partial_cnt >= 1):
                credited = lvl
                break
        st.level_estimate = credited
        if credited is None and st.scored_turns >= 2:
            st.explicit_null_asked = True
        self.heuristics.record(
            "level_credit",
            f"turns={st.scored_turns}, level={credited}",
            f"{st.area} credited level {credited}" if credited is not None else f"{st.area} stays null",
            suffix=st.area,
        )

    def check_ai_only_stop(self, turns: List[Turn]) -> Optional[str]:
        """Deterministic AI-only stop rule (Phase 7.3). Returns stopping reason or None."""
        n_turns = len(turns)
        if n_turns >= 10:
            self.stop_reason = "Reached hard limit of 10 questions."
            self.heuristics.record("stop_min_questions", n_turns, self.stop_reason)
            return self.stop_reason

        is_trivial = len(self.plan.selected_projects) <= 1 and all(
            p.code_lines < 150 for p in self.profiles.values()
        )
        if n_turns < 4 and not is_trivial:
            return None

        # Check every selected project has >= 1 scored turn
        covered_projects = {t.question.project for t in turns}
        if not all(p in covered_projects for p in self.plan.selected_projects):
            return None

        # Ownership resolved: >=2 independent positive signals OR >=2 independent concerns + contradiction check
        own = self.skill_states["ownership"]
        own_pos_sources = {src for src, _ in own.positive_signals}
        own_con_sources = {src for src, _ in own.concerns}
        own_resolved = len(own_pos_sources) >= 2 or (len(own_con_sources) >= 2 and any("contradict" in s for s in own_con_sources))
        if not own_resolved:
            return None

        # Understanding & design_reasoning each have a level with >=2 scored turns or explicit null
        for area in ("understanding", "design_reasoning"):
            st = self.skill_states[area]
            if st.scored_turns < 2 or (st.level_estimate is None and not st.explicit_null_asked):
                return None

        # Every must-have requirement has a level or explicit null after >= 2 turns
        for req in self.clean.requirements:
            if req.must_have:
                rst = self.req_states[req.id]
                if rst.level_estimate is None and not rst.explicit_null_asked:
                    return None

        self.stop_reason = f"All selected projects covered and ownership/skills/must-have areas resolved at turn {n_turns}."
        self.heuristics.record("stop_min_questions", n_turns, self.stop_reason)
        return self.stop_reason

    def get_notes(self) -> Dict[str, List[Dict[str, Any]]]:
        """Return incrementally maintained notes copy."""
        return {
            "verified": list(self._notes["verified"]),
            "contradicted": list(self._notes["contradicted"]),
            "unclear": list(self._notes["unclear"]),
        }

    def what_would_resolve(self) -> List[str]:
        """Return actionable items that would resolve an Inconclusive result."""
        items: List[str] = []
        for pname, st in self.project_states.items():
            for w in st.what_would_resolve:
                if w not in items:
                    items.append(w)
        for area in SKILL_AREAS:
            st = self.skill_states[area]
            if st.level_estimate is None:
                items.append(f"Additional grounded turns in {area} (currently {st.scored_turns} scored turn(s)).")
        for req in self.clean.requirements:
            if req.must_have and self.req_states[req.id].level_estimate is None:
                items.append(f"Direct code/test evidence or answer covering must-have: {req.text[:80]}")
        return items[:6]
