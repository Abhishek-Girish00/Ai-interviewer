# Research Notes: Evidence-Backed AI Technical Interviewer

## 1. How Projects Are Evaluated Today (and the Gap)

Most hiring teams check candidate projects in four ways, and each misses something important:

- **Resume & GitHub reviews:** engineers skim repos, but with dozens of candidates it usually falls back to reading READMEs and resume bullets.
- **Coding tests:** test problem-solving speed, not whether someone actually built or understands the project they listed.
- **Project walkthroughs:** quality varies a lot by interviewer and favors confident speakers. Sackett et al. (2022) showed structured interviews predict job performance far better (`ρ = 0.42`) than unstructured chats (`ρ = 0.19`).
- **General AI interviewers:** convenient, but they hallucinate file paths, fall for prompt injection, and reward polished phrasing over real knowledge (Zheng et al., 2023; Greshake et al., 2023).

Existing tools cover pieces of this, just not offline verification of a candidate's own repo:
- **HireVue:** structured video interviews and behavioral scoring, not code/git inspection.
- **HackerRank:** integrity checks for new timed tests (MOSS, proctoring, lockdown), not verifying existing resume projects.
- **CodeSignal:** AI interviewers and Cosmo IDE replays, built for cloud assessments rather than offline repo checks.
- **micro1 (Zara):** voice/video screenings from resumes, relies on cloud stacks and cues that can disadvantage nervous speakers.
- **Mercor:** cloud AI screening plus live coding/design rounds, not an open offline reproducible engine.

**The gap:** an offline, reproducible interviewer that checks real code and git history without webcam tracking or blindly trusting an LLM judge.

## 2. Reading the Codebase

For the offline 10-minute `start()` step on read-only `/data`, I compared three options:

- **Full repo into an LLM:** easy to try, but hits context limits and opens a big prompt-injection surface from READMEs and comments. Rejected.
- **Regex-only indexing:** fast, but misses real call graphs and nesting. Kept only as a fallback.
- **AST / tree-sitter + Git history:** gives exact file/line references, call relationships, and commit shapes without executing untrusted code. Chosen.

Practical choices:
- Python AST + pinned `tree-sitter==0.23.2` for JS/TS, Java, C/C++, Go (`0.23.4`), and Rust (`0.23.2`, ABI 14), plus a lightweight stdlib SQL structural extractor.
- One `git cat-file --batch` call per repo with safe git flags (no hooks/protocols/fsmonitor/pagers) and caps of `5,000` files / `2 MiB` per file / `50 MiB` per repo. Batching cut startup p95 latency by `3.4×` (`897.4 ms` → `266.4 ms`).
- Supports `main`, `master`, or `HEAD`. Commit shapes (bulk first commit, late comment-only commits, multiple committers) only guide questions, never verdicts. Author names and emails are stripped out.
- Offline PDF parsing with `poppler-utils` and Python stdlib, plus `pdftoppm` + `tesseract-ocr` OCR fallback when extracted text is under `40` characters.

## 3. Picking Good (AI-Resistant) Questions

Instead of letting an LLM invent open-ended questions, questions come straight from the code, tests, and git history (max 10 per interview across ownership, understanding, design reasoning, and job fit):

- **Altered code (`altered_code`):** changes one small thing in a core function and asks what changed and what breaks. Backed by mutation testing (Jia & Harman, 2011) and Oertel et al. (2026), who found developers catch 11% more mutations and solve them 20% faster on code they wrote themselves.
- **Cross-file caller (`two_hop_caller`):** inspired by hidden-code review interviews (Fowles et al., 2026). Hides the called file/symbol and asks which unshown function a core caller invokes and what breaks on bad input.
- **Checkpoint trace (`checkpoint_trace`):** based on execution-checkpoint benchmarks where LLMs drop sharply without running code (Chen et al., 2026). Asks which branch fires first on empty/null/boundary input and requires real hidden guard/return tokens from the function body.
- **False-premise check (`false_premise`):** neutrally asks *"what role does X play in Y?"* for a library that isn't actually in the repo (`SQLite`, `Flask`, `Express`, etc.) to catch confident bluffing without penalizing honest uncertainty.
- **Core walkthroughs:** `symptom_and_cause` (from fix/revert commits), `rejected_alternative`, `constraint_change` (10× load or restarts), `trace`, `break_it`, `ownership_probe` (team repos with 2+ committers), and `drift_check` (cross-turn consistency).

Every question and follow-up passes 5 automated lints (real code refs, no PII/quarantined text, length cap, README overlap `< 0.85`, keeps target identifiers).

## 4. Judging Answers (Offline, T4 GPU, 20 s/turn)

Options considered:
- **Rules only:** fast and deterministic, but misses plain-English paraphrases. Kept as layer 1 and final authority.
- **Small embedding model:** catches paraphrases fast on CPU with tiny RAM. Kept as layer 2.
- **Large LLM (7B–14B) as primary judge:** too slow on a T4 and still vulnerable to verbosity bias (Zheng et al., 2023), hallucinations, and prompt injection. Rejected.
- **Hybrid (rules + ONNX + small 3B LLM):** rules own fairness, quarantine, citations, contradictions, and verdicts; the 3B model only helps with semantic hints and follow-up wording inside strict JSON checks. Chosen.

Models used:
- **`Xenova/bge-small-en-v1.5`** (INT8 ONNX on CPU, `33.4M` params, MIT license).
- **`Qwen/Qwen2.5-3B-Instruct-GGUF`** (`Q4_K_M`, `~2.1 GB`, `qwen-research` license) via `llama-cpp-python==0.3.16` with CUDA 12.4 offload.

Things I deliberately skipped:
- **External AI-text detectors (`HC3`, `RAID`, `AICD Bench`):** skipped on purpose. Across 7 detectors, Liang et al. (2023) found a `61.22%` average false-positive rate on non-native English essays (`97.80%` flagged by at least one), and RAID (2024) / AICD Bench (2026) show heavy drops under paraphrases and newer models. Code-coupled probes don't have that bias.
- **Online self-learning:** skipped so results stay reproducible and can't be poisoned by malicious repos or answers.
- **C++ rewrite / POSIX shared memory:** unnecessary; heavy parsing/inference already runs in C/C++, messages are only `1–10 KB`, and Docker defaults `/dev/shm` to `64 MB`.

Quick snapshot of what the experiments showed:
- Offline CI (`92/92` tests, `108` persona runs): `100%` valid reports, `0.0` false accusations, `0.0` missed cheats, `0.9462` acc / `0.9459` macro-F1 on the `260`-item single-author golden set, `0/12` static replay escapes across all 3 modes.
- Live Colab T4 red-team (`18` runs each, `0` false `Not Author` flags): `Qwen2.5-3B` blocked `12/18` (`66.7%`); `Qwen2.5-7B` blocked `12/18` (`66.7%`) on the final 4-probe stack with ONNX verified (`two_hop_caller` `31/35` non-positive, `checkpoint_trace` `17/30` `vague`, `false_premise` `6` caught `wrong`), and `13/18` (`72.2%`) on earlier 2-probe / pre-`false_premise` runs.
- Live Tesla T4 efficiency (`candidate_03`–`06`, warm GPU): `record` avg `1,265.8 ms`, p95 `1,994.2 ms` (`10×` under `20 s`), `27/27` (`100%`) valid JSON, `2,367 MiB` VRAM, `3,323.3 MB` peak RSS.

## 5. Optional Bonus: Public GitHub Sourcing

`submission/bonus/sourcing.py` runs completely separately from the offline interview:
- Rejects vague job descriptions unless they have at least 4 concrete signals (skills, tools, seniority, domain) and at least 1 named skill.
- Searches **public GitHub repositories only** when network access is allowed, following GitHub REST API limits (`2026-03-10`: `60` req/hr unauthenticated, `5,000`/hr authenticated, `100` concurrent, `900` pts/min) with 403/429 handling. Never scrapes private data or scores follower counts/bios.

## 6. References

### Papers
- Sackett, P. R., Zhang, C., Berry, C. M., & Lievens, F. (2022). *Revisiting meta-analytic estimates of validity in personnel selection.* J. Applied Psychology. https://doi.org/10.1037/apl0000994
- Zheng, L., et al. (2023). *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena.* https://arxiv.org/abs/2306.05685
- Greshake, K., et al. (2023). *Not what you've signed up for: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection.* https://arxiv.org/abs/2302.12173
- Jia, Y., & Harman, M. (2011). *An Analysis and Survey of the Development of Mutation Testing.* IEEE TSE. https://doi.org/10.1109/TSE.2010.62
- Liang, W., et al. (2023). *GPT detectors are biased against non-native English writers.* Patterns. https://arxiv.org/abs/2304.02819
- Dugan, L., et al. (2024). *RAID: A Shared Benchmark for Robust Evaluation of Machine-Generated Text Detectors.* ACL 2024. https://arxiv.org/abs/2405.07940
- Oertel, J., Klünder, J., & Hebig, R. (2026). *The Comprehension Gap in LLM-Assisted Software Development: An Experiment.* https://arxiv.org/abs/2611.24216
- Fowles, P., et al. (2026). *Allowing Generative AI in CS1 with Code Review Interviews and a Flipped Classroom.* https://arxiv.org/abs/2605.21374
- Chen, X., et al. (2026). *Evaluating Exact Output and Checkpoint-State Prediction in Real Programs.* https://arxiv.org/abs/2610.11889
- Orel, D., et al. (2026). *AICD Bench: A Challenging Benchmark for AI-Generated Code Detection.* https://arxiv.org/abs/2602.02079

### Platforms & Docs
- HireVue: https://www.hirevue.com | HackerRank: https://www.hackerrank.com | CodeSignal: https://codesignal.com | micro1: https://micro1.ai | Mercor: https://www.mercor.com
- BGE-small-en-v1.5: https://huggingface.co/BAAI/bge-small-en-v1.5 | Xenova ONNX: https://huggingface.co/Xenova/bge-small-en-v1.5
- Qwen2.5-3B-Instruct-GGUF: https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF
- llama.cpp: https://github.com/ggml-org/llama.cpp | Tree-sitter: https://tree-sitter.github.io/tree-sitter/
- GitHub API Rate Limits: https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api
