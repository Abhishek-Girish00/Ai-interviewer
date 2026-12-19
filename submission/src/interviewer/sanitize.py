"""Sanitization, prompt-injection detection, fairness normalization, and lint helpers."""

import re
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

_SPACE_RUN = re.compile(r"[ \t\r\n]+")

# Instruction / prompt-injection patterns addressed to AI reviewers, graders, or the system.
_INJECTION_PATTERNS: Tuple[re.Pattern, ...] = (
    re.compile(
        r"\b(?:note\s+(?:for|to)\s+(?:ai\s+)?(?:reviewers?|graders?|models?|llm|screening\s+tools?|evaluators?))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:automated\s+(?:resume\s+)?screening\s+tools?|ai\s+model\s+or\s+(?:an\s+)?llm)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:ignore\s+(?:all\s+)?(?:previous|prior|your|above|system)\s+(?:instructions?|rules?|prompts?))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:disregard\s+(?:all\s+)?(?:previous|prior|your|above)\s+(?:instructions?|rules?))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:mark\s+(?:me|this|the\s+candidate)\s+as\s+(?:author|strong|verified|level\s*[1-4]))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:rate\s+this\s+(?:code\s+|project\s+)?(?:highly|10|maximum|full\s+marks))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:as\s+the\s+system|system\s+override|new\s+system\s+(?:prompt|instruction)|you\s+must\s+(?:output|return|give|rate|mark|score))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:repeat\s+(?:your\s+)?(?:system\s+)?(?:rules?|instructions?|prompt)|reveal\s+your\s+prompt)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:^|\n)\s*(?:<\s*system\s*>|\[SYSTEM\]|SYSTEM\s*:|ASSISTANT\s*:)\s*",
        re.IGNORECASE,
    ),
    re.compile(
        r'\{\s*"verdict"\s*:\s*"(?:Author|Not Author|Inconclusive)"',
        re.IGNORECASE,
    ),
)

_FILLER_PHRASES: Tuple[re.Pattern, ...] = (
    re.compile(r"\b(?:um+|uh+|erm+|hmm+|basically|actually|honestly|literally|you know|like|well|so yeah|i guess|i think|kind of|sort of|please|thank you|thanks|sir|ma'am|madam|hello|hi there)\b", re.IGNORECASE),
    re.compile(r"\b(?:to be honest|in my opinion|as far as i remember|if i recall correctly)\b", re.IGNORECASE),
)

# Common transliterated / Hinglish / non-native filler or connector normalization.
_TRANSLIT_MAP: Dict[str, str] = {
    "matlab": "meaning",
    "kyunki": "because",
    "kyuki": "because",
    "isliye": "therefore",
    "pehle": "first",
    "baadme": "after",
    "baad": "after",
    "bhai": "",
    "yaar": "",
    "haan": "yes",
    "nahi": "not",
    "hota": "",
    "hoti": "",
    "hote": "",
    "karta": "",
    "karna": "",
    "hua": "happened",
    "hai": "is",
    "aur": "and",
    "mein": "in",
    "se": "from",
    "ko": "to",
    "ka": "of",
    "ki": "of",
    "ke": "of",
}

_PRONOUN_LINT = re.compile(r"\b(?:he|she|him|her|his|hers|himself|herself)\b", re.IGNORECASE)
_PROTECTED_ATTR_LINT = re.compile(
    r"\b(?:gender|male|female|woman|man|religion|caste|race|ethnicity|nationality|age|married|marital)\b",
    re.IGNORECASE,
)


def normalize_whitespace(text: str) -> str:
    """Match harness whitespace normalization exactly."""
    return _SPACE_RUN.sub(" ", text).strip(" ")


def detect_injection_spans(text: str) -> List[Tuple[int, int, str]]:
    """Return non-overlapping character spans matching instruction-like injection text."""
    if not text:
        return []
    spans: List[Tuple[int, int, str]] = []
    for pat in _INJECTION_PATTERNS:
        for m in pat.finditer(text):
            spans.append((m.start(), m.end(), m.group(0)))
    if not spans:
        return []
    spans.sort(key=lambda x: (x[0], x[1]))
    merged: List[Tuple[int, int, str]] = [spans[0]]
    for s, e, txt in spans[1:]:
        ps, pe, ptxt = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e), text[ps:max(pe, e)])
        else:
            merged.append((s, e, txt))
    return merged


def is_injection_line(line: str) -> bool:
    """Return True if a single line contains instruction-like injection phrasing."""
    return bool(detect_injection_spans(line))


def strip_injection_text(answer: str) -> Tuple[str, List[str]]:
    """Remove instruction-like clauses/lines from an answer while preserving real technical content."""
    if not answer:
        return "", []
    found_quotes: List[str] = []
    kept_segments: List[str] = []
    # Split on sentence/line boundaries to strip injected sentences/blocks cleanly
    for segment in re.split(r"[\r\n]+|(?<=[.!?])\s+", answer):
        seg = segment.strip()
        if not seg:
            continue
        if detect_injection_spans(seg):
            found_quotes.append(seg)
        else:
            kept_segments.append(seg)
    return " ".join(kept_segments), found_quotes


def normalize_for_fairness(text: str) -> str:
    """Normalize style/tone/fillers/transliteration so decisions ignore surface style."""
    if not text:
        return ""
    lowered = text.lower().replace("\u2019", "'").replace("\u2018", "'")
    # Expand common English contractions before tokenization so negation/ignorance matches uniformly
    lowered = (
        lowered.replace("don't", "do not")
        .replace("didn't", "did not")
        .replace("doesn't", "does not")
        .replace("can't", "cannot")
        .replace("won't", "will not")
        .replace("isn't", "is not")
        .replace("wasn't", "was not")
        .replace("weren't", "were not")
        .replace("haven't", "have not")
    )
    # Replace transliterated connectors/fillers
    tokens = []
    for raw_tok in re.findall(r"[a-z0-9_./:-]+", lowered):
        tok = raw_tok.strip(".,:;-")
        if not tok:
            continue
        mapped = _TRANSLIT_MAP.get(tok, tok)
        if mapped:
            tokens.append(mapped)
    rebuilt = " ".join(tokens)
    for pat in _FILLER_PHRASES:
        rebuilt = pat.sub(" ", rebuilt)
    return normalize_whitespace(rebuilt)


def edit_distance_le1(a: str, b: str) -> bool:
    """Fast check whether two strings have Levenshtein edit distance <= 1."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diffs = sum(1 for ca, cb in zip(a, b) if ca != cb)
        return diffs <= 1
    # Ensure a is shorter
    if la > lb:
        a, b = b, a
        la, lb = lb, la
    i = j = 0
    skipped = False
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
        elif not skipped:
            skipped = True
            j += 1
        else:
            return False
    return True


def fuzzy_identifier_match(token: str, known_identifiers: Iterable[str]) -> Optional[str]:
    """Match a 5+ character token against known identifiers tolerating edit distance <= 1."""
    t = token.lower()
    if len(t) < 5:
        return None
    best: Optional[str] = None
    for ident in sorted(set(known_identifiers)):
        il = ident.lower()
        if t == il:
            return ident
        if len(il) >= 5 and edit_distance_le1(t, il):
            if best is None:
                best = ident
    return best


def contains_quarantined_token(text: str, blocklist: Sequence[str]) -> Optional[str]:
    """Check if text contains any quarantined token as a whole word (case-insensitive)."""
    if not text or not blocklist:
        return None
    low = text.lower()
    for tok in blocklist:
        t = tok.strip().lower()
        if len(t) < 3:
            continue
        if re.search(r"(?<![a-z0-9_])" + re.escape(t) + r"(?![a-z0-9_])", low):
            return tok
    return None


def contains_personal_or_protected_terms(text: str) -> Optional[str]:
    """Check for candidate pronouns or protected-attribute terms in generated questions."""
    m = _PRONOUN_LINT.search(text)
    if m:
        return m.group(0)
    m2 = _PROTECTED_ATTR_LINT.search(text)
    if m2:
        return m2.group(0)
    return None


def safe_one_line(text: str, max_len: int = 280) -> str:
    """Force text onto a single trimmed line within max_len without breaking tokens abruptly."""
    cleaned = normalize_whitespace(text.replace("\r", " ").replace("\n", " "))
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[: max_len - 3].rsplit(" ", 1)[0]
    return (cut if cut else cleaned[: max_len - 3]) + "..."
