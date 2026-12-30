# Solution Notes: Evidence-Backed AI Technical Interviewer

## Big Picture

The whole design is built around one rule: **plain Python rules make every decision**, and small local models only help where rigid string matching falls short. That keeps verdicts conservative, deterministic, and easy to audit.

- **Rules** handle quarantine, citations, contradictions, verdicts, stopping, and ranking.
- **ONNX embedder** (`Xenova/bge-small-en-v1.5`, INT8 on CPU) catches plain-English paraphrases.
- **Local 3B model** (`Qwen/Qwen2.5-3B-Instruct-GGUF`, Q4_K_M on GPU) only helps with semantic hints and follow-up phrasing inside strict JSON checks. If the GPU isn't there or it times out (8s), it falls back to ONNX + rules.

## How It Runs

```mermaid
flowchart TD
    IN["Inputs (read-only /data): Resume, JD, Git Repos, Build Logs"]
    IN --> CLEAN["1. Parse & Quarantine (ingest.py, sanitize.py)"]
    CLEAN --> QBOX["Blocked: PII, Education, Committers, Injections"]
    CLEAN --> REPO["2. Analyze Repos & Git History (repo.py)"]
    REPO --> PLAN["3. Verify Claims & Build Questions (verify.py, plan.py, mutate.py)"]
    PLAN --> LINT["4. 5 Automated Lints (Real Code, No PII, Low README Overlap)"]
    LINT --> LOOP["5. Interview Loop (max 10 turns): suggest, asked, record, notes"]
    LOOP --> JUDGE["3-Layer Judge: Rules → ONNX BGE-small → Optional Qwen 3B"]
    JUDGE -->|Follow-up if unclear| LOOP
    JUDGE --> OUT["6. Evidence-Checked Report & Verdict (report.py, validate.py)"]
    OUT --> RANK["7. Ranking with Score Intervals (rank.py)"]
```

In plain English:
- **Start (`start()`):** reads resume/JD/repos/build logs from read-only `/data`, strips personal info and prompt injections into a blocklist, scans repos in parallel using `git cat-file --batch`, checks resume claims against the actual code, and builds up to 10 lint-checked questions across at most 6 projects.
- **Repo parsing:** uses Python AST and `tree-sitter==0.23.2` for JS/TS, Java, C/C++, Go (`0.23.4`), and Rust (`0.23.2`), plus a lightweight SQL extractor and an offline OCR fallback (`pdftoppm` + `tesseract-ocr`) for scanned PDFs with under 40 characters of text.
- **Questions I rely on:** `altered_code` (small one-line code edits), `two_hop_caller` (hides the called file/function so the candidate has to actually know it), `checkpoint_trace` (traces the first real guard branch on boundary input), `false_premise` (neutrally asks about an absent library like `SQLite`/`Flask`/`Express` to catch bluffing), plus `symptom_and_cause`, `rejected_alternative`, `constraint_change`, `trace`, `break_it`, `ownership_probe`, and `drift_check`.
- **Two modes & stopping:** works in both `copilot` (human can ask their own questions) and `ai_only` (stops with `question: null` after 4–10 turns).
- **Verdict & ranking:** default is `Inconclusive`. `Not Author` needs at least 2 independent root contradictions and zero positive signals. Every quote and line number is re-verified before output, and `rank()` outputs `[lower, upper]` intervals (`0.55` job fit, `0.30` ownership, `0.15` depth).
- **Packaging:** `python:3.11.18-slim-trixie` pinned by digest, CUDA 12.4 wheel on `linux/amd64`, SHA-256-verified models baked in at build time. Published as `abhishek8851/ai-interviewer:latest`, and `docker build -t submission .` works from both the repo root and `submission/`.

## Main Things I Fixed Along the Way

- **Dropped questions & token leaks:** 24 ladder/altered-code questions were silently failing lint checks because they missed required identifiers, and generic words/repo names were leaking through as "evidence". Tightened templates and token filters.
- **Unfair false accusations:** naming a real file from a build error (`core.hpp`), writing repo-prefixed paths (`emberkv/src/table.hpp`), or mentioning `node.js` all triggered fake-file flags at one point. Fixed all three, bringing false accusations back to `0.0`.
- **Copy-paste & prompt-echo loopholes:**
  - Quotes pasted straight from `README.md`, `Makefile`, docstrings, or test names used to earn `strong`. Capping verbatim quotes without reasoning at `partial` dropped replay escapes to `0/12`.
  - On `two_hop_caller`, repeating the caller name without naming the hidden callee used to get `partial`; now it caps at `vague`.
  - On `checkpoint_trace`, repeating prompt words (`"empty"`, `"null"`, `"return"`) gave free `strong` turns; extracting real hidden guard tokens from the function body dropped `strong` leaks from `12/25` to `4/30`.
  - On `altered_code`, saying *"the code snippet is missing"* and guessing from context now caps at `partial`.
- **T4 GPU speed:** disabling slow CPU-side `json_object` grammar sampling (while keeping schema validation) and skipping redundant `extract_claims_json` calls when rules already matched cut live T4 turn latency by roughly `5×` down to `1.27 s` avg. Raising `wait_ready()` from `5 s` to `30 s` also made sure the GPU model was actually ready on Turn 1.
- **Rust ABI mismatch:** `tree-sitter-rust==0.23.3` crashed against `tree-sitter==0.23.2`, so pinned it to `0.23.2` (ABI 14).
- **No AI-text detectors:** skipped external detectors on purpose since they heavily misflag non-native English writers (over 60% false positives in Liang et al. 2023). Code-grounded questions avoid that bias.

## Testing & Results

All tests are in `submission/tests/` (92 tests, all passing) and `submission/eval/` (`eval/ci.py`). Full outputs are in [eval_results.json](submission/docs/eval_results.json) and [LATENCY.md](submission/LATENCY.md).

- **108 simulated persona runs:** `100.0%` valid reports, `0.0` false accusations, `0.0` missed cheats, stop turns `8–10`.
- **Fairness & determinism:** counterfactual name/college/city swap leaked `0` tokens, all 7 writing styles (fluent, terse, typos, Hinglish, ALL-CAPS, etc.) scored identically (`1.0`), prompt injections had `0` effect, and 3-run + 1-vs-4 worker + `repro` + `rank` outputs were byte-identical.
- **Golden set (260 single-author answers):** `0.9462` accuracy, `0.9459` macro-F1, `0` vague or wrong answers promoted (`wrong` and `no_content` F1 `1.0`).
- **Inconclusive rates:** `A_genuine_fluent` `0.0`, `B_genuine_terse` `0.333`, `C_genuine_non_native` `0.333`, `D_ai_fed_generic` `1.0`, `E_copied_repo` `0.0`, `F_partial_author` `0.5`, `G_failed_build` `0.0`, `H_overclaimer` `0.0`, `I_forgetful_genuine` `0.167`.
- **Red-team replay (12 runs each):** `0/12` `Author` escapes across `readme_only`, `full_repo`, and `repo_plus_ladder`. Both `two_hop_caller` (`24/24`) and `checkpoint_trace` (`16/16`, `24/24`, `18/18`) scored `100%` `vague`.
- **Live LLM red-team on Colab T4 (18 runs each, `0` false `Not Author` flags):**
  - `Qwen2.5-3B`: `12/18` (`66.7%`) blocked.
  - `Qwen2.5-7B` (final 4-probe stack, ONNX verified): `12/18` (`66.7%`) blocked (`readme_only` `5/6`, `full_repo` `4/6`, `repo_plus_ladder` `3/6`). `two_hop_caller` caught `31/35` non-positive (`0` `partial`), `checkpoint_trace` caught `17/30` as `vague`, and `false_premise` caught `6` real `SQLite` hallucinations as `wrong`. Earlier 2-probe and pre-`false_premise` runs hit `13/18` (`72.2%`).
- **Live Tesla T4 latency (`candidate_03`–`06`, 37 warm turns):** `record` avg `1,265.8 ms`, p50 `1,582.4 ms`, p95 `1,994.2 ms`, max `2,288.5 ms` (`10×` under `20 s`), `27/27` (`100%`) valid JSON, `0/37` `extract_claims_json` calls needed, `2,367 MiB` VRAM, `3,323.3 MB` peak RSS, `start` p95 `5,420.9 ms` cold. On CPU/ONNX CI (`start` p95 `268.9 ms`, `record` p95 `48.22 ms`, `rank` `0.40 ms`, `350.2 MB` RSS).

## Heuristics

Every threshold lives in one file (`submission/src/interviewer/heuristics.py`, exported in [heuristics.md](submission/docs/heuristics.md)) and gets printed inside every report. None are claimed as statistically calibrated on large human datasets. Key ones: `author_evidence_gate` (`vague_ratio < 0.50`), `level_credit` (`2` signals), `strong_answer_claims` (`2` claims, `0.60` coverage), `semantic_match` (`0.38`), `readme_trivia_overlap` (`0.85`), `generic_overlap` (`0.15`), `rank_weights` (`0.55/0.30/0.15`), and `team_shape` (`2+` committers). Commit-shape flags (`bulk_first_commit_share 0.90`, `late_docstring_commit 0.50`) only steer questions, never verdicts.

## Honest Gaps & What I'd Do Next

- **Live 7B attackers with full code:** static replay is `0/12`, but a live `Qwen2.5-7B` reading raw source excerpts still slips through roughly `1/3` of runs (`5–6/18`).
- **Cautious on terse/non-native:** `B_genuine_terse` and `C_genuine_non_native` sit at `0.333` `Inconclusive` (never falsely accused, just cautious).
- **Single-author golden set:** the 260 items aren't crowdsourced yet. Added `eval/inter_rater.py` (`--export` / `--score`) so real human raters can calibrate it later.
- **SQL & OCR limits:** SQL extraction is structural (not a full parser), and OCR only handles clean scanned PDFs.
- **CPU fallback speed:** without a GPU, the 3B model can hit the `8.0 s` timeout before falling back to rules.
- **Quick future wins:** reuse the system-prompt KV cache to drop T4 turns under `1 s`, and tighten `two_hop_caller` follow-ups when someone denies passing arguments.
