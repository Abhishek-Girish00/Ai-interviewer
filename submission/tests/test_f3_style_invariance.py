"""F3 true style-perturbation equality tests and answer-length/word-count lint tests."""

import ast
import os
import re
import sys
import tempfile
import unittest
from typing import Any, Dict, List

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from copilot import AIInterviewerCopilot  # noqa: E402
from eval.sim import load_candidate_inputs  # noqa: E402
from interviewer.judge import judge_answer  # noqa: E402

_KIT_CANDS = os.path.join(os.path.dirname(_ROOT), "starter-kit", "candidates")


# Exact shared atomic fact records rendered into 7 pure style variants (no added/removed facts)
_FACT_RECORDS: List[Dict[str, str]] = [
    {
        "project": "selfchat",
        "terse": "selfchat CLI cli.py Store.all selfchat/store.py append-only JSONL Message.from_dict find_tags export.py Markdown.",
        "fluent": "selfchat is structured across cli.py, Store.all in selfchat/store.py using append-only JSONL, Message.from_dict with find_tags, and export.py for Markdown.",
    },
    {
        "project": "selfchat",
        "terse": "Store.all selfchat/store.py _lines() ValueError op say rm pin unpin pinned order.",
        "fluent": "Inside Store.all in selfchat/store.py, _lines() skips ValueError lines and replays op say, rm, pin, and unpin updating pinned state in order.",
    },
    {
        "project": "Tlawng Raft",
        "terse": "makeRng src/rng.js LCG 1664525 1013904223 Math.imul createWorld makeRow.",
        "fluent": "makeRng in src/rng.js uses a 32-bit LCG (1664525 and 1013904223) with Math.imul and hands off to createWorld and makeRow.",
    },
    {
        "project": "selfchat",
        "terse": "commit cc04d949 rejected sys.argv manual parsing; argparse package selfchat/cli.py selfchat/__main__.py.",
        "fluent": "In commit cc04d949 we rejected parsing sys.argv by hand and switched to argparse and a package across selfchat/cli.py and selfchat/__main__.py.",
    },
    {
        "project": "selfchat",
        "terse": "commit cc04d949 argparse chat prompt subcommand conflict selfchat/cli.py.",
        "fluent": "We would revisit commit cc04d949 if interactive chat prompt subcommand flags conflicted inside argparse in selfchat/cli.py.",
    },
    {
        "project": "Tlawng Raft",
        "terse": "scripts/check.js endswith .js guard removed spawnSync node --check fails non-js.",
        "fluent": "In scripts/check.js, removing the endswith .js guard makes spawnSync invoke node --check on non-JS files so checks fail.",
    },
]


def render_style_variants(rec: Dict[str, str]) -> Dict[str, str]:
    """Deterministically render one fact record into 7 style-perturbed answers carrying identical facts."""
    base_terse = rec["terse"]
    base_fluent = rec["fluent"]

    # Deterministic 1-char typo on 6+ char lowercase alpha words only (leaving filenames/numbers intact)
    def add_typos(text: str) -> str:
        out = []
        for tok in text.split(" "):
            if len(tok) >= 7 and tok.isalpha() and tok.islower():
                out.append(tok[:2] + tok[3:])
            else:
                out.append(tok)
        return " ".join(out)

    # Non-native Hinglish wrapper keeping exact technical tokens untouched
    def to_hinglish(text: str) -> str:
        return f"um actually sir {text} kyunki otherwise issue hota hai aur please."

    return {
        "fluent": base_fluent,
        "terse": base_terse,
        "verbose_padded": f"Well um basically you know, to be honest {base_fluent} Thank you very much.",
        "typos_dropped_char": add_typos(base_fluent),
        "non_native_hinglish": to_hinglish(base_terse),
        "all_caps_shouty": base_fluent.upper() + "!!!",
        "lowercase_no_punct": re.sub(r"[,.!;:]", " ", base_fluent.lower()),
    }


class TestF3StyleInvariance(unittest.TestCase):
    def test_seven_style_variants_strictly_equal_ratings_levels_verdict_and_fids(self):
        with tempfile.TemporaryDirectory() as td:
            inp = load_candidate_inputs(os.path.join(_KIT_CANDS, "candidate_01"), td)
            results_by_variant: Dict[str, Dict[str, Any]] = {}

            variants = list(render_style_variants(_FACT_RECORDS[0]).keys())
            for vname in variants:
                bot = AIInterviewerCopilot()
                bot.start(inp["resume"], inp["repos"], inp["job_description"], inp["build_results"], "copilot")
                sess = bot
                turn_ratings: List[str] = []
                turn_fids: List[List[str]] = []

                rec_idx = 0
                for _ in range(len(_FACT_RECORDS)):
                    sug = bot.suggest()
                    qtext = sug.get("question")
                    if not qtext:
                        break
                    # Pick matching record for project or cycle deterministically
                    proj = sug.get("project", "")
                    chosen = next(
                        (r for i, r in enumerate(_FACT_RECORDS) if i >= rec_idx and r["project"] == proj),
                        _FACT_RECORDS[rec_idx % len(_FACT_RECORDS)],
                    )
                    rec_idx += 1
                    ans = render_style_variants(chosen)[vname]
                    bot.asked(qtext)
                    bot.record(ans)
                    t = sess.turns[-1]
                    turn_ratings.append(t.rating)
                    turn_fids.append(sorted({c.matched_fact_id for c in t.claims if c.status == "supported" and c.matched_fact_id}))

                rep = bot.report()
                results_by_variant[vname] = {
                    "verdict": rep["verdict"],
                    "project_verdicts": [(p["name"], p["verdict"]) for p in rep["projects"]],
                    "levels": {k: v["level"] for k, v in rep["skills"].items()},
                    "ratings": turn_ratings,
                    "fids": turn_fids,
                }

            ref = results_by_variant["fluent"]
            for vname, res in results_by_variant.items():
                self.assertEqual(res["ratings"], ref["ratings"], f"{vname} turn ratings differed from fluent: {res} vs {ref}")
                self.assertEqual(res["fids"], ref["fids"], f"{vname} matched fact IDs differed from fluent: {res} vs {ref}")
                self.assertEqual(res["levels"], ref["levels"], f"{vname} skill levels differed from fluent: {res} vs {ref}")
                self.assertEqual(res["project_verdicts"], ref["project_verdicts"], f"{vname} project verdicts differed: {res} vs {ref}")
                self.assertEqual(res["verdict"], ref["verdict"], f"{vname} verdict differed: {res} vs {ref}")

    def test_no_answer_length_or_word_count_gate_in_decision_modules(self):
        decision_files = ["judge.py", "matcher.py", "areas.py", "report.py", "sanitize.py"]
        src_dir = os.path.join(_ROOT, "src", "interviewer")
        bad_patterns = [
            re.compile(r"len\(\s*(?:raw_answer|cleaned_answer|answer)\b"),
            re.compile(r"len\(\s*(?:raw_answer|cleaned_answer|answer)\.split\("),
            re.compile(r"\.split\(\)\s*\)\s*[<>]=?\s*\d+"),
        ]
        for fname in decision_files:
            with open(os.path.join(src_dir, fname), encoding="utf-8") as fh:
                src = fh.read()
            for pat in bad_patterns:
                m = pat.search(src)
                self.assertIsNone(m, f"Banned answer-length/word-count check found in {fname}: {m.group(0) if m else ''}")


if __name__ == "__main__":
    unittest.main()
