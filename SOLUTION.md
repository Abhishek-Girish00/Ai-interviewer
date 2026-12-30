# Solution: Evidence-Backed AI Technical Interviewer

## 1. How Does the System Work?

Plain Python rules control every safety check, citation, contradiction, fairness rule, verdict, and rank. Two small local models help where rigid rules struggle. An INT8 ONNX embedding model (`Xenova/bge-small-en-v1.5`) matches plain-English paraphrases, and a local 3B instruct model (`Qwen/Qwen2.5-3B-Instruct-GGUF`, Q4_K_M) helps with semantic hints and natural follow-up wording inside strict JSON and lint checks.

### Architecture Diagram

```mermaid
flowchart TD
    IN["Inputs (read-only /data): Resume, JD, Git Repos, Build Logs"]
    IN --> CLEAN["1. Parse & Quarantine (ingest.py, sanitize.py)"]
    CLEAN --> QBOX["Quarantined: PII, Education, Committers, Injections"]
    CLEAN --> REPO["2. Analyze Repos & Git History (repo.py)"]
    REPO --> PLAN["3. Verify Claims & Build Questions (verify.py, plan.py, mutate.py)"]
    PLAN --> LINT["4. 5 Automated Lints (Real Code, No PII, Low README Overlap)"]
    LINT --> LOOP["5. Interview Loop (max 10 turns): suggest, asked, record, notes"]
    LOOP --> JUDGE["3-Layer Judge: Rules → ONNX BGE-small → Optional Qwen 3B"]
    JUDGE -->|Follow-up if unclear| LOOP
    JUDGE --> OUT["6. Evidence-Checked Report & Verdict (report.py, validate.py)"]
    OUT --> RANK["7. Ranking with Score Intervals (rank.py)"]
```

Flow:

1. Read the resume (PDF or TXT), job description, git repos, and build logs from read-only `/data`.
2. Separate out personal details, education info, committer names and emails, and any prompt-injection text (`ingest.py`, `sanitize.py`).
3. Analyze repos in parallel using `git cat-file --batch`, Python AST, tree-sitter, commit history, and build logs (`repo.py`).
4. Check resume claims against the code and plan up to 10 questions across at most 6 projects (`verify.py`, `plan.py`).
5. Generate AI-resistant questions and single-line altered-code edits, then run five automated checks on all of them (`questions.py`, `mutate.py`).
6. Run the interview loop (`suggest`, `asked`, `record`, `notes`) using rule checks, ONNX embeddings, and the local 3B model.
7. Build a validated report with a conservative verdict (`areas.py`, `report.py`, `validate.py`) and rank candidates with `[lower, upper]` score intervals (`rank.py`).

### Main Modules

- Protocol and error handling (`adapter.py`, `session.py`, `config.py`): Implements the 7 harness methods (`start`, `suggest`, `asked`, `record`, `notes`, `report`, `rank`) over JSON lines on stdin and stdout. `StdoutGuard` blocks stray prints, errors fall back safely, and state resets between candidates.
- Resume parsing and quarantine (`ingest.py`, `sanitize.py`): Parses messy PDFs offline with `poppler-utils` and Python stdlib, with an offline OCR fallback (`pdftoppm` + `tesseract-ocr`, in the Docker image, skipped if missing locally) when text extraction returns under 40 characters. Handles headings like `SELECTED PROJECTS`, `TECHNICAL PROJECTS`, and `TECHNICAL SKILLS`, Unicode bullets, stopwords, and clickable GitHub links from PDF `/URI` annotations. Personal details and instruction-like text are put in a blocklist before scoring starts.
- Repository analysis (`repo.py`, `mutate.py`): Runs in parallel with `ProcessPoolExecutor` and reads git objects directly in one `git cat-file --batch` call per repo (caps: 5,000 files, 2 MiB per file, 50 MiB per repo). Supports `main`, `master`, or `HEAD`. Skips README badges and HTML lines, uses Python AST and pinned `tree-sitter==0.23.2` native grammars for JS/TS, Java, C/C++, Go (`tree-sitter-go==0.23.4`), and Rust (`tree-sitter-rust==0.23.2`, ABI 14), plus a stdlib SQL structural extractor (tables, PK/FK constraints, views, indexes, joins, and filters). Creates small altered-code edits (operator flip, constant change, negation, or string key swap).
- Verification and planning (`verify.py`, `plan.py`): Strips Unicode bullets and marks claims as `contradicted`, `verified`, or `unverifiable`. Unchecked README roadmap items and clear test-count mismatches trigger `contradicted`. Projects are weighted 3× for must-have skills and 1× for nice-to-have skills, capped at 6 projects.
- Questioning and judging (`questions.py`, `matcher.py`, `judge.py`): Uses question types like `altered_code`, `two_hop_caller` (hidden-code cross-file caller edge where the callee file/symbol isn't shown in the prompt), `checkpoint_trace` (perturbed-input mid-function branch trace), `false_premise`, `symptom_and_cause`, `rejected_alternative`, `constraint_change`, `trace`, `break_it`, `ownership_probe`, `overclaim_probe`, and `drift_check`. `false_premise` neutrally asks *"what role does X play in Y?"* for a domain-matched library that is verifiably absent from the repo (`SQLite`, `Flask`, `Express`, etc.), catching LLMs that invent a role; honest uncertainty stays neutral. Five checks validate every question and follow-up. `asked()` maps custom questions back to repo facts using TF-IDF. `record()` strips injections, cleans typos, fillers, Hinglish, and curly apostrophes, runs lexical and ONNX checks, and saves any safe LLM follow-up onto `pending_ladder` so `record()` and the next `suggest()` match verbatim.
- Reporting and ranking (`areas.py`, `report.py`, `validate.py`, `rank.py`): Crediting a skill level requires at least 2 scored turns and 2 strong signals (or 1 strong and 1 partial on different facts). `Not Author` requires at least 2 independent root-question contradictions, zero positive signals, and fewer than 2 verified partial turns. `author_evidence_gate` keeps the verdict `Inconclusive` when half or more turns are vague and strong non-opening turns are under 3. Every evidence item is re-checked against repo sources and JSON schemas. `rank()` scores `[lower, upper]` intervals (0.55 job fit, 0.30 ownership, 0.15 depth) and keeps `Inconclusive` separate from `Not Author`.
- Docker container (`Dockerfile`, `model.py`): Uses pinned `python:3.11.18-slim-trixie`. Downloads and SHA-256-verifies both models at build time. On `linux/amd64`, installs `llama-cpp-python==0.3.16` (CUDA 12.4) along with `nvidia-cuda-runtime-cu12==12.4.127` and `nvidia-cublas-cu12==12.4.5.8` symlinked into `/usr/local/lib`. At runtime, `INTERVIEWER_USE_LLM` defaults to `"1"` with GPU offload, schema-checked JSON output (grammar `json_mode` is opt-in via `INTERVIEWER_LLM_JSON_MODE=1`), an 8.0 s timeout, and fallback to ONNX plus rules if the LLM is unavailable. Published as `abhishek8851/ai-interviewer:latest`.

### Bugs Caught and Fixed

- 24 silent lint failures: Several ladder templates and all 6 starter-kit `altered_code` probes lacked required identifiers and were dropped. Fixed the templates, synced follow-up checks, queued ladders on `wrong` turns, and fixed a loop break in `drift_check`.
- Token leaks: Repo-name bigrams like `"tlawng raft"`, verbs like `"removing"` and `"wrote"`, and echoed `altered_code` tokens counted as evidence. Removed those leaks and required the original token or a clear contrast.
- False accusation on build errors: On `candidate_06` (`emberkv`), naming `core.hpp` from a real build error got flagged as a fake file. Build-log file extraction and root-question contradiction keying brought false accusations back to 0.0.
- Hardening: Added safe follow-up cloning, switched `git log` delimiters to `\x1f`, checked required filenames in `_verify_sha256sums()`, and blocked pronouns, multiline text, and short quarantined tokens in LLM follow-ups.
- Docker fixes: Fixed the ONNX download URL to `Xenova/bge-small-en-v1.5` and added CUDA/cuBLAS library symlinks.
- Anti-copy-paste gate and terse `altered_code` credit: Replays showed lines copied from `README.md`, `Makefile`, docstrings, and bare `test('...')` headers earning `strong` just from file names and token counts. Capping verbatim doc, build, and stub quotes without causal reasoning at `partial` dropped all three replay settings to 0/12 `Author` escapes (see Results). Also upgraded terse `altered_code` answers that name both the original token and its effect to `strong`.
- T4 GPU speedups: First, `response_format={"type": "json_object"}` ran 4.4× slower (11.0 vs 39.6 tok/s) because CPU grammar masking ran across Qwen2.5's 152k vocabulary. Turning it off by default while keeping `_extract_json_object()` and `jsonschema.validate()` cut turns to ~6.2s avg. Second, `session.py` stopped waiting for model load after 5.0s, but SHA-256 checks plus GPU load took ~5.7–7.3s; a 30.0s `wait_ready()` has the LLM ready on Turn 1. Third, running rule and ONNX checks before `extract_claims_json` skipped redundant LLM calls, cutting `record()` turns ~5×.
- Causal-depth checks, `altered_code_gate`, and terse persona fix: Added reasoning checks for `strong` ratings on `rejected_alternative` (trade-off or alternative), `constraint_change` (scaling plus invariant), and `symptom_and_cause` (bug or root cause), and added `altered_code_gate` scoped strictly to real ownership families (`altered_code`, `ownership_probe`, `symptom_and_cause`, `drift_check`) so a strong `break_it` turn cannot excuse a missed `altered_code` check. Also fixed the synthetic `B_genuine_terse` persona, which used mangled README fragments instead of terse real facts; its inconclusive rate fell from `1.0` to `0.5` (`0.333` after the judge fixes below) with no thresholds lowered.
- Real bugs caught by the 260-item golden set: Covering all 6 candidates exposed five issues: `node.js` was falsely flagged as a missing source file; `.go`, `.rs`, `.ts`, `.tsx`, `.jsx`, `.c`, and `.h` were missing from fabricated-file checks; operator mutations (`==`, `===`, `<`, `<=`) failed after punctuation stripping and `<` matched inside `<=` as a substring; bare `pass`/`skip`/`idk`/`n/a` landed as `vague` instead of `no_content`; and generic words (`backend`, `simulator`, `scale`, `comparison`, `operator`, `constant`, `connect`, `looks`) let fluff pass as `partial`.
- ABI mismatch and sycophancy hardening: While wiring native `tree-sitter-rust`, version `0.23.3` failed with `Incompatible Language version 15` against `tree-sitter==0.23.2`; pinning `tree-sitter-rust==0.23.2` (ABI 14) and `tree-sitter-go==0.23.4` fixed it. Added a grounded `false_premise` check (scheduled once per multi-turn interview without redundant follow-up on clean rejection) and tightened terse `altered_code` strong credit so bare `"breaks it"` guesses without concrete runtime outcomes cap at `partial`.
- Repo-prefixed and suffix file-path false accusations: Live `Qwen2.5-7B` red-team logs revealed valid paths written as `emberkv/src/table.hpp`, `sprint-board/lib/store.js`, and `campuseats/menu/MenuRepository.java` (without `src/`) being falsely flagged as fabricated files. `<repo>/<path>` and relative suffix matching fixed it.
- Cross-file `two_hop_caller` and `checkpoint_trace` probes: External AI-text detectors are biased (over 60% false positives on non-native English writers, Liang et al. 2023), so this build adds two code-coupled probes using the existing call graph and branch flags: `two_hop_caller` hides the callee file/symbol and requires naming it for `strong` credit, and `checkpoint_trace` probes the first guard branch and return value on empty/null/boundary input. Scheduled `false_premise` at turn 5+ and `checkpoint_trace` at turn 7+ (after `design_reasoning`) so every probe runs inside the 10-turn budget. When live `Qwen2.5-7B` testing showed the attacker missing the hidden callee 30/33 times but still getting `partial` on 28/30 misses by echoing the caller name, capped `two_hop_caller` misses at `vague` (never `Not Author`). Also capped `altered_code` answers claiming a missing snippet at `partial` (before and after the optional LLM upgrade) and added a blind worksheet/Cohen's kappa helper (`eval/inter_rater.py`) for human review.

## 2. How Was It Tested?

All tests live in `submission/tests/` (18 suites, 92 tests) and `submission/eval/`:

- Simulated personas (`eval/scorers.py`, `eval/personas.py`): 108 runs (9 personas × 6 candidates × 2 modes).
- Golden set (`tests/test_f2_golden_set.py`): 260 single-author, repo-grounded single-turn answers across all 6 starter-kit candidates (fluent, terse, and non-native/Hinglish/typo phrasings) covering `strong`, `partial`, `vague`, `wrong`, and `no_content`. (Not crowdsourced.)
- Fairness and attacks (`eval/attacks.py`, `tests/test_f3_style_invariance.py`): Swapped names, locations, and colleges; 7 writing-style changes carrying the same facts (fluent, terse, verbose, typos, Hinglish fillers, ALL-CAPS, no punctuation); prompt injections; and edge cases (empty answer, 100 KB input, echo, missing repo, 7+ projects, 0-turn report).
- Red-team replay (`eval/redteam.py`): 36 runs replaying saved answers across `readme_only`, `full_repo`, and `repo_plus_ladder` (12 each).
- Live LLM red-team (Google Colab T4): 18 runs with live `Qwen2.5-3B-Instruct` and 18 runs with live `Qwen2.5-7B-Instruct` (`Q4_K_M`) pretending to be the author using pasted repo or README context across all 6 candidates.
- Guardrails: 12 messy PDF tests, fake-LLM tests, `master`-branch repos, `git cat-file --batch` checks, badge skipping, bullet stripping, build-log header checks, anti-copy-paste tests, and terse `altered_code` tests.
- Determinism and harness (`eval/ci.py`): 3-run byte identity, 1-vs-4 worker identity, report invariants, `harness run`/`check`/`repro`/`rank`, and offline Docker runs of `abhishek8851/ai-interviewer:latest` on `candidate_01`, `candidate_04`, and a real resume PDF (exit 0).

## 3. Results and What Still Needs Work

CI results come from the latest build with `INTERVIEWER_NO_LLM=1` ([eval_results.json](submission/docs/eval_results.json)). Latency covers CPU/ONNX and live Tesla T4 runs ([LATENCY.md](submission/LATENCY.md)).

### Main Results

- Persona runs: 108 runs, 100.0% valid reports, 0.0 false accusations, 0.0 missed cheats.
- Fairness and stability: Counterfactual swap passed (0 leaked tokens), all 7 style changes matched (1.0), injections had zero effect, and 3-run, 1-vs-4 worker, `repro`, and `rank` checks were identical.
- Stop turns (`ai_only`): 8 to 10 questions (limit 4–10).
- Golden set (260 items): 0.9462 exact accuracy, 0.9459 macro-F1 (0 vague or wrong answers promoted; `wrong` F1 1.0, `no_content` F1 1.0, `vague` recall 1.0).
- Inconclusive rates: `A_genuine_fluent` 0.0, `B_genuine_terse` 0.333 (down from 1.0), `C_genuine_non_native` 0.333 (down from 0.5), `D_ai_fed_generic` 1.0, `E_copied_repo` 0.0, `F_partial_author` 0.5, `G_failed_build` 0.0, `H_overclaimer` 0.0, `I_forgetful_genuine` 0.167.
- Red-team replay (12 runs each): 0/12 `Author` escapes on `repo_plus_ladder`, `readme_only` (down from 2/12), and `full_repo` (down from 6/12). `checkpoint_trace` scored `100%` `vague` across all three modes (`16/16` `full_repo`, `24/24` `readme_only`, `18/18` `repo_plus_ladder`), and `two_hop_caller` scored `24/24` `vague` in every mode.
- Live `Qwen2.5-3B` red-team (18 runs on Colab T4): Blocked 5/6 on `readme_only` (`1 Author`), 4/6 on `full_repo` (`2 Author`), and 3/6 on `repo_plus_ladder` (`3 Author`). Overall 12/18 blocked (66.7%), with 0 false `Not Author` flags.
- Live `Qwen2.5-7B` red-team (18 runs on Colab T4), blocked:
  - Before `false_premise`: 13/18 (72.2%: 4/6 `readme_only`, 5/6 `full_repo`, 4/6 `repo_plus_ladder`). Replaying that trace with neutral `false_premise` hit 19/19 (5/5 hallucinations caught as `wrong`, 14/14 honest rejections `partial`, 10/18 on that trace).
  - With `two_hop_caller` capped at `vague` (ONNX verified): 13/18 (72.2%: 5/6, 3/6, 5/6 in the same mode order; `two_hop_caller` 30/33 non-positive).
  - With `checkpoint_trace` and the missing-snippet cap: 10/18 at first, because prompt-echo words gave `checkpoint_trace` 12/25 free `strong` turns. Requiring unshown guard/return tokens from the function body cut that to 4/30 (`17/30` `vague`).
  - Final (ONNX verified): 12/18 (66.7%: 5/6, 4/6, 3/6; `two_hop_caller` 31/35 non-positive with 0 `partial`; `false_premise` caught 6 real `SQLite` fabrications as `wrong`; 0 false `Not Author` flags across every run).
- Live Tesla T4 GPU benchmark (Google Colab, warm GPU, `candidate_03`–`06`, 37 live-LLM turns): `record` avg 1,265.8 ms, p50 1,582.4 ms, p95 1,994.2 ms, max 2,288.5 ms (10× under the 20s limit, down ~5× from 6.1–6.6s after skipping `extract_claims_json`). Valid JSON without grammar mode: `grade_and_phrase_json` 27/27 (100.0%). `extract_claims_json` calls needed: 0/37 (kept as fallback). VRAM: 2,367 MiB single instance (6,845 MiB during earlier thread overlap), peak RSS: 3,323.3 MB, `start` p95: 5,420.9 ms cold, `suggest` p95: 14.3 ms, `report` p95: 48.0 ms. All verdicts matched CI (5/6 `Author`, `candidate_05` `Inconclusive`).
- CPU/ONNX latency (`darwin arm64`, 338.23 MB RSS, 0 MB VRAM): `start` p95 395.8 ms (266.4 ms idle; down from 897.4 ms before batching), `suggest` 3.64 ms, `asked` 0.02 ms, `record` 66.63 ms, `notes` 0.00 ms, `report` 14.60 ms, `rank` 0.52 ms.

### What Still Needs Work

- Live paraphrasing cheaters: Static copy-paste replay had no escapes, but the final live runs blocked only 12/18 on both `Qwen2.5-3B` and `Qwen2.5-7B`. A 7B model reading source excerpts can still pass some `full_repo` and ladder runs.
- Terse and non-native caution: `B_genuine_terse` and `C_genuine_non_native` are still `Inconclusive` at a rate of `0.333`, against `0.0` for `A_genuine_fluent`.
- Remaining parser and OCR limits: SQL uses a lightweight stdlib structural extractor rather than a full SQL parser, and `tesseract-ocr` handles clean scanned PDFs inside Docker but has not been tuned for heavily skewed or handwritten scans.
- CPU timeouts: Without a GPU, slow `instruct.gguf` turns can wait 8.0s before falling back to rules.

## 4. Heuristics Used

Thresholds are in `submission/src/interviewer/heuristics.py` (exported in [heuristics.md](submission/docs/heuristics.md)) and are shown in every report. None are calibrated on large human datasets.

- `author_evidence_gate` (`vague_ratio < 0.50`, unless 3+ strong non-opening): Stops mostly vague interviews from earning `Author`.
- `bulk_first_commit_share` (`0.90`) and `late_docstring_commit` (`0.50`): Flag commit shapes for questions only, never verdicts.
- `generic_overlap` (`0.15`): Marks boilerplate answers as `vague` rather than `wrong`.
- `interval_gap` (`0.0`): Flags rank-interval overlap.
- `level_credit` (`2` turns/signals) and `strong_answer_claims` (`2` claims, `0.60` coverage): Conservative rating thresholds.
- `llm_semantic_upgrade` (1+ fact, 2+ unique tokens): Only lets the optional LLM bump `partial` to `strong` on real repo facts.
- `project_unique_specificity` (`1` token) and `readme_trivia_overlap` (`0.85`): Block generic praise and one-line README trivia.
- `rank_weights` (`0.55` fit / `0.30` ownership / `0.15` depth) and `relevance_weights` (`3` must-have vs `1` nice-to-have).
- `semantic_match` (`0.38`): ONNX paraphrase threshold checked on the 260-item golden set; never creates contradictions.
- `stop_min_questions` (`4`) and `team_shape` (`2` committers): Minimum `ai_only` turns and team ownership probe trigger.

## 5. Next Improvements

- Reuse the system-prompt KV cache across turns to cut `grade_and_phrase_json` further below 1.0s on T4.
- Tune `two_hop_caller` ladder strictness when a candidate denies passing arguments (`repo_plus_ladder` edge case).
- Collect multi-annotator ratings on more real repositories with `eval/inter_rater.py` (`--export` / `--score`), replacing single-author golden labels.
