"""Core typed records shared across all interviewer components."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Fact:
    """Immutable, traceable unit of ground truth extracted from inputs or answers."""

    id: str
    type: str  # code | commit | build | answer | resume | job_description
    repo: Optional[str] = None
    path: Optional[str] = None
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    exact_text: str = ""
    commit_sha: Optional[str] = None
    source_hash: str = ""
    trust: str = "trusted"  # trusted | untrusted_instruction
    turn: Optional[int] = None
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_evidence(self) -> Optional[Dict[str, Any]]:
        """Convert this fact into a harness-valid evidence dict."""
        if self.type == "code":
            if not self.repo or not self.path or not self.start_line or not self.end_line:
                return None
            return {
                "type": "code",
                "repo": self.repo,
                "path": self.path,
                "start_line": int(self.start_line),
                "end_line": int(self.end_line),
            }
        if self.type == "commit":
            if not self.repo or not self.commit_sha:
                return None
            return {"type": "commit", "repo": self.repo, "commit": self.commit_sha}
        if self.type == "build":
            if not self.repo:
                return None
            ev: Dict[str, Any] = {"type": "build", "repo": self.repo}
            if self.exact_text and self.exact_text.strip():
                ev["quote"] = self.exact_text.strip()[:240]
            return ev
        if self.type == "answer":
            if self.turn is None or not self.exact_text.strip():
                return None
            return {"type": "answer", "turn": int(self.turn), "quote": self.exact_text.strip()}
        if self.type == "resume":
            if not self.exact_text.strip():
                return None
            return {"type": "resume", "quote": self.exact_text.strip()}
        if self.type == "job_description":
            if not self.exact_text.strip():
                return None
            return {"type": "job_description", "quote": self.exact_text.strip()}
        return None


@dataclass
class Quarantine:
    """Identity, demographic, and education fields stripped before decision logic."""

    header_lines: List[str] = field(default_factory=list)
    education_lines: List[str] = field(default_factory=list)
    pronouns_found: List[str] = field(default_factory=list)
    blocklist_tokens: Tuple[str, ...] = ()
    committer_names_count: int = 0


@dataclass
class ResumeProject:
    """Structured resume project before and after repo matching."""

    id: str
    name: str
    link: Optional[str]
    bullets: List[str]
    bullet_fact_ids: List[str]
    technologies: List[str]
    metrics: List[str]
    scope_phrases: List[str]
    role_phrases: List[str]
    repo: Optional[str] = None
    build_status: str = "unknown"


@dataclass
class Requirement:
    """Concrete requirement parsed from job_description.md."""

    id: str
    text: str
    raw_line: str
    must_have: bool
    weight: int
    rule: str
    fact_id: str
    keywords: Tuple[str, ...] = ()


@dataclass
class BuildFactInfo:
    """Parsed build and run metadata for a repository."""

    repo: str
    status: str
    build_command: str
    build_exit_code: int
    build_log_path: str
    run_command: Optional[str]
    run_exit_code: Optional[int]
    run_output_path: Optional[str]
    error_quote: Optional[str]
    build_fact_id: str
    run_tests_total: Optional[int] = None
    run_tests_passed: Optional[int] = None
    run_test_names: List[str] = field(default_factory=list)
    run_numbers: List[str] = field(default_factory=list)
    run_fact_ids: List[str] = field(default_factory=list)


@dataclass
class SymbolInfo:
    """Indexed code symbol (class, function, method)."""

    name: str
    qualname: str
    kind: str  # class | function | method
    repo: str
    path: str
    start_line: int
    end_line: int
    signature: str
    calls: List[str] = field(default_factory=list)
    centrality: float = 0.0
    is_test: bool = False
    is_boilerplate: bool = False
    has_branch: bool = False
    has_constant: bool = False
    has_args: bool = False
    docstring: str = ""
    fact_id: str = ""


@dataclass
class CommitInfo:
    """Parsed commit metadata without exposing author PII to decisions."""

    sha: str
    timestamp: int
    message: str
    adds: int
    dels: int
    files_changed: List[str]
    is_fix: bool
    is_refactor: bool
    is_revert: bool
    is_decision: bool
    is_docstring_only: bool
    docstring_share: float
    fact_id: str


@dataclass
class HotspotInfo:
    """Interesting code construct (error handling, retry, cache, lock, guard, config)."""

    kind: str  # error_handling | retry | cache | lock | data_structure | config | guard
    repo: str
    path: str
    start_line: int
    end_line: int
    symbol: str
    summary: str
    snippet: str
    fact_id: str


@dataclass
class Claim:
    """Verification record for a single resume claim bullet."""

    id: str
    project_name: str
    source_fact_id: str
    text: str
    raw_line: str
    kind: str  # built | owns_part | technology | metric | scope
    status: str  # verified | contradicted | unverifiable
    supporting_fact_ids: List[str] = field(default_factory=list)
    contradicting_fact_ids: List[str] = field(default_factory=list)
    overclaim_risk: bool = False
    doubt_reason: Optional[str] = None


@dataclass
class ProjectProfile:
    """Comprehensive deterministic profile of a candidate repository."""

    repo: str
    project_name: str
    purpose: str
    architecture_summary: str
    language_mix: Dict[str, int]
    file_count: int
    non_boilerplate_files: List[str]
    boilerplate_files: List[str]
    entry_points: List[str]
    manifests: List[str]
    dependencies: List[str]
    symbols: List[SymbolInfo]
    commits: List[CommitInfo]
    distinct_committers: int
    total_lines: int
    code_lines: int
    first_commit_share: float
    late_docstring_commit_share: float
    incremental_shape: bool
    key_decision_fact_ids: List[str]
    hotspots: List[HotspotInfo]
    readme_unchecked: List[Tuple[str, str]]  # (text, fact_id)
    readme_checked: List[Tuple[str, str]]
    readme_features: List[str]
    test_names: List[str]
    test_to_symbols: Dict[str, List[str]]
    build_state: Optional[BuildFactInfo]
    injection_fact_ids: List[str] = field(default_factory=list)
    key_evidence_fact_ids: List[str] = field(default_factory=list)
    relevance_score: float = 0.0
    job_coverage: Dict[str, List[str]] = field(default_factory=dict)  # req_id -> fact_ids
    overclaim_findings: List[str] = field(default_factory=list)
    doubt_reasons: List[str] = field(default_factory=list)


@dataclass
class AnswerKey:
    """Structured expectation for judging an answer without LLM authority."""

    expected_fact_ids: List[str]
    expected_tokens: List[str]
    expected_numbers: List[str]
    key_glosses: List[Tuple[str, str]]  # (fact_id, plain-language gloss)
    acceptable_alternatives: List[str] = field(default_factory=list)
    red_flag_claims: List[str] = field(default_factory=list)
    mutation_info: Optional[Dict[str, Any]] = None
    ungrounded: bool = False


@dataclass
class Question:
    """Prepared question with deterministic metadata, answer key, and follow-up ladder."""

    id: str
    text: str
    project: str
    repo: Optional[str]
    area: str  # ownership | understanding | design_reasoning | job_fit
    level: int  # 1..4
    family: str
    reason: str
    answer_key: AnswerKey
    evidence_fact_ids: List[str]
    requirement_ids: List[str] = field(default_factory=list)
    ai_resistance: float = 0.5
    ladder: Optional["Question"] = None
    parent_question_id: Optional[str] = None
    module_key: Optional[str] = None
    target_identifiers: List[str] = field(default_factory=list)


@dataclass
class ExtractedClaim:
    """Atomic claim extracted from candidate answer text."""

    subject: str
    relation: str
    value: str
    quote: str
    status: str = "unverifiable"  # supported | contradicted | generic | unverifiable
    matched_fact_id: Optional[str] = None
    contradicting_fact_id: Optional[str] = None
    match_stage: str = "none"  # lexical | semantic | rule_conflict | generic | none
    match_score: float = 0.0
    has_unique_token: bool = False
    unique_tokens: List[str] = field(default_factory=list)
    is_duplicate: bool = False


@dataclass
class Turn:
    """Recorded interview turn."""

    number: int
    question: Question
    asked_text: str
    origin: str  # suggested | modified | own
    raw_answer: str
    cleaned_answer: str
    answer_fact_id: Optional[str]
    claims: List[ExtractedClaim]
    rating: str  # strong | partial | vague | wrong | no_content
    contradictions_found: List[str] = field(default_factory=list)
    injection_detected: bool = False
    is_ladder_followup: bool = False
    ladder_collapsed: bool = False
    unique_evidence_tokens: int = 0


@dataclass
class AreaState:
    """Running evidence state for a skill area or job_fit requirement."""

    area: str
    level_estimate: Optional[int] = None
    confidence: float = 0.0
    scored_turns: int = 0
    strong_turns_by_level: Dict[int, List[int]] = field(default_factory=dict)
    partial_turns_by_level: Dict[int, List[int]] = field(default_factory=dict)
    supporting_fact_ids: List[str] = field(default_factory=list)
    positive_signals: List[Tuple[str, str]] = field(default_factory=list)  # (source, desc)
    concerns: List[Tuple[str, str]] = field(default_factory=list)  # (source, desc)
    open_doubts: List[str] = field(default_factory=list)
    what_would_resolve: List[str] = field(default_factory=list)
    explicit_null_asked: bool = False


@dataclass
class CleanInputs:
    """Decision-safe view of candidate inputs with all PII quarantined."""

    mode: str
    resume_facts: List[Fact]
    resume_projects: List[ResumeProject]
    skills_tokens: List[str]
    requirements: List[Requirement]
    repos: List[Dict[str, str]]
    build_infos: Dict[str, BuildFactInfo]
    fact_store: Dict[str, Fact]
    injection_fact_ids: List[str]
