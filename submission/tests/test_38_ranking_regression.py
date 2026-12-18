"""3.8 Ranking regression suite (>= 8 cases testing ordering, intervals, nulls, Not Author, permutations)."""

import os
import sys
import unittest
from typing import Any, Dict, List

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from interviewer.rank import rank_candidates  # noqa: E402

_JD = """## Requirements
### Must have
- Python: clean data scripts.
- SQL: queries and joins.
### Nice to have
- Docker: container builds.
"""


def _make_report(
    verdict: str = "Author",
    jf_levels: List[Any] = (3, 3, 2),
    skill_levels: Dict[str, Any] = None,
    has_ev: bool = True,
    proj_verdict: str = None,
    pos_sigs: int = 3,
    concerns: int = 0,
) -> Dict[str, Any]:
    s_lvls = skill_levels or {"ownership": 3, "understanding": 3, "design_reasoning": 2}
    ev = [{"type": "answer", "turn": 1, "quote": "real detail"}] if has_ev else []
    pv = proj_verdict or verdict
    reqs = ["Python: clean data scripts.", "SQL: queries and joins.", "Docker: container builds."]
    return {
        "verdict": verdict,
        "evidence": ev,
        "summary": f"Verdict: {verdict}.",
        "projects": [{"name": "proj", "repo": "proj", "verdict": pv, "evidence": ev}],
        "skills": {k: {"level": s_lvls.get(k), "evidence": ev if s_lvls.get(k) else []} for k in ("ownership", "understanding", "design_reasoning")},
        "job_fit": [{"requirement": r, "level": lvl, "evidence": ev if lvl else []} for r, lvl in zip(reqs, jf_levels)],
        "heuristics": [],
        "must_have_flags": [True, True, False],
        "ownership_strength": {"positive_signals": pos_sigs, "concerns": concerns},
    }


class TestRankingRegression38(unittest.TestCase):
    def test_01_author_above_inconclusive_above_not_author(self):
        cands = [
            {"candidate": "bad", "report": _make_report("Not Author", [None, None, None], {"ownership": None, "understanding": None, "design_reasoning": None}, pos_sigs=0, concerns=3)},
            {"candidate": "mid", "report": _make_report("Inconclusive", [2, None, None], {"ownership": 1, "understanding": 1, "design_reasoning": None}, pos_sigs=1, concerns=0)},
            {"candidate": "top", "report": _make_report("Author", [3, 3, 2])},
        ]
        order = [r["candidate"] for r in rank_candidates(_JD, cands)["ranking"]]
        self.assertEqual(order, ["top", "mid", "bad"])

    def test_02_higher_must_have_job_fit_beats_higher_nice_to_have(self):
        # Candidate A covers both must-haves at L3 (must=3x weight); Candidate B skips one must-have and hits nice-to-have L4
        a = _make_report("Author", [3, 3, None], pos_sigs=2)
        b = _make_report("Author", [2, None, 4], pos_sigs=2)
        out = [r["candidate"] for r in rank_candidates(_JD, [{"candidate": "b", "report": b}, {"candidate": "a", "report": a}])["ranking"]]
        self.assertEqual(out, ["a", "b"])

    def test_03_depth_levels_break_ties_when_job_fit_and_ownership_equal(self):
        deep = _make_report("Author", [3, 3, 2], {"ownership": 3, "understanding": 4, "design_reasoning": 4})
        shallow = _make_report("Author", [3, 3, 2], {"ownership": 3, "understanding": 1, "design_reasoning": 1})
        out = [r["candidate"] for r in rank_candidates(_JD, [{"candidate": "shallow", "report": shallow}, {"candidate": "deep", "report": deep}])["ranking"]]
        self.assertEqual(out, ["deep", "shallow"])

    def test_04_overlapping_null_intervals_flag_uncertainty(self):
        c1 = _make_report("Inconclusive", [None, None, None], {"ownership": None, "understanding": None, "design_reasoning": None}, pos_sigs=0)
        c2 = _make_report("Inconclusive", [None, None, None], {"ownership": None, "understanding": None, "design_reasoning": None}, pos_sigs=0)
        res = rank_candidates(_JD, [{"candidate": "c1", "report": c1}, {"candidate": "c2", "report": c2}])["ranking"]
        self.assertIn("order uncertain", res[0]["reason"].lower())
        self.assertIn("order uncertain", res[1]["reason"].lower())

    def test_05_permutation_invariance(self):
        cands = [
            {"candidate": "c_top", "report": _make_report("Author", [4, 3, 2])},
            {"candidate": "c_mid", "report": _make_report("Inconclusive", [2, 2, None], {"ownership": 2, "understanding": 2, "design_reasoning": None}, pos_sigs=1)},
            {"candidate": "c_low", "report": _make_report("Not Author", [None, None, None], {"ownership": None, "understanding": None, "design_reasoning": None}, pos_sigs=0, concerns=2)},
            {"candidate": "c_bad", "report": {"corrupt": True}},
        ]
        ref = rank_candidates(_JD, cands)["ranking"]
        for perm in (list(reversed(cands)), [cands[2], cands[0], cands[3], cands[1]], [cands[3], cands[1], cands[0], cands[2]]):
            self.assertEqual(rank_candidates(_JD, perm)["ranking"], ref)

    def test_06_malformed_report_sorted_last_with_reason(self):
        cands = [
            {"candidate": "broken", "report": None},
            {"candidate": "na", "report": _make_report("Not Author", [None, None, None], {"ownership": None, "understanding": None, "design_reasoning": None}, pos_sigs=0, concerns=2)},
        ]
        res = rank_candidates(_JD, cands)["ranking"]
        self.assertEqual([r["candidate"] for r in res], ["na", "broken"])
        self.assertEqual(res[1]["reason"], "report unreadable")

    def test_07_equal_scores_tie_break_deterministically_by_candidate_id(self):
        a = _make_report("Author", [3, 3, 2])
        b = _make_report("Author", [3, 3, 2])
        res = rank_candidates(_JD, [{"candidate": "cand_z", "report": a}, {"candidate": "cand_a", "report": b}])["ranking"]
        self.assertEqual([r["candidate"] for r in res], ["cand_a", "cand_z"])

    def test_08_not_author_without_evidence_does_not_get_explicit_demotion_penalty(self):
        ungrounded_na = _make_report("Not Author", [None, None, None], {"ownership": None, "understanding": None, "design_reasoning": None}, has_ev=False, pos_sigs=0, concerns=0)
        grounded_na = _make_report("Not Author", [None, None, None], {"ownership": None, "understanding": None, "design_reasoning": None}, has_ev=True, pos_sigs=0, concerns=3)
        res = rank_candidates(_JD, [{"candidate": "grounded_na", "report": grounded_na}, {"candidate": "ungrounded_na", "report": ungrounded_na}])["ranking"]
        self.assertEqual([r["candidate"] for r in res], ["ungrounded_na", "grounded_na"])


if __name__ == "__main__":
    unittest.main()
