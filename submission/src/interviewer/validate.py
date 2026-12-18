"""Local schema and evidence validator mirroring all harness validation checks."""

import json
import math
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .sanitize import contains_quarantined_token, normalize_whitespace

_SUBMISSION_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_SCHEMAS_DIR = os.path.join(_SUBMISSION_ROOT, "schemas")
_SCHEMA_CACHE: Dict[str, Dict[str, Any]] = {}


def _load_schema(name: str) -> Optional[Dict[str, Any]]:
    if name in _SCHEMA_CACHE:
        return _SCHEMA_CACHE[name]
    path = os.path.join(_SCHEMAS_DIR, f"{name}.schema.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            _SCHEMA_CACHE[name] = json.load(fh)
        return _SCHEMA_CACHE[name]
    except Exception:
        return None


def validate_against_schema(payload: Dict[str, Any], schema_name: str) -> bool:
    """Validate payload against pinned JSON schema using jsonschema + referencing when available."""
    schema = _load_schema(schema_name)
    if schema is None:
        return True
    try:
        import jsonschema  # type: ignore
        from referencing import Registry, Resource  # type: ignore

        resources = []
        for fn in os.listdir(_SCHEMAS_DIR):
            if fn.endswith(".schema.json"):
                sname = fn[: -len(".schema.json")]
                sub = _load_schema(sname)
                if sub is not None:
                    resources.append((fn, Resource.from_contents(sub)))
                    if "$id" in sub:
                        resources.append((sub["$id"], Resource.from_contents(sub)))
        registry = Registry().with_resources(resources)
        validator_cls = jsonschema.validators.validator_for(schema)
        validator_cls(schema, registry=registry).validate(payload)
        return True
    except ImportError:
        return True
    except Exception:
        return False

AREAS = ("ownership", "understanding", "design_reasoning", "job_fit")
SKILL_AREAS = ("ownership", "understanding", "design_reasoning")
VERDICTS = ("Author", "Not Author", "Inconclusive")
CLAIM_STATUSES = ("verified", "contradicted", "unverifiable")
BUILD_STATUSES = ("success", "failure", "unknown")
EVIDENCE_TYPES = ("code", "commit", "build", "answer", "resume", "job_description")

_COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")


class EvidenceSourceIndex:
    """In-memory ground-truth source index used to self-validate every reply before returning."""

    def __init__(
        self,
        repo_line_counts: Optional[Dict[Tuple[str, str], int]] = None,
        repo_commits: Optional[Dict[str, Set[str]]] = None,
        resume_text: str = "",
        job_description_text: str = "",
        build_texts: Optional[Dict[str, List[str]]] = None,
        answers: Optional[Dict[int, str]] = None,
        blocklist_tokens: Sequence[str] = (),
    ) -> None:
        self.repo_line_counts = repo_line_counts or {}
        self.repo_commits = repo_commits or {}
        self.resume_norm = normalize_whitespace(resume_text)
        self.jd_norm = normalize_whitespace(job_description_text)
        self.build_norms: Dict[str, List[str]] = {
            repo: [normalize_whitespace(t) for t in texts if t]
            for repo, texts in (build_texts or {}).items()
        }
        self.answers_norm: Dict[int, str] = {
            turn: normalize_whitespace(ans) for turn, ans in (answers or {}).items()
        }
        self.repo_names: Set[str] = set(self.repo_commits.keys()) | {
            r for r, _ in self.repo_line_counts.keys()
        } | set(self.build_norms.keys())
        self.blocklist_tokens = tuple(blocklist_tokens)

    def add_answer(self, turn: int, answer_text: str) -> None:
        self.answers_norm[turn] = normalize_whitespace(answer_text)

    def validate_evidence_item(self, item: Any) -> bool:
        if not isinstance(item, dict):
            return False
        kind = item.get("type")
        if kind not in EVIDENCE_TYPES:
            return False
        if kind == "code":
            repo = item.get("repo")
            path = item.get("path")
            s = item.get("start_line")
            e = item.get("end_line")
            if not isinstance(repo, str) or not isinstance(path, str):
                return False
            if isinstance(s, bool) or isinstance(e, bool) or not isinstance(s, int) or not isinstance(e, int):
                return False
            if s < 1 or e < s:
                return False
            if path.startswith("/") or "\0" in path or "//" in path or path.endswith("/"):
                return False
            if any(seg in ("", ".", "..") for seg in path.split("/")):
                return False
            count = self.repo_line_counts.get((repo, path))
            if count is None or e > count:
                return False
            return True
        if kind == "commit":
            repo = item.get("repo")
            commit = item.get("commit")
            if not isinstance(repo, str) or not isinstance(commit, str):
                return False
            if not _COMMIT_RE.fullmatch(commit):
                return False
            shas = self.repo_commits.get(repo)
            if not shas:
                return False
            return any(sha.startswith(commit) for sha in shas)
        if kind == "build":
            repo = item.get("repo")
            if not isinstance(repo, str) or repo not in self.repo_names:
                return False
            if "quote" in item:
                q = item.get("quote")
                if not isinstance(q, str) or not q.strip():
                    return False
                qn = normalize_whitespace(q)
                sources = self.build_norms.get(repo, [])
                return any(qn in src for src in sources)
            return True
        if kind == "answer":
            turn = item.get("turn")
            q = item.get("quote")
            if isinstance(turn, bool) or not isinstance(turn, int) or turn < 1:
                return False
            if not isinstance(q, str) or not q.strip():
                return False
            ans = self.answers_norm.get(turn, "")
            if not ans:
                return False
            return normalize_whitespace(q) in ans
        if kind == "resume":
            q = item.get("quote")
            if not isinstance(q, str) or not q.strip() or not self.resume_norm:
                return False
            return normalize_whitespace(q) in self.resume_norm
        if kind == "job_description":
            q = item.get("quote")
            if not isinstance(q, str) or not q.strip() or not self.jd_norm:
                return False
            return normalize_whitespace(q) in self.jd_norm
        return False


def validate_evidence(
    evidence_list: Any, source_index: Optional[EvidenceSourceIndex] = None
) -> List[Dict[str, Any]]:
    """Filter an evidence list to valid, source-verified items only."""
    if not isinstance(evidence_list, list):
        return []
    out: List[Dict[str, Any]] = []
    seen = set()
    for item in evidence_list:
        if not isinstance(item, dict):
            continue
        if source_index is not None and not source_index.validate_evidence_item(item):
            continue
        # Blocklist lint on quotes/paths
        if source_index is not None and source_index.blocklist_tokens:
            q = str(item.get("quote", "")) + " " + str(item.get("path", ""))
            if contains_quarantined_token(q, source_index.blocklist_tokens):
                continue
        key = tuple(sorted((k, str(v)) for k, v in item.items()))
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _is_text(v: Any) -> bool:
    return isinstance(v, str) and bool(re.search(r"\S", v))


def _is_finite_number(v: Any) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return True
    return isinstance(v, float) and math.isfinite(v)


def validate_brief(brief: Dict[str, Any], source_index: EvidenceSourceIndex, build_status: Dict[str, str]) -> Dict[str, Any]:
    """Validate and sanitize a start() brief before returning it."""
    if not _is_text(brief.get("summary")):
        brief["summary"] = "Candidate brief prepared."
    valid_projects = []
    seen_names: Set[str] = set()
    seen_repos: Set[str] = set()
    for proj in brief.get("projects", []):
        if not isinstance(proj, dict) or not _is_text(proj.get("name")):
            continue
        name = proj["name"]
        if name in seen_names:
            continue
        seen_names.add(name)
        repo = proj.get("repo")
        if repo is not None:
            if repo not in source_index.repo_names or repo in seen_repos:
                repo = None
            else:
                seen_repos.add(repo)
        expected_build = "unknown" if repo is None else build_status.get(repo, "unknown")
        claims = []
        for cl in proj.get("claims", []):
            if not isinstance(cl, dict) or not _is_text(cl.get("claim")):
                continue
            ev = validate_evidence(cl.get("evidence", []), source_index)
            status = cl.get("status", "unverifiable")
            if status not in CLAIM_STATUSES:
                status = "unverifiable"
            if status in ("verified", "contradicted") and not ev:
                status = "unverifiable"
            claims.append({"claim": cl["claim"], "status": status, "evidence": ev})
        statements = []
        for st in proj.get("statements", []):
            if not isinstance(st, dict) or not _is_text(st.get("text")):
                continue
            ev = validate_evidence(st.get("evidence", []), source_index)
            if not ev:
                continue  # Never ship an ungrounded brief statement
            statements.append({"text": st["text"], "evidence": ev})
        valid_projects.append({
            "name": name,
            "repo": repo,
            "overview": proj["overview"] if _is_text(proj.get("overview")) else f"Project {name}.",
            "relevance": proj["relevance"] if _is_text(proj.get("relevance")) else "Evaluated against job requirements.",
            "build_status": expected_build if expected_build in BUILD_STATUSES else "unknown",
            "claims": claims,
            "statements": statements,
        })
    plan = []
    for step in brief.get("plan", []):
        if isinstance(step, dict) and step.get("area") in AREAS and _is_text(step.get("focus")):
            plan.append({"area": step["area"], "focus": step["focus"]})
    out_brief = {"summary": brief["summary"], "projects": valid_projects, "plan": plan}
    if not validate_against_schema(out_brief, "brief"):
        out_brief["plan"] = []
    return out_brief


def validate_report(report: Dict[str, Any], source_index: EvidenceSourceIndex) -> Dict[str, Any]:
    """Re-verify every evidence object and enforce strict Author/Not Author/skill invariants."""
    out = dict(report)
    if not _is_text(out.get("summary")):
        out["summary"] = "Inconclusive due to insufficient validated evidence."

    turns_scored_raw = out.get("turns_scored")
    if isinstance(out.get("evidence_counts"), dict) and turns_scored_raw is None:
        turns_scored_raw = out["evidence_counts"].get("answer_turns")
    turns_scored: Optional[int] = int(turns_scored_raw) if isinstance(turns_scored_raw, int) and not isinstance(turns_scored_raw, bool) else None

    # Validate top-level evidence first (verdict invariants checked after projects & skills)
    top_ev = validate_evidence(out.get("evidence", []), source_index)
    out["evidence"] = top_ev

    # Projects
    validated_projects = []
    for proj in out.get("projects", []):
        if not isinstance(proj, dict) or not _is_text(proj.get("name")):
            continue
        pev = validate_evidence(proj.get("evidence", []), source_index)
        pv = proj.get("verdict", "Inconclusive")
        if pv not in VERDICTS or (pv != "Inconclusive" and not pev):
            pv = "Inconclusive"
        elif pv == "Author":
            has_ans = any(e.get("type") == "answer" for e in pev)
            has_repo = any(e.get("type") in ("code", "commit") for e in pev)
            if not (has_ans and has_repo) or (turns_scored is not None and turns_scored < 2):
                pv = "Inconclusive"
        elif pv == "Not Author":
            p_sources = {
                (e.get("type"), str(e.get("path") or e.get("file") or e.get("turn") or e.get("commit") or e.get("quote", "")[:24]))
                for e in pev
            }
            if len(p_sources) < 2 or (turns_scored is not None and turns_scored < 2):
                pv = "Inconclusive"
        validated_projects.append({
            "name": proj["name"],
            "repo": proj.get("repo"),
            "verdict": pv,
            "evidence": pev,
        })
    out["projects"] = validated_projects

    # Skills
    skills = {}
    raw_skills = out.get("skills", {})
    for area in SKILL_AREAS:
        item = raw_skills.get(area, {}) if isinstance(raw_skills, dict) else {}
        sev = validate_evidence(item.get("evidence", []), source_index)
        lvl = item.get("level")
        if lvl not in (1, 2, 3, 4) or not sev:
            lvl = None
        skills[area] = {"level": lvl, "evidence": sev}
    out["skills"] = skills

    # Strict top-level verdict invariants
    verdict = out.get("verdict", "Inconclusive")
    downgrade_reasons: List[str] = []
    if verdict not in VERDICTS:
        verdict = "Inconclusive"
    elif verdict == "Author":
        has_ans = any(e.get("type") == "answer" for e in top_ev)
        has_repo = any(e.get("type") in ("code", "commit") for e in top_ev)
        has_non_null_skill = any(skills[a]["level"] is not None for a in SKILL_AREAS)
        has_author_proj = (not validated_projects) or any(p["verdict"] == "Author" for p in validated_projects)
        if not (has_ans and has_repo):
            downgrade_reasons.append("Author missing answer+code/commit evidence")
        if turns_scored is not None and turns_scored < 2:
            downgrade_reasons.append("Author requires >=2 scored turns")
        if not has_non_null_skill:
            downgrade_reasons.append("Author requires at least one non-null skill level")
        if not has_author_proj:
            downgrade_reasons.append("Author requires at least one Author project")
        if downgrade_reasons:
            verdict = "Inconclusive"
    elif verdict == "Not Author":
        distinct_sources = {
            (e.get("type"), str(e.get("path") or e.get("file") or e.get("turn") or e.get("commit") or e.get("quote", "")[:24]))
            for e in top_ev
        }
        has_na_proj = (not validated_projects) or any(p["verdict"] == "Not Author" for p in validated_projects)
        if len(distinct_sources) < 2:
            downgrade_reasons.append("Not Author requires >=2 distinct-source evidence items")
        if turns_scored is not None and turns_scored < 2:
            downgrade_reasons.append("Not Author requires >=2 scored turns")
        if not has_na_proj:
            downgrade_reasons.append("Not Author requires at least one Not Author project")
        if downgrade_reasons:
            verdict = "Inconclusive"

    out["verdict"] = verdict
    if downgrade_reasons:
        out["summary"] = (
            f"{out['summary']} Trust/invariant downgrade to Inconclusive: {'; '.join(downgrade_reasons)}."
        ).strip()

    # Explain every null skill level in summary if missing
    summary_low = out["summary"].lower()
    unexplained_nulls = [a for a in SKILL_AREAS if skills[a]["level"] is None and a not in summary_low]
    if unexplained_nulls:
        out["summary"] = (
            f"{out['summary']} Unestablished skill levels (null): {', '.join(unexplained_nulls)}."
        ).strip()

    # Job fit
    validated_jf = []
    for jf in out.get("job_fit", []):
        if not isinstance(jf, dict) or not _is_text(jf.get("requirement")):
            continue
        jev = validate_evidence(jf.get("evidence", []), source_index)
        jlvl = jf.get("level")
        if jlvl not in (1, 2, 3, 4) or not jev:
            jlvl = None
        validated_jf.append({"requirement": jf["requirement"], "level": jlvl, "evidence": jev})
    out["job_fit"] = validated_jf

    # Heuristics
    validated_heur = []
    for h in out.get("heuristics", []):
        if not isinstance(h, dict):
            continue
        if not (_is_text(h.get("name")) and _is_text(h.get("verdict")) and _is_text(h.get("source"))):
            continue
        rv = h.get("raw_value")
        th = h.get("threshold")
        if not ((_is_finite_number(rv) or _is_text(rv)) and (_is_finite_number(th) or _is_text(th))):
            continue
        validated_heur.append(h)
    out["heuristics"] = validated_heur
    if not validate_against_schema(out, "report"):
        out["verdict"] = "Inconclusive"
    return out
