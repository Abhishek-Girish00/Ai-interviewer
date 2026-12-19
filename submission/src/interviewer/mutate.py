"""Phase 5.2: Deterministic altered-code snippet mutation generator."""

import ast
import re
import subprocess
from typing import Any, Dict, List, Optional, Tuple

from .config import GIT_COMMAND_TIMEOUT_S, hardened_git_cmd, resolve_default_git_ref
from .models import ProjectProfile, SymbolInfo
from .sanitize import detect_injection_spans, normalize_whitespace

_COMP_FLIPS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("<=", "<", ("less than or equal", "strictly less", "off by one", "boundary", "equal")),
    (">=", ">", ("greater than or equal", "strictly greater", "off by one", "boundary", "equal")),
    (" < ", " <= ", ("less than", "strictly", "off by one", "boundary", "equal")),
    (" > ", " >= ", ("greater than", "strictly", "off by one", "boundary", "equal")),
    ("===", "!==", ("strict equality", "not equal", "inverted", "opposite")),
    ("!==", "===", ("strict inequality", "equal", "inverted", "opposite")),
    ("==", "!=", ("equality", "not equal", "inverted", "opposite")),
    ("!=", "==", ("not equal", "equal", "inverted", "opposite")),
)

_NUM_RE = re.compile(r"(?<![A-Za-z0-9_])(\d+)(?![A-Za-z0-9_])")
_STR_KEY_RE = re.compile(r'(["\'])([A-Za-z0-9_./:-]{3,20})\1')
_PY_NOT_RE = re.compile(r"\bif\s+not\s+(.+):")
_PY_IF_RE = re.compile(r"^(\s*if\s+)(.+)(:\s*)$")
_C_NOT_RE = re.compile(r"\bif\s*\(\s*!([^()]+)\)")
_C_IF_RE = re.compile(r"^(\s*if\s*\()([^()!=<>]+)(\)\s*\{?)")


def _read_blob_lines(repo_path: str, path: str, git_ref: Optional[str] = None) -> List[str]:
    ref = git_ref or resolve_default_git_ref(repo_path)
    try:
        done = subprocess.run(
            hardened_git_cmd(repo_path, "cat-file", "blob", f"{ref}:{path}"),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=GIT_COMMAND_TIMEOUT_S,
        )
    except Exception:
        return []
    if done.returncode != 0:
        return []
    parts = done.stdout.split(b"\n")
    if parts and parts[-1] == b"":
        parts.pop()
    return [p.decode("utf-8", "replace") for p in parts]


def _python_line_parses(line: str) -> bool:
    """Check syntactic plausibility of a mutated Python statement line."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return False
    # Add dummy body if line starts a compound block
    candidate = stripped + ("\n    pass" if stripped.endswith(":") else "")
    # If elif/else, wrap with dummy if
    if stripped.startswith("elif "):
        candidate = "if True:\n    pass\n" + candidate
    try:
        ast.parse(candidate)
        return True
    except SyntaxError:
        return False


def _brace_line_valid(orig: str, mutated: str) -> bool:
    if orig == mutated:
        return False
    for ch in ("(", ")", "{", "}", "[", "]"):
        if orig.count(ch) != mutated.count(ch):
            return False
    return True


def _mutate_single_line(line: str, is_python: bool) -> Optional[Tuple[str, str, str, str, Tuple[str, ...]]]:
    """Apply highest-priority valid mutation to one line. Returns (mutated_line, orig_tok, mut_tok, effect, aliases)."""
    if detect_injection_spans(line):
        return None
    stripped = line.strip()
    if not stripped or stripped.startswith(("#", "//", "/*", "*")):
        return None

    # Priority 1: Flip a comparison operator
    for orig_op, mut_op, aliases in _COMP_FLIPS:
        if orig_op in line:
            mutated = line.replace(orig_op, mut_op, 1)
            if mutated != line and (not is_python or _python_line_parses(mutated)) and (is_python or _brace_line_valid(line, mutated)):
                return (
                    mutated,
                    orig_op.strip(),
                    mut_op.strip(),
                    f"changes comparison '{orig_op.strip()}' to '{mut_op.strip()}', altering boundary behavior",
                    aliases,
                )

    # Priority 2: Change a numeric constant
    for m in _NUM_RE.finditer(line):
        val = int(m.group(1))
        # Avoid changing line numbers or tiny bit-masks arbitrarily; pick clean delta
        new_val = val + 1 if val in (0, 1, 2) else (val - 1 if val < 20 else val * 2)
        if new_val == val:
            continue
        mutated = line[: m.start(1)] + str(new_val) + line[m.end(1) :]
        if mutated != line and (not is_python or _python_line_parses(mutated)) and (is_python or _brace_line_valid(line, mutated)):
            return (
                mutated,
                str(val),
                str(new_val),
                f"changes constant {val} to {new_val}, altering threshold or limit",
                (str(val), str(new_val), "constant", "value", "threshold", "limit", "number"),
            )

    # Priority 3: Negate a condition
    if is_python:
        mn = _PY_NOT_RE.search(line)
        if mn:
            mutated = line.replace("if not ", "if ", 1)
            if _python_line_parses(mutated):
                return (
                    mutated,
                    f"not {mn.group(1).strip()}",
                    mn.group(1).strip(),
                    "removes negation in condition, inverting branch execution",
                    ("not", "negate", "invert", "opposite", "condition", "branch"),
                )
        mi = _PY_IF_RE.match(line)
        if mi and not mi.group(2).strip().startswith("not "):
            mutated = f"{mi.group(1)}not ({mi.group(2).strip()}){mi.group(3)}"
            if _python_line_parses(mutated):
                return (
                    mutated,
                    mi.group(2).strip(),
                    f"not ({mi.group(2).strip()})",
                    "negates the condition, inverting when the branch runs",
                    ("not", "negate", "invert", "opposite", "condition", "branch"),
                )
    else:
        mc = _C_NOT_RE.search(line)
        if mc:
            mutated = line.replace("!" + mc.group(1), mc.group(1), 1)
            if _brace_line_valid(line, mutated):
                return (
                    mutated,
                    "!" + mc.group(1).strip(),
                    mc.group(1).strip(),
                    "removes logical negation (!), inverting the branch",
                    ("!", "not", "negate", "invert", "opposite", "condition"),
                )
        mci = _C_IF_RE.match(line)
        if mci:
            mutated = f"{mci.group(1)}!({mci.group(2).strip()}){mci.group(3)}"
            if _brace_line_valid(line, mutated):
                return (
                    mutated,
                    mci.group(2).strip(),
                    f"!({mci.group(2).strip()})",
                    "negates the condition with !, inverting branch behavior",
                    ("!", "not", "negate", "invert", "opposite", "condition"),
                )

    # Priority 4: Change a string literal key (non-import)
    if "import " not in stripped and "#include" not in stripped and "require(" not in stripped:
        ms = _STR_KEY_RE.search(line)
        if ms:
            orig_s = ms.group(2)
            mut_s = orig_s + "_alt" if not orig_s.endswith("_alt") else orig_s[:-4]
            mutated = line[: ms.start(2)] + mut_s + line[ms.end(2) :]
            if mutated != line and (not is_python or _python_line_parses(mutated)) and (is_python or _brace_line_valid(line, mutated)):
                return (
                    mutated,
                    orig_s,
                    mut_s,
                    f"changes string literal '{orig_s}' to '{mut_s}', breaking key/name lookup",
                    (orig_s, mut_s, "string", "key", "name"),
                )
    return None


def generate_altered_code_probes(
    profile: ProjectProfile,
    repo_path: str,
    max_probes: int = 3,
) -> List[Dict[str, Any]]:
    """Generate deterministic altered-code spot items for a repository."""
    candidates: List[SymbolInfo] = [
        s
        for s in profile.symbols
        if not s.is_test
        and not s.is_boilerplate
        and s.kind in ("function", "method")
        and (s.end_line - s.start_line) >= 3
        and (s.has_branch or s.has_constant or s.has_args)
    ]
    candidates.sort(key=lambda s: (-s.centrality, s.path, s.start_line))

    probes: List[Dict[str, Any]] = []
    seen_modules: set = set()
    blob_cache: Dict[str, List[str]] = {}
    git_ref = resolve_default_git_ref(repo_path)

    for sym in candidates:
        if len(probes) >= max_probes:
            break
        mod_key = f"{profile.repo}:{sym.path}"
        if mod_key in seen_modules:
            continue
        if sym.path not in blob_cache:
            blob_cache[sym.path] = _read_blob_lines(repo_path, sym.path, git_ref=git_ref)
        lines = blob_cache[sym.path]
        if not lines:
            continue

        is_py = sym.path.lower().endswith(".py")
        s_idx = max(1, sym.start_line)
        e_idx = min(len(lines), sym.end_line)

        chosen: Optional[Tuple[int, str, str, str, str, Tuple[str, ...]]] = None
        for lnum in range(s_idx + 1, e_idx + 1):
            raw_line = lines[lnum - 1]
            res = _mutate_single_line(raw_line, is_py)
            if res is not None:
                mut_line, orig_tok, mut_tok, effect, aliases = res
                chosen = (lnum, mut_line, orig_tok, mut_tok, effect, aliases)
                break
        if chosen is None:
            continue

        lnum, mut_line, orig_tok, mut_tok, effect, aliases = chosen
        win_start = max(1, lnum - 1)
        win_end = min(len(lines), lnum + 1)
        snippet_lines: List[str] = []
        for idx in range(win_start, win_end + 1):
            content = mut_line if idx == lnum else lines[idx - 1]
            snippet_lines.append(normalize_whitespace(content))
        joined_snippet = " ⏎ ".join(snippet_lines)
        if len(joined_snippet) > 160:
            joined_snippet = normalize_whitespace(mut_line)[:150]
            win_start = lnum
            win_end = lnum

        seen_modules.add(mod_key)
        probes.append({
            "repo": profile.repo,
            "path": sym.path,
            "symbol": sym.qualname,
            "module_key": mod_key,
            "start_line": win_start,
            "end_line": win_end,
            "mutated_line": lnum,
            "original_line": lines[lnum - 1].strip(),
            "mutated_text": mut_line.strip(),
            "snippet": joined_snippet,
            "original_token": orig_tok,
            "mutated_token": mut_tok,
            "effect": effect,
            "aliases": list(aliases),
            "fact_id": sym.fact_id,
        })

    return probes
