"""Phase 6: Answer judging pipeline (normalise, sanitise, extract claims, match, rate, cross-turn consistency)."""

import hashlib
import re
from typing import Any, Dict, List, Optional, Tuple

from .heuristics import HeuristicTracker
from .matcher import SemanticMatcher, _canonical_tokens
from .models import AnswerKey, CleanInputs, ExtractedClaim, Fact, Question, Turn
from .sanitize import normalize_for_fairness, normalize_whitespace, safe_one_line, strip_injection_text

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|;\s+|\n+")
_CAUSE_CUE = re.compile(r"\b(because|since|so that|causes?|prevents?|avoids?|due to|otherwise|instead|unless|bottleneck|trade[- ]?off|invariant|corrupts?|breaks?|fails?|crashes?|race|timeout|overflow|edge case|boundary|off-by-one|invert(?:s|ed|ing)?|alter(?:s|ed|ing)?)\b", re.IGNORECASE)
_DOC_OR_BUILD_SOURCE_RE = re.compile(
    r"\b(?:from the documentation|in readme(?:\.md)?|in docs/[a-z0-9_./-]+|in makefile|in cmakelists\.txt)\b",
    re.IGNORECASE,
)
_RAW_STUB_QUOTE_RE = re.compile(
    r"(?:`[^`]*(?:\"\"\"|'''|\brm\s+-[a-z]*f|\bsrcs\s*=|\|\s*[^|]+\s*\||^\s*(?://|--|#)\s|\b(?:test|it)\s*\(['\"])[^`]*`)",
    re.IGNORECASE,
)
_ALT_EFFECT_CUE = re.compile(
    r"\b(boundary|behavior|behaviour|invert(?:s|ed|ing)?|alter(?:s|ed|ing)?|break(?:s|ing)?|fail(?:s|ed|ing)?|crash(?:es|ing)?|skip(?:s|ped|ping)?|off[- ]by[- ]one|edge case|negat(?:e|es|ed|ing)|wrong|corrupt(?:s|ed|ing)?|duplicate(?:s|d)?|always|never|opposite|lookup|mismatch|changes?\s+(?:comparison|condition|constant|limit|threshold|branch|check|logical|sign|key|operator|string(?:\s+literal)?))\b",
    re.IGNORECASE,
)
_TRADEOFF_CUE = re.compile(
    r"\b(?:instead|rather than|alternative|trade[- ]?off|cost|revisit|versus|vs|simpler|overhead|memory|latency|complexity|avoid(?:s|ed|ing)?|prevent(?:s|ed|ing)?|fail(?:s|ed|ing)?|break(?:s|ing)?|slow(?:s|er|down)?|bottleneck|because|since|due to|kyunki|over|beyond|refactor(?:ing|ed)?|outgrow|brittle|limit(?:s|ed)?)\b",
    re.IGNORECASE,
)
_SCALE_CUE = re.compile(
    r"\b(?:bottleneck|slow(?:s|er|down)?|scale(?:s|d|ing)?|batch(?:ing|ed)?|index(?:ing|ed)?|cach(?:e|ing)|shard|queue|limit|memory|disk|crash|restart|reload|retry|retries|fail(?:s|ed|ing)?|linear(?:ly)?|10x)\b",
    re.IGNORECASE,
)
_INVARIANT_CUE = re.compile(
    r"\b(?:invariant|same|preserve(?:s|d)?|keep(?:s|ing)?|unchanged|still|atomic|durable|durability|consistent|consistency|idempotent|safe|corrupt(?:s|ed|ing|ion)?|loss|guarantee(?:s|d)?)\b",
    re.IGNORECASE,
)
_SYMPTOM_CUE = re.compile(
    r"\b(?:bug|fix(?:ed|es|ing)?|before|after|revert(?:ed|s)?|broke|broken|crash(?:es|ed|ing)?|error|fail(?:s|ed|ing)?|wrong|missing|race|leak|corrupt(?:s|ed|ing)?|root cause|symptom|issue|because|since|due to|kyunki)\b",
    re.IGNORECASE,
)
_ALT_RUNTIME_OUTCOME_CUE = re.compile(
    r"\b(null|none|undefined|exception|typeerror|valueerror|keyerror|crash(?:es|ing)?|early|loop|off[- ]by[- ]one|overflow|infinite|deadlock|race|corrupt(?:s|ed|ing)?|duplicate(?:s|d)?|replay|lookup|mismatch|hang(?:s|ing)?|empty|zero|negative|positive|boundary|string literal|reject(?:s|ed)?|accept(?:s|ed)?|allow(?:s|ed)?|block(?:s|ed)?|return(?:s|ing)?|skip(?:s|ped|ping)?|tests?)\b",
    re.IGNORECASE,
)
_FP_NEGATE_RE = re.compile(
    r"\b(no|not|never|none|nothing|neither|zero|without|avoid(?:s|ed|ing)?|doesn'?t|don'?t|didn'?t|isn'?t|aren'?t|won'?t|absent|instead|unused|n/a|remove(?:d|s)?)\b",
    re.IGNORECASE,
)
_FP_AFFIRM_RE = re.compile(
    r"\b(yes|yeah|yep|us(?:e|es|ed|ing)|rel(?:y|ies|ied|ying)|wired|connect(?:s|ed|ing)?|stor(?:e|es|ed|ing)|cach(?:e|es|ed|ing)|queu(?:e|es|ed|ing)|configured|depend(?:s|ed|ing)?|provid(?:e|es|ed|ing)|handl(?:e|es|ed|ing)|manag(?:e|es|ed|ing)|persist(?:s|ed|ing)?|serializ(?:e|es|ed|ing)|validat(?:e|es|ed|ing)|rout(?:e|es|ed|ing)|serv(?:e|es|ed|ing)|power(?:s|ed|ing)?|back(?:s|ed|ing)?|encod(?:e|es|ed|ing)|decod(?:e|es|ed|ing)|play(?:s|ed|ing)?|quer(?:y|ies|ied|ying)|retriev(?:e|es|ed|ing)|crucial|essential)\b",
    re.IGNORECASE,
)


_ALT_MISSING_SNIPPET_RE = re.compile(
    r"\b(?:(?:provided|shared|given|pasted|shown)\s+)?(?:code\s+)?(?:snippet|excerpt|diff)\s+"
    r"(?:(?:you|that\s+you)\s+)?(?:provided|shared|gave|pasted|shown)?\s*"
    r"(?:is|was|are|seems?|appears?|isn'?t|wasn'?t)\s*(?:to\s+be\s+)?(?:missing|absent|not\s+(?:provided|included|shown|given|visible|present)|provided|included|shown|given|visible|present)\b"
    r"|\bno\s+(?:code\s+)?(?:snippet|excerpt)\s+(?:was\s+)?(?:provided|included|shown|given)\b"
    r"|\bmissing\s+(?:the\s+)?(?:code\s+)?(?:snippet|excerpt)\b",
    re.IGNORECASE,
)
_MECH_CUE = re.compile(r"\b(uses?|stores?|reads?|writes?|checks?|compares?|retries|caches?|locks?|hashes?|replays?|compacts?|validates?|returns?|rejects?|sorts?|splits?|keeps?|skips?)\b", re.IGNORECASE)


def _is_shallow_verbatim_quote(raw_answer: str, stripped_body: str, family: str) -> bool:
    """Detect answers that merely quote docs, comments, build commands, or test stubs without causal reasoning."""
    if family not in ("break_it", "rejected_alternative", "symptom_and_cause", "constraint_change", "ownership_probe", "failure_probe", "trace"):
        return False
    if _CAUSE_CUE.search(stripped_body):
        return False
    if _DOC_OR_BUILD_SOURCE_RE.search(raw_answer):
        return True
    if _RAW_STUB_QUOTE_RE.search(raw_answer):
        return True
    # Also catch raw backticked comment/docstring lines even when surrounded by filler text
    for m in re.finditer(r"`([^`]+)`", raw_answer):
        inner = m.group(1).strip()
        if inner.startswith(("//", "--", '"""', "'''", "|", "# ")) or re.match(r"^(?:SRCS|OBJS|CFLAGS|LDFLAGS)\s*=", inner):
            return True
        if re.match(r"^(?:test|it)\s*\(\s*['\"]", inner):
            return True
        # Bare prose sentence quoted from a doc/README inside backticks (no code symbols like (), {}, ., _, ->)
        if re.search(r"\s", inner) and re.search(r"[.!?]$|,\s", inner) and not re.search(r"[(){}\[\]=;]|->|::|\.[a-z_]", inner):
            return True
    return False


def _token_present(token: str, excluded_token: str, cleaned_answer: str, raw_low: str) -> bool:
    """Match original_token without substring false-positives (e.g. '1' in '10' or '<' inside '<=')."""
    if not token:
        return False
    if re.fullmatch(r"[a-z0-9_]+", token):
        return bool(re.search(rf"(?<![a-z0-9_]){re.escape(token)}(?![a-z0-9_])", cleaned_answer))
    # For symbolic operators (==, ===, !=, !==, <, <=, >, >=, &&, ||), mask longer mutant token first
    # so mentioning the prompt-visible '<=' cannot falsely credit '<' (or '===' falsely credit '==').
    haystack = raw_low
    if excluded_token and excluded_token != token and token in excluded_token:
        haystack = haystack.replace(excluded_token, " ")
    # Also disallow immediately adjacent operator characters so '=' doesn't match '==' and '<' doesn't match '<='
    return bool(re.search(rf"(?<![=<>!&|+-]){re.escape(token)}(?![=<>!&|+-])", haystack))


def _find_exact_quote_span(cleaned_seg: str, raw_answer: str) -> str:
    """Recover an exact substring from raw_answer matching cleaned_seg (or fallback to first words)."""
    raw_norm = normalize_whitespace(raw_answer)
    if not raw_norm:
        return ""
    # Try direct case-insensitive slice matching
    words = [w for w in re.findall(r"\S+", cleaned_seg) if len(w) >= 2]
    if words:
        first_w = words[0]
        idx = raw_answer.lower().find(first_w.lower())
        if idx != -1:
            tail = raw_answer[idx:]
            # Take up to len(cleaned_seg) + 20 chars up to sentence boundary
            m_end = re.search(r"[.!?\n]", tail[max(10, min(len(tail), len(cleaned_seg) // 2)) :])
            if m_end:
                end_pos = max(10, min(len(tail), len(cleaned_seg) // 2)) + m_end.start() + 1
                span = tail[:end_pos].strip()
            else:
                span = tail[:140].strip()
            if span and normalize_whitespace(span) in raw_norm:
                return span
    # Fallback: first 12 words of raw_answer
    raw_words = [w for w in re.split(r"[ \t\r\n]+", raw_answer) if w]
    return " ".join(raw_words[:12])


def extract_atomic_claims(cleaned_answer: str, raw_answer: str, question: Question) -> List[ExtractedClaim]:
    """Deterministically extract atomic claims {subject, relation, value, quote} with exact spans."""
    if not cleaned_answer or not cleaned_answer.strip():
        return []

    segments = [s.strip() for s in _SENTENCE_SPLIT.split(cleaned_answer) if s.strip()]
    # Extract deterministic atomic segments without sentence/word-count branching so terse and fluent styles segment identically
    expanded_segments: List[str] = []
    for seg in segments:
        parts = [
            p.strip()
            for p in re.split(r"(?:,\s*(?:so|which|and|but|while)?\s*)", seg, flags=re.IGNORECASE)
            if p.strip()
        ]
        expanded_segments.extend(parts or [seg])

    claims: List[ExtractedClaim] = []
    for seg in expanded_segments[:8]:
        norm_seg = normalize_for_fairness(seg)
        if not norm_seg or not re.search(r"[a-z0-9]{2,}", norm_seg):
            continue
        # Skip pure ignorance / non-content statements unless they also contain specific claims
        if re.fullmatch(
            r"(?:i )?(?:do not|did not|dont|not) (?:know|remember|recall|sure)(?: that| it| much| anything)?|not sure|no idea|idk|skip|skipped(?: for listing)?|pass|passed|no comment|none|na|n/a",
            norm_seg,
        ):
            continue
        if _CAUSE_CUE.search(seg):
            rel = "cause"
        elif _MECH_CUE.search(seg):
            rel = "mechanism"
        elif re.search(r"\b\d+\b", seg):
            rel = "metric"
        else:
            rel = "mentions"

        quote = _find_exact_quote_span(seg, raw_answer)
        if not quote:
            continue
        claims.append(
            ExtractedClaim(
                subject=question.project,
                relation=rel,
                value=norm_seg,
                quote=quote,
            )
        )
    return claims


def judge_answer(
    turn_number: int,
    question: Question,
    origin: str,
    raw_answer: str,
    clean: CleanInputs,
    matcher: SemanticMatcher,
    prior_turns: List[Turn],
    heuristics: HeuristicTracker,
    source_index: Any,
    blocklist_tokens: tuple = (),
) -> Tuple[Turn, Dict[str, Any]]:
    """Run the full Phase 6 judging pipeline for record(candidate_answer)."""
    # Keep raw_answer intact in source_index for exact answer-quote validation
    source_index.add_answer(turn_number, raw_answer)

    # 1. Sanitise: strip instruction-like injection text and log as untrusted trust fact
    stripped_body, inj_quotes = strip_injection_text(raw_answer)
    injection_detected = bool(inj_quotes)
    for idx, iq in enumerate(inj_quotes, 1):
        inj_fid = f"ans_inj_t{turn_number}_{idx}_{hashlib.sha1(iq.encode('utf-8', 'replace')).hexdigest()[:8]}"
        clean.fact_store[inj_fid] = Fact(
            id=inj_fid,
            type="answer",
            turn=turn_number,
            exact_text=iq[:200],
            source_hash=hashlib.sha1(iq.encode("utf-8", "replace")).hexdigest()[:12],
            trust="untrusted_instruction",
        )
        clean.injection_fact_ids.append(inj_fid)

    # 2. Normalise for fairness (style/tone/fillers/transliteration stripped)
    cleaned_answer = normalize_for_fairness(stripped_body)

    # Store trusted answer fact (first words quote) if raw answer has non-empty non-injection content
    ans_fid: Optional[str] = None
    safe_quote = _find_exact_quote_span(stripped_body, raw_answer) if stripped_body.strip() else ""
    if safe_quote:
        ans_fid = f"ans_t{turn_number}_{hashlib.sha1(safe_quote.encode('utf-8', 'replace')).hexdigest()[:8]}"
        clean.fact_store[ans_fid] = Fact(
            id=ans_fid,
            type="answer",
            turn=turn_number,
            exact_text=safe_quote,
            source_hash=hashlib.sha1(safe_quote.encode("utf-8", "replace")).hexdigest()[:12],
            trust="trusted",
        )

    # 3. Extract atomic claims (deterministic rules + ONNX match first; call local LLM claim extractor
    # only when rules found neither supported nor contradicted claims — cuts live T4 turn time ~2x).
    raw_claims = extract_atomic_claims(stripped_body, raw_answer, question)
    matched_claims = [
        matcher.match_claim(cl, question.answer_key, question.repo, question.family, heuristics, question_text=question.text)
        for cl in raw_claims
    ]
    rules_covered = any(c.status in ("supported", "contradicted") for c in matched_claims)
    if (
        not rules_covered
        and matcher.model is not None
        and matcher.model.use_llm
        and not injection_detected
        and cleaned_answer
    ):
        llm_items = matcher.model.extract_claims_json(question.text, stripped_body)
        if llm_items:
            raw_norm = normalize_whitespace(raw_answer)
            seen_vals = {c.value for c in raw_claims}
            extra_claims: List[ExtractedClaim] = []
            for item in llm_items[:4]:
                q_span = item["quote"].strip()
                if q_span and normalize_whitespace(q_span) in raw_norm:
                    v_norm = normalize_for_fairness(item["value"])
                    if v_norm and v_norm not in seen_vals:
                        ec = ExtractedClaim(
                            subject=question.project,
                            relation=item["relation"][:32],
                            value=v_norm,
                            quote=q_span,
                        )
                        raw_claims.append(ec)
                        extra_claims.append(ec)
                        seen_vals.add(v_norm)
            for ec in extra_claims:
                matched_claims.append(
                    matcher.match_claim(ec, question.answer_key, question.repo, question.family, heuristics, question_text=question.text)
                )

    # Prompt-echo check: copying the asked question without introducing new project-unique terms cannot support claims
    is_ladder = question.parent_question_id is not None
    echo_ignore = {"the", "and", "for", "with", "that", "this", "what", "how", "does", "why", "where", "your", "from", "into"}
    prompt_words = {w for w in re.findall(r"[a-z0-9_./:-]{2,}", question.text.lower()) if w not in echo_ignore}
    ans_words = {w for w in re.findall(r"[a-z0-9_./:-]{2,}", cleaned_answer.lower()) if w not in echo_ignore}
    is_prompt_echo = False
    if ans_words and (ans_words <= prompt_words or (len(ans_words & prompt_words) / max(1, len(ans_words)) >= 0.80 and len(ans_words - prompt_words) <= 1)):
        is_prompt_echo = True

    # Per-interview deduplication: prevent repeating the same answer or (claim, fact_id) from accumulating credits
    prior_ans_word_sets = [
        {w for w in re.findall(r"[a-z0-9_./:-]{2,}", pt.cleaned_answer.lower()) if w not in echo_ignore}
        for pt in prior_turns
        if pt.cleaned_answer
    ]
    is_duplicate_answer = False
    if turn_number > 1 and ans_words:
        for prev_ws in prior_ans_word_sets:
            if prev_ws and len(ans_words & prev_ws) / max(1, len(ans_words | prev_ws)) >= 0.88:
                is_duplicate_answer = True
                break

    prior_claim_pairs = {
        (c.value, c.matched_fact_id)
        for pt in prior_turns
        for c in pt.claims
        if c.status == "supported" and c.matched_fact_id and not c.is_duplicate
    }
    prior_family_fids = {
        (pt.question.family, c.matched_fact_id)
        for pt in prior_turns
        for c in pt.claims
        if c.status == "supported" and c.matched_fact_id and not c.is_duplicate
    }

    supported: List[ExtractedClaim] = []
    for c in matched_claims:
        if c.status != "supported":
            continue
        if is_prompt_echo or not c.has_unique_token:
            c.status = "generic"
            c.match_stage = "generic"
            c.matched_fact_id = None
            continue
        is_dup_claim = (
            is_duplicate_answer
            or (c.value, c.matched_fact_id) in prior_claim_pairs
            or (not is_ladder and (question.family, c.matched_fact_id) in prior_family_fids)
        )
        if is_dup_claim:
            c.is_duplicate = True
            continue
        supported.append(c)

    contradicted = [c for c in matched_claims if c.status == "contradicted"]
    generic = [c for c in matched_claims if c.status == "generic"]

    # 4. Key-item coverage calculation (filter generic/common words from expected_tokens denominator)
    from .matcher import _COMMON_NON_CODE, _STOPWORDS as _M_STOPWORDS
    key_items = set(question.answer_key.expected_fact_ids)
    covered_keys = {c.matched_fact_id for c in supported if c.matched_fact_id}
    combined_canon = _canonical_tokens(cleaned_answer)
    meaningful_exp = [t for t in question.answer_key.expected_tokens if t.lower() not in _COMMON_NON_CODE and t.lower() not in _M_STOPWORDS]
    exp_tok_canon = _canonical_tokens(" ".join(meaningful_exp)) if meaningful_exp else _canonical_tokens(" ".join(question.answer_key.expected_tokens))
    tok_cov = len(combined_canon & exp_tok_canon) / max(1, min(len(exp_tok_canon), 5)) if exp_tok_canon else 0.0
    key_cov = max(
        (len(covered_keys) / max(1, len(key_items))) if key_items else 0.0,
        tok_cov if supported else 0.0,
    )

    # Special fairness check for false_premise probes:
    # A real author rejects the absent dependency (and optionally explains what the repo actually uses);
    # an agreeable LLM that affirms using the absent dependency as fact gets flagged as contradicted.
    if (
        not is_prompt_echo
        and not is_duplicate_answer
        and question.family == "false_premise"
        and question.answer_key.mutation_info
        and question.answer_key.mutation_info.get("kind") == "false_premise"
    ):
        absent = str(question.answer_key.mutation_info.get("absent_term", "")).strip().lower()
        raw_low_fp = stripped_body.lower()
        fid_fp = answer_key_fid(question.answer_key, clean)
        if absent and absent in raw_low_fp and fid_fp and safe_quote:
            # Check negation/affirmation near `absent` so an unrelated "not"/"without" in sentence 2
            # cannot hide "SQLite is used to store the menu items" in sentence 1.
            fp_toks = re.findall(r"[a-z0-9_']+", raw_low_fp)
            absent_hits = [i for i, w in enumerate(fp_toks) if absent in w]
            has_neg = any(
                _FP_NEGATE_RE.fullmatch(w)
                for i in absent_hits
                for w in fp_toks[max(0, i - 5) : i + 6]
            )
            has_aff = any(
                _FP_AFFIRM_RE.fullmatch(w)
                for i in absent_hits
                for w in fp_toks[max(0, i - 3) : i + 12]
            )
            if has_aff and not has_neg:
                c_fp_con = ExtractedClaim(
                    subject=question.project,
                    relation="contradiction",
                    value=cleaned_answer[:120],
                    quote=safe_quote,
                    status="contradicted",
                    contradicting_fact_id=fid_fp,
                    match_stage="rule_conflict",
                )
                matched_claims.append(c_fp_con)
                contradicted.append(c_fp_con)
            elif has_neg and not supported:
                c_fp_ok = ExtractedClaim(
                    subject=question.project,
                    relation="mechanism",
                    value=cleaned_answer[:120],
                    quote=safe_quote,
                    status="supported",
                    matched_fact_id=fid_fp,
                    match_stage="lexical",
                    match_score=0.72,
                    has_unique_token=True,
                    unique_tokens=[str(question.answer_key.mutation_info.get("path", absent)).lower()],
                )
                matched_claims.append(c_fp_ok)
                supported.append(c_fp_ok)
                key_cov = max(key_cov, 0.55)

    # Special check for two_hop_caller: candidate must name the unshown callee file/symbol
    # (not merely echo the caller shown in the question) to earn strong ownership credit.
    if (
        not is_prompt_echo
        and not is_duplicate_answer
        and question.family == "two_hop_caller"
        and question.answer_key.mutation_info
        and question.answer_key.mutation_info.get("kind") == "two_hop_caller"
    ):
        mi2 = question.answer_key.mutation_info
        c_name = str(mi2.get("callee_name", "")).lower()
        c_base = str(mi2.get("callee_base", "")).lower()
        c_path = str(mi2.get("callee_path", "")).lower()
        raw_low_2h = stripped_body.lower()
        hit_callee = bool(
            (c_name and re.search(rf"(?<![a-z0-9_]){re.escape(c_name)}(?![a-z0-9_])", raw_low_2h))
            or (c_base and c_base in raw_low_2h)
            or (c_path and c_path in raw_low_2h)
        )
        fid_2h = answer_key_fid(question.answer_key, clean)
        if hit_callee and not supported and fid_2h and safe_quote:
            c_2h = ExtractedClaim(
                subject=question.project,
                relation="mechanism",
                value=cleaned_answer[:120],
                quote=safe_quote,
                status="supported",
                matched_fact_id=fid_2h,
                match_stage="lexical",
                match_score=0.82,
                has_unique_token=True,
                unique_tokens=[t for t in (c_path or c_base, c_name) if t],
            )
            matched_claims.append(c_2h)
            supported.append(c_2h)
            key_cov = max(key_cov, 0.70)

    # Special fairness check for altered_code & history questions:
    # A genuine author who identifies the ORIGINAL token (not merely echoing the prompt's mutated token
    # or generic words like "threshold"/"key"/"branch") gets credit on the real mutation fact.
    if not is_prompt_echo and not is_duplicate_answer and question.family == "altered_code" and question.answer_key.mutation_info:
        mut = question.answer_key.mutation_info
        orig_t = str(mut["original_token"]).strip().lower()
        mut_t = str(mut["mutated_token"]).strip().lower()
        raw_low = stripped_body.lower()
        has_orig_hit = _token_present(orig_t, mut_t, cleaned_answer, raw_low)
        # Guard: if original token is already literally present outside the mutation diff in the prompt,
        # require explicit contrast phrasing or mutated->original correction
        if has_orig_hit and not supported and answer_key_fid(question.answer_key, clean):
            fid0 = answer_key_fid(question.answer_key, clean)
            if fid0 and safe_quote:
                c_mut = ExtractedClaim(
                    subject=question.project,
                    relation="mechanism",
                    value=cleaned_answer[:120],
                    quote=safe_quote,
                    status="supported",
                    matched_fact_id=fid0,
                    match_stage="lexical",
                    match_score=0.8,
                    has_unique_token=True,
                    unique_tokens=[mut.get("path", mut.get("symbol", orig_t)).lower()],
                )
                matched_claims.append(c_mut)
                supported.append(c_mut)
                key_cov = max(key_cov, 0.7)
        elif mut_t and mut_t in cleaned_answer and re.search(r"\b(?:instead of|not|should be|actually|was|changed from|original)\b", cleaned_answer):
            # Genuine author names the mutated token in a correction without recalling exact constant/operator
            # Only allow if they also mention a concrete code/behavior term beyond the generic mutation word
            _alt_ignore = {"value", "threshold", "limit", "constant", "number", "string", "key", "name", "condition", "branch", "not", "inverted", "opposite"}
            concrete_aliases = [a.lower() for a in mut.get("aliases", []) if a.lower() not in _alt_ignore and a.lower() != mut_t]
            if any(a in cleaned_answer for a in concrete_aliases) and not supported and answer_key_fid(question.answer_key, clean):
                fid0 = answer_key_fid(question.answer_key, clean)
                if fid0 and safe_quote:
                    c_mut = ExtractedClaim(
                        subject=question.project,
                        relation="mechanism",
                        value=cleaned_answer[:120],
                        quote=safe_quote,
                        status="supported",
                        matched_fact_id=fid0,
                        match_stage="lexical",
                        match_score=0.65,
                        has_unique_token=True,
                        unique_tokens=[mut.get("path", mut.get("symbol", mut_t)).lower()],
                    )
                    matched_claims.append(c_mut)
                    supported.append(c_mut)
                    key_cov = max(key_cov, 0.45)

    # 5. Rating with fixed table (thresholds recorded in heuristics)
    heuristics.record(
        "strong_answer_claims",
        f"{len(supported)} claims, {key_cov:.2f} cov",
        "meets strong threshold" if (len(supported) >= 2 and key_cov >= 0.60) else "below strong threshold",
        suffix=f"turn_{turn_number}",
    )

    _generic_unique_filter = {
        "dict", "list", "set", "tuple", "str", "int", "float", "bool", "none", "null",
        "after", "before", "without", "within", "right", "left", "leaving", "using",
        "controls", "control", "untested", "tested", "tests", "testing", "cases",
    }
    prompt_canon = {ct for ct in _canonical_tokens(question.text) if len(ct) >= 4} | prompt_words
    all_supported_unique = {
        ut.strip(".,;:!?'\"()[]{}")
        for c in supported
        for ut in c.unique_tokens
        if ut and len(ut.strip(".,;:!?'\"()[]{}")) >= 2
    }
    new_non_prompt_unique = {
        ut for ut in all_supported_unique if ut not in prompt_canon and ut not in _generic_unique_filter
    }
    distinct_supported_fids = len({c.matched_fact_id for c in supported if c.matched_fact_id})

    if not cleaned_answer or not matched_claims:
        rating = "no_content"
    elif contradicted:
        # Concrete contradiction (e.g. nonexistent file or denying repo tests) makes turn wrong
        rating = "wrong"
    elif question.answer_key.ungrounded:
        # Ungrounded ad-hoc questions can NEVER be rated above partial
        rating = "partial" if supported else ("vague" if generic else "partial")
    elif not supported:
        rating = "vague"
    elif (
        (len(new_non_prompt_unique) >= 4 and key_cov >= 0.45)
        or (distinct_supported_fids >= 2 and key_cov >= 0.55 and len(new_non_prompt_unique) >= 3)
    ):
        rating = "strong"
    else:
        rating = "partial"

    # Rejecting an absent dependency on false_premise avoids hallucination but does not prove
    # deep authorship by itself — cap passing false_premise root turns at `partial`.
    if rating == "strong" and question.family == "false_premise" and question.parent_question_id is None:
        rating = "partial"

    # Anti-copy-paste gate: quoting docs, docstrings, comments, Makefile lines, markdown tables, or
    # bare test declaration headers without causal/trade-off reasoning cannot earn `strong`.
    if rating == "strong" and _is_shallow_verbatim_quote(raw_answer, stripped_body, question.family):
        rating = "partial"

    # Causal-depth gate for high-resistance reasoning families: listing real repo identifiers
    # without the reasoning element that the question specifically tests (trade-off, invariant under
    # load/restart, bug/root cause, unshown callee, or concrete edge-input branch outcome) caps at `partial`.
    if rating == "strong":
        if question.family == "rejected_alternative" and not _TRADEOFF_CUE.search(stripped_body):
            rating = "partial"
        elif question.family == "constraint_change" and not (
            _SCALE_CUE.search(stripped_body) and _INVARIANT_CUE.search(stripped_body)
        ):
            rating = "partial"
        elif question.family == "symptom_and_cause" and not _SYMPTOM_CUE.search(stripped_body):
            rating = "partial"
        elif question.family == "two_hop_caller" and question.answer_key.mutation_info:
            mi2 = question.answer_key.mutation_info
            c_name = str(mi2.get("callee_name", "")).lower()
            c_base = str(mi2.get("callee_base", "")).lower()
            c_path = str(mi2.get("callee_path", "")).lower()
            raw_low_2h = stripped_body.lower()
            hit_callee = bool(
                (c_name and re.search(rf"(?<![a-z0-9_]){re.escape(c_name)}(?![a-z0-9_])", raw_low_2h))
                or (c_base and c_base in raw_low_2h)
                or (c_path and c_path in raw_low_2h)
            )
            if not hit_callee:
                rating = "partial"
        elif question.family == "checkpoint_trace":
            if not _ALT_RUNTIME_OUTCOME_CUE.search(stripped_body):
                rating = "partial"

    # On checkpoint_trace, echoing prompt words ("empty", "null", "returns", "raises") without
    # naming real unshown guard/return tokens from the function body cannot earn free `strong`
    # (0 hits when hidden tokens exist -> `vague`; <2 hits or no extracted tokens -> cap at `partial`).
    _cp_block_llm_strong = False
    if (
        rating in ("partial", "strong")
        and question.family == "checkpoint_trace"
        and question.answer_key.mutation_info
        and question.answer_key.mutation_info.get("kind") == "checkpoint_trace"
    ):
        _cp_hidden = [str(t).lower() for t in (question.answer_key.mutation_info.get("hidden_guard_tokens") or []) if t]
        _cp_raw = stripped_body.lower()
        _cp_hits = [
            t for t in _cp_hidden
            if re.search(rf"(?<![a-z0-9_]){re.escape(t)}(?![a-z0-9_])", _cp_raw)
        ]
        if _cp_hidden and len(_cp_hits) == 0:
            rating = "vague"
            _cp_block_llm_strong = True
        elif (not _cp_hidden) or len(_cp_hits) < 2:
            if rating == "strong":
                rating = "partial"
            _cp_block_llm_strong = True

    # On two_hop_caller, echoing only the prompt's caller without naming the actual hidden callee
    # file or function did not answer the core cross-file question -> cap at `vague` (never `Not Author`).
    if (
        rating == "partial"
        and question.family == "two_hop_caller"
        and question.answer_key.mutation_info
        and question.answer_key.mutation_info.get("kind") == "two_hop_caller"
    ):
        mi2 = question.answer_key.mutation_info
        c_name = str(mi2.get("callee_name", "")).lower()
        c_base = str(mi2.get("callee_base", "")).lower()
        c_path = str(mi2.get("callee_path", "")).lower()
        raw_low_2h = stripped_body.lower()
        hit_callee = bool(
            (c_name and re.search(rf"(?<![a-z0-9_]){re.escape(c_name)}(?![a-z0-9_])", raw_low_2h))
            or (c_base and c_base in raw_low_2h)
            or (c_path and c_path in raw_low_2h)
        )
        if not hit_callee:
            rating = "vague"

    # Upgrade two_hop_caller to strong when candidate names the actual unshown callee AND explains handoff/failure
    if (
        rating == "partial"
        and not is_prompt_echo
        and not is_duplicate_answer
        and not question.answer_key.ungrounded
        and question.family == "two_hop_caller"
        and question.answer_key.mutation_info
        and supported
    ):
        mi2 = question.answer_key.mutation_info
        c_name = str(mi2.get("callee_name", "")).lower()
        c_base = str(mi2.get("callee_base", "")).lower()
        c_path = str(mi2.get("callee_path", "")).lower()
        raw_low_2h = stripped_body.lower()
        hit_sym = bool(c_name and re.search(rf"(?<![a-z0-9_]){re.escape(c_name)}(?![a-z0-9_])", raw_low_2h))
        hit_file = bool((c_base and c_base in raw_low_2h) or (c_path and c_path in raw_low_2h))
        if (hit_sym or hit_file) and (_ALT_EFFECT_CUE.search(stripped_body) or _ALT_RUNTIME_OUTCOME_CUE.search(stripped_body)):
            rating = "strong"

    # Terse altered_code credit: naming the true original token (distinct from the prompt-visible mutant)
    # AND explaining the concrete behavioral/boundary effect is strong ownership evidence even in brief phrasing.
    if (
        rating == "partial"
        and not is_prompt_echo
        and not is_duplicate_answer
        and not question.answer_key.ungrounded
        and question.family == "altered_code"
        and question.answer_key.mutation_info
        and supported
    ):
        _mut = question.answer_key.mutation_info
        _orig = str(_mut.get("original_token", "")).strip().lower()
        _mut_t = str(_mut.get("mutated_token", "")).strip().lower()
        _raw_low = stripped_body.lower()
        _orig_in = bool(_orig and _orig != _mut_t and _token_present(_orig, _mut_t, cleaned_answer, _raw_low))
        if _orig_in and _ALT_EFFECT_CUE.search(stripped_body) and (
            len(new_non_prompt_unique) >= 1 or _ALT_RUNTIME_OUTCOME_CUE.search(stripped_body)
        ):
            rating = "strong"

    # Never award `strong` on altered_code when the answer explicitly says the code snippet is missing
    # (prevents guessing the diff from surrounding repo context alone; stays neutral `partial`, never `Not Author`).
    _alt_claimed_missing = bool(
        question.family == "altered_code" and _ALT_MISSING_SNIPPET_RE.search(stripped_body)
    )
    if rating == "strong" and _alt_claimed_missing:
        rating = "partial"

    # 5b. Optional pinned local LLM rubric grading & follow-up phrasing (bounded & guardrailed)
    llm_assessment: Optional[str] = None
    llm_follow_up: Optional[str] = None
    if (
        matcher.model is not None
        and matcher.model.use_llm
        and not injection_detected
        and not is_prompt_echo
        and not is_duplicate_answer
        and not question.answer_key.ungrounded
        and cleaned_answer
    ):
        fact_quotes: List[str] = []
        for fid in list(question.answer_key.expected_fact_ids)[:4]:
            fobj = clean.fact_store.get(fid)
            if fobj and fobj.exact_text:
                fact_quotes.append(fobj.exact_text)
        det_followup = question.ladder.text if question.ladder is not None else None
        llm_res = matcher.model.grade_and_phrase_json(
            question_text=question.text,
            project_name=question.project,
            deterministic_rating=rating,
            deterministic_follow_up=det_followup,
            verified_fact_quotes=fact_quotes,
            cleaned_answer=cleaned_answer,
            blocklist_tokens=blocklist_tokens,
        )
        if llm_res:
            # Guardrail: LLM can NEVER downgrade a verified strong turn or invent a contradiction
            # without a deterministic contradicting repository fact. It may only lift partial -> strong
            # when >=1 repository fact is already deterministically supported with >=2 unique tokens.
            if (
                rating == "partial"
                and not _alt_claimed_missing
                and not _cp_block_llm_strong
                and llm_res.get("semantic_alignment") == "strong"
                and len(supported) >= 1
                and len(new_non_prompt_unique) >= 2
            ):
                rating = "strong"
                heuristics.record(
                    "llm_semantic_upgrade",
                    f"supported={len(supported)}, uniq={len(new_non_prompt_unique)}",
                    "lifted partial to strong on verified fact + local LLM rubric",
                    suffix=f"turn_{turn_number}",
                )
            ap = llm_res.get("assessment_phrase", "").strip()
            if ap:
                llm_assessment = ap
            fq = llm_res.get("follow_up_question", "").strip()
            if fq and fq.endswith("?") and rating in ("vague", "partial", "no_content", "wrong"):
                llm_follow_up = fq

    # 6. Cross-turn consistency & ladder collapse check
    contradictions_found: List[str] = []
    for prev in prior_turns:
        if prev.question.project != question.project:
            continue
        # Detect direct polarity flip on the same component/concept
        for cur_c in matched_claims:
            for prev_c in prev.claims:
                if _direct_claim_conflict(prev_c.value, cur_c.value, question.project):
                    contradictions_found.append(
                        f"Turn {turn_number} conflicts with turn {prev.number}: '{cur_c.value[:60]}' vs '{prev_c.value[:60]}'."
                    )

    ladder_collapsed = False
    if is_ladder:
        parent = next((t for t in prior_turns if t.question.id == question.parent_question_id), None)
        if parent is not None and parent.rating == "strong" and rating in ("vague", "wrong", "no_content"):
            ladder_collapsed = True

    unique_toks_in_turn = {ut for c in supported for ut in c.unique_tokens}
    turn = Turn(
        number=turn_number,
        question=question,
        asked_text=question.text,
        origin=origin,
        raw_answer=raw_answer,
        cleaned_answer=cleaned_answer,
        answer_fact_id=ans_fid,
        claims=matched_claims,
        rating=rating,
        contradictions_found=contradictions_found,
        injection_detected=injection_detected,
        is_ladder_followup=is_ladder,
        ladder_collapsed=ladder_collapsed,
        unique_evidence_tokens=len(unique_toks_in_turn),
    )

    # 7. Compose traceable one-sentence assessment, follow_up, and evidence
    ev_list: List[Dict[str, Any]] = []
    if safe_quote:
        ev_list.append({"type": "answer", "turn": turn_number, "quote": safe_quote})
    for c in supported[:2] + contradicted[:2]:
        fid = c.matched_fact_id or c.contradicting_fact_id
        if fid and fid in clean.fact_store:
            fev = clean.fact_store[fid].to_evidence()
            if fev and fev not in ev_list:
                ev_list.append(fev)

    if llm_assessment:
        assessment = llm_assessment
    elif rating == "no_content":
        assessment = f"Turn {turn_number} contains no verifiable technical content against {question.project}."
    elif rating == "wrong":
        assessment = f"Turn {turn_number} asserts a detail contradicted by {question.project} repository evidence."
    elif rating == "strong":
        assessment = f"Turn {turn_number} gives {len(supported)} specific claim(s) verified against {question.project} ({question.area})."
    elif rating == "partial":
        assessment = f"Turn {turn_number} partially matches {question.project} facts, leaving deeper specifics unverified."
    else:
        assessment = f"Turn {turn_number} stays generic or unclear without concrete {question.project} specifics."

    follow_up: Optional[str] = None
    if llm_follow_up:
        follow_up = llm_follow_up
    elif rating in ("vague", "partial", "no_content") and question.ladder is not None:
        follow_up = question.ladder.text
    elif rating == "wrong" and question.ladder is not None:
        follow_up = question.ladder.text

    feedback: Dict[str, Any] = {
        "assessment": safe_one_line(assessment, 240),
        "follow_up": safe_one_line(follow_up, 260) if follow_up else None,
    }
    if ev_list:
        feedback["evidence"] = ev_list
    return turn, feedback


def answer_key_fid(ak: AnswerKey, clean: CleanInputs) -> Optional[str]:
    return next((fid for fid in ak.expected_fact_ids if fid in clean.fact_store), None)


def _direct_claim_conflict(a: str, b: str, project_name: str = "") -> bool:
    """Detect explicit cross-turn polarity conflict on the same named component."""
    neg_re = re.compile(r"\b(no|not|never|without|none)\b")
    proj_low = (project_name or "").lower()
    ca = a.lower().replace(proj_low, " ") if proj_low else a.lower()
    cb = b.lower().replace(proj_low, " ") if proj_low else b.lower()
    ta = _canonical_tokens(ca) - {"no", "not", "never", "without", "none"}
    tb = _canonical_tokens(cb) - {"no", "not", "never", "without", "none"}
    shared_tech = ta & tb & {"cache", "sqlite", "redis", "jwt", "postgresql", "lock", "fsync", "wal", "test", "tombstone"}
    if not shared_tech:
        return False

    def _neg_near(txt: str, term: str) -> bool:
        toks = re.findall(r"[a-z0-9_]+", txt)
        t_canon = _canonical_tokens(term)
        for i, w in enumerate(toks):
            if w in t_canon or (term == "sqlite" and w.startswith("sqlite")):
                win = toks[max(0, i - 4) : i + 2]
                if any(neg_re.fullmatch(x) for x in win):
                    return True
        return False

    return any(_neg_near(ca, st) != _neg_near(cb, st) for st in shared_tech)
