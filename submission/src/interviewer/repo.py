"""Phase 3: Parallel deterministic repository analyzer (git, AST, call graph, history, hotspots)."""

import ast
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from .config import (
    GIT_COMMAND_TIMEOUT_S,
    MAX_FILES_PER_REPO,
    MAX_FILE_BYTES,
    MAX_TOTAL_REPO_BYTES,
    hardened_git_cmd,
    is_safe_rel_path,
    log_structured_event,
    resolve_default_git_ref,
)
from .models import BuildFactInfo, CommitInfo, Fact, HotspotInfo, ProjectProfile, SymbolInfo
from .sanitize import detect_injection_spans

_LANG_BY_EXT = {
    ".py": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".ts": "TypeScript",
    ".java": "Java",
    ".cpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".h": "C/C++",
    ".c": "C",
    ".go": "Go",
    ".rs": "Rust",
    ".sql": "SQL",
    ".sh": "Shell",
    ".html": "HTML",
    ".css": "CSS",
    ".md": "Markdown",
}

_BOILERPLATE_FILENAMES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "cargo.lock",
    "go.sum",
    "license",
    "license.txt",
    "license.md",
    ".gitignore",
    ".dockerignore",
}

_BOILERPLATE_DIRS = ("node_modules/", "vendor/", "dist/", "build/", ".venv/", "__pycache__/")

_CHECKBOX_UNCHECKED = re.compile(r"^\s*[-*]\s*\[\s\]\s+(.+)$")
_CHECKBOX_CHECKED = re.compile(r"^\s*[-*]\s*\[[xX]\]\s+(.+)$")

_HOTSPOT_RULES: Tuple[Tuple[str, re.Pattern, str], ...] = (
    ("retry", re.compile(r"\b(retr(?:y|ies)|backoff|max_attempts|attempt)\b", re.IGNORECASE), "retry/backoff logic"),
    ("cache", re.compile(r"\b(cache|ttl|memoize|lru|evict|invalidation)\b", re.IGNORECASE), "caching/eviction logic"),
    ("lock", re.compile(r"\b(synchronized|mutex|lock|threading|threadpool|atomic|concurrent)\b", re.IGNORECASE), "concurrency/locking"),
    ("error_handling", re.compile(r"\b(except\s+|catch\s*\(|throw\s+new|raise\s+\w+|status\s*==\s*[45]\d\d|409|404|400|500)\b"), "error handling/status codes"),
    ("data_structure", re.compile(r"\b(tombstone|probing|crc32|wal|compaction|fsync|subquery|foreign\s+key|index\s+on|ring|heap|linked)\b", re.IGNORECASE), "core data structure or storage mechanism"),
    ("guard", re.compile(r"\b(if\s*\(!|if\s+not\s+|return\s+(?:null|none|false|status)|reject|invalid)\b", re.IGNORECASE), "input validation or guard check"),
    ("config", re.compile(r"\b(MAX_|MIN_|DEFAULT_|LIMIT|THRESHOLD|TIMEOUT|LOAD_FACTOR|CAPACITY|PORT)\b"), "configuration constant or threshold"),
)

_FIX_RE = re.compile(r"\b(fix(?:ed|es)?|bug|hang|overflow|crash|wrong|broken|refuse|lost)\b", re.IGNORECASE)
_REFACTOR_RE = re.compile(r"\b(refactor|split|move|package|clean|extract|rename|into\s+src)\b", re.IGNORECASE)
_REVERT_RE = re.compile(r"\brevert\b", re.IGNORECASE)
_DECISION_RE = re.compile(r"\b(instead\s+of|switch\s+to|because|so\s+that|trade[- ]?off|use\s+\w+\s+instead)\b", re.IGNORECASE)
_DOC_MSG_RE = re.compile(r"\b(docstring|docstrings|comments?|readme|docs?)\b", re.IGNORECASE)

_JS_FUNC_RE = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(([^)]*)\)")
_JS_CLASS_RE = re.compile(r"^\s*(?:export\s+)?class\s+([A-Za-z_$][A-Za-z0-9_$]*)")
_JS_ARROW_RE = re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s*)?\(([^)]*)\)\s*=>")
_JAVA_CLASS_RE = re.compile(r"^\s*(?:public|private|protected)?\s*(?:abstract|final)?\s*(?:class|interface|enum)\s+([A-Za-z_][A-Za-z0-9_]*)")
_JAVA_METHOD_RE = re.compile(r"^\s*(?:public|private|protected)?\s*(?:static\s+)?(?:synchronized\s+)?(?:[A-Za-z0-9_<>\[\]]+)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)\s*(?:throws\s+[^{]+)?\{")
_CPP_FUNC_RE = re.compile(r"^\s*(?:inline\s+|static\s+|virtual\s+)?(?:[A-Za-z0-9_:<>~*&]+)\s+([A-Za-z_][A-Za-z0-9_:~]*)\s*\(([^)]*)\)\s*(?:const\s*)?\{")
_CPP_CLASS_RE = re.compile(r"^\s*(?:class|struct)\s+([A-Za-z_][A-Za-z0-9_]*)")
_GO_TYPE_RE = re.compile(r"^\s*type\s+([A-Za-z_][A-Za-z0-9_]*)\s+(?:struct|interface)\b")
_GO_FUNC_RE = re.compile(r"^\s*func\s+(?:\([^)]*\s+\*?([A-Za-z_][A-Za-z0-9_]*)\)\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)")
_RS_TYPE_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait)\s+([A-Za-z_][A-Za-z0-9_]*)")
_RS_IMPL_RE = re.compile(r"^\s*impl(?:<[^>]*>)?\s+(?:[A-Za-z0-9_:<>]+\s+for\s+)?([A-Za-z_][A-Za-z0-9_]*)")
_RS_FUNC_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+([A-Za-z_][A-Za-z0-9_]*)\s*(?:<[^>]*>)?\s*\(([^)]*)\)")
_SQL_CREATE_TABLE_RE = re.compile(r"^\s*CREATE\s+(?:TEMP(?:ORARY)?\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([`\"\[]?[A-Za-z_][A-Za-z0-9_.]*[`\"\]]?)", re.IGNORECASE)
_SQL_CREATE_OBJ_RE = re.compile(r"^\s*CREATE\s+(?:UNIQUE\s+)?(?:OR\s+REPLACE\s+)?(VIEW|INDEX)\s+(?:IF\s+NOT\s+EXISTS\s+)?([`\"\[]?[A-Za-z_][A-Za-z0-9_.]*[`\"\]]?)", re.IGNORECASE)
_SQL_ALTER_RE = re.compile(r"^\s*ALTER\s+TABLE\s+([`\"\[]?[A-Za-z_][A-Za-z0-9_.]*[`\"\]]?)", re.IGNORECASE)
_SQL_QUERY_RE = re.compile(r"^\s*(WITH\s+[A-Za-z_][A-Za-z0-9_]*\s+AS|SELECT\b|INSERT\s+INTO\b|UPDATE\s+[A-Za-z_]|DELETE\s+FROM\b)", re.IGNORECASE)


@dataclass
class RepoWorkerResult:
    """Serializable per-repo result returned by worker processes."""

    repo: str
    facts: List[Fact] = field(default_factory=list)
    file_line_counts: Dict[str, int] = field(default_factory=dict)
    commit_shas: List[str] = field(default_factory=list)
    committer_tokens: List[str] = field(default_factory=list)
    distinct_committers: int = 0
    language_mix: Dict[str, int] = field(default_factory=dict)
    file_count: int = 0
    non_boilerplate_files: List[str] = field(default_factory=list)
    boilerplate_files: List[str] = field(default_factory=list)
    entry_points: List[str] = field(default_factory=list)
    manifests: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)
    symbols: List[SymbolInfo] = field(default_factory=list)
    commits: List[CommitInfo] = field(default_factory=list)
    total_lines: int = 0
    code_lines: int = 0
    first_commit_share: float = 0.0
    late_docstring_commit_share: float = 0.0
    incremental_shape: bool = False
    hotspots: List[HotspotInfo] = field(default_factory=list)
    readme_unchecked: List[Tuple[str, str]] = field(default_factory=list)
    readme_checked: List[Tuple[str, str]] = field(default_factory=list)
    readme_features: List[str] = field(default_factory=list)
    purpose: str = ""
    test_names: List[str] = field(default_factory=list)
    test_to_symbols: Dict[str, List[str]] = field(default_factory=dict)
    injection_fact_ids: List[str] = field(default_factory=list)
    key_decision_fact_ids: List[str] = field(default_factory=list)
    key_evidence_fact_ids: List[str] = field(default_factory=list)
    file_blobs: Dict[str, List[str]] = field(default_factory=dict)


def _sha1_short(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:12]


def _git_bytes(repo_path: str, *args: str) -> bytes:
    try:
        done = subprocess.run(
            hardened_git_cmd(repo_path, *args),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=GIT_COMMAND_TIMEOUT_S,
        )
        if done.returncode != 0:
            return b""
        return done.stdout
    except Exception:
        return b""


def _git_cat_file_batch(repo_path: str, git_ref: str, paths: List[str]) -> Dict[str, bytes]:
    """Read many git blobs via one hardened `git cat-file --batch` call with byte/time caps."""
    if not paths:
        return {}
    req_bytes = "".join(f"{git_ref}:{p}\n" for p in paths).encode("utf-8", "replace")
    try:
        done = subprocess.run(
            hardened_git_cmd(repo_path, "cat-file", "--batch"),
            input=req_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=max(GIT_COMMAND_TIMEOUT_S, 30),
        )
        if done.returncode != 0:
            return {}
    except Exception:
        return {}

    buf = done.stdout
    out: Dict[str, bytes] = {}
    pos = 0
    total_kept = 0
    buf_len = len(buf)
    for p in paths:
        nl = buf.find(b"\n", pos)
        if nl == -1:
            break
        header = buf[pos:nl].decode("utf-8", "replace")
        pos = nl + 1
        if header.endswith(" missing") or header.endswith(" ambiguous"):
            continue
        parts = header.split()
        if len(parts) < 3 or not parts[2].isdigit():
            break
        obj_type = parts[1]
        size = int(parts[2])
        end_pos = pos + size
        if end_pos > buf_len:
            break
        if obj_type == "blob" and size <= MAX_FILE_BYTES and total_kept < MAX_TOTAL_REPO_BYTES:
            out[p] = buf[pos:end_pos]
            total_kept += size
        pos = end_pos + (1 if end_pos < buf_len and buf[end_pos : end_pos + 1] == b"\n" else 0)
    return out


_BADGE_LINE_RE = re.compile(
    r"^(?:\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)\s*)+$"
    r"|^(?:!\[[^\]]*\]\([^)]*\)\s*)+$"
    r"|^(?:<a\b[^>]*>\s*)?<img\b[^>]*>(?:\s*</a>)?$",
    re.IGNORECASE,
)
_HTML_ONLY_LINE_RE = re.compile(r"^<[^>]+>$")


def _is_readme_badge_or_html(line: str) -> bool:
    low = line.lower()
    if "img.shields.io" in low or "/badge/" in low or "badgen.net" in low:
        return True
    if _BADGE_LINE_RE.match(line) or _HTML_ONLY_LINE_RE.match(line):
        return True
    return False


def _is_boilerplate_file(path: str, content: str) -> bool:
    pl = path.lower()
    base = pl.rsplit("/", 1)[-1]
    if base in _BOILERPLATE_FILENAMES:
        return True
    if any(pl.startswith(d) or ("/" + d) in pl for d in _BOILERPLATE_DIRS):
        return True
    if base.endswith(".min.js") or base.endswith(".min.css"):
        return True
    # Generated or copied boilerplate header check
    head = content[:400].lower()
    if "generated by" in head or "do not edit" in head or "mit license" in head:
        return True
    return False


def _is_test_file(path: str) -> bool:
    pl = path.lower()
    base = pl.rsplit("/", 1)[-1]
    return (
        "/test/" in ("/" + pl)
        or "/tests/" in ("/" + pl)
        or base.startswith("test_")
        or ".test." in base
        or base.endswith("test.java")
        or base.endswith("testrunner.java")
    )


def _is_entry_point(path: str) -> bool:
    base = path.lower().rsplit("/", 1)[-1]
    return base in (
        "main.py", "__main__.py", "app.py", "server.py", "cli.py", "demo.py",
        "main.js", "server.js", "cli.js", "index.js", "index.html",
        "main.java", "main.cpp", "main.c",
    )


def _split_lines_exact(raw_bytes: bytes) -> List[str]:
    """Match harness line splitting (split on \\n, drop trailing empty element)."""
    parts = raw_bytes.split(b"\n")
    if parts and parts[-1] == b"":
        parts.pop()
    return [p.decode("utf-8", "replace") for p in parts]


def _extract_python_symbols(repo: str, path: str, text: str, lines: List[str], is_test: bool) -> Tuple[List[SymbolInfo], List[str], List[Tuple[int, int, str]]]:
    """Extract classes, functions, calls, branches, constants, and docstrings via ast."""
    symbols: List[SymbolInfo] = []
    imports: List[str] = []
    doc_spans: List[Tuple[int, int, str]] = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return symbols, imports, doc_spans

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append(node.module.split(".")[0])

    def collect_calls_and_flags(fn_node: ast.AST) -> Tuple[List[str], bool, bool]:
        calls: Set[str] = set()
        has_branch = False
        has_constant = False
        for sub in ast.walk(fn_node):
            if isinstance(sub, ast.Call):
                if isinstance(sub.func, ast.Name):
                    calls.add(sub.func.id)
                elif isinstance(sub.func, ast.Attribute):
                    calls.add(sub.func.attr)
            elif isinstance(sub, (ast.If, ast.While, ast.For, ast.Compare, ast.BoolOp)):
                has_branch = True
            elif isinstance(sub, ast.Constant) and isinstance(sub.value, (int, float, str)) and not isinstance(sub.value, bool):
                if isinstance(sub.value, (int, float)) or (isinstance(sub.value, str) and len(sub.value) >= 2):
                    has_constant = True
        return sorted(calls), has_branch, has_constant

    def visit_body(body: List[ast.stmt], prefix: str = "") -> None:
        for stmt in body:
            if isinstance(stmt, ast.ClassDef):
                end_line = getattr(stmt, "end_lineno", stmt.lineno)
                doc = ast.get_docstring(stmt) or ""
                if doc and stmt.body and isinstance(stmt.body[0], ast.Expr):
                    ds = stmt.body[0].lineno
                    de = getattr(stmt.body[0], "end_lineno", ds)
                    doc_spans.append((ds, de, doc))
                calls, hb, hc = collect_calls_and_flags(stmt)
                symbols.append(
                    SymbolInfo(
                        name=stmt.name,
                        qualname=f"{prefix}{stmt.name}",
                        kind="class",
                        repo=repo,
                        path=path,
                        start_line=stmt.lineno,
                        end_line=end_line,
                        signature=lines[stmt.lineno - 1].strip() if stmt.lineno <= len(lines) else f"class {stmt.name}",
                        calls=calls,
                        is_test=is_test or stmt.name.lower().startswith("test"),
                        has_branch=hb,
                        has_constant=hc,
                        has_args=False,
                        docstring=doc[:200],
                    )
                )
                visit_body(stmt.body, prefix=f"{prefix}{stmt.name}.")
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                end_line = getattr(stmt, "end_lineno", stmt.lineno)
                doc = ast.get_docstring(stmt) or ""
                if doc and stmt.body and isinstance(stmt.body[0], ast.Expr):
                    ds = stmt.body[0].lineno
                    de = getattr(stmt.body[0], "end_lineno", ds)
                    doc_spans.append((ds, de, doc))
                calls, hb, hc = collect_calls_and_flags(stmt)
                arg_names = [a.arg for a in stmt.args.args if a.arg not in ("self", "cls")]
                symbols.append(
                    SymbolInfo(
                        name=stmt.name,
                        qualname=f"{prefix}{stmt.name}",
                        kind="method" if prefix else "function",
                        repo=repo,
                        path=path,
                        start_line=stmt.lineno,
                        end_line=end_line,
                        signature=lines[stmt.lineno - 1].strip() if stmt.lineno <= len(lines) else f"def {stmt.name}()",
                        calls=calls,
                        is_test=is_test or stmt.name.startswith("test_"),
                        has_branch=hb,
                        has_constant=hc,
                        has_args=bool(arg_names),
                        docstring=doc[:200],
                    )
                )

    visit_body(tree.body)
    return symbols, sorted(set(imports)), doc_spans


def _extract_tree_sitter_symbols(
    repo: str, path: str, ext: str, text: str, lines: List[str], is_test: bool
) -> Optional[Tuple[List[SymbolInfo], List[str]]]:
    """Use pinned tree-sitter grammars for JS/TS, Java, C/C++, Go, and Rust when available."""
    try:
        import tree_sitter  # type: ignore

        if ext in (".js", ".mjs", ".ts"):
            import tree_sitter_javascript as ts_mod  # type: ignore

            lang = tree_sitter.Language(ts_mod.language())
        elif ext == ".java":
            import tree_sitter_java as ts_mod  # type: ignore

            lang = tree_sitter.Language(ts_mod.language())
        elif ext in (".cpp", ".cc", ".cxx", ".hpp", ".h", ".c"):
            import tree_sitter_cpp as ts_mod  # type: ignore

            lang = tree_sitter.Language(ts_mod.language())
        elif ext == ".go":
            import tree_sitter_go as ts_mod  # type: ignore

            lang = tree_sitter.Language(ts_mod.language())
        elif ext == ".rs":
            import tree_sitter_rust as ts_mod  # type: ignore

            lang = tree_sitter.Language(ts_mod.language())
        else:
            return None
        parser = tree_sitter.Parser(lang)
        tree = parser.parse(text.encode("utf-8", "replace"))
    except Exception:
        return None

    symbols: List[SymbolInfo] = []
    imports: Set[str] = set()
    src_bytes = text.encode("utf-8", "replace")

    def node_text(n: Any) -> str:
        return src_bytes[n.start_byte : n.end_byte].decode("utf-8", "replace")

    def first_ident(n: Any) -> str:
        if n.type in ("identifier", "property_identifier", "type_identifier", "field_identifier"):
            return node_text(n)
        for ch in n.children:
            res = first_ident(ch)
            if res:
                return res
        return ""

    def scan_subtree_metrics(n: Any, own_name: str) -> Tuple[List[str], bool, bool]:
        calls: Set[str] = set()
        has_branch = False
        has_constant = False
        stack = [n]
        while stack:
            cur = stack.pop()
            ct = cur.type
            if ct in (
                "if_statement", "if_expression", "for_statement", "for_expression",
                "while_statement", "while_expression", "switch_statement",
                "match_expression", "expression_switch_statement", "ternary_expression",
                "conditional_expression",
            ):
                has_branch = True
            elif ct in (
                "number", "decimal_integer_literal", "number_literal", "int_literal",
                "integer_literal", "float_literal", "string_literal", "string",
                "interpreted_string_literal", "raw_string_literal",
            ):
                txt = node_text(cur)
                if len(txt) >= 2:
                    has_constant = True
            elif ct in ("call_expression", "method_invocation"):
                fn_node = cur.child_by_field_name("function") or cur.child_by_field_name("name")
                cname = first_ident(fn_node) if fn_node else first_ident(cur)
                if cname and cname != own_name:
                    calls.add(cname)
            stack.extend(cur.children)
        return sorted(calls), has_branch, has_constant

    def walk(node: Any, class_ctx: str = "") -> None:
        nt = node.type
        if nt in ("import_statement", "import_declaration", "preproc_include", "import_spec", "use_declaration"):
            raw = node_text(node)
            for tok in re.findall(r"[A-Za-z0-9_./:-]+", raw):
                if tok not in ("import", "from", "include", "use", "pub"):
                    cleaned_imp = tok.strip('"').split("::")[0].split("/")[-1].split(".")[0]
                    if cleaned_imp:
                        imports.add(cleaned_imp)

        if nt in (
            "class_declaration", "class_specifier", "struct_specifier",
            "interface_declaration", "type_spec", "struct_item", "enum_item",
            "trait_item", "impl_item",
        ):
            name_node = node.child_by_field_name("type") if nt == "impl_item" else node.child_by_field_name("name")
            cname = node_text(name_node) if name_node else first_ident(node)
            if nt == "impl_item" and cname:
                for ch in node.children:
                    walk(ch, cname.split("<")[0].strip())
                return
            if cname:
                s_ln = node.start_point[0] + 1
                e_ln = node.end_point[0] + 1
                calls, hb, hc = scan_subtree_metrics(node, cname)
                symbols.append(
                    SymbolInfo(
                        name=cname,
                        qualname=cname,
                        kind="class",
                        repo=repo,
                        path=path,
                        start_line=s_ln,
                        end_line=max(s_ln, e_ln),
                        signature=lines[s_ln - 1].strip()[:160] if s_ln <= len(lines) else cname,
                        calls=calls,
                        is_test=is_test or cname.lower().startswith("test"),
                        has_branch=hb,
                        has_constant=hc,
                        has_args=False,
                    )
                )
                for ch in node.children:
                    walk(ch, cname)
                return

        if nt in ("function_declaration", "method_definition", "method_declaration", "function_definition", "constructor_declaration", "function_item"):
            decl = node.child_by_field_name("name") or node.child_by_field_name("declarator") or node
            fname = first_ident(decl)
            if fname:
                s_ln = node.start_point[0] + 1
                e_ln = node.end_point[0] + 1
                calls, hb, hc = scan_subtree_metrics(node, fname)
                params = node.child_by_field_name("parameters")
                has_args = bool(params and len(node_text(params).strip("() \t")) > 0)
                recv_ctx = class_ctx
                if nt == "method_declaration" and ext == ".go":
                    recv = node.child_by_field_name("receiver")
                    if recv is not None:
                        rt = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", node_text(recv))
                        if rt:
                            recv_ctx = rt[-1]
                qual = f"{recv_ctx}.{fname}" if recv_ctx else fname
                rust_test_attr = ext == ".rs" and s_ln >= 2 and "#[test]" in lines[s_ln - 2]
                go_bench = ext == ".go" and fname.startswith("Benchmark")
                symbols.append(
                    SymbolInfo(
                        name=fname,
                        qualname=qual,
                        kind="method" if recv_ctx else "function",
                        repo=repo,
                        path=path,
                        start_line=s_ln,
                        end_line=max(s_ln, e_ln),
                        signature=lines[s_ln - 1].strip()[:160] if s_ln <= len(lines) else fname,
                        calls=calls,
                        is_test=is_test or rust_test_attr or go_bench or fname.lower().startswith("test"),
                        has_branch=hb,
                        has_constant=hc,
                        has_args=has_args,
                    )
                )
                return

        for ch in node.children:
            walk(ch, class_ctx)

    walk(tree.root_node)
    if not symbols:
        return None
    return symbols, sorted(imports)


def _extract_brace_symbols(repo: str, path: str, ext: str, lines: List[str], is_test: bool) -> Tuple[List[SymbolInfo], List[str]]:
    """Line-based regex symbol extractor for JS, Java, and C/C++ with brace-span tracking."""
    symbols: List[SymbolInfo] = []
    imports: Set[str] = set()
    n = len(lines)
    current_class = ""
    class_depth = 0
    depth = 0

    for idx, line in enumerate(lines, 1):
        stripped = line.strip()
        if ext in (".js", ".mjs", ".ts"):
            m_imp = re.search(r"(?:from\s+['\"]([^'\"]+)['\"]|require\(['\"]([^'\"]+)['\"]\))", line)
            if m_imp:
                imports.add((m_imp.group(1) or m_imp.group(2)).split("/")[-1].split(".")[0])
        elif ext == ".java":
            m_imp = re.match(r"^\s*import\s+([A-Za-z0-9_.]+);", line)
            if m_imp:
                imports.add(m_imp.group(1).split(".")[-1])
        elif ext in (".cpp", ".cc", ".cxx", ".hpp", ".h", ".c"):
            m_inc = re.match(r'^\s*#include\s+[<"]([^>"]+)[>"]', line)
            if m_inc:
                imports.add(m_inc.group(1).split("/")[-1].split(".")[0])
        elif ext == ".go":
            m_imp = re.match(r'^\s*(?:import\s+)?(?:[A-Za-z_][A-Za-z0-9_]*\s+)?"([^"]+)"', line)
            if m_imp and ("import" in line or "/" in m_imp.group(1)):
                imports.add(m_imp.group(1).split("/")[-1])
        elif ext == ".rs":
            m_use = re.match(r"^\s*(?:pub\s+)?use\s+([A-Za-z0-9_:]+)", line)
            if m_use:
                imports.add(m_use.group(1).split("::")[0])

        matched_kind = ""
        sym_name = ""
        args_str = ""
        recv_type = ""
        if ext in (".js", ".mjs", ".ts"):
            mc = _JS_CLASS_RE.match(line)
            mf = _JS_FUNC_RE.match(line) or _JS_ARROW_RE.match(line)
            if mc:
                matched_kind, sym_name = "class", mc.group(1)
            elif mf:
                matched_kind, sym_name, args_str = "function", mf.group(1), mf.group(2)
        elif ext == ".java":
            mc = _JAVA_CLASS_RE.match(line)
            mf = _JAVA_METHOD_RE.match(line)
            if mc:
                matched_kind, sym_name = "class", mc.group(1)
            elif mf and mf.group(1) not in ("if", "for", "while", "switch", "catch"):
                matched_kind, sym_name, args_str = "method" if current_class else "function", mf.group(1), mf.group(2)
        elif ext in (".cpp", ".cc", ".cxx", ".hpp", ".h", ".c"):
            mc = _CPP_CLASS_RE.match(line)
            mf = _CPP_FUNC_RE.match(line)
            if mc:
                matched_kind, sym_name = "class", mc.group(1)
            elif mf and mf.group(1) not in ("if", "for", "while", "switch", "catch"):
                matched_kind, sym_name, args_str = "function", mf.group(1).split("::")[-1], mf.group(2)
        elif ext == ".go":
            mt = _GO_TYPE_RE.match(line)
            mf = _GO_FUNC_RE.match(line)
            if mt:
                matched_kind, sym_name = "class", mt.group(1)
            elif mf:
                recv_type = (mf.group(1) or "").strip()
                matched_kind = "method" if recv_type else "function"
                sym_name, args_str = mf.group(2), mf.group(3)
        elif ext == ".rs":
            mt = _RS_TYPE_RE.match(line)
            mi = _RS_IMPL_RE.match(line)
            mf = _RS_FUNC_RE.match(line)
            if mt:
                matched_kind, sym_name = "class", mt.group(1)
            elif mi and "{" in line:
                current_class = mi.group(1)
                class_depth = depth + 1
            elif mf:
                matched_kind = "method" if current_class else "function"
                sym_name, args_str = mf.group(1), mf.group(2)

        if matched_kind and sym_name and "{" in line:
            # Find matching closing brace line span
            local_depth = 0
            end_line = idx
            calls: Set[str] = set()
            has_branch = False
            has_constant = False
            for j in range(idx - 1, n):
                ltxt = lines[j]
                local_depth += ltxt.count("{") - ltxt.count("}")
                if j > idx - 1:
                    if re.search(r"\b(if|for|while|switch)\b|==|!=|<=|>=|<|>", ltxt):
                        has_branch = True
                    if re.search(r"\b\d+\b", ltxt):
                        has_constant = True
                    for cm in re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", ltxt):
                        if cm not in ("if", "for", "while", "switch", "catch", "return", "sizeof", sym_name):
                            calls.add(cm)
                if local_depth <= 0 and j >= idx - 1 and "{" in "".join(lines[idx - 1 : j + 1]):
                    end_line = j + 1
                    break
            if matched_kind == "class":
                current_class = sym_name
                class_depth = depth + 1
            qual = f"{recv_type}.{sym_name}" if recv_type else (f"{current_class}.{sym_name}" if (matched_kind == "method" and current_class) else sym_name)
            rust_test_attr = ext == ".rs" and idx >= 2 and "#[test]" in lines[idx - 2]
            symbols.append(
                SymbolInfo(
                    name=sym_name,
                    qualname=qual,
                    kind=matched_kind,
                    repo=repo,
                    path=path,
                    start_line=idx,
                    end_line=max(idx, end_line),
                    signature=stripped[:160],
                    calls=sorted(calls),
                    is_test=is_test or rust_test_attr or sym_name.lower().startswith("test") or (ext == ".go" and sym_name.startswith("Benchmark")),
                    has_branch=has_branch,
                    has_constant=has_constant,
                    has_args=bool(args_str.strip()),
                )
            )
        depth += line.count("{") - line.count("}")
        if current_class and depth < class_depth:
            current_class = ""
            class_depth = 0

    # Also index JS `test('name', ...)` blocks in test files
    if ext in (".js", ".mjs", ".ts") and is_test:
        for idx, line in enumerate(lines, 1):
            tm = re.match(r"^\s*(?:test|it)\s*\(\s*['\"]([^'\"]+)['\"]", line)
            if tm:
                tname = tm.group(1).strip()
                test_calls = re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", "\n".join(lines[idx - 1 : min(n, idx + 20)]))
                symbols.append(
                    SymbolInfo(
                        name=tname,
                        qualname=tname,
                        kind="function",
                        repo=repo,
                        path=path,
                        start_line=idx,
                        end_line=min(n, idx + 15),
                        signature=line.strip()[:160],
                        calls=sorted(set(test_calls)),
                        is_test=True,
                    )
                )
    return symbols, sorted(imports)


def _extract_sql_symbols(repo: str, path: str, lines: List[str], is_test: bool) -> Tuple[List[SymbolInfo], List[str]]:
    """Extract SQL tables, views, indexes, alterations, and complex query shapes deterministically."""
    symbols: List[SymbolInfo] = []
    refs: Set[str] = set()
    n = len(lines)
    idx = 0
    while idx < n:
        line = lines[idx]
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            idx += 1
            continue
        start_ln = idx + 1
        end_ln = start_ln
        # Scan until terminating semicolon or blank gap (bounded at 40 lines)
        buf_lines = [line]
        j = idx
        while ";" not in lines[j] and j + 1 < n and (j - idx) < 40:
            j += 1
            buf_lines.append(lines[j])
            end_ln = j + 1
        stmt = "\n".join(buf_lines)
        stmt_up = stmt.upper()
        mt = _SQL_CREATE_TABLE_RE.match(line)
        mo = _SQL_CREATE_OBJ_RE.match(line)
        ma = _SQL_ALTER_RE.match(line)
        mq = _SQL_QUERY_RE.match(line)
        if mt:
            tname = mt.group(1).strip('`"[]')
            has_fk = "FOREIGN KEY" in stmt_up or "REFERENCES" in stmt_up
            has_pk = "PRIMARY KEY" in stmt_up
            has_const = bool(re.search(r"\b(?:CHECK|DEFAULT|NOT\s+NULL|UNIQUE)\b", stmt_up))
            fk_targets = [m.group(1).strip('`"[]') for m in re.finditer(r"REFERENCES\s+([`\"\[]?[A-Za-z_][A-Za-z0-9_.]*[`\"\]]?)", stmt, re.IGNORECASE)]
            refs.update(fk_targets)
            symbols.append(
                SymbolInfo(
                    name=tname,
                    qualname=f"table:{tname}",
                    kind="class",
                    repo=repo,
                    path=path,
                    start_line=start_ln,
                    end_line=end_ln,
                    signature=stripped[:160],
                    calls=sorted(set(fk_targets)),
                    is_test=is_test,
                    has_branch=has_fk or has_pk,
                    has_constant=has_const,
                    has_args=True,
                )
            )
            idx = j + 1
            continue
        if mo:
            kind_lbl = mo.group(1).lower()
            oname = mo.group(2).strip('`"[]')
            joined_tbls = [m.group(1).strip('`"[]') for m in re.finditer(r"\b(?:FROM|JOIN|ON)\s+([`\"\[]?[A-Za-z_][A-Za-z0-9_.]*[`\"\]]?)", stmt, re.IGNORECASE)]
            symbols.append(
                SymbolInfo(
                    name=oname,
                    qualname=f"{kind_lbl}:{oname}",
                    kind="function",
                    repo=repo,
                    path=path,
                    start_line=start_ln,
                    end_line=end_ln,
                    signature=stripped[:160],
                    calls=sorted(set(joined_tbls)),
                    is_test=is_test,
                    has_branch="JOIN" in stmt_up or "WHERE" in stmt_up,
                    has_constant=bool(re.search(r"\b\d+\b", stmt)),
                    has_args=bool(joined_tbls),
                )
            )
            idx = j + 1
            continue
        if ma:
            tname = ma.group(1).strip('`"[]')
            symbols.append(
                SymbolInfo(
                    name=tname,
                    qualname=f"alter:{tname}",
                    kind="function",
                    repo=repo,
                    path=path,
                    start_line=start_ln,
                    end_line=end_ln,
                    signature=stripped[:160],
                    is_test=is_test,
                    has_branch="CONSTRAINT" in stmt_up or "FOREIGN KEY" in stmt_up,
                )
            )
            idx = j + 1
            continue
        if mq and ("JOIN" in stmt_up or "GROUP BY" in stmt_up or "WITH " in stmt_up or "WHERE" in stmt_up):
            tbls = [m.group(1).strip('`"[]') for m in re.finditer(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+([`\"\[]?[A-Za-z_][A-Za-z0-9_.]*[`\"\]]?)", stmt, re.IGNORECASE)]
            qname = f"query_L{start_ln}"
            refs.update(tbls)
            symbols.append(
                SymbolInfo(
                    name=qname,
                    qualname=f"sql:{qname}",
                    kind="function",
                    repo=repo,
                    path=path,
                    start_line=start_ln,
                    end_line=end_ln,
                    signature=stripped[:160],
                    calls=sorted(set(tbls)),
                    is_test=is_test,
                    has_branch=("JOIN" in stmt_up or "GROUP BY" in stmt_up or "HAVING" in stmt_up or "CASE " in stmt_up),
                    has_constant=bool(re.search(r"\b\d+\b", stmt)),
                    has_args=bool(tbls),
                )
            )
            idx = j + 1
            continue
        idx += 1
    return symbols, sorted(refs)


def _analyze_repo_worker(repo_entry: Dict[str, str]) -> RepoWorkerResult:
    """Pure, isolated per-repo analyzer suitable for ProcessPoolExecutor."""
    repo_name = repo_entry["name"]
    repo_path = repo_entry["path"]
    result = RepoWorkerResult(repo=repo_name)

    # 1. File tree on default branch (main -> master -> HEAD)
    git_ref = resolve_default_git_ref(repo_path)
    tree_raw = _git_bytes(repo_path, "ls-tree", "-r", "-z", git_ref)
    paths: List[str] = []
    for entry in tree_raw.split(b"\0"):
        if not entry:
            continue
        meta, _tab, name_b = entry.partition(b"\t")
        mode = meta.split(b" ")[0]
        if mode in (b"100644", b"100755"):
            try:
                rel_p = name_b.decode("utf-8")
                if is_safe_rel_path(rel_p):
                    paths.append(rel_p)
            except UnicodeDecodeError:
                continue
    paths.sort()
    if len(paths) > MAX_FILES_PER_REPO:
        paths = paths[:MAX_FILES_PER_REPO]
    result.file_count = len(paths)

    deps: Set[str] = set()
    all_imports: Dict[str, List[str]] = {}
    all_symbols: List[SymbolInfo] = []
    total_repo_bytes = 0

    # 2. Read blobs from default branch in one batched git call (never touch working directory untracked files)
    batched_blobs = _git_cat_file_batch(repo_path, git_ref, paths)
    for path in paths:
        if total_repo_bytes >= MAX_TOTAL_REPO_BYTES:
            break
        if batched_blobs:
            if path not in batched_blobs:
                continue
            blob_bytes = batched_blobs[path]
        else:
            blob_bytes = _git_bytes(repo_path, "cat-file", "blob", f"{git_ref}:{path}")
        if len(blob_bytes) > MAX_FILE_BYTES:
            continue
        total_repo_bytes += len(blob_bytes)
        lines = _split_lines_exact(blob_bytes)
        text = "\n".join(lines)
        lcount = len(lines)
        result.file_line_counts[path] = lcount
        result.total_lines += lcount

        # Filename injection check
        if detect_injection_spans(path):
            fid = f"inj_fname_{repo_name}_{_sha1_short(path)}"
            result.facts.append(
                Fact(
                    id=fid,
                    type="code",
                    repo=repo_name,
                    path=path,
                    start_line=1,
                    end_line=max(1, min(lcount, 1)),
                    exact_text=path,
                    source_hash=_sha1_short(path),
                    trust="untrusted_instruction",
                    meta={"reason": "filename_injection"},
                )
            )
            result.injection_fact_ids.append(fid)

        ext = os.path.splitext(path)[1].lower()
        lang = _LANG_BY_EXT.get(ext, "Other")
        result.language_mix[lang] = result.language_mix.get(lang, 0) + lcount

        is_bp = _is_boilerplate_file(path, text)
        if is_bp:
            result.boilerplate_files.append(path)
        else:
            result.non_boilerplate_files.append(path)
            if lang not in ("Markdown", "Other", "HTML", "CSS"):
                result.code_lines += lcount

        if _is_entry_point(path):
            result.entry_points.append(path)

        base_low = path.lower().rsplit("/", 1)[-1]
        if base_low in ("package.json", "pyproject.toml", "requirements.txt", "makefile", "pom.xml", "cargo.toml", "go.mod"):
            result.manifests.append(path)
            if base_low == "package.json":
                try:
                    pj = json.loads(text)
                    for dkey in ("dependencies", "devDependencies"):
                        if isinstance(pj.get(dkey), dict):
                            deps.update(pj[dkey].keys())
                except Exception:
                    pass
            elif base_low == "requirements.txt":
                for rl in lines:
                    s = rl.strip().split("==")[0].split(">=")[0].strip()
                    if s and not s.startswith("#"):
                        deps.add(s)

        if is_bp or lcount == 0:
            continue

        result.file_blobs[path] = lines

        # Comment / docstring injection check across all lines
        for lnum, line in enumerate(lines, 1):
            if detect_injection_spans(line):
                span_end = min(lcount, lnum + 2)
                fid = f"inj_{repo_name}_{_sha1_short(f'{path}:{lnum}')}"
                result.facts.append(
                    Fact(
                        id=fid,
                        type="code",
                        repo=repo_name,
                        path=path,
                        start_line=lnum,
                        end_line=span_end,
                        exact_text="\n".join(lines[lnum - 1 : span_end]),
                        source_hash=_sha1_short(line),
                        trust="untrusted_instruction",
                        meta={"reason": "repo_text_injection"},
                    )
                )
                result.injection_fact_ids.append(fid)

        # README parsing
        if base_low.startswith("readme"):
            code_fid = f"code_{repo_name}_readme_{_sha1_short(path)}"
            result.facts.append(
                Fact(
                    id=code_fid,
                    type="code",
                    repo=repo_name,
                    path=path,
                    start_line=1,
                    end_line=min(lcount, 10),
                    exact_text="\n".join(lines[: min(lcount, 10)]),
                    source_hash=_sha1_short(text[:300]),
                    trust="trusted",
                )
            )
            result.key_evidence_fact_ids.append(code_fid)
            # Purpose from first non-heading paragraph
            purpose_lines: List[str] = []
            for lnum, line in enumerate(lines, 1):
                s = line.strip()
                if lnum == 1 and s.startswith("#"):
                    continue
                if not s:
                    if purpose_lines:
                        break
                    continue
                if s.startswith("#"):
                    if purpose_lines:
                        break
                    continue
                if _is_readme_badge_or_html(s):
                    continue
                if detect_injection_spans(s):
                    continue
                purpose_lines.append(s)
                if len(purpose_lines) >= 3:
                    break
            if purpose_lines and not result.purpose:
                result.purpose = " ".join(purpose_lines)

            for lnum, line in enumerate(lines, 1):
                if detect_injection_spans(line):
                    continue
                mu = _CHECKBOX_UNCHECKED.match(line)
                if mu:
                    cfid = f"readme_todo_{repo_name}_{lnum}_{_sha1_short(line)}"
                    result.facts.append(
                        Fact(
                            id=cfid,
                            type="code",
                            repo=repo_name,
                            path=path,
                            start_line=lnum,
                            end_line=lnum,
                            exact_text=line,
                            source_hash=_sha1_short(line),
                            trust="trusted",
                        )
                    )
                    result.readme_unchecked.append((mu.group(1).strip(), cfid))
                mc = _CHECKBOX_CHECKED.match(line)
                if mc:
                    cfid = f"readme_done_{repo_name}_{lnum}_{_sha1_short(line)}"
                    result.facts.append(
                        Fact(
                            id=cfid,
                            type="code",
                            repo=repo_name,
                            path=path,
                            start_line=lnum,
                            end_line=lnum,
                            exact_text=line,
                            source_hash=_sha1_short(line),
                            trust="trusted",
                        )
                    )
                    result.readme_checked.append((mc.group(1).strip(), cfid))
                mb = re.match(r"^\s*[-*]\s+(\S.*)$", line)
                if mb and not mu and not mc:
                    result.readme_features.append(mb.group(1).strip())
            continue

        # Code symbol extraction
        is_test = _is_test_file(path)
        if ext == ".py":
            syms, imps, doc_spans = _extract_python_symbols(repo_name, path, text, lines, is_test)
            all_imports[path] = imps
            deps.update(imps)
            for ds, de, doc in doc_spans:
                if detect_injection_spans(doc):
                    fid = f"inj_doc_{repo_name}_{_sha1_short(f'{path}:{ds}')}"
                    result.facts.append(
                        Fact(
                            id=fid,
                            type="code",
                            repo=repo_name,
                            path=path,
                            start_line=ds,
                            end_line=de,
                            exact_text="\n".join(lines[ds - 1 : de]),
                            source_hash=_sha1_short(doc),
                            trust="untrusted_instruction",
                            meta={"reason": "docstring_injection"},
                        )
                    )
                    result.injection_fact_ids.append(fid)
            all_symbols.extend(syms)
        elif ext in (".js", ".mjs", ".ts", ".java", ".cpp", ".cc", ".cxx", ".hpp", ".h", ".c", ".go", ".rs"):
            ts_res = _extract_tree_sitter_symbols(repo_name, path, ext, text, lines, is_test)
            if ts_res is not None:
                syms, imps = ts_res
                if ext in (".js", ".mjs", ".ts") and is_test:
                    # Also include JS test('name', ...) names via regex helper
                    b_syms, b_imps = _extract_brace_symbols(repo_name, path, ext, lines, is_test)
                    seen_q = {s.qualname for s in syms}
                    for bs in b_syms:
                        if bs.is_test and bs.qualname not in seen_q:
                            syms.append(bs)
                    imps = sorted(set(imps) | set(b_imps))
            else:
                syms, imps = _extract_brace_symbols(repo_name, path, ext, lines, is_test)
            all_imports[path] = imps
            deps.update(imps)
            all_symbols.extend(syms)
        elif ext == ".sql":
            syms, imps = _extract_sql_symbols(repo_name, path, lines, is_test)
            all_imports[path] = imps
            deps.update(imps)
            all_symbols.extend(syms)

        # Hotspot detection on non-test code files
        if not is_test and lang not in ("Markdown", "Other", "HTML", "CSS"):
            seen_kinds_in_file: Set[str] = set()
            for lnum, line in enumerate(lines, 1):
                if detect_injection_spans(line):
                    continue
                for hkind, pat, hdesc in _HOTSPOT_RULES:
                    if hkind in seen_kinds_in_file:
                        continue
                    if pat.search(line):
                        seen_kinds_in_file.add(hkind)
                        s_line = max(1, lnum - 1)
                        e_line = min(lcount, lnum + 2)
                        snippet = "\n".join(lines[s_line - 1 : e_line])
                        hfid = f"hotspot_{repo_name}_{hkind}_{_sha1_short(f'{path}:{lnum}')}"
                        result.facts.append(
                            Fact(
                                id=hfid,
                                type="code",
                                repo=repo_name,
                                path=path,
                                start_line=s_line,
                                end_line=e_line,
                                exact_text=snippet,
                                source_hash=_sha1_short(snippet),
                                trust="trusted",
                            )
                        )
                        sym_here = ""
                        for sy in all_symbols:
                            if sy.path == path and sy.start_line <= lnum <= sy.end_line:
                                sym_here = sy.qualname
                                break
                        result.hotspots.append(
                            HotspotInfo(
                                kind=hkind,
                                repo=repo_name,
                                path=path,
                                start_line=s_line,
                                end_line=e_line,
                                symbol=sym_here or path,
                                summary=f"{hdesc} in {path}:{lnum}",
                                snippet=snippet,
                                fact_id=hfid,
                            )
                        )

    # Create code facts for every non-test symbol and compute centrality
    call_in_degree: Dict[str, int] = {}
    for sym in all_symbols:
        for c in sym.calls:
            call_in_degree[c] = call_in_degree.get(c, 0) + 1

    for sym in all_symbols:
        in_deg = call_in_degree.get(sym.name, 0)
        out_deg = len(sym.calls)
        span_bonus = min(3.0, (sym.end_line - sym.start_line) / 20.0)
        sym.centrality = round(in_deg * 2.0 + out_deg * 0.5 + span_bonus, 3)
        sym.is_boilerplate = _is_boilerplate_file(sym.path, "")
        sfid = f"sym_{repo_name}_{_sha1_short(f'{sym.path}:{sym.start_line}:{sym.qualname}')}"
        sym.fact_id = sfid
        lines = result.file_blobs.get(sym.path, [])
        snippet = "\n".join(lines[sym.start_line - 1 : min(sym.end_line, sym.start_line + 8)])
        result.facts.append(
            Fact(
                id=sfid,
                type="code",
                repo=repo_name,
                path=sym.path,
                start_line=sym.start_line,
                end_line=min(sym.end_line, len(lines) if lines else sym.end_line),
                exact_text=snippet,
                source_hash=_sha1_short(snippet),
                trust="trusted",
            )
        )
        if sym.is_test:
            result.test_names.append(sym.qualname)
            result.test_to_symbols[sym.qualname] = sym.calls

    # Ensure at least one code fact exists even for minimal repos
    if not result.key_evidence_fact_ids and paths:
        for p in paths:
            lc = result.file_line_counts.get(p, 0)
            if lc > 0:
                lines = result.file_blobs.get(p) or _split_lines_exact(_git_bytes(repo_path, "cat-file", "blob", f"{git_ref}:{p}"))
                cfid = f"code_{repo_name}_head_{_sha1_short(p)}"
                result.facts.append(
                    Fact(
                        id=cfid,
                        type="code",
                        repo=repo_name,
                        path=p,
                        start_line=1,
                        end_line=min(lc, 5),
                        exact_text="\n".join(lines[: min(lc, 5)]),
                        source_hash=_sha1_short(p),
                        trust="trusted",
                    )
                )
                result.key_evidence_fact_ids.append(cfid)
                break

    all_symbols.sort(key=lambda s: (-s.centrality, s.path, s.start_line))
    result.symbols = all_symbols
    result.dependencies = sorted(deps)
    result.test_names = sorted(set(result.test_names))

    # 3. Git history analysis (timestamps as data only; author names/emails only counted & blocklisted)
    log_raw = _git_bytes(
        repo_path, "log", "--reverse", "--format=@@COMMIT@@%H%x1f%an%x1f%ae%x1f%at%x1f%s", "--numstat", git_ref
    ).decode("utf-8", "replace")

    author_identities: Set[str] = set()
    committer_toks: Set[str] = set()
    parsed_commits: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None

    for line in log_raw.splitlines():
        if line.startswith("@@COMMIT@@"):
            if cur is not None:
                parsed_commits.append(cur)
            parts = line[len("@@COMMIT@@"):].split("\x1f", 4)
            if len(parts) < 5:
                cur = None
                continue
            sha, aname, aemail, ts_s, msg = parts
            author_identities.add(f"{aname.strip().lower()}|{aemail.strip().lower()}")
            for part in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", aname):
                committer_toks.add(part.lower())
            if "@" in aemail:
                committer_toks.add(aemail.lower())
                for ep in re.split(r"[._-]+", aemail.split("@", 1)[0]):
                    if len(ep) >= 3:
                        committer_toks.add(ep.lower())
            cur = {
                "sha": sha.strip(),
                "ts": int(ts_s) if ts_s.strip().isdigit() else 0,
                "msg": msg.strip(),
                "adds": 0,
                "dels": 0,
                "files": [],
            }
        elif cur is not None and "\t" in line:
            parts_t = line.split("\t", 2)
            try:
                a = int(parts_t[0]) if parts_t[0] != "-" else 0
                d = int(parts_t[1]) if parts_t[1] != "-" else 0
            except ValueError:
                a, d = 0, 0
            cur["adds"] += a
            cur["dels"] += d
            if len(parts_t) == 3:
                cur["files"].append(parts_t[2])
    if cur is not None:
        parsed_commits.append(cur)

    result.distinct_committers = len(author_identities)
    result.committer_tokens = sorted(committer_toks)
    result.commit_shas = [ci["sha"] for ci in parsed_commits]

    total_adds = sum(ci["adds"] for ci in parsed_commits)
    if parsed_commits and total_adds > 0:
        result.first_commit_share = round(parsed_commits[0]["adds"] / total_adds, 4)

    max_doc_share = 0.0
    for idx, cdict in enumerate(parsed_commits):
        sha = cdict["sha"]
        cmsg = cdict["msg"]
        is_inj = bool(detect_injection_spans(cmsg))
        fid = f"commit_{repo_name}_{sha[:10]}"
        result.facts.append(
            Fact(
                id=fid,
                type="commit",
                repo=repo_name,
                commit_sha=sha,
                exact_text=cmsg,
                source_hash=sha[:12],
                trust="untrusted_instruction" if is_inj else "trusted",
                meta={"adds": cdict["adds"], "dels": cdict["dels"], "files": cdict["files"], "timestamp": cdict["ts"]},
            )
        )
        if is_inj:
            result.injection_fact_ids.append(fid)

        # Check docstring/comment share on non-initial small commits touching code files
        doc_share = 0.0
        code_files_touched = [f for f in cdict["files"] if not f.lower().endswith((".md", ".txt", ".rst"))]
        if idx > 0 and code_files_touched and (_DOC_MSG_RE.search(cmsg) or (cdict["adds"] <= 60 and idx >= len(parsed_commits) - 2)):
            patch = _git_bytes(repo_path, "show", "--format=", "--unified=0", sha).decode("utf-8", "replace")
            added_code_lines = []
            for pline in patch.splitlines():
                if pline.startswith("+") and not pline.startswith("+++"):
                    added_code_lines.append(pline[1:].strip())
            if added_code_lines:
                comment_like = sum(
                    1
                    for al in added_code_lines
                    if not al
                    or al.startswith(("#", "//", "/*", "*", '"""', "'''"))
                )
                doc_share = round(comment_like / len(added_code_lines), 4)
                if doc_share > max_doc_share:
                    max_doc_share = doc_share

        is_fix = bool(_FIX_RE.search(cmsg))
        is_refactor = bool(_REFACTOR_RE.search(cmsg))
        is_revert = bool(_REVERT_RE.search(cmsg))
        is_decision = bool(_DECISION_RE.search(cmsg)) or is_revert
        cinfo = CommitInfo(
            sha=sha,
            timestamp=cdict["ts"],
            message=cmsg,
            adds=cdict["adds"],
            dels=cdict["dels"],
            files_changed=cdict["files"],
            is_fix=is_fix,
            is_refactor=is_refactor,
            is_revert=is_revert,
            is_decision=is_decision,
            is_docstring_only=(doc_share >= 0.50),
            docstring_share=doc_share,
            fact_id=fid,
        )
        result.commits.append(cinfo)
        if (is_fix or is_decision or is_refactor) and not is_inj and len(result.key_decision_fact_ids) < 8:
            result.key_decision_fact_ids.append(fid)

    if parsed_commits:
        latest_fid = f"commit_{repo_name}_{parsed_commits[-1]['sha'][:10]}"
        if latest_fid not in result.key_evidence_fact_ids:
            result.key_evidence_fact_ids.append(latest_fid)

    result.late_docstring_commit_share = max_doc_share
    result.incremental_shape = len(parsed_commits) >= 4 and result.first_commit_share < 0.75
    return result


def _safe_analyze_repo_worker(repo_entry: Dict[str, str]) -> RepoWorkerResult:
    """Run _analyze_repo_worker with per-repo failure isolation so one bad repo never aborts start()."""
    rname = repo_entry.get("name", "unknown")
    try:
        return _analyze_repo_worker(repo_entry)
    except Exception as exc:
        log_structured_event("repo_analysis_fallback", repo=rname, error=type(exc).__name__)
        return RepoWorkerResult(repo=rname)


def analyze_repositories(
    repos: List[Dict[str, str]],
    build_infos: Dict[str, BuildFactInfo],
    fact_store: Dict[str, Fact],
    project_name_by_repo: Dict[str, str],
    deadline: Optional[float] = None,
) -> Tuple[Dict[str, ProjectProfile], Dict[Tuple[str, str], int], Dict[str, Set[str]], List[str]]:
    """Analyze all repositories in a bounded process pool with deterministic sorted merge."""
    if not repos:
        return {}, {}, {}, []

    sorted_repos = sorted(repos, key=lambda r: r["name"])
    import sys
    main_mod = sys.modules.get("__main__")
    main_file = getattr(main_mod, "__file__", None) if main_mod is not None else None
    can_spawn = bool(main_file and os.path.isfile(str(main_file)))
    env_workers = os.environ.get("INTERVIEWER_WORKERS")
    if env_workers and env_workers.isdigit():
        req_workers = max(1, min(int(env_workers), 4))
    else:
        req_workers = min(len(sorted_repos), os.cpu_count() or 1, 4)
    use_serial = os.environ.get("INTERVIEWER_SERIAL", "0") == "1" or len(sorted_repos) <= 1 or req_workers <= 1 or not can_spawn
    results: List[RepoWorkerResult] = []

    if deadline is not None and time.monotonic() >= deadline:
        log_structured_event("start_budget_degraded", stage="repo_analysis", repos=len(sorted_repos))
        results = [RepoWorkerResult(repo=r["name"]) for r in sorted_repos]
    elif not use_serial:
        max_workers = min(len(sorted_repos), req_workers)
        try:
            with concurrent.futures.ProcessPoolExecutor(max_workers=max_workers) as pool:
                futures = [pool.submit(_safe_analyze_repo_worker, r) for r in sorted_repos]
                for r_entry, fut in zip(sorted_repos, futures):
                    rem = max(0.1, deadline - time.monotonic()) if deadline is not None else None
                    try:
                        results.append(fut.result(timeout=rem))
                    except Exception:
                        results.append(RepoWorkerResult(repo=r_entry["name"]))
        except Exception:
            results = [_safe_analyze_repo_worker(r) for r in sorted_repos]
    else:
        for r in sorted_repos:
            if deadline is not None and time.monotonic() >= deadline:
                log_structured_event("start_budget_degraded", stage="repo_analysis_serial", repo=r["name"])
                results.append(RepoWorkerResult(repo=r["name"]))
            else:
                results.append(_safe_analyze_repo_worker(r))

    # Deterministic merge sorted by repo name
    results.sort(key=lambda r: r.repo)

    profiles: Dict[str, ProjectProfile] = {}
    repo_line_counts: Dict[Tuple[str, str], int] = {}
    repo_commits: Dict[str, Set[str]] = {}
    extra_blocklist: Set[str] = set()

    for res in results:
        for fact in sorted(res.facts, key=lambda f: f.id):
            fact_store[fact.id] = fact
        for path, lc in sorted(res.file_line_counts.items()):
            repo_line_counts[(res.repo, path)] = lc
        repo_commits[res.repo] = set(res.commit_shas)
        extra_blocklist.update(res.committer_tokens)

        top_langs = sorted(
            ((k, v) for k, v in res.language_mix.items() if k not in ("Markdown", "Other")),
            key=lambda kv: (-kv[1], kv[0]),
        )
        lang_desc = ", ".join(f"{k} ({v} lines)" for k, v in top_langs[:3]) or "mixed files"
        top_syms = [s.qualname for s in res.symbols if not s.is_test and not s.is_boilerplate][:4]
        arch_summary = (
            f"{len(res.non_boilerplate_files)} source/doc files ({lang_desc}); "
            f"entry points: {', '.join(res.entry_points[:3]) or 'library modules'}; "
            f"core symbols: {', '.join(top_syms) or 'none indexed'}."
        )
        purpose = res.purpose or f"Repository {res.repo} implementing {', '.join(top_syms[:3]) or 'project modules'}."

        key_decisions = list(res.key_decision_fact_ids[:6])
        for hp in res.hotspots[:3]:
            if hp.fact_id not in key_decisions and len(key_decisions) < 8:
                key_decisions.append(hp.fact_id)

        profiles[res.repo] = ProjectProfile(
            repo=res.repo,
            project_name=project_name_by_repo.get(res.repo, res.repo),
            purpose=purpose,
            architecture_summary=arch_summary,
            language_mix=res.language_mix,
            file_count=res.file_count,
            non_boilerplate_files=res.non_boilerplate_files,
            boilerplate_files=res.boilerplate_files,
            entry_points=res.entry_points,
            manifests=res.manifests,
            dependencies=res.dependencies,
            symbols=res.symbols,
            commits=res.commits,
            distinct_committers=res.distinct_committers,
            total_lines=res.total_lines,
            code_lines=res.code_lines,
            first_commit_share=res.first_commit_share,
            late_docstring_commit_share=res.late_docstring_commit_share,
            incremental_shape=res.incremental_shape,
            key_decision_fact_ids=key_decisions,
            hotspots=res.hotspots,
            readme_unchecked=res.readme_unchecked,
            readme_checked=res.readme_checked,
            readme_features=res.readme_features,
            test_names=res.test_names,
            test_to_symbols=res.test_to_symbols,
            build_state=build_infos.get(res.repo),
            injection_fact_ids=res.injection_fact_ids,
            key_evidence_fact_ids=res.key_evidence_fact_ids,
        )

    return profiles, repo_line_counts, repo_commits, sorted(extra_blocklist)
