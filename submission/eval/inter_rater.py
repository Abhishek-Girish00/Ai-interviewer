"""Human inter-rater calibration utility (Cohen's kappa & blind worksheet export).

No synthetic labels are generated here: this tool lets 2+ real human reviewers
independently rate the golden-set answers and measure agreement against the judge.

Usage:
    python -m eval.inter_rater --export worksheet.csv
    python -m eval.inter_rater --score rater_a.csv rater_b.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter
from typing import Dict, List, Tuple

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_LABELS = ("strong", "partial", "vague", "wrong", "no_content")
_GOLDEN_DIR = os.path.join(_ROOT, "eval", "golden")


def cohens_kappa(pairs: List[Tuple[str, str]]) -> float:
    """Compute unweighted Cohen's kappa over (label_a, label_b) pairs."""
    n = len(pairs)
    if n == 0:
        return 0.0
    agree = sum(1 for a, b in pairs if a == b)
    po = agree / n
    ca = Counter(a for a, _ in pairs)
    cb = Counter(b for _, b in pairs)
    pe = sum((ca[k] / n) * (cb[k] / n) for k in set(ca) | set(cb))
    if pe >= 1.0:
        return 1.0 if po >= 1.0 else 0.0
    return (po - pe) / (1.0 - pe)


def export_worksheet(out_path: str) -> int:
    """Export blind rating rows (no gold labels shown) for real human reviewers."""
    rows: List[Dict[str, str]] = []
    if not os.path.isdir(_GOLDEN_DIR):
        raise FileNotFoundError(f"golden set dir missing: {_GOLDEN_DIR}")
    for fn in sorted(os.listdir(_GOLDEN_DIR)):
        if not fn.endswith(".json"):
            continue
        with open(os.path.join(_GOLDEN_DIR, fn), encoding="utf-8") as f:
            data = json.load(f)
        cand = str(data.get("candidate", fn[:-5]))
        items = data.get("items", []) if isinstance(data, dict) else data
        for idx, item in enumerate(items):
            rows.append(
                {
                    "id": str(item.get("id", f"{cand}_{idx:03d}")),
                    "candidate": cand,
                    "question": str(item.get("question", "")),
                    "answer": str(item.get("answer_text", "")),
                    "human_label": "",
                    "notes": "",
                }
            )
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "candidate", "question", "answer", "human_label", "notes"],
        )
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def _load_labels(csv_path: str) -> Dict[str, str]:
    labels: Dict[str, str] = {}
    with open(csv_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            lab = (row.get("human_label") or "").strip().lower()
            if lab:
                if lab not in _LABELS:
                    raise ValueError(f"invalid label {lab!r} for {row.get('id')}; expected one of {_LABELS}")
                labels[str(row["id"])] = lab
    return labels


def score_raters(path_a: str, path_b: str) -> Dict[str, object]:
    la = _load_labels(path_a)
    lb = _load_labels(path_b)
    shared = sorted(set(la) & set(lb))
    pairs = [(la[k], lb[k]) for k in shared]
    exact = (sum(1 for a, b in pairs if a == b) / len(pairs)) if pairs else 0.0
    return {
        "shared_items": len(shared),
        "exact_agreement": round(exact, 4),
        "cohens_kappa": round(cohens_kappa(pairs), 4),
    }


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Human inter-rater calibration helper")
    ap.add_argument("--export", metavar="CSV", help="Export blind annotation worksheet")
    ap.add_argument("--score", nargs=2, metavar=("RATER_A", "RATER_B"), help="Compute agreement & Cohen's kappa")
    args = ap.parse_args(argv)
    if args.export:
        count = export_worksheet(args.export)
        print(json.dumps({"exported_rows": count, "path": args.export}))
        return 0
    if args.score:
        print(json.dumps(score_raters(args.score[0], args.score[1]), indent=2))
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
