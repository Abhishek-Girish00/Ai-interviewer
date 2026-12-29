"""Phase 6.2: Two-stage deterministic semantic matcher (lexical + plain-language gloss similarity)."""

import math
import re
from typing import Dict, List, Optional, Set

from .heuristics import HeuristicTracker
from .model import LocalModelWrapper
from .models import AnswerKey, CleanInputs, ExtractedClaim, ProjectProfile
from .sanitize import fuzzy_identifier_match

# Curated CS concept canonicalization table so terse/paraphrased answers match code glosses
_CONCEPT_SYNONYMS: Dict[str, str] = {
    "cache": "cache",
    "cached": "cache",
    "caching": "cache",
    "memoize": "cache",
    "recent": "cache",
    "skip": "cache",
    "lru": "cache",
    "evict": "cache",
    "stale": "cache",
    "retry": "retry",
    "retries": "retry",
    "retrying": "retry",
    "backoff": "retry",
    "attempt": "retry",
    "attempts": "retry",
    "append": "append",
    "append-only": "append",
    "jsonl": "append",
    "wal": "wal",
    "log": "wal",
    "replay": "replay",
    "recover": "recovery",
    "recovery": "recovery",
    "crash": "crash",
    "restart": "crash",
    "power": "crash",
    "fsync": "fsync",
    "flush": "fsync",
    "durability": "fsync",
    "durable": "fsync",
    "compact": "compaction",
    "compaction": "compaction",
    "tombstone": "tombstone",
    "tombstones": "tombstone",
    "deleted": "tombstone",
    "probe": "probing",
    "probing": "probing",
    "linear": "probing",
    "hash": "hash",
    "bucket": "hash",
    "collision": "hash",
    "crc": "crc32",
    "crc32": "crc32",
    "crc-32": "crc32",
    "checksum": "crc32",
    "corrupt": "crc32",
    "corrupted": "crc32",
    "truncate": "truncate",
    "cutoff": "truncate",
    "cut": "truncate",
    "lock": "lock",
    "locked": "lock",
    "mutex": "lock",
    "synchronized": "lock",
    "thread": "thread",
    "threads": "thread",
    "concurrent": "thread",
    "concurrency": "thread",
    "race": "thread",
    "index": "index",
    "indexed": "index",
    "subquery": "subquery",
    "query": "sql",
    "sqlite": "sqlite",
    "sqlite3": "sqlite",
    "foreign": "foreign_key",
    "paise": "integer_money",
    "integer": "integer_money",
    "rounding": "integer_money",
    "float": "integer_money",
    "greedy": "greedy",
    "timestep": "timestep",
    "fixed": "timestep",
    "seed": "seed",
    "seeded": "seed",
    "rng": "seed",
    "deterministic": "seed",
    "replayable": "seed",
    "400": "status_400",
    "404": "status_404",
    "405": "status_405",
    "409": "status_409",
    "500": "status_500",
    "conflict": "status_409",
    "transition": "state_machine",
    "status": "state_machine",
    "lifecycle": "state_machine",
    "boundary": "boundary",
    "off": "boundary",
    "strict": "boundary",
    "strictly": "boundary",
    "equal": "boundary",
    "less": "boundary",
    "greater": "boundary",
    "negate": "negate",
    "negated": "negate",
    "invert": "negate",
    "inverted": "negate",
    "opposite": "negate",
    "test": "test",
    "tests": "test",
    "unittest": "test",
    "coverage": "test",
    "untested": "test",
    "missing": "missing",
    "header": "header",
    "include": "header",
    "compile": "compile",
    "position": "ordering",
    "order": "ordering",
    "renumber": "ordering",
    "optimistic": "optimistic",
    "rollback": "rollback",
    "revert": "revert",
    "reverted": "revert",
    "planned": "planned",
    "roadmap": "planned",
    "unchecked": "planned",
    "todo": "planned",
}

_GENERIC_PHRASES = (
    "scalable",
    "clean code",
    "best practices",
    "uses a database",
    "modular design",
    "good performance",
    "handles errors",
    "well structured",
    "easy to maintain",
    "industry standard",
    "works efficiently",
    "follows solid",
    "proper architecture",
    "high quality",
    "very fast",
)

_COMMON_NON_CODE = {
    "replace", "placeholder", "answer", "question", "name", "value", "values", "item", "items",
    "list", "main", "test", "tests", "testing", "tested", "code", "data", "file", "files",
    "text", "line", "lines", "start", "end", "check", "checks", "checked", "checking",
    "update", "updates", "updated", "create", "creates", "created", "delete", "deletes",
    "deleted", "read", "reads", "reading", "write", "writes", "writing", "written",
    "error", "errors", "handle", "handles", "handled", "handling", "input", "inputs",
    "output", "outputs", "standard", "clean", "modular", "architecture", "scalable",
    "properly", "efficiently", "practices", "practice", "works", "work", "working", "worked",
    "logic", "issues", "issue", "correctly", "design", "designed", "system", "systems",
    "module", "modules", "function", "functions", "method", "methods", "approach", "using",
    "used", "use", "uses", "all", "any", "every", "very", "well", "good", "better", "best",
    "proper", "easy", "easily", "fast", "faster", "simple", "simpler", "maintain",
    "maintainable", "follows", "follow", "industry", "make", "makes", "made", "hand",
    "memory", "performance", "consistency", "simplicity", "alternative", "tradeoff", "instead",
    "save", "saves", "saved", "saving", "store", "stores", "stored", "storing", "storage",
    "validate", "validates", "validated", "validating", "validation", "valid", "invalid",
    "note", "notes", "request", "requests", "response", "responses", "server", "client",
    "record", "records", "entry", "entries", "run", "runs", "running", "return", "returns",
    "returning", "add", "adds", "added", "get", "gets", "set", "sets", "load", "loads",
    "dump", "dumps", "parse", "parses", "parsed", "print", "prints", "send", "sends", "sent",
    "config", "state", "status", "index", "field", "fields", "table", "tables", "query",
    "queries", "database", "db", "api", "app", "cli", "tool", "script", "think", "something",
    "some", "kind", "sort", "maybe", "probably", "basically", "usually", "bug", "bugs",
    "fix", "fixed", "feature", "features", "step", "steps", "part", "parts", "thing",
    "things", "way", "process", "processing", "helper", "helpers", "utils", "util",
    "common", "base", "core", "wrapper", "build", "builds", "built", "path", "paths",
    "user", "users", "type", "types", "format", "formats", "count", "counts", "number",
    "numbers", "object", "objects", "keep", "keeps", "kept", "skip", "skips", "skipped",
    "move", "moves", "moving", "call", "calls", "called", "pass", "passes", "passed",
    "fail", "fails", "failed", "failure", "throw", "throws", "catch", "catches", "try",
    "tries", "loop", "loops", "case", "cases", "edge", "next", "prev", "last", "first",
    "old", "new", "same", "different", "change", "changes", "changed", "compare", "compares",
    "result", "results", "empty", "null", "none", "true", "false", "flag", "flags", "mode",
    "option", "options", "arg", "args", "param", "params", "key", "keys", "pair", "pairs",
    "map", "dict", "array", "string", "str", "int", "bool", "size", "length", "len",
    "max", "min", "sum", "total", "done", "ready", "init", "setup", "cleanup", "split",
    "splits", "join", "joins", "merge", "merges", "filter", "filters", "match", "search",
    "searches", "find", "finds", "show", "display", "render", "view", "page", "route",
    "handler", "endpoint", "service", "unit", "unittest", "python", "javascript", "java",
    "command", "application", "rest", "route", "routes", "interface", "interfaces",
    "missing", "miss", "suite", "automated", "behavior", "behaviour", "modularity",
    "concerns", "concern", "separation", "downstream", "exposes", "expose", "reliable",
    "remove", "removes", "removed", "removing",
    "wrote", "myself", "yourself", "ourselves", "authored", "coded", "developed",
    "reliably", "typical", "workload", "workloads", "readable", "unnecessary", "complexity",
    "integration", "expected", "cover", "covers", "covering", "otherwise",
    "backend", "frontend", "fullstack", "simulator", "scale", "scales", "scaling", "smoothly",
    "connect", "connects", "connected", "connecting", "connection",
    "comparison", "operator", "constant", "constants", "slightly", "looks", "look", "nicely",
    "cleanly", "everything", "anything", "something", "adjusted", "adjust",
}

_KNOWN_RUNTIME_DOT_NAMES = {
    "node.js", "express.js", "react.js", "next.js", "vue.js", "nuxt.js",
    "nest.js", "three.js", "d3.js", "chart.js", "p5.js", "backbone.js",
    "ember.js", "angular.js", "alpine.js", "solid.js", "svelte.js",
}

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "when", "where",
    "which", "what", "there", "their", "they", "them", "then", "than", "only",
    "also", "have", "has", "had", "was", "were", "are", "been", "being", "will",
    "would", "could", "should", "can", "not", "yes", "but", "about", "because",
    "code", "file", "project", "function", "method", "module", "system", "data",
}


def _canonical_tokens(text: str) -> Set[str]:
    raw = [t.strip(".:,-") for t in re.findall(r"[a-z0-9_./:-]{2,}", text.lower())]
    out: Set[str] = set()
    for tok in raw:
        if len(tok) < 2 or tok in _STOPWORDS:
            continue
        # Split snake/dot/camel parts too
        subparts = [p for p in re.split(r"[._/:-]+", tok) if p and p not in _STOPWORDS]
        for sp in [tok] + subparts:
            if len(sp) < 2 or sp in _STOPWORDS:
                continue
            out.add(sp)
            if sp in _CONCEPT_SYNONYMS:
                out.add(_CONCEPT_SYNONYMS[sp])
            # Simple stem
            if len(sp) >= 5 and sp.endswith(("ing", "ies")):
                out.add(sp[:-3])
            elif len(sp) >= 4 and sp.endswith(("ed", "es")):
                out.add(sp[:-2])
            elif len(sp) >= 4 and sp.endswith("s") and not sp.endswith("ss"):
                out.add(sp[:-1])
    return out


def _char_ngrams(text: str, n: int = 3) -> Dict[str, float]:
    clean = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    clean = re.sub(r"\s+", " ", clean).strip()
    if len(clean) < n:
        return {clean: 1.0} if clean else {}
    counts: Dict[str, float] = {}
    for i in range(len(clean) - n + 1):
        g = clean[i : i + n]
        counts[g] = counts.get(g, 0.0) + 1.0
    norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0
    return {k: v / norm for k, v in counts.items()}


def _cosine(a: Dict[str, float], b: Dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b[k] for k, v in a.items() if k in b)


class SemanticMatcher:
    """Two-stage matcher: lexical identifier/alias/number match + Stage B gloss similarity."""

    def __init__(
        self,
        clean: CleanInputs,
        profiles: Dict[str, ProjectProfile],
        model_wrapper: Optional[LocalModelWrapper] = None,
    ) -> None:
        self.clean = clean
        self.profiles = profiles
        self.model = model_wrapper
        self.repo_identifiers: Dict[str, Set[str]] = {}
        self.repo_unique_tokens: Dict[str, Set[str]] = {}
        self.repo_unique_phrases: Dict[str, Set[str]] = {}
        self.all_identifiers: Set[str] = set()
        self.all_unique_tokens: Set[str] = set()
        self.repo_numbers: Dict[str, Set[str]] = {}
        self._build_indices()

    def _build_indices(self) -> None:
        # Cross-repo document frequency of bare tokens in code/commit facts for IDF filtering
        repo_word_df: Dict[str, Dict[str, int]] = {}
        repo_fact_counts: Dict[str, int] = {}
        repo_phrase_df: Dict[str, Dict[str, int]] = {}
        word_repo_sets: Dict[str, Set[str]] = {}

        for f in self.clean.fact_store.values():
            if f.trust != "trusted" or not f.repo or f.type not in ("code", "commit", "build"):
                continue
            r = f.repo
            repo_fact_counts[r] = repo_fact_counts.get(r, 0) + 1
            wdf = repo_word_df.setdefault(r, {})
            pdf = repo_phrase_df.setdefault(r, {})
            words_seq = [w for w in re.findall(r"[a-z0-9_./:-]{3,}", f.exact_text.lower())]
            for w in set(words_seq):
                if w not in _STOPWORDS and w not in _COMMON_NON_CODE:
                    wdf[w] = wdf.get(w, 0) + 1
                    word_repo_sets.setdefault(w, set()).add(r)
            clean_seq = [w for w in re.findall(r"[a-z0-9_-]{3,}", f.exact_text.lower()) if w not in _STOPWORDS]
            seen_bigrams: Set[str] = set()
            for a, b in zip(clean_seq, clean_seq[1:]):
                if a not in _COMMON_NON_CODE or b not in _COMMON_NON_CODE:
                    bg = f"{a} {b}"
                    if bg not in seen_bigrams:
                        seen_bigrams.add(bg)
                        pdf[bg] = pdf.get(bg, 0) + 1

        multi_repo = len(self.profiles) >= 2
        for repo, prof in self.profiles.items():
            idents: Set[str] = {repo.lower()}
            unique: Set[str] = set()
            for fp in prof.non_boilerplate_files:
                fl = fp.lower()
                base = fl.rsplit("/", 1)[-1]
                idents.add(fl)
                idents.add(base)
                unique.add(fl)
                unique.add(base)
                stem = base.rsplit(".", 1)[0]
                if len(stem) >= 4 and stem not in _COMMON_NON_CODE and stem not in _STOPWORDS:
                    unique.add(stem)
                for part in re.split(r"[._/-]+", fl):
                    if len(part) >= 3:
                        idents.add(part)
                        if len(part) >= 4 and part not in _COMMON_NON_CODE and part not in _STOPWORDS:
                            unique.add(part)
            for s in prof.symbols:
                sn = s.name.lower()
                sq = s.qualname.lower()
                idents.add(sn)
                idents.add(sq)
                if "." in sq or "_" in sq or len(sn) >= 4 and sn not in _COMMON_NON_CODE and sn not in _STOPWORDS:
                    if "." in sq or "_" in sq:
                        unique.add(sq)
                    if len(sn) >= 4 and sn not in _COMMON_NON_CODE and sn not in _STOPWORDS:
                        unique.add(sn)
                s_split = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s.name).lower()
                for part in re.split(r"[._\s]+", s_split):
                    if len(part) >= 3:
                        idents.add(part)
                        if len(part) >= 4 and part not in _COMMON_NON_CODE and part not in _STOPWORDS:
                            unique.add(part)
            for dep in prof.dependencies:
                dl = dep.lower()
                idents.add(dl)
                if dl not in _COMMON_NON_CODE and dl not in _STOPWORDS:
                    unique.add(dl)
            for c in prof.commits:
                sha = getattr(c, "sha", "")
                if sha and len(sha) >= 7:
                    unique.add(sha[:7].lower())
                    unique.add(sha[:8].lower())
                    idents.add(sha[:8].lower())
            # Add repo-level rare/IDF tokens (low within-repo df, single-repo if multiple repos)
            total_rf = max(1, repo_fact_counts.get(repo, 1))
            max_df = max(2, int(0.45 * total_rf))
            for w, df in repo_word_df.get(repo, {}).items():
                if len(w) >= 4 and df <= max_df and (not multi_repo or len(word_repo_sets.get(w, set())) == 1 or w in _CONCEPT_SYNONYMS):
                    unique.add(w)
            # Rare multi-word phrases
            unique_phrases: Set[str] = {
                bg for bg, pdf in repo_phrase_df.get(repo, {}).items() if pdf <= 2
            }

            nums: Set[str] = set()
            if prof.build_state:
                nums.update(prof.build_state.run_numbers)
                if prof.build_state.run_tests_total is not None:
                    nums.add(str(prof.build_state.run_tests_total))
            for n in nums:
                if len(n) >= 2 or "/" in n or "%" in n:
                    unique.add(n.lower())

            self.repo_identifiers[repo] = idents
            self.repo_unique_tokens[repo] = unique - _COMMON_NON_CODE - _STOPWORDS
            self.repo_unique_phrases[repo] = unique_phrases
            self.all_identifiers.update(idents)
            self.all_unique_tokens.update(self.repo_unique_tokens[repo])
            self.repo_numbers[repo] = nums

    def collect_unique_hits(
        self,
        text: str,
        answer_key: Optional[AnswerKey],
        repo: Optional[str],
        question_text: str = "",
    ) -> List[str]:
        """Return project-unique identifiers, file paths, SHAs, real numbers, or rare phrases hit in text."""
        low = text.lower()
        toks = {t.strip(".:,-") for t in re.findall(r"[a-z0-9_./:-]{2,}", low)}
        toks = {t for t in toks if len(t) >= 2}
        repo_parts = set(re.split(r"[-_]", repo.lower())) | {repo.lower()} if repo else set()
        prompt_words = {
            t.strip(".:,-") for t in re.findall(r"[a-z0-9_./:-]{2,}", question_text.lower())
        } if question_text else set()
        base_unique = set(self.repo_unique_tokens.get(repo, self.all_unique_tokens) if repo else self.all_unique_tokens)

        # Include non-common unique expected tokens / numbers from this question's answer key
        exp_nums: Set[str] = set()
        gloss_unique_canon: Set[str] = set()
        mut_tok_excluded: Set[str] = set()
        common_canon = _canonical_tokens(" ".join(_COMMON_NON_CODE))
        if answer_key is not None:
            if answer_key.mutation_info:
                mt = str(answer_key.mutation_info.get("mutated_token", "")).strip().lower()
                if mt:
                    mut_tok_excluded.add(mt)
            for t in answer_key.expected_tokens:
                tl = t.lower()
                if tl in _STOPWORDS or tl in repo_parts or tl in mut_tok_excluded:
                    continue
                if "." in tl or "/" in tl or "_" in tl or (len(tl) >= 4 and tl not in _COMMON_NON_CODE):
                    base_unique.add(tl)
            exp_nums = {
                n.lower()
                for n in answer_key.expected_numbers
                if len(n) >= 2 or "/" in n or "%" in n
            }
            for _, g in answer_key.key_glosses:
                for ct in _canonical_tokens(g):
                    if (
                        len(ct) >= 4
                        and ct not in _COMMON_NON_CODE
                        and ct not in common_canon
                        and ct not in _STOPWORDS
                        and ct not in repo_parts
                        and ct not in mut_tok_excluded
                    ):
                        gloss_unique_canon.add(ct)

        target_unique = {
            t for t in base_unique
            if t not in _COMMON_NON_CODE and t not in _STOPWORDS and t not in repo_parts and t not in mut_tok_excluded
        }
        hits: Set[str] = set()

        for t in toks:
            if t in _STOPWORDS or t in _COMMON_NON_CODE or t in repo_parts:
                continue
            if t in target_unique:
                hits.add(t)
            elif len(t) >= 5:
                fm = fuzzy_identifier_match(t, target_unique)
                if fm is not None:
                    hits.add(fm.lower())

        # Numbers & compound paths / percentages
        all_nums = exp_nums | {n.lower() for n in self.repo_numbers.get(repo or "", set())}
        for n in all_nums:
            if (len(n) >= 2 or "/" in n or "%" in n) and re.search(r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])", low):
                hits.add(n)

        # Rare multi-word phrases (exclude phrases made solely of repo name parts or common words)
        for bg in self.repo_unique_phrases.get(repo or "", set()):
            bg_parts = bg.split()
            if bg_parts and all(bp in repo_parts or bp in _COMMON_NON_CODE or bp in _STOPWORDS for bp in bg_parts):
                continue
            if bg in low:
                hits.add(bg)

        # Canonical CS concepts shared with answer-key gloss (only specific concepts, not _COMMON_NON_CODE)
        if gloss_unique_canon:
            claim_canon = {
                ct for ct in _canonical_tokens(text)
                if len(ct) >= 4 and ct not in _COMMON_NON_CODE and ct not in common_canon and ct not in _STOPWORDS and ct not in repo_parts and ct not in mut_tok_excluded
            }
            for ct in claim_canon & gloss_unique_canon:
                hits.add(ct)

        # Prevent purely echoing a word/concept quoted inside the question text from counting as sole unique proof
        if question_text and hits:
            prompt_canon = {
                ct for ct in _canonical_tokens(question_text)
                if len(ct) >= 4
            } | prompt_words
            if all((h in prompt_canon and "." not in h and "/" not in h and "_" not in h and not any(ch.isdigit() for ch in h)) for h in hits):
                return []
        return sorted(hits)

    def is_generic_claim(
        self,
        claim_text: str,
        repo: Optional[str],
        heuristics: HeuristicTracker,
        answer_key: Optional[AnswerKey] = None,
        question_text: str = "",
    ) -> bool:
        """Flag generic boilerplate claims based on absence of project-unique tokens and generic phrases."""
        toks = {t.strip(".:,-") for t in re.findall(r"[a-z0-9_./-]{2,}", claim_text.lower())}
        toks = {t for t in toks if len(t) >= 2}
        if not toks:
            return True
        repo_parts = set(re.split(r"[-_]", repo.lower())) | {repo.lower()} if repo else set()
        raw_idents = self.repo_identifiers.get(repo, self.all_identifiers) if repo else self.all_identifiers
        target_idents = {t for t in raw_idents if t not in _COMMON_NON_CODE and t not in repo_parts}
        overlap_count = sum(1 for t in toks if t in target_idents or (len(t) >= 5 and fuzzy_identifier_match(t, target_idents) is not None))
        overlap_ratio = overlap_count / max(1, len(toks))
        low = claim_text.lower()
        generic_hits = sum(1 for gp in _GENERIC_PHRASES if gp in low)

        unique_hits = self.collect_unique_hits(claim_text, answer_key, repo, question_text=question_text)
        heuristics.record(
            "project_unique_specificity",
            len(unique_hits),
            "has project-unique evidence" if unique_hits else "no project-unique token",
        )
        heuristics.record(
            "generic_overlap",
            overlap_ratio,
            "generic phrase" if (len(unique_hits) == 0 or (overlap_ratio < 0.15 and generic_hits > 0)) else "specific enough",
        )
        if not unique_hits:
            return True
        return overlap_ratio < 0.15 and (generic_hits > 0 or len(toks) <= 4)

    def match_claim(
        self,
        claim: ExtractedClaim,
        answer_key: AnswerKey,
        repo: Optional[str],
        family: str,
        heuristics: HeuristicTracker,
        question_text: str = "",
    ) -> ExtractedClaim:
        """Classify claim as supported, contradicted, generic, or unverifiable."""
        text = claim.value
        low = text.lower()
        toks = {t.strip(".:,-") for t in re.findall(r"[a-z0-9_./:-]{2,}", low)}
        toks = {t for t in toks if len(t) >= 2}
        canon_claim = _canonical_tokens(text)

        # --- Check rule-checkable contradictions first (never via Stage B!) ---
        # 1. Explicit negation of something proven present in repo facts
        if repo and repo in self.profiles:
            prof = self.profiles[repo]
            if re.search(r"\b(?:no|zero|without|never\s+(?:wrote|added|had))\s+(?:any\s+|unit\s+|automated\s+)*tests?\b", low) and len(prof.test_names) >= 3:
                tfid = next((s.fact_id for s in prof.symbols if s.is_test and s.fact_id), None)
                if tfid and tfid in self.clean.fact_store:
                    claim.status = "contradicted"
                    claim.contradicting_fact_id = tfid
                    claim.match_stage = "rule_conflict"
                    return claim

            # 2. Explicitly named non-existent file path (e.g. "in foo/bar.py" or "xyz_missing.cpp")
            # Never flag a file explicitly cited in the repo's own build error / build log (e.g. missing header core.hpp).
            build_mentioned_files: Set[str] = set()
            if prof.build_state is not None:
                btexts = [prof.build_state.error_quote or ""]
                bf = self.clean.fact_store.get(prof.build_state.build_fact_id)
                if bf and isinstance(bf.meta, dict):
                    btexts.append(str(bf.meta.get("build_log", "")))
                for bt in btexts:
                    for bmf in re.findall(r"([a-zA-Z0-9][a-zA-Z0-9_-]*(?:/[a-zA-Z0-9][a-zA-Z0-9_-]*)*\.(?:py|js|java|cpp|hpp|h|c|sql))", bt):
                        build_mentioned_files.add(bmf.lower())
                        build_mentioned_files.add(bmf.rsplit("/", 1)[-1].lower())
            all_known_files = (
                {f.lower() for p2 in self.profiles.values() for f in p2.non_boilerplate_files}
                | {f.rsplit("/", 1)[-1].lower() for p2 in self.profiles.values() for f in p2.non_boilerplate_files}
                | {f"{p2.repo.lower()}/{f.lower()}" for p2 in self.profiles.values() for f in p2.non_boilerplate_files}
            )
            for m_file in re.findall(r"(?<![a-zA-Z0-9_.-])([a-zA-Z0-9][a-zA-Z0-9_-]*(?:/[a-zA-Z0-9][a-zA-Z0-9_-]*)*\.(?:py|js|jsx|ts|tsx|java|go|rs|cpp|hpp|c|h|sql))(?![a-zA-Z0-9_])", text):
                stem = m_file.rsplit(".", 1)[0]
                if stem.endswith(("-", "_")):
                    continue
                ml = m_file.lower()
                if ml in _KNOWN_RUNTIME_DOT_NAMES:
                    continue
                known_files = (
                    {f.lower() for f in prof.non_boilerplate_files}
                    | {f.rsplit("/", 1)[-1].lower() for f in prof.non_boilerplate_files}
                    | {f"{prof.repo.lower()}/{f.lower()}" for f in prof.non_boilerplate_files}
                    | build_mentioned_files
                )
                is_known_suffix = "/" in ml and any(kf.endswith("/" + ml) for kf in known_files)
                if not is_known_suffix and ml not in known_files and fuzzy_identifier_match(ml, known_files) is None:
                    is_other_suffix = "/" in ml and any(kf.endswith("/" + ml) for kf in all_known_files)
                    if is_other_suffix or ml in all_known_files or fuzzy_identifier_match(ml, all_known_files) is not None:
                        # Valid file from another project of the candidate -> off-project, not fabrication
                        claim.status = "unverifiable"
                        claim.match_stage = "none"
                        return claim
                    # Ensure we have a repo fact to anchor the contradiction
                    anchor = prof.key_evidence_fact_ids[0] if prof.key_evidence_fact_ids else None
                    if anchor and anchor in self.clean.fact_store:
                        claim.status = "contradicted"
                        claim.contradicting_fact_id = anchor
                        claim.match_stage = "rule_conflict"
                        return claim

            # 3. Altered-code explicit false claim: asserts original token IS the mutated token or names a completely wrong operator
            if family == "altered_code" and answer_key.mutation_info:
                mut = answer_key.mutation_info
                orig_t = str(mut["original_token"]).lower()
                mut_t = str(mut["mutated_token"]).lower()
                if re.search(r"\b(?:unchanged|identical|exact\s+same|nothing\s+differs|no\s+difference)\b", low):
                    fid = answer_key.expected_fact_ids[0] if answer_key.expected_fact_ids else None
                    if fid and fid in self.clean.fact_store:
                        claim.status = "contradicted"
                        claim.contradicting_fact_id = fid
                        claim.match_stage = "rule_conflict"
                        return claim
                # Wrong numeric claim when asserting exact constant ("it should be 999")
                if orig_t.isdigit() and mut_t.isdigit():
                    nums_here = re.findall(r"\b\d+\b", low)
                    if nums_here and orig_t not in nums_here and mut_t not in nums_here and re.search(r"\b(?:should be|actually|original is|changed from)\b", low):
                        fid = answer_key.expected_fact_ids[0] if answer_key.expected_fact_ids else None
                        if fid and fid in self.clean.fact_store:
                            claim.status = "contradicted"
                            claim.contradicting_fact_id = fid
                            claim.match_stage = "rule_conflict"
                            return claim

        # --- Generic detection gate BEFORE Stage A & B ---
        unique_hits = self.collect_unique_hits(text, answer_key, repo, question_text=question_text)
        claim.unique_tokens = unique_hits[:8]
        claim.has_unique_token = len(unique_hits) > 0
        if self.is_generic_claim(text, repo, heuristics, answer_key=answer_key, question_text=question_text):
            claim.status = "generic"
            claim.match_stage = "generic"
            return claim

        # --- Stage A: Lexical identifier, number, fuzzy edit-distance-1, and alias match ---
        repo_parts = set(re.split(r"[-_]", repo.lower())) | {repo.lower()} if repo else set()
        exp_tokens = {t for t in answer_key.expected_tokens if len(t) >= 3 and t not in _STOPWORDS and t not in repo_parts and t not in _COMMON_NON_CODE}
        target_unique = {
            t for t in (self.repo_unique_tokens.get(repo, self.all_unique_tokens) if repo else self.all_unique_tokens)
            if t not in _STOPWORDS and t not in repo_parts and t not in _COMMON_NON_CODE
        }
        specific_exp = {t for t in exp_tokens if "." in t or "/" in t or "_" in t or len(t) >= 4}
        specific_idents = target_unique

        specific_hits = 0
        general_hits = 0
        for t in toks:
            if t in _STOPWORDS or t in repo_parts or t in _COMMON_NON_CODE:
                continue
            if t in specific_exp or t in specific_idents:
                specific_hits += 1
            elif len(t) >= 5 and fuzzy_identifier_match(t, specific_exp | specific_idents) is not None:
                specific_hits += 1
            elif t in exp_tokens:
                general_hits += 1

        exp_nums = {n for n in answer_key.expected_numbers if len(n) >= 2 or "/" in n or "%" in n}
        num_hits = sum(1 for n in exp_nums if re.search(r"(?<![a-z0-9])" + re.escape(n.lower()) + r"(?![a-z0-9])", low))

        if claim.has_unique_token and (specific_hits >= 1 or general_hits >= 2 or (num_hits >= 1 and (specific_hits + general_hits) >= 1)) and answer_key.expected_fact_ids:
            # Verify the matched fact exists in fact_store
            best_fid = next((fid for fid in answer_key.expected_fact_ids if fid in self.clean.fact_store), None)
            if best_fid:
                claim.status = "supported"
                claim.matched_fact_id = best_fid
                claim.match_stage = "lexical"
                claim.match_score = round(min(1.0, 0.5 + 0.15 * (specific_hits + general_hits) + 0.25 * num_hits), 4)
                return claim

        # --- Stage B: Semantic plain-language gloss matching (never creates contradictions) ---
        best_sem_score = 0.0
        best_sem_fid: Optional[str] = None
        claim_ngrams = _char_ngrams(text)

        # Calibrated neural embedding similarity from hash-pinned offline ONNX bge-small-en-v1.5
        # Raw cosine >= 0.72 maps above the 0.38 Stage B threshold (blocking <0.70 baseline noise)
        neural_sims: Dict[str, float] = {}
        if self.model is not None and answer_key.key_glosses:
            texts_to_encode = [text] + [g for _, g in answer_key.key_glosses]
            vecs = self.model.encode(texts_to_encode)
            if vecs and len(vecs) == len(texts_to_encode):
                qv = vecs[0]
                for (fid, _), gv in zip(answer_key.key_glosses, vecs[1:]):
                    raw_cos = round(sum(a * b for a, b in zip(qv, gv)), 4)
                    # Calibrate raw BGE cosine [0.64..0.82] -> [0.0..0.85] so >=0.72 clears 0.38
                    calibrated = round(max(0.0, (raw_cos - 0.64) / (0.82 - 0.64) * 0.85), 4)
                    neural_sims[fid] = calibrated

        for fid, gloss in answer_key.key_glosses:
            if fid not in self.clean.fact_store:
                continue
            gloss_canon = _canonical_tokens(gloss)
            if not gloss_canon:
                continue
            concept_sim = round(len(canon_claim & gloss_canon) / max(1.0, math.sqrt(len(canon_claim) * len(gloss_canon))), 4)
            ngram_sim = round(_cosine(claim_ngrams, _char_ngrams(gloss)), 4)
            rule_sem = round(0.72 * concept_sim + 0.28 * ngram_sim, 4)
            combined = round(max(neural_sims.get(fid, 0.0), rule_sem), 4)
            if combined > best_sem_score:
                best_sem_score = combined
                best_sem_fid = fid

        # Also check canonical overlap with repo-wide concept glosses (requires >=1 unique token/alias)
        if best_sem_fid is not None:
            best_sem_score = round(best_sem_score, 4)
            heuristics.record(
                "semantic_match",
                best_sem_score,
                "promoted to supported" if (best_sem_score >= 0.38 and claim.has_unique_token) else "below promotion threshold",
            )
        if best_sem_fid is not None and best_sem_score >= 0.38 and claim.has_unique_token:
            claim.status = "supported"
            claim.matched_fact_id = best_sem_fid
            claim.match_stage = "semantic"
            claim.match_score = round(best_sem_score, 4)
            return claim

        claim.status = "unverifiable"
        claim.match_stage = "none"
        return claim
