"""Phase 4: Claim verification, scope/overclaim analysis, JD coverage, and project ranking."""

import re
from typing import Dict, List, Optional, Set, Tuple

from .heuristics import HeuristicTracker
from .models import BuildFactInfo, Claim, CleanInputs, Fact, ProjectProfile, ResumeProject

_NUMBER_TESTS_RE = re.compile(r"\b(\d+)\s+(?:unit\s+|api\s+)?tests?\b", re.IGNORECASE)
_BENCHMARK_RE = re.compile(
    r"\b(?:\d+(?:\.\d+)?\s*%|\d+(?:,\d+)*(?:\.\d+)?\s*(?:million|reads/sec|writes/sec|ops/sec|ms)\b|\bcoverage\b)",
    re.IGNORECASE,
)

# Domain concept synonyms for matching JD requirements against project code/facts
_REQ_CONCEPT_EXPAND: Dict[str, Set[str]] = {
    "python": {"python", ".py", "unittest", "argparse", "sqlite3", "http.server"},
    "java": {"java", ".java", "javac", "jdk"},
    "c++": {"c++", "cpp", "c++17", ".cpp", ".hpp", "g++", "make"},
    "c++17": {"c++", "cpp", "c++17", ".cpp", ".hpp", "g++", "make"},
    "javascript": {"javascript", "js", ".js", "node", "node.js", "npm"},
    "sql": {"sql", "sqlite", "sqlite3", "postgresql", "postgres", "subquery", "select", "join", "schema.sql"},
    "sqlite": {"sqlite", "sqlite3", "schema.sql", "db"},
    "postgresql": {"postgresql", "postgres", "pg", "psycopg"},
    "rest": {"rest", "http", "endpoint", "endpoints", "router", "server", "api", "get", "post", "put", "patch", "delete", "400", "404", "409"},
    "http": {"http", "server", "router", "endpoint", "api", "status", "json"},
    "api": {"api", "endpoint", "endpoints", "router", "http", "rest"},
    "testing": {"test", "tests", "unittest", "testrunner", "assert", "check"},
    "tests": {"test", "tests", "unittest", "testrunner", "assert", "check"},
    "docker": {"docker", "dockerfile", "container"},
    "redis": {"redis", "cache"},
    "data": {"json", "jsonl", "csv", "sqlite", "store", "storage", "file", "parse", "export", "database"},
    "storing": {"json", "jsonl", "csv", "sqlite", "store", "storage", "wal", "file", "database"},
    "storage": {"wal", "fsync", "store", "storage", "sqlite", "json", "jsonl", "crc", "compaction"},
    "csv": {"csv", "split", "parse"},
    "json": {"json", "jsonl"},
    "git": {"git", "commit", "commits"},
    "version": {"git", "commit", "commits"},
    "linux": {"linux", "posix", "make", "fsync", "cli", "shell"},
    "debugging": {"fix", "bug", "hang", "overflow", "gdb", "valgrind", "error"},
    "structures": {"table", "hash", "list", "map", "tree", "probing", "tombstone", "lru", "fifo"},
    "object-oriented": {"class", "interface", "enum", "service", "repository", "java"},
    "oop": {"class", "interface", "enum", "service", "repository", "java"},
    "design": {"design", "trade", "decision", "revert", "refactor", "cache", "index", "status"},
    "programming": {"src", "main", "module", "package"},
}


def _classify_claim_kind(text: str, project: ResumeProject) -> str:
    low = text.lower()
    if any(sp in low for sp in ("complete backend", "entire ", "from scratch", "end-to-end", "every endpoint")):
        return "scope"
    if _BENCHMARK_RE.search(low) or _NUMBER_TESTS_RE.search(low):
        return "metric"
    if any(w in low for w in ("my part", "module i", "owned", "responsible for")):
        return "owns_part"
    if any(w in low for w in ("using ", "in python", "in java", "in javascript", "in c++", "redis", "postgresql", "sqlite", "docker", "kubernetes", "jwt")):
        return "technology"
    return "built"


def _repo_corpus_tokens(profile: ProjectProfile, fact_store: Dict[str, Fact]) -> Tuple[Set[str], Dict[str, str]]:
    """Collect trusted lowercase tokens in repo files/symbols/manifests -> representative fact_id."""
    token_fact: Dict[str, str] = {}
    tokens: Set[str] = set()

    def add_tok(tok: str, fid: str) -> None:
        tl = tok.lower()
        if len(tl) >= 2:
            tokens.add(tl)
            if tl not in token_fact:
                token_fact[tl] = fid

    fallback_fid = profile.key_evidence_fact_ids[0] if profile.key_evidence_fact_ids else ""
    code_files_only = [f for f in profile.non_boilerplate_files if not f.lower().endswith((".md", ".txt", ".rst"))]
    for fpath in code_files_only:
        for part in re.split(r"[/._-]+", fpath.lower()):
            if part and fallback_fid:
                add_tok(part, fallback_fid)
        ext = fpath.lower().rsplit(".", 1)[-1] if "." in fpath else ""
        if ext in _LANG_EXT_TOKENS and fallback_fid:
            for lt in _LANG_EXT_TOKENS[ext]:
                add_tok(lt, fallback_fid)
        if fpath.lower() == "dockerfile" and fallback_fid:
            add_tok("docker", fallback_fid)
            add_tok("dockerfile", fallback_fid)

    for dep in profile.dependencies:
        if fallback_fid:
            add_tok(dep, fallback_fid)

    for sym in profile.symbols:
        if sym.fact_id:
            for part in re.findall(r"[A-Za-z0-9_]{2,}", sym.qualname):
                add_tok(part, sym.fact_id)
            for c in sym.calls:
                add_tok(c, sym.fact_id)

    for hp in profile.hotspots:
        for part in re.findall(r"[A-Za-z0-9_]{3,}", hp.snippet):
            add_tok(part, hp.fact_id)

    for fid, fact in sorted(fact_store.items()):
        if (
            fact.repo == profile.repo
            and fact.trust == "trusted"
            and fact.type == "code"
            and fact.path
            and not fact.path.lower().endswith((".md", ".txt", ".rst"))
        ):
            for part in re.findall(r"[A-Za-z0-9_./-]{2,}", fact.exact_text):
                add_tok(part, fid)

    return tokens, token_fact


_LANG_EXT_TOKENS = {
    "py": ("python",),
    "js": ("javascript", "js", "node", "node.js"),
    "mjs": ("javascript", "js", "node", "node.js"),
    "java": ("java",),
    "cpp": ("c++", "c++17", "cpp"),
    "hpp": ("c++", "c++17", "cpp"),
    "sql": ("sql", "sqlite"),
}


def _strip_bullet_prefix(raw: str) -> str:
    """Strip leading ASCII or Unicode bullet markers from a resume claim line."""
    return re.sub(r"^\s*(?:[-*\u2022\u25e6\u25aa\u25cf\u00b7\u2023\u2043\u2013\u2014]+\s*)+", "", raw).strip()


def verify_project_claims(
    project: ResumeProject,
    profile: Optional[ProjectProfile],
    fact_store: Dict[str, Fact],
    heuristics: HeuristicTracker,
) -> List[Claim]:
    """Verify every resume claim bullet strictly following verified -> contradicted -> unverifiable."""
    claims: List[Claim] = []
    if profile is None:
        # No matching repository: all claims stay unverifiable
        for idx, (raw_b, bf_id) in enumerate(zip(project.bullets, project.bullet_fact_ids), 1):
            clean_b = _strip_bullet_prefix(raw_b)
            claims.append(
                Claim(
                    id=f"{project.id}_c{idx:02d}",
                    project_name=project.name,
                    source_fact_id=bf_id,
                    text=clean_b,
                    raw_line=raw_b,
                    kind=_classify_claim_kind(clean_b, project),
                    status="unverifiable",
                    doubt_reason="no repository linked or matched",
                )
            )
        return claims

    tokens, token_fact = _repo_corpus_tokens(profile, fact_store)
    is_team = profile.distinct_committers >= 2
    heuristics.record(
        "team_shape",
        profile.distinct_committers,
        "team repository" if is_team else "solo repository",
        suffix=profile.repo,
    )

    build_info: Optional[BuildFactInfo] = profile.build_state
    total_indexed_tests = sum(1 for s in profile.symbols if s.is_test and s.kind == "function")
    reported_tests = build_info.run_tests_total if build_info is not None else None

    for idx, (raw_b, bf_id) in enumerate(zip(project.bullets, project.bullet_fact_ids), 1):
        clean_b = _strip_bullet_prefix(raw_b)
        low = clean_b.lower()
        kind = _classify_claim_kind(clean_b, project)
        supporting: List[str] = []
        contradicting: List[str] = []
        overclaim_risk = False
        doubt_reason: Optional[str] = None

        # 1. Check concrete contradictions first (strictly requiring a conflicting fact)
        # 1a. Unchecked README roadmap item + absent from code/manifests
        for unchecked_text, unchecked_fid in profile.readme_unchecked:
            u_low = unchecked_text.lower()
            u_kws = [
                w
                for w in re.findall(r"[a-z0-9]{3,}", u_low)
                if w not in {"with", "instead", "more", "than", "each", "user", "their", "none", "them", "started", "yet", "only", "that", "have", "from", "into", "right", "now", "there", "here", "for", "the", "and"}
            ]
            overlap_u = [w for w in u_kws if re.search(r"\b" + re.escape(w) + r"\b", low)]
            # Also check specific technology names like redis, postgresql, jwt, kubernetes
            specific_techs = [t for t in ("redis", "postgresql", "postgres", "jwt", "kubernetes", "k8s") if t in u_low and t in low]
            if specific_techs or len(overlap_u) >= 2:
                # Confirm absence in actual code/manifests
                tech_present_in_code = any(
                    t in tokens or any(t in f.lower() for f in profile.non_boilerplate_files if not f.lower().startswith("readme"))
                    for t in (specific_techs or overlap_u[:2])
                )
                if not tech_present_in_code:
                    contradicting.append(unchecked_fid)
                    overclaim_risk = True

        # 1b. Claimed test count vs explicit run output test count ("Ran N tests")
        m_tests = _NUMBER_TESTS_RE.search(clean_b)
        if m_tests and not contradicting:
            claimed_count = int(m_tests.group(1))
            if reported_tests is not None and build_info is not None:
                # Only contradict when run_output/build_log had an explicit Ran N tests mismatch AND code test count also disagrees
                build_log_txt = fact_store[build_info.build_fact_id].meta.get("build_log", "") if build_info.build_fact_id in fact_store else ""
                has_explicit_ran = bool(re.search(r"\bRan\s+\d+\s+tests?\b", build_log_txt))
                if reported_tests == claimed_count:
                    supporting.append(build_info.build_fact_id)
                elif has_explicit_ran and total_indexed_tests != claimed_count:
                    contradicting.append(build_info.build_fact_id)
            elif total_indexed_tests > 0 and total_indexed_tests == claimed_count:
                test_syms = [s.fact_id for s in profile.symbols if s.is_test and s.fact_id]
                if test_syms:
                    supporting.append(test_syms[0])

        # Team-shape scope overclaim check
        if is_team and kind == "scope":
            overclaim_risk = True
            doubt_reason = "team repository (multiple committers); full-project scope claim needs claimed-part probe"
            profile.overclaim_findings.append(
                f"Scope claim '{clean_b}' on multi-author repo {profile.repo} ({profile.distinct_committers} committers)."
            )

        # 2. Decide status strictly: contradicted > verified > unverifiable
        if contradicting:
            status = "contradicted"
            profile.overclaim_findings.append(
                f"Contradicted claim '{clean_b}': README unchecked/test count conflicts with code."
            )
            evidence_ids = sorted(set(contradicting)) + [bf_id]
        elif is_team and kind == "scope":
            # Explicitly unverifiable with overclaim_risk for team scope claims
            status = "unverifiable"
            evidence_ids = [bf_id]
        elif _BENCHMARK_RE.search(low) and not m_tests:
            # Benchmarks / percentage coverage without tool output are strictly unverifiable
            status = "unverifiable"
            evidence_ids = [bf_id]
            doubt_reason = "no benchmark or coverage tool output provided"
        else:
            # Look for positive supporting facts in code/manifests/tests/build
            if supporting:
                status = "verified"
                evidence_ids = sorted(set(supporting)) + [bf_id]
            else:
                # Check technology + feature symbols/files/hotspots
                claim_kws = [
                    w
                    for w in re.findall(r"[a-z0-9+#._-]{3,}", low)
                    if w not in {"built", "wrote", "added", "used", "with", "from", "that", "which", "each", "only", "using", "into", "when", "where", "over", "three", "months", "scratch"}
                ]
                matched_fids: List[str] = []
                for kw in claim_kws:
                    if kw in tokens and token_fact.get(kw):
                        fid = token_fact[kw]
                        if fid not in matched_fids:
                            matched_fids.append(fid)
                    else:
                        # Check expanded synonyms
                        for syn in _REQ_CONCEPT_EXPAND.get(kw, set()):
                            if syn in tokens and token_fact.get(syn):
                                fid = token_fact[syn]
                                if fid not in matched_fids:
                                    matched_fids.append(fid)
                                break
                # Require at least 2 distinct supporting tokens (or 1 strong symbol/test + commit) and NOT an unchecked contradiction
                if len(matched_fids) >= 2 and not overclaim_risk:
                    status = "verified"
                    evidence_ids = matched_fids[:2] + [bf_id]
                else:
                    status = "unverifiable"
                    evidence_ids = [bf_id]

        # Ensure failed build raises doubt without turning claims contradicted
        if build_info is not None and build_info.status == "failure" and status == "unverifiable":
            doubt_reason = build_info.error_quote or "build failed"

        claims.append(
            Claim(
                id=f"{project.id}_c{idx:02d}",
                project_name=project.name,
                source_fact_id=bf_id,
                text=clean_b,
                raw_line=raw_b,
                kind=kind,
                status=status,
                supporting_fact_ids=[eid for eid in evidence_ids if eid != bf_id],
                contradicting_fact_ids=sorted(set(contradicting)),
                overclaim_risk=overclaim_risk,
                doubt_reason=doubt_reason,
            )
        )
    return claims


def evaluate_jd_coverage_and_rank(
    clean: CleanInputs,
    profiles: Dict[str, ProjectProfile],
    heuristics: HeuristicTracker,
) -> Tuple[List[ResumeProject], Dict[str, List[Claim]]]:
    """Compute requirement coverage, record doubts, rank projects deterministically."""
    claims_by_project: Dict[str, List[Claim]] = {}

    for proj in clean.resume_projects:
        prof = profiles.get(proj.repo) if proj.repo else None
        claims = verify_project_claims(proj, prof, clean.fact_store, heuristics)
        claims_by_project[proj.name] = claims
        if prof is None:
            continue

        # Record history shape heuristics (never verdicts)
        heuristics.record(
            "bulk_first_commit_share",
            prof.first_commit_share,
            "single bulk commit shape" if prof.first_commit_share >= 0.90 else "incremental/multi-commit start",
            suffix=prof.repo,
        )
        heuristics.record(
            "late_docstring_commit",
            prof.late_docstring_commit_share,
            "late docstring/comment commit detected" if prof.late_docstring_commit_share >= 0.50 else "normal commit mix",
            suffix=prof.repo,
        )

        # Build failure doubt
        if prof.build_state is not None and prof.build_state.status == "failure":
            err = prof.build_state.error_quote or "build exited non-zero"
            prof.doubt_reasons.append(f"Build failed: {err}")
        if prof.first_commit_share >= 0.90:
            prof.doubt_reasons.append(
                f"Single bulk first commit ({prof.first_commit_share:.0%} of lines); probe design decisions."
            )
        if prof.distinct_committers >= 2:
            prof.doubt_reasons.append(
                f"Multi-author repo ({prof.distinct_committers} committers); probe candidate's exact module."
            )
        if any(c.status == "contradicted" for c in claims):
            prof.doubt_reasons.append("Resume claims features marked unchecked or mismatched in repo.")

        # Requirement coverage
        repo_tokens, token_fact = _repo_corpus_tokens(prof, clean.fact_store)
        if len(prof.commits) >= 3:
            repo_tokens.add("git")
            repo_tokens.add("commit")
            repo_tokens.add("commits")
            if prof.commits:
                token_fact.setdefault("git", prof.commits[-1].fact_id)
                token_fact.setdefault("commit", prof.commits[-1].fact_id)
                token_fact.setdefault("commits", prof.commits[-1].fact_id)

        proj_bullet_low = " ".join(proj.bullets).lower()
        relevance = 0.0
        for req in clean.requirements:
            matched_fids: List[str] = []
            hits = 0
            # Direct keyword + synonym expansion match
            req_core_terms = [kw for kw in req.keywords if len(kw) >= 2]
            for kw in req_core_terms:
                candidates = {kw} | _REQ_CONCEPT_EXPAND.get(kw, set())
                for cand in sorted(candidates):
                    if cand in repo_tokens:
                        hits += 1
                        fid = token_fact.get(cand)
                        if fid and fid not in matched_fids:
                            matched_fids.append(fid)
                        break
            # Boost when primary tech in requirement title (before ':') matches repo languages/files
            req_title = req.text.split(":", 1)[0].lower()
            title_terms = [t for t in re.findall(r"[a-z0-9+#.-]{2,}", req_title)]
            title_matched = False
            for tt in title_terms:
                cands = {tt} | _REQ_CONCEPT_EXPAND.get(tt, set())
                if any(c in repo_tokens for c in cands):
                    title_matched = True
                    break
            # Penalize if requirement explicitly names a language/tool absent from repo when repo uses another primary language
            cov = min(1.0, (hits / max(1, min(len(req_core_terms), 5))) + (0.35 if title_matched else 0.0))
            if req_title.strip() in ("sql", "postgresql", "redis", "docker", "java", "python", "c++17", "c++") and not title_matched:
                cov *= 0.25
            if any(t in proj_bullet_low for t in title_terms if len(t) >= 3) and cov > 0:
                cov = min(1.0, cov + 0.1)
            if matched_fids and cov >= 0.25:
                prof.job_coverage[req.id] = matched_fids[:4]
                relevance += req.weight * cov

        heuristics.record(
            "relevance_weights",
            f"{sum(1 for r in clean.requirements if r.must_have)} must / {sum(1 for r in clean.requirements if not r.must_have)} nice",
            f"weighted relevance {relevance:.2f}",
            suffix=prof.repo,
        )
        substance = min(1.0, prof.code_lines / 2000.0) + min(0.5, len(prof.test_names) / 100.0)
        prof.relevance_score = round(relevance + substance, 4)

    # Sort projects deterministically: higher relevance, then sorted repo/name
    def sort_key(p: ResumeProject) -> Tuple[float, str, str]:
        prof = profiles.get(p.repo) if p.repo else None
        rel = prof.relevance_score if prof is not None else 0.0
        return (-rel, p.repo or "~", p.name)

    ordered = sorted(clean.resume_projects, key=sort_key)
    return ordered, claims_by_project
