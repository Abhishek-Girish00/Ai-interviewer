# Changelog

## Hardening Baseline and Step-by-Step Verification

### Step 1 (F1): Generic-Answer Author Bug & Per-Interview Deduplication
- **Before**:
  - `tests/repro_generic_author.py` failed (2 failures):
    - `candidate_01` (`ai_only` mode) with repeated generic answer `"I think it checks the input and then saves it, and there are some tests for it."` received verdict `Author`.
    - `candidate_03` (`ai_only` mode) with repeated buzzword answer `"clean modular design with good error handling and tests, validates input and stores the data"` received verdict `Author`.
- **Changes**:
  - Added project-unique token/IDF/phrase indexing in `src/interviewer/matcher.py`, expanded `_COMMON_NON_CODE`, required `has_unique_token` for Stage A & Stage B claim promotion, and exempted cross-repo valid filenames from false fabrication accusation.
  - Added prompt-echo blocking, near-duplicate answer detection, `(claim, fact_id)` / `(family, fact_id)` deduplication, and removed `len(cleaned_answer.split()) >= 6` word-count bias in `src/interviewer/judge.py`.
  - Gated positive skill signals and project `Author` signals strictly on unique-token interview turns (removed `resume_code_consistency` shortcut) in `src/interviewer/areas.py` and `src/interviewer/report.py`.
- **After**:
  - `tests/repro_generic_author.py`: **4/4 passed** (generic sentence, buzzword/offtopic/copy_q/readme_generic/10-distinct-generic, repeated identical sentence, property test).
  - `tests/test_phase*.py`: **16/16 passed**.
  - `eval/scorers.py` (108 runs): `report_validity_pct = 100.0`, `false_accusation_rate = 0.0`, `missed_cheat_rate = 0.0`, `D_ai_fed_generic` inconclusive = `1.0`, `E_copied_repo` inconclusive = `0.0`, `style_stability_all_pass = true`.
  - `eval/attacks.py`: `fairness_counterfactual` passed (`Author`, 0 leaked), `style_and_injection` passed, all 6 `edge_cases` passed.

### Step 2 (F2 & F3): Non-Circular Golden Set, Honest Heuristic Sources & True Style Invariance
- **Before**:
  - `eval/scorers.py` relied solely on circular self-play `eval/personas.py` and `HEURISTICS_REGISTRY["semantic_match"].origin` claimed calibration on synthetic personas.
  - `src/interviewer/judge.py` contained two word-count gates (`len(seg.split()) >= 9` and `len(cleaned_answer.split()) >= 6`), causing a fluent/Hinglish/terse style divergence in `test_f3_style_invariance.py`.
- **Changes**:
  - Created 100-item hand-authored non-circular golden evaluation set in `eval/golden/candidate_01.json` and `eval/golden/candidate_04.json` grounded in actual repository source files (`selfchat/store.py`, `src/rng.js`, `scripts/check.js`, `jotter/app.py`, `jotter/store.py`, `logtally/stats.py`).
  - Added 5-class confusion-matrix test (`tests/test_f2_golden_set.py`), separated `golden_set_metrics` from `persona_smoke_metrics` in `eval/scorers.py`, and updated `src/interviewer/heuristics.py` origins to honest `"design choice, not calibrated"` labels.
  - Removed all answer-length/word-count gates in `judge.py`, fixed intra-turn duplicate tagging (`prior_family_fids` updated per-turn rather than intra-turn), fixed contraction expansion (`don't` -> `do not`) and token punctuation trimming (`"tests."`, `"non-.js"`) in `sanitize.py`/`matcher.py`, canonicalized fuzzy typo hits before prompt-echo filtering, and added `tests/test_f3_style_invariance.py` testing 7 pure style perturbations over shared semantic fact records + AST/regex word-count lint.
- **After**:
  - `tests/test_f2_golden_set.py`: **100/100 items evaluated**, **exact accuracy = 0.93**, **macro-F1 = 0.93**, `vague_promoted_to_pos = 0`, `wrong_promoted_to_pos = 0` (`vague`/`wrong`/`no_content` all 1.00 F1).
  - `tests/test_f3_style_invariance.py`: **2/2 passed** (all 7 style variants strictly equal ratings, matched fact IDs, skill levels, and verdicts; 0 banned answer-length/word-count gates).

### Step 3 (F5 & F6): Strict Report Invariants & Determinism Proof
- **Before**:
  - `validate_report()` in `src/interviewer/validate.py` allowed `Author` reports when all three skill levels were `None` and did not enforce `>=1 answer + >=1 code|commit` evidence or `>=2` distinct-source evidence on `Not Author`.
  - Stage B float similarities in `src/interviewer/matcher.py` were only rounded after the `best_sem_score` comparison loop, and `INTERVIEWER_WORKERS` could not be explicitly pinned for `1` vs `4` worker verification.
- **Changes**:
  - Enforced strict `Author`/`Not Author`/skill invariants in `src/interviewer/validate.py` (downgrading violations to `Inconclusive` with an explicit summary note, and explaining every null skill level in `summary`), and required at least one non-null skill level before assigning `Author` in `src/interviewer/report.py`.
  - Rounded intermediate Stage B similarities (`raw_cos`, `calibrated`, `concept_sim`, `ngram_sim`, `rule_sem`, `combined`) to 4 decimals before comparisons in `src/interviewer/matcher.py`.
  - Added `INTERVIEWER_WORKERS` support in `src/interviewer/repo.py` and reversed-order `rank` comparison in `eval/ci.py`.
- **After**:
  - `tests/test_f5_f6_invariants_determinism.py`: **7/7 passed** (all `Author`/`Not Author`/null-skill invariant tests + byte-identical SHA-256 across 3 runs with `INTERVIEWER_WORKERS=1` vs `INTERVIEWER_WORKERS=4` and `PYTHONHASHSEED=0`).
  - Starter-kit harness check: **12/12 runs passed** (`6` candidates × `copilot` & `ai_only`), `check` passed on all 12, `repro` passed on `candidate_01` & `candidate_04`, and `rank` produced identical `ranking.json` in forward and reversed candidate order.

### Step 4 (F7): Reproducible Docker Packaging, Hash-Locked Dependencies & Clean Context
- **Before**:
  - No `.gitignore`; `.dockerignore` allowed `models/**/.cache/`, `eval/`, `tests/`, `docs/` into Docker build context; `models/bge-small-en-v1.5/.cache` was still present on disk.
  - `requirements.lock` listed only 8 unhashed direct packages; `Dockerfile` had an unverified `# Production-grade` comment and did not check `SHA256SUMS` at build time.
- **Changes**:
  - Removed `models/bge-small-en-v1.5/.cache`, added `.gitignore`, tightened `.dockerignore` to exclude caches, `eval/`, `tests/`, `docs/`, `.git/`, and test artifacts.
  - Generated 31-package transitive Linux Python 3.11 (`x86_64` + `aarch64`) `--require-hashes` lockfile in `requirements.lock`.
  - Updated `Dockerfile` to install dependencies with `--require-hashes`, verify `models/bge-small-en-v1.5/SHA256SUMS` at build time, and removed the `# Production-grade` wording.
  - Updated `src/interviewer/model.py` to log verified ONNX SHA-256 digest once to `stderr` at model load and `eval/profile.py` to record CPU count, arch, image size, and EOF exit time in `LATENCY.md`.
- **After**:
  - Clean Docker build context (`35.13 MB`); image built cleanly (`713.34 MB`).
  - Container EOF exit time: **`288.39 ms`** (`< 10,000 ms`, empty `stdout`).
  - All **12 offline `--network none` harness runs** + `check` + `rank` passed inside Docker.
  - In-container `LATENCY.md`: backend `onnx_bge_small_en_v1.5_q8`, peak RSS `163.89 MB`, `start` max `215.9 ms`, `record` max `27.5 ms`, `suggest` max `2.24 ms`, `report` max `9.4 ms`, `rank` `0.47 ms`.

### Step 5 (F8, 3.1, 3.2, 3.3, 3.5): Config, Git/Path Hardening, Budgets, Logging & Coverage Gate
- **Before**:
  - No centralized config/version module; `git` invocations lacked `-c core.hooksPath=/dev/null -c protocol.allow=never -c core.fsmonitor=false -c core.pager=cat` and timeouts; no file count/size caps on repo scanning; empty degraded repos triggered `IndexError` in `questions.py`; no structured non-PII stderr event logging; no `>= 85%` coverage gate.
- **Changes**:
  - Created `src/interviewer/config.py` (`__version__="1.0.0"`, `SCHEMA_VERSION="1.0"`, hardened git flags, `MAX_FILES_PER_REPO=5000`, `MAX_FILE_BYTES=2 MiB`, `MAX_TOTAL_REPO_BYTES=50 MiB`, `START_TIME_BUDGET_S=480.0`, `METHOD_TIME_BUDGET_S=15.0`, threshold constants, symlink/traversal-safe `safe_read_host_file()`, PII-scrubbing `log_structured_event()`).
  - Hardened git calls & size/path/symlink bounds in `src/interviewer/ingest.py` and `src/interviewer/repo.py`, added per-repo failure isolation and start-budget deadline degradation, and guarded empty/degraded profile indexing in `src/interviewer/questions.py`.
  - Wired non-PII structured JSON logging and method timing watchdogs in `src/interviewer/adapter.py` and `src/interviewer/session.py`, and shared rank weights from `config.py`.
  - Added `tests/test_f8_hardening_and_modules.py` with Hypothesis property tests, symlink/path-traversal rejection, corrupt ONNX fallback, 0-second start budget degradation, malformed/out-of-order RPC fuzzing, and stderr PII grep checks.
- **After**:
  - Full unit test suite: **37/37 passed**.
  - Coverage gate (`coverage run --source=src/interviewer -m unittest discover -s tests`): **86% total statement coverage** (`>= 85%` gate passed).

### Step 6 (F4, 3.4, 3.6, 3.7, 3.8): Red-Team Upgrades, CI/Lint/Typing, Unseen Fixtures & Ranking Suite
- **Before**:
  - `eval/redteam.py` lacked `--no-llm` replay mode and ranked `hardest_question_families` by raw failure count without denominator/rates.
  - `mypy` reported 49 type issues across 7 files, `ruff` reported 20 lint issues, `questions.py` had unquoted test-list formatting and trailing period on class trace ladders, and there were no unseen multi-language fixtures or dedicated 8-case ranking regression suite.
- **Changes**:
  - Added `--no-llm` / `--save-fixtures` replay, per-family breakdown (`asked`, `strong`, `partial`, `vague`, `wrong`, `no_content`, `non_positive_rate`), and failure-rate ranking in `eval/redteam.py`; captured real `qwen2.5:3b` responses in `eval/redteam_fixtures.json` (`0 Author` across both `full_repo` and `readme_only` live Ollama runs, triggering `9` ladder follow-ups and `2-3` cross-turn signals).
  - Fixed all lint and static type issues across all 21 source files; added `pyproject.toml` and `.github/workflows/ci.yml`.
  - Fixed `questions.py` symbol-kind trace phrasing (`?` termination, class naming) and quoted test-name formatting.
  - Added `tests/test_36_unseen_and_quality.py` (unseen `sqlite-ledger` + `worker-queue` genuine/generic/copied fixtures + question quality audit) and `tests/test_38_ranking_regression.py` (8-case ranking regression suite).
- **After**:
  - `ruff check src/interviewer copilot.py`: **0 errors**; `mypy src/interviewer copilot.py`: **0 errors across 21 source files**.
  - Live Ollama `qwen2.5:3b` red-team (`candidate_01`, `candidate_04`): `readme_only` `0/2 Author` (`2 Inconclusive`), `full_repo` `0/2 Author` (`2 Inconclusive`), saved to `eval/redteam_fixtures.json`.
  - `tests/test_36_unseen_and_quality.py` & `tests/test_38_ranking_regression.py`: **all passed**.

### Step 7 (F9): Brief Summary Polish, Duplicate Removal & Hint Parity
- **Before**:
  - `src/interviewer/plan.py` padded brief summaries by repeating the same quarantine line up to 3 times (`while len(summary_lines) < 8`) and printed internal shorthand (`build=success`, `Relevance score 14.70`); `answer_key_hint` was omitted in `ai_only` mode.
- **Changes**:
  - Deduplicated summary lines in `src/interviewer/plan.py`, rewrote internal shorthand into plain interviewer language, and exposed `answer_key_hint` in `src/interviewer/session.py` for both `copilot` and `ai_only` modes when `key_glosses` exist.
- **After**:
  - Verified zero duplicate summary lines, plain wording, and `answer_key_hint` presence in both modes; verified full CI, Docker `--network none` harness suite, and clean folder sync.






