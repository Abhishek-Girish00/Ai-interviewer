"""Step 17: Neutral, non-verdict batch observations across candidates' repositories."""

from __future__ import annotations

import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _git_tree_sha(repo_path: Optional[str]) -> Optional[str]:
    if not repo_path:
        return None
    p = Path(repo_path)
    if not p.is_dir():
        return None
    try:
        proc = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "safe.directory=*", "-C", str(p), "rev-parse", "main^{tree}"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            val = proc.stdout.strip()
            return val or None
    except Exception:
        return None
    return None


def detect_batch_observations(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Detect neutral shared URL, commit SHA, or file-tree matches across a batch (never verdicts, never names)."""
    by_url: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    by_head: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    by_tree: Dict[str, List[Tuple[str, str]]] = defaultdict(list)

    for cand in sorted(candidates, key=lambda c: str(c.get("candidate_label") or c.get("candidate_id") or "")):
        label = str(cand.get("candidate_label") or "Candidate")
        for repo in cand.get("repos") or []:
            rname = str(repo.get("name") or "repo")
            url = str(repo.get("url") or repo.get("normalized_url") or "").strip().lower().rstrip("/")
            if url:
                by_url[url].append((label, rname))
            head = str(repo.get("head_sha") or "").strip().lower()
            if head:
                by_head[head].append((label, rname))
            tree = str(repo.get("tree_sha") or "").strip().lower() or (_git_tree_sha(repo.get("path")) or "")
            if tree:
                by_tree[tree].append((label, rname))

    observations: List[Dict[str, Any]] = []

    for url, refs in sorted(by_url.items()):
        distinct = sorted({lbl for lbl, _ in refs})
        if len(distinct) >= 2:
            observations.append({
                "kind": "shared_repository_url",
                "statement": f"Identical content observed: same repository link referenced by {', '.join(distinct)}.",
                "candidate_labels": distinct,
                "evidence": {"url": url, "refs": [{"candidate_label": lbl, "repo": rn} for lbl, rn in sorted(refs)]},
            })

    for head, refs in sorted(by_head.items()):
        distinct = sorted({lbl for lbl, _ in refs})
        if len(distinct) >= 2:
            observations.append({
                "kind": "identical_commit_sha",
                "statement": f"Identical content observed: matching HEAD commit {head[:12]} in {', '.join(distinct)}.",
                "candidate_labels": distinct,
                "evidence": {"head_sha": head, "refs": [{"candidate_label": lbl, "repo": rn} for lbl, rn in sorted(refs)]},
            })

    for tree, refs in sorted(by_tree.items()):
        distinct = sorted({lbl for lbl, _ in refs})
        if len(distinct) >= 2:
            observations.append({
                "kind": "identical_file_tree",
                "statement": f"Identical content observed: matching repository file tree {tree[:12]} in {', '.join(distinct)}.",
                "candidate_labels": distinct,
                "evidence": {"tree_sha": tree, "refs": [{"candidate_label": lbl, "repo": rn} for lbl, rn in sorted(refs)]},
            })

    return observations
