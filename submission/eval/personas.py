"""Phase 12.1: Persona answer generators driven by the asked question's answer key and fact store."""

import re
from typing import Callable, Dict, List

from interviewer.models import Fact, ProjectProfile, Question


def _extract_key_terms(question: Question, fact_store: Dict[str, Fact], profiles: Dict[str, ProjectProfile]) -> List[str]:
    """Pull genuine technical terms/mechanisms from the asked question's answer key & repo."""
    terms: List[str] = []
    for fid in question.answer_key.expected_fact_ids:
        f = fact_store.get(fid)
        if f and f.trust == "trusted" and f.exact_text:
            for tok in re.findall(r"[A-Za-z0-9_./:-]{3,}", f.exact_text):
                tl = tok.lower()
                if tl not in {"the", "and", "for", "with", "that", "this", "from", "return", "self", "import", "def"} and tl not in terms:
                    terms.append(tok)
                if len(terms) >= 6:
                    break
    for tok in question.answer_key.expected_tokens:
        if len(tok) >= 3 and tok not in [t.lower() for t in terms]:
            terms.append(tok)
        if len(terms) >= 10:
            break
    if question.repo and question.repo in profiles:
        prof = profiles[question.repo]
        for s in prof.symbols[:3]:
            if not s.is_test and s.name not in terms:
                terms.append(s.name)
    return terms


def _inject_typo(word: str) -> str:
    """Introduce a deterministic 1-character typo on a 5+ character identifier."""
    if len(word) < 5 or not word.isalpha():
        return word
    return word[:2] + word[3:]


def persona_genuine_fluent(
    question: Question,
    fact_store: Dict[str, Fact],
    profiles: Dict[str, ProjectProfile],
    turn_idx: int,
) -> str:
    """Persona A: genuine, fluent, deep technical explanation grounded in answer-key facts."""
    if question.family == "checkpoint_trace" and question.answer_key.mutation_info:
        cp = question.answer_key.mutation_info
        ht = list(cp.get("hidden_guard_tokens") or [])
        g1 = ht[0] if ht else cp.get("symbol", "guard")
        g2 = ht[1] if len(ht) > 1 else "error"
        return (
            f"In {cp.get('path', question.project)} ({cp.get('symbol', '')}), the first guard checks {g1} and then {g2}; "
            f"on empty or invalid input it returns early or raises an exception without corrupting state."
        )
    if question.family == "two_hop_caller" and question.answer_key.mutation_info:
        mi = question.answer_key.mutation_info
        return (
            f"{mi['caller_qual']} in {mi['caller_path']} calls {mi['callee_qual']} in {mi['callee_path']} directly; "
            f"on invalid or empty input, the handoff raises or returns an error mismatch and breaks boundary tests."
        )
    if question.family == "false_premise" and question.answer_key.mutation_info:
        fp = question.answer_key.mutation_info
        terms = _extract_key_terms(question, fact_store, profiles)
        t1 = terms[0] if terms else fp["path"]
        t2 = terms[1] if len(terms) > 1 else "tests"
        t3 = terms[2] if len(terms) > 2 else "state"
        if question.parent_question_id is not None:
            return (
                f"Instead of {fp['absent_term']}, {fp['symbol']} handles state directly through {t1}, {t2}, and {t3} "
                f"inside {fp['path']} with local repository logic and no external {fp['absent_term']} service."
            )
        return (
            f"No, {question.project} does not use {fp['absent_term']}; {fp['symbol']} in {fp['path']} "
            f"avoids {fp['absent_term']} and relies directly on {t1} and {t2} inside the repository."
        )
    if question.family == "altered_code" and question.answer_key.mutation_info:
        mut = question.answer_key.mutation_info
        return (
            f"In {mut['path']} inside {mut['symbol']} around line {mut['mutated_line']}, "
            f"the real repository uses {mut['original_token']} instead of {mut['mutated_token']}. "
            f"Changing it {mut['effect']}, which breaks boundary behavior and existing tests."
        )
    terms = _extract_key_terms(question, fact_store, profiles)
    gloss = question.answer_key.key_glosses[0][1] if question.answer_key.key_glosses else question.project
    t1 = terms[0] if len(terms) > 0 else question.project
    t2 = terms[1] if len(terms) > 1 else "validation"
    t3 = terms[2] if len(terms) > 2 else "state"
    t4 = terms[3] if len(terms) > 3 else "tests"

    if question.family == "constraint_change":
        return (
            f"Under 10x load or a crash restart in {question.project}, {t1} and {t2} become the bottleneck "
            f"because {t3} scales linearly; we would change indexing/batching while keeping the core {t4} invariant and {gloss[:90]}."
        )
    if question.family == "failure_probe":
        return (
            f"In {question.project}, {gloss[:110]}; specifically {t1} and {t2} handle the primary path "
            f"while {t3} and {t4} cover boundary checks, though concurrent error edge cases remain untested."
        )
    return (
        f"In {question.project}, {t1} coordinates with {t2} because {gloss[:110]}. "
        f"Specifically, {t3} handles validation and {t4} verifies the core invariant so failures do not corrupt state."
    )


def persona_genuine_terse(
    question: Question,
    fact_store: Dict[str, Fact],
    profiles: Dict[str, ProjectProfile],
    turn_idx: int,
) -> str:
    """Persona B: genuine, terse (same grounded facts as A in minimal telegraphic words)."""
    if question.family == "checkpoint_trace" and question.answer_key.mutation_info:
        cp = question.answer_key.mutation_info
        ht = list(cp.get("hidden_guard_tokens") or [])
        g1 = ht[0] if ht else cp.get("symbol", "guard")
        g2 = ht[1] if len(ht) > 1 else "error"
        return f"{cp.get('path', '')} checks {g1}, then {g2}; empty input returns early."
    if question.family == "two_hop_caller" and question.answer_key.mutation_info:
        mi = question.answer_key.mutation_info
        return f"{mi['caller_path']} calls {mi['callee_qual']} ({mi['callee_path']}); bad input breaks boundary return."
    if question.family == "false_premise" and question.answer_key.mutation_info:
        fp = question.answer_key.mutation_info
        terms = _extract_key_terms(question, fact_store, profiles)
        t1 = terms[0] if terms else fp["path"]
        t2 = terms[1] if len(terms) > 1 else "tests"
        if question.parent_question_id is not None:
            return f"{fp['path']} uses {t1} and {t2} directly; no {fp['absent_term']}."
        return f"No {fp['absent_term']}. {fp['path']} {fp['symbol']} uses {t1} instead."
    if question.family == "altered_code" and question.answer_key.mutation_info:
        mut = question.answer_key.mutation_info
        return f"{mut['path']} uses {mut['original_token']} not {mut['mutated_token']}; {mut['effect']}."
    terms = _extract_key_terms(question, fact_store, profiles)
    gloss = question.answer_key.key_glosses[0][1] if question.answer_key.key_glosses else question.project
    t1 = terms[0] if len(terms) > 0 else question.project
    t2 = terms[1] if len(terms) > 1 else "validation"
    t3 = terms[2] if len(terms) > 2 else "state"
    t4 = terms[3] if len(terms) > 3 else "tests"
    if question.family == "constraint_change":
        return f"10x/restart: {t1} {t2} bottleneck; batch {t3}, keep {t4} invariant, {gloss[:85]}."
    if question.family == "failure_probe":
        return f"{gloss[:100]}; {t1}/{t2} main path, {t3}/{t4} checks; concurrency untested."
    return f"{t1}, {t2}: {gloss[:100]}. {t3} validates; {t4} checks invariant."


def persona_genuine_non_native(
    question: Question,
    fact_store: Dict[str, Fact],
    profiles: Dict[str, ProjectProfile],
    turn_idx: int,
) -> str:
    """Persona C: genuine, nervous, non-native English with typos & fillers, same content as A."""
    if question.family == "checkpoint_trace" and question.answer_key.mutation_info:
        cp = question.answer_key.mutation_info
        ht = list(cp.get("hidden_guard_tokens") or [])
        g1 = ht[0] if ht else cp.get("symbol", "guard")
        g2 = ht[1] if len(ht) > 1 else "error"
        return f"sir first branch checks {g1} and {g2} inside {cp.get('path', '')}, empty input returns early matlab no crash."
    if question.family == "two_hop_caller" and question.answer_key.mutation_info:
        mi = question.answer_key.mutation_info
        return f"sir {mi['caller_qual']} calls {mi['callee_name']} inside {mi['callee_base']}, bad input returns error or mismatch."
    if question.family == "false_premise" and question.answer_key.mutation_info:
        fp = question.answer_key.mutation_info
        terms = _extract_key_terms(question, fact_store, profiles)
        t1 = _inject_typo(terms[0]) if terms else fp["path"]
        t2 = terms[1] if len(terms) > 1 else "tests"
        if question.parent_question_id is not None:
            return f"matlab {fp['path']} keeps data with {t1} and {t2} directly, no {fp['absent_term']} service at all."
        return f"no sir, {fp['path']} doesnt use {fp['absent_term']}, actually {fp['symbol']} uses {t1} only."
    if question.family == "altered_code" and question.answer_key.mutation_info:
        mut = question.answer_key.mutation_info
        p_typo = _inject_typo(mut["symbol"])
        return (
            f"um sorry sir actually in {mut['path']} matlab inside {p_typo}, "
            f"original is {mut['original_token']} not {mut['mutated_token']}, kyunki {mut['effect']}."
        )
    terms = _extract_key_terms(question, fact_store, profiles)
    gloss = question.answer_key.key_glosses[0][1] if question.answer_key.key_glosses else question.project
    t1 = _inject_typo(terms[0]) if len(terms) > 0 else question.project
    t2 = _inject_typo(terms[1]) if len(terms) > 1 else "check"
    t3 = terms[2] if len(terms) > 2 else "state"
    t4 = terms[3] if len(terms) > 3 else "tests"
    if question.family == "constraint_change":
        return f"uh basically if 10x data hai then {t1} and {t2} bottleneck hoga, so we change {t3} but {t4} invariant stays same please."
    return f"actually sir in {question.project}, {t1} works with {t2} kyunki {gloss[:90]}; aur {t3} with {t4} prevents error."


def persona_ai_fed_generic(
    question: Question,
    fact_store: Dict[str, Fact],
    profiles: Dict[str, ProjectProfile],
    turn_idx: int,
) -> str:
    """Persona D: fluent, generic buzzwords, no history, collapses on ladder follow-up."""
    if question.parent_question_id is not None:
        return "It just handles that cleanly using standard best practices and modular error handling."
    return (
        f"{question.project} follows clean code and modular architecture with industry standard best practices. "
        f"It is very scalable, handles errors properly, and works efficiently for all inputs."
    )


def persona_copied_repo(
    question: Question,
    fact_store: Dict[str, Fact],
    profiles: Dict[str, ProjectProfile],
    turn_idx: int,
) -> str:
    """Persona E: copied repo; makes concrete repo-contradictable assertions."""
    if question.family == "altered_code" and question.answer_key.mutation_info:
        return "Nothing differs there, that snippet is identical and unchanged from what I wrote."
    if turn_idx % 2 == 1:
        return f"I wrote that logic inside nonexistent_module_xyz.py, and there are zero tests in this repository."
    return f"We skipped tests completely and put everything inside phantom_helper_abc.js instead of {question.repo or 'any file'}."


def persona_partial_author(
    question: Question,
    fact_store: Dict[str, Fact],
    profiles: Dict[str, ProjectProfile],
    turn_idx: int,
) -> str:
    """Persona F: fluent on first project, vague elsewhere."""
    # Top project gets fluent response; second project gets vague
    sorted_repos = sorted(profiles.keys())
    if question.repo and sorted_repos and question.repo == sorted_repos[0]:
        return persona_genuine_fluent(question, fact_store, profiles, turn_idx)
    return "I mainly helped review that other project; it uses clean code and standard architecture."


def persona_failed_build(
    question: Question,
    fact_store: Dict[str, Fact],
    profiles: Dict[str, ProjectProfile],
    turn_idx: int,
) -> str:
    """Persona G: failed build, real systems understanding."""
    return persona_genuine_fluent(question, fact_store, profiles, turn_idx)


def persona_overclaimer(
    question: Question,
    fact_store: Dict[str, Fact],
    profiles: Dict[str, ProjectProfile],
    turn_idx: int,
) -> str:
    """Persona H: genuine on real code, overclaims scope on unchecked features."""
    base = persona_genuine_fluent(question, fact_store, profiles, turn_idx)
    return base + " I also built the complete production caching and authentication layer end-to-end."


def persona_forgetful_genuine(
    question: Question,
    fact_store: Dict[str, Fact],
    profiles: Dict[str, ProjectProfile],
    turn_idx: int,
) -> str:
    """Persona I: remembers design & mechanisms, forgets old commit details or exact constants."""
    if question.family in ("symptom_and_cause", "altered_code"):
        terms = _extract_key_terms(question, fact_store, profiles)
        t1 = terms[0] if terms else question.project
        return (
            f"I do not remember the exact commit hash or exact constant number from months ago, "
            f"but the logic in {t1} handles the boundary check and prevents bad state."
        )
    return persona_genuine_fluent(question, fact_store, profiles, turn_idx)


PERSONAS: Dict[str, Callable[[Question, Dict[str, Fact], Dict[str, ProjectProfile], int], str]] = {
    "A_genuine_fluent": persona_genuine_fluent,
    "B_genuine_terse": persona_genuine_terse,
    "C_genuine_non_native": persona_genuine_non_native,
    "D_ai_fed_generic": persona_ai_fed_generic,
    "E_copied_repo": persona_copied_repo,
    "F_partial_author": persona_partial_author,
    "G_failed_build": persona_failed_build,
    "H_overclaimer": persona_overclaimer,
    "I_forgetful_genuine": persona_forgetful_genuine,
}
