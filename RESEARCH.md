# Research — Evidence-Backed AI Technical Interviewer

## 1. How Are Projects Evaluated Today?

Hiring teams generally use four methods to evaluate candidate projects:

- Resume and GitHub reviews: Engineers inspect code, architecture, and commit history. However, reviewing every repository takes time, so evaluations often fall back to READMEs and resume descriptions.
- Coding tests: These measure problem-solving skills, but they don't show whether candidates actually understand or built the projects they list.
- Project walkthroughs: Interviewers ask candidates to explain their work. The quality depends heavily on the interviewer and can favour confident speakers. Sackett et al. (2022) showed that once range-restriction overestimates are corrected, structured interviews are the strongest single predictor of job performance (`ρ = 0.42`), while unstructured ones fall to `ρ = 0.19`.
- AI interviewers: General-purpose LLMs are convenient, but they can hallucinate file paths, fall for prompt injection, and reward polished answers over real knowledge. Zheng et al. (2023) documented position, verbosity, and self-enhancement biases in LLM judges, and Greshake et al. (2023) showed how untrusted text inside files can hijack models through indirect prompt injection.

Existing platforms solve parts of this, though none focus on offline verification of a candidate's own repositories:

- HireVue: Good at structured video interviews and AI competency summaries, but focuses on behavioural and general Q&A rather than inspecting code or git history.
- HackerRank: Strong integrity checks for new timed tests (MOSS similarity, proctoring, lockdown mode), not verifying authorship of existing resume projects.
- CodeSignal: Offers AI interviewers and Cosmo, an in-IDE assistant with session replays. Built for cloud tasks rather than offline repository checks.
- micro1 (Zara): Runs conversational voice and video screenings from resumes, but relies on cloud stacks and behavioural cues like pauses or eye movement that can disadvantage nervous speakers.
- Mercor: Combines AI screening with live coding and design rounds, which works well in the cloud but is not an open, offline, reproducible system.

The main gap: We need an offline interviewer that verifies technical knowledge using real repository evidence, without relying on webcam tracking or trusting an LLM to judge everything on its own.

## 2. Understanding the Codebase

During the 10-minute startup step (offline, read-only `/data`), we looked at three approaches:

- Full repository analysis using an LLM: Simple to set up, but struggles with large codebases, context limits, and indirect prompt injection from READMEs or comments. Rejected.
- Regex-based indexing: Fast, but misses code structure, call relationships, and branches. Kept as a fallback.
- AST and tree-sitter with Git history: Gives exact file and line references, code structure, and commit history without running untrusted code. Chosen.

Key implementation decisions:

- Use Python AST and pinned `tree-sitter==0.23.2` native grammars to find functions, classes, calls, branches, constants, and tests across Python, JS/TS, Java, C/C++, Go (`tree-sitter-go==0.23.4`), and Rust (`tree-sitter-rust==0.23.2`, ABI 14), plus a stdlib SQL structural extractor (tables, PK/FK constraints, views, indexes, joins, and filters). Call frequency helps focus questions on core logic instead of boilerplate.
- Read Git objects directly in batches with strict security flags (no hooks, protocols, fsmonitor, or pagers) and size caps (5,000 files, 2 MiB per file, 50 MiB per repo). Switching from per-file `git cat-file` calls to `git cat-file --batch` improved startup p95 latency by 3.4× (897.4 ms to 266.4 ms) and cut CI time from 4m 23s to 1m 50s.
- Support repositories whose default branch is `main`, `master`, or `HEAD`.
- Use commit history (like bulk initial commits, late comment-only commits, or multiple committers) only to guide questions, never to judge candidates automatically. Author names and emails are stripped out.
- Parse real-world resume PDFs offline using `poppler-utils` and Python stdlib (plus a `pdftoppm` + `tesseract-ocr` OCR fallback preinstalled in the Docker image when extracted text is under 40 characters), handling headings like `SELECTED PROJECTS`, `TECHNICAL PROJECTS`, and `TECHNICAL SKILLS`, Unicode bullets, stopwords, and clickable GitHub links.

## 3. Selecting Interview Questions

The system asks at most 10 questions across four areas: ownership, understanding, design reasoning, and job fit. Instead of letting an LLM write open-ended questions (which risks made-up files or README trivia), we build questions from code, tests, and commit history:

- Altered code: Based on mutation testing (Jia and Harman, 2011) and empirically validated in a 35-participant crossover study showing developers catch 11% more mutations and solve them 20% faster on self-written code than on LLM-generated code (Oertel et al., 2026), we change one small thing in a core function and ask what changed and what breaks. Repeating the changed token or giving a bare `"breaks it"` guess cannot earn `strong`.
- Cross-file two-hop caller checks: Inspired by hidden-code walkthrough interviews (Fowles et al., 2026), ask which *unshown* file and function a core caller invokes directly and what fails at that handoff on bad input.
- Perturbed-input checkpoint traces: Following CRUXEval and execution-checkpoint studies showing frontier models drop sharply from 93% on short traces to 63.5%–65.5% on intermediate state checkpoints without code execution (Chen et al., 2026), probe the first guard branch and return value on empty/null/boundary input.
- False-premise checks: Neutrally ask *"what role does X play in Y?"* for a domain-matched library that is verifiably absent from the repo (such as `SQLite` in a JSONL app, `Flask` in a `sqlite3` script, or `Express` in a raw Node `http` server), catching sycophantic LLMs that invent a role without penalizing honest uncertainty.
- Symptom and cause: Ask what bug happened before a fix or revert commit and how the candidate tracked it down.
- Rejected alternatives: Ask why one approach (like caching, retries, locks, or error handling) was picked over another.
- Constraint changes: Ask what breaks and what still holds under 10× load or an unexpected restart.
- Code tracing and failure checks: Ask candidates to walk through real execution paths and build output.
- Ownership checks: In team repos (2 or more committers), ask which module the candidate owned and what passes across its boundary.
- Consistency checks: Compare current answers with claims made earlier in the interview.

Every question and follow-up passes five automated checks: it must reference real code, avoid personal or quarantined text, stay under 320 characters, keep README overlap below 0.85, and retain the target identifiers. Adding these checks to follow-up ladders fixed 24 silent drops across the starter-kit candidates.

## 4. Evaluating Candidate Answers

The target setup is offline, with a 16 GB NVIDIA T4 GPU, 30 GB RAM, and a maximum of 20 seconds per turn. We tested four options:

- Rule-based evaluation: Fast, reliable, and reproducible, but misses valid answers phrased in plain English. Used as the first layer and safety check.
- Embedding models: Handle technical paraphrases quickly on CPU with a tiny footprint. Used as the second layer.
- Large LLM (7B–14B) as the main judge: Slow on a T4 and still vulnerable to verbosity bias (Zheng et al., 2023), hallucinations, and prompt injection. Rejected.
- Hybrid evaluation: Rules control fairness, quarantine, citations, and contradictions. Embeddings help match paraphrases. A small local 3B model only assists with semantic hints and follow-up wording inside strict JSON and lint checks. Chosen.

### Models and Tools

- BGE-small-en-v1.5 (Xenova ONNX export): A 33.4M-parameter MIT-licensed embedding model running INT8 on CPU for semantic similarity.
- Qwen2.5-3B-Instruct (GGUF, Q4_K_M): A 3.09B-parameter model (~2.1 GB) under the `qwen-research` license that fits easily on a 16 GB T4 GPU.
- llama.cpp: Runs local inference with CUDA 12.4 offload and structured JSON output through `llama-cpp-python==0.3.16`.

### Additional Decisions

- No online self-learning, so results stay reproducible and cannot be poisoned by malicious repos or answers.
- No external AI-text detector classifiers (`HC3`, `RAID`, `AICD Bench`). Across 7 widely used GPT detectors, non-native human TOEFL essays suffered a 61.22% average false-positive rate (97.80% flagged by at least one; Liang et al., 2023), while RAID (ACL 2024) and AICD Bench (2026) show severe false positives and obsolescence under paraphrases and unseen models. Code-coupled probing avoids both bias and domain shift.
- No C++ rewrite or POSIX shared memory. Heavy work already runs in C/C++, messages are only 1–10 KB, and Docker limits `/dev/shm` to 64 MB by default.
- Missing repositories and unclear turns are treated as `Inconclusive`, never as proof against a candidate.

### Current Results and Open Gap

In offline CPU/ONNX CI runs (`INTERVIEWER_NO_LLM=1`, 108 persona runs, 92/92 unit tests), the system reached 100.0% valid reports, 0.0 false accusations, 0.0 missed cheats, and 0.9462 accuracy (0.9459 macro-F1, 0 vague or wrong promoted, `wrong` F1 1.0, `no_content` F1 1.0, `vague` recall 1.0) on a 260-item single-author, repo-grounded golden set across all 6 candidates (including terse and non-native phrasings). Adding hidden-code `two_hop_caller` and `checkpoint_trace` probes alongside the fixed judge brought `A_genuine_fluent`, `G_failed_build`, `H_overclaimer`, and `I_forgetful_genuine` all to `0.0` (with `I_forgetful_genuine` at `0.167` once hidden body guard tokens were required on `checkpoint_trace`), `F_partial_author` to `0.5`, and kept `B_genuine_terse` and `C_genuine_non_native` at `0.333`. After adding an anti-copy-paste gate and causal-depth checks, all three red-team replay settings (12 runs each) stayed at 0/12 `Author` escapes. Testing against live paraphrasing attackers on Colab (18 runs each across 6 candidates) showed:
- `Qwen2.5-3B-Instruct`: 12/18 blocked (5/6 `readme_only`, 4/6 `full_repo`, 3/6 `repo_plus_ladder`), 0 false `Not Author` flags.
- `Qwen2.5-7B-Instruct`: 13/18 blocked (72.2%: 4/6 `readme_only`, 5/6 `full_repo`, 4/6 `repo_plus_ladder`) pre-`false_premise`. With neutral, domain-matched `false_premise` (`SQLite`/`Flask`/`Express`), raw Colab output was 7/18 before fixing indirect phrasing (`"plays a crucial role ... by providing"`). Replaying all 19 real `false_premise` outputs from that run after widening the verb list and affirmation window matched 19/19 (5/5 hallucinations caught as `wrong`, 14/14 honest rejections kept `partial`, 0 false positives), yielding 10/18 on that trace. With verified ONNX plus `two_hop_caller` and `false_premise` (before the `two_hop_caller` vague-cap fix), `Qwen2.5-7B` was blocked 11/18 (61.1%: 4/6 `readme_only`, 4/6 `full_repo`, 3/6 `repo_plus_ladder`, 0 false `Not Author` flags), and missed the hidden callee on `two_hop_caller` 30/33 times (90.9%) while `false_premise` caught 5 real fabrications as `wrong`. That run exposed why `28/30` misses still received `partial` from echoing the caller; after patching `judge.py` to cap misses at `vague`, replay `two_hop_caller` non-positive rate hit `1.0` (`24/24` in all 3 modes), and a fresh live `Qwen2.5-7B` Colab T4 run (with ONNX verified) jumped back to 13/18 blocked (72.2%: 5/6 `readme_only`, 3/6 `full_repo`, 5/6 `repo_plus_ladder`, 0 false `Not Author` flags). On `two_hop_caller`, 30/33 (90.9%) were non-positive (`28` `vague`, `2` `wrong`, `0` `partial`, `3` `strong`), and `false_premise` caught 4 real `SQLite` fabrications as `wrong` with 0 false positives. After that run, we added a priority slot for `checkpoint_trace` at turn 7+ (yielding to `design_reasoning` first), capped `altered_code` answers that claim the snippet is missing at `partial` (both before and after the optional local LLM upgrade block), and added a blind CSV inter-rater calibration script (`eval/inter_rater.py`) for future multi-annotator human review. In the first live `Qwen2.5-7B` test with `checkpoint_trace` active, the attacker echoed prompt words (`"empty"`, `"null"`, `"returns"`, `"raises"`) for `12/25` `strong` turns (`10/18` blocked). Extracting real unshown guard/return tokens from the function body and requiring them on `checkpoint_trace` dropped replay `checkpoint_trace` to `100%` `vague` across all three modes (`16/16`, `24/24`, `18/18`) and lifted the final live `Qwen2.5-7B` Colab T4 run (with ONNX verified) to `12/18` blocked (66.7%: `5/6` `readme_only`, `4/6` `full_repo`, `3/6` `repo_plus_ladder`, `0` false `Not Author` flags), with `two_hop_caller` `31/35` (88.6%) non-positive (`0` `partial`), `checkpoint_trace` `17/30` (56.7%) `vague` (down from `2/25`, `strong` cut `12/25 → 4/30`), and `false_premise` catching `6` real `SQLite` fabrications as `wrong`.

In live Google Colab Tesla T4 testing (`gpu_layers=-1`), `Qwen2.5-3B-Instruct` (`Q4_K_M`) used `2,367 MiB / 15,360 MiB` VRAM (single-instance) and `3,323.3 MB` peak RSS. Two measured optimizations sped up turn latency by roughly 5.3× from the initial `json_mode=True` baseline (`6,670.9 ms` single call): disabling CPU-side `json_object` grammar sampling (11.0 to 39.6 tok/s, `json_mode` off by default) and skipping redundant `extract_claims_json` calls when rules already match (`0/37` needed). Final warm T4 `record()` latency (`n=37` live-LLM turns, `candidate_03`–`06`) hit avg `1,265.8 ms`, p50 `1,582.4 ms`, p95 `1,994.2 ms`, and max `2,288.5 ms` (10× under the 20s limit), with `27/27` (100.0%) valid schema JSON on `grade_and_phrase_json`.

## 5. Optional Bonus: GitHub Repository Sourcing

The optional sourcing feature (`submission/bonus/sourcing.py`) runs separately from the offline interview:

- Job description check: Looks for at least 4 concrete signals (skills, tools, seniority, domain) and at least one named skill. Vague descriptions are rejected.
- GitHub search: Only runs when network access is allowed, searching public repositories by language and skill keywords.
- Follows GitHub REST API limits (`2026-03-10`: 60 requests/hour unauthenticated, 5,000/hour authenticated, 100 concurrent, 900 points/minute) and handles 403/429 throttling. It uses public repository data only and never evaluates candidates by follower counts or bios.

## 6. References

### Research Papers
- Sackett, P. R., Zhang, C., Berry, C. M., & Lievens, F. (2022). *Revisiting meta-analytic estimates of validity in personnel selection.* Journal of Applied Psychology, 107(11), 2040–2068. https://doi.org/10.1037/apl0000994
- Zheng, L., et al. (2023). *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena.* https://arxiv.org/abs/2306.05685
- Greshake, K., et al. (2023). *Not what you've signed up for: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection.* ACM AISec@CCS. https://arxiv.org/abs/2302.12173
- Jia, Y., & Harman, M. (2011). *An Analysis and Survey of the Development of Mutation Testing.* IEEE Transactions on Software Engineering, 37(5), 649–678. https://doi.org/10.1109/TSE.2010.62
- Liang, W., et al. (2023). *GPT detectors are biased against non-native English writers.* Patterns (Cell Press). https://arxiv.org/abs/2304.02819
- Dugan, L., et al. (2024). *RAID: A Shared Benchmark for Robust Evaluation of Machine-Generated Text Detectors.* ACL 2024. https://arxiv.org/abs/2405.07940
- Oertel, J., Klünder, J., & Hebig, R. (2026). *The Comprehension Gap in LLM-Assisted Software Development: An Experiment.* https://arxiv.org/abs/2611.24216
- Fowles, P., et al. (2026). *Allowing Generative AI in CS1 with Code Review Interviews and a Flipped Classroom.* https://arxiv.org/abs/2605.21374
- Chen, X., et al. (2026). *Evaluating Exact Output and Checkpoint-State Prediction in Real Programs.* NeurIPS 2026 Workshop. https://arxiv.org/abs/2610.11889
- Orel, D., et al. (2026). *AICD Bench: A Challenging Benchmark for AI-Generated Code Detection.* https://arxiv.org/abs/2602.02079

### Existing Platforms
- HireVue: https://www.hirevue.com
- HackerRank: https://www.hackerrank.com
- CodeSignal: https://codesignal.com
- micro1: https://micro1.ai
- Mercor: https://www.mercor.com

### Models, Tools, and Docs
- BGE-small-en-v1.5: https://huggingface.co/BAAI/bge-small-en-v1.5
- Xenova ONNX Export: https://huggingface.co/Xenova/bge-small-en-v1.5
- Qwen2.5-3B-Instruct-GGUF: https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF
- llama.cpp: https://github.com/ggml-org/llama.cpp
- Tree-sitter: https://tree-sitter.github.io/tree-sitter/
- GitHub API Rate Limits: https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api
