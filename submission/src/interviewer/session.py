"""Session controller orchestrating the interview lifecycle state machine."""

from dataclasses import replace
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional, Set

from .areas import AreaTracker
from .config import (
    SCHEMA_VERSION,
    START_TIME_BUDGET_S,
    __version__,
    log_structured_event,
)
from .heuristics import HeuristicTracker
from .ingest import ingest_inputs
from .judge import judge_answer
from .matcher import SemanticMatcher
from .model import LocalModelWrapper
from .plan import InterviewPlan, build_brief, build_interview_plan
from .questions import build_question_pool, lint_question, resolve_asked_question, select_next_question
from .rank import rank_candidates
from .repo import analyze_repositories
from .models import CleanInputs, ProjectProfile, Question, Quarantine, Turn
from .report import build_final_report
from .validate import EvidenceSourceIndex, validate_evidence


class AIInterviewerCopilot(object):
    """Deterministic AI interviewer implementing the 7-method harness contract."""

    def __init__(self) -> None:
        self.state = "INIT"
        self.model = LocalModelWrapper()
        self.clean: Optional[CleanInputs] = None
        self.quarantine: Optional[Quarantine] = None
        self.profiles: Dict[str, ProjectProfile] = {}
        self.ordered_projects: List[Any] = []
        self.claims_by_project: Dict[str, List[Any]] = {}
        self.plan: Optional[InterviewPlan] = None
        self.pool: List[Question] = []
        self.turns: List[Turn] = []
        self.asked_qids: Set[str] = set()
        self.used_altered_modules: Set[str] = set()
        self.last_suggestion: Optional[Question] = None
        self.current_question: Optional[Question] = None
        self.current_origin: str = "suggested"
        self.pending_ladder: Optional[Question] = None
        self.heuristics = HeuristicTracker()
        self.source_index = EvidenceSourceIndex()
        self.matcher: Optional[SemanticMatcher] = None
        self.tracker: Optional[AreaTracker] = None
        self._cached_report: Optional[Dict[str, Any]] = None

    def start(self, resume, repos, job_description, build_results, mode) -> Dict[str, Any]:
        """Prepare all candidate inputs, analyze repos in parallel, verify claims, and return brief."""
        t0 = time.monotonic()
        budget_s = float(os.environ.get("INTERVIEWER_START_BUDGET_S", str(START_TIME_BUDGET_S)))
        deadline = t0 + max(0.0, budget_s)
        self.model.start_background_load()
        self.heuristics = HeuristicTracker()
        self.turns = []
        self.asked_qids = set()
        self.used_altered_modules = set()
        self.last_suggestion = None
        self.current_question = None
        self.pending_ladder = None
        self._cached_report = None

        clean, quarantine, _unmatched = ingest_inputs(resume, repos, job_description, build_results, mode)
        proj_by_repo = {p.repo: p.name for p in clean.resume_projects if p.repo}
        profiles, repo_line_counts, repo_commits, committer_tokens = analyze_repositories(
            clean.repos, clean.build_infos, clean.fact_store, proj_by_repo, deadline=deadline
        )

        # Merge committer tokens into quarantine blocklist (decision modules never see them)
        quarantine.blocklist_tokens = tuple(sorted(set(quarantine.blocklist_tokens) | set(committer_tokens)))
        for prof in profiles.values():
            clean.injection_fact_ids.extend(prof.injection_fact_ids)
        clean.injection_fact_ids = sorted(set(clean.injection_fact_ids))

        # Populate source index for self-validation
        resume_txt = "\n".join(f.exact_text for f in clean.resume_facts)
        jd_txt = "\n".join(r.raw_line for r in clean.requirements)
        build_texts: Dict[str, List[str]] = {}
        for rname, bi in clean.build_infos.items():
            bf = clean.fact_store.get(bi.build_fact_id)
            texts = []
            if bf:
                if bf.meta.get("build_log"):
                    texts.append(bf.meta["build_log"])
                if bf.meta.get("run_output"):
                    texts.append(bf.meta["run_output"])
            build_texts[rname] = texts

        self.source_index = EvidenceSourceIndex(
            repo_line_counts=repo_line_counts,
            repo_commits=repo_commits,
            resume_text=resume_txt,
            job_description_text=jd_txt,
            build_texts=build_texts,
            blocklist_tokens=quarantine.blocklist_tokens,
        )

        from .verify import evaluate_jd_coverage_and_rank

        ordered_projects, claims_by_project = evaluate_jd_coverage_and_rank(clean, profiles, self.heuristics)
        plan = build_interview_plan(ordered_projects, profiles, clean)
        pool = build_question_pool(ordered_projects, profiles, claims_by_project, clean, plan)

        remaining = max(0.2, deadline - time.monotonic())
        wait_cap = 30.0 if self.model.use_llm else 5.0
        self.model.wait_ready(timeout=min(wait_cap, remaining))
        self.clean = clean
        self.quarantine = quarantine
        self.profiles = profiles
        self.ordered_projects = ordered_projects
        self.claims_by_project = claims_by_project
        self.plan = plan
        self.pool = pool
        self.matcher = SemanticMatcher(clean, profiles, self.model)
        self.tracker = AreaTracker(
            clean, profiles, claims_by_project, ordered_projects, plan, self.heuristics, self.source_index
        )

        if os.environ.get("INTERVIEWER_DEBUG_FACTS") == "1":
            for fid in sorted(clean.fact_store):
                f = clean.fact_store[fid]
                print(json.dumps({"id": f.id, "type": f.type, "repo": f.repo, "trust": f.trust}), file=sys.stderr)

        self.state = "PREPARED"
        brief = build_brief(ordered_projects, profiles, claims_by_project, clean, plan, self.source_index)
        log_structured_event(
            "start_complete",
            mode=mode,
            projects=len(ordered_projects),
            repos=len(profiles),
            elapsed_ms=round((time.monotonic() - t0) * 1000.0, 2),
        )
        return brief

    def suggest(self) -> Dict[str, Any]:
        """Select next AI-resistant question or return null when stop rule triggers."""
        assert self.clean is not None and self.plan is not None and self.tracker is not None and self.quarantine is not None
        turn_num = len(self.turns) + 1
        if turn_num > 10:
            self.last_suggestion = None
            return {"question": None, "reason": "The maximum limit of 10 questions has been reached."}

        if self.clean.mode == "ai_only":
            stop_reason = self.tracker.check_ai_only_stop(self.turns)
            if stop_reason is not None:
                self.last_suggestion = None
                return {"question": None, "reason": stop_reason}

        last_turn = self.turns[-1] if self.turns else None
        q = select_next_question(
            self.pool,
            self.turns,
            self.tracker.skill_states,
            self.tracker.req_states,
            self.plan,
            self.clean,
            self.quarantine,
            self.profiles,
            self.heuristics,
            self.asked_qids,
            self.used_altered_modules,
            self.pending_ladder,
            last_turn,
        )
        if q is None:
            self.last_suggestion = None
            return {"question": None, "reason": "All planned project and skill probes have been covered."}

        self.last_suggestion = q
        evs = []
        for fid in q.evidence_fact_ids[:3]:
            f = self.clean.fact_store.get(fid)
            if f:
                ev = f.to_evidence()
                if ev:
                    evs.append(ev)
        evs = validate_evidence(evs, self.source_index)
        out: Dict[str, Any] = {
            "question": q.text,
            "reason": q.reason,
            "area": q.area,
            "project": q.project,
        }
        if evs:
            out["evidence"] = evs
        if q.answer_key.key_glosses:
            out["answer_key_hint"] = q.answer_key.key_glosses[0][1][:160]
        return out

    def asked(self, question: str) -> Dict[str, Any]:
        """Bind the actually asked question (suggested, modified, or own) and update plan."""
        assert self.clean is not None and self.plan is not None
        q_obj, origin = resolve_asked_question(
            question, self.last_suggestion, self.clean, self.profiles, self.plan, len(self.turns)
        )
        self.current_question = q_obj
        self.current_origin = origin
        self.asked_qids.add(q_obj.id)
        if q_obj.family == "drift_check":
            self.asked_qids.add("drift_check_used")
        if q_obj.family == "altered_code" and q_obj.module_key:
            self.used_altered_modules.add(q_obj.module_key)
        self.state = "ASKING"
        self._cached_report = None
        return {}

    def record(self, candidate_answer: str) -> Dict[str, Any]:
        """Judge the candidate's answer against the asked question, facts, and earlier turns."""
        assert self.clean is not None and self.matcher is not None and self.tracker is not None and self.current_question is not None
        turn_number = len(self.turns) + 1
        turn, feedback = judge_answer(
            turn_number,
            self.current_question,
            self.current_origin,
            candidate_answer or "",
            self.clean,
            self.matcher,
            self.turns,
            self.heuristics,
            self.source_index,
            blocklist_tokens=self.quarantine.blocklist_tokens if self.quarantine else (),
        )
        self.turns.append(turn)
        self.tracker.update_on_turn(turn)
        # Queue ladder if answer was vague/partial/no_content/wrong AND the ladder passes all safety lints.
        # If the local LLM rephrased follow_up, verify the rephrased text passes lint_question() too so
        # record()["follow_up"] and the next suggest()["question"] are always 100% identical.
        ladder_cand = self.current_question.ladder
        # On false_premise, a candidate who already rejected the absent dependency (partial) doesn't need
        # a redundant follow-up turn; reserve the ladder for wrong/vague/no_content responses.
        skip_fp_ladder = self.current_question.family == "false_premise" and turn.rating == "partial"
        if (
            turn_number < 10
            and not skip_fp_ladder
            and turn.rating in ("vague", "partial", "no_content", "wrong")
            and ladder_cand is not None
            and ladder_cand.id not in self.asked_qids
            and self.quarantine is not None
            and lint_question(ladder_cand, self.clean, self.quarantine, self.profiles, self.heuristics)[0]
        ):
            chosen_ladder = ladder_cand
            fu_text = feedback.get("follow_up")
            if isinstance(fu_text, str) and fu_text.strip() and fu_text.strip() != ladder_cand.text:
                rephrased = replace(ladder_cand, text=fu_text.strip())
                if lint_question(rephrased, self.clean, self.quarantine, self.profiles, self.heuristics)[0]:
                    chosen_ladder = rephrased
                else:
                    feedback["follow_up"] = ladder_cand.text
            self.pending_ladder = chosen_ladder
        else:
            self.pending_ladder = None
            feedback["follow_up"] = None

        # Validate feedback evidence before returning
        if "evidence" in feedback:
            valid_evs = validate_evidence(feedback["evidence"], self.source_index)
            if valid_evs:
                feedback["evidence"] = valid_evs
            else:
                del feedback["evidence"]

        if turn_number >= 10:
            feedback["follow_up"] = None
        log_structured_event(
            "turn_recorded",
            turn=turn_number,
            family=turn.question.family,
            area=turn.question.area,
            rating=turn.rating,
            unique_tokens=turn.unique_evidence_tokens,
        )
        self.state = "ANSWERED"
        self._cached_report = None
        return feedback

    def notes(self) -> Dict[str, List[Dict[str, Any]]]:
        """Return incrementally maintained live notes."""
        if self.tracker is None:
            return {"verified": [], "contradicted": [], "unclear": []}
        return self.tracker.get_notes()

    def report(self) -> Dict[str, Any]:
        """Generate idempotent, validated final report."""
        if self._cached_report is not None:
            return self._cached_report
        assert self.clean is not None and self.plan is not None and self.tracker is not None
        rep = build_final_report(
            self.clean,
            self.ordered_projects,
            self.profiles,
            self.claims_by_project,
            self.plan,
            self.turns,
            self.tracker,
            self.heuristics,
            self.source_index,
        )
        rep.setdefault("version", __version__)
        rep.setdefault("schema_version", SCHEMA_VERSION)
        self._cached_report = rep
        log_structured_event("report_built", verdict=rep.get("verdict"), turns=len(self.turns))
        self.state = "DONE"
        return rep

    def rank(self, job_description, reports) -> Dict[str, Any]:
        """Stateless candidate ranking from final reports and job description only."""
        return rank_candidates(job_description, reports)

    def safe_job_fit_fallback(self) -> List[Dict[str, Any]]:
        if self.clean is None:
            return []
        return [{"requirement": r.text, "level": None, "evidence": []} for r in self.clean.requirements]
