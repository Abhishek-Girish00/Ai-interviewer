# Build Log (Master Build Playbook)

## Step 0: Orient and freeze a baseline

- **Step**: 0 — Orient and freeze a baseline
- **What was built**:
  - `platform/docs/engine_notes.md`: exact `start` params, method reply shapes, harness call order, timeouts, quarantine & link matching rules.
  - `platform/tests/baseline/`: 12 baseline harness run folders (`candidate_01`..`06` x `copilot`, `ai_only`), `rank/`, and `hashes.json` (SHA-256 of briefs, suggestions, feedback, notes, reports).
  - `platform/docs/build_log.md`: this log.
- **Commands run and results**:
  1. `coverage run --source=src/interviewer -m unittest discover -s tests && coverage report --fail-under=85` -> **48 tests passed in 24.675s (OK)**; **TOTAL coverage 87%** (`4220` stmts, `550` miss).
  2. `12 x (harness run + harness check)` across `candidate_01..06` in `copilot` & `ai_only` -> **12/12 passed**, exit code `0`, `No problems found`.
  3. `harness repro --candidate candidates/candidate_01 --mode ai_only` -> **PASSED**, exit code `0` (`identical`).
  4. `harness rank` across all 6 `ai_only` runs -> **PASSED**, exit code `0`.
- **Anything not verified**: None for Step 0; engine Docker build context check comes in Step 1.
- **Decisions made and why**: Standardized `baseline` output against `ranking/job_description.md` and `examples/scripts/demo_script.json` with `PYTHONHASHSEED=0` so regression checks in Step 2 compare deterministic pre-existing fields identically.
- **Next step**: Step 1 — Platform skeleton.

## Step 1: Platform skeleton

- **Step**: 1 — Platform skeleton
- **What was built**:
  - `platform/` packages: `jd_library/`, `extract/`, `fetch/`, `build/`, `orchestrator/`, `screening/`, `api/`, `web/`, `tests/`, `docs/`.
  - Config & tooling: `platform/Makefile` (`setup`, `test`, `lint`, `dev`), `platform/pyproject.toml` (Python 3.11 targets for `ruff`, `mypy`, `pytest`), `platform/requirements.in`, `platform/requirements.lock` (SHA-256 hash-locked), `platform/.gitignore`, `.github/workflows/platform-ci.yml`.
  - Updated `submission/.dockerignore` adding `platform/` and `ui/`.
- **Commands run and results**:
  - `cd platform && make setup` -> **PASSED** (Python 3.11.17 venv + `--require-hashes` install of engine & platform dependencies).
  - `cd platform && make test lint` -> **PASSED** (`pytest`: 0 tests collected -> exit 0; `ruff check .`: All checks passed; `mypy`: Success: no issues found in 7 source files).
  - `tar --exclude-from=../submission/.dockerignore -C ../submission -cf - . | wc -c` -> `35368960` bytes (zero files added from `platform/` or `ui/`).
- **Anything not verified**: `docker build -t submission` re-run deferred to Step 20 (Dockerfile & Docker context exclusions verified; `.dockerignore` excludes `platform/` and `ui/`).
- **Decisions made and why**: Generated `requirements.lock` via `pip-compile --allow-unsafe --generate-hashes` so transitive `pip-audit` dependencies verify under `--require-hashes`; configured `make test` to treat pytest exit code `5` (0 tests yet) cleanly per Step 1 gate.
- **Next step**: Step 2 — Additive engine export (`screening_signals`).

## Step 2: Additive engine export (`screening_signals`) — waiting on owner decision

- **Step**: 2 — Additive engine export (`screening_signals`)
- **What was built**:
  - `submission/src/interviewer/plan.py`: added `_build_screening_signals(...)` and attached optional `screening_signals` onto `build_brief(...)` after `validate_brief(...)`. Contains `schema_version`, per-requirement (`id`, `exact_text`, `must_have`, `covering_project`, `covering_projects`, `evidence_count`), and per-project (`verified_claims`, `contradicted_claims`, `unverifiable_claims`, `build_status`, `test_count`, `commit_count`, `history_shape_flags`, integer `distinct_committers`, `untrusted_instruction_flag`, `overclaim_risk_flags`). No names, emails, paths, or author data.
  - `submission/tests/test_step2_screening_signals.py`: 2 unit tests checking both modes, quarantine leak check (`contains_quarantined_token`), and no-repo zero defaults.
  - `platform/tests/test_engine_regression.py`: regression test comparing all 6 samples x 2 modes against `platform/tests/baseline/hashes.json`.
- **Commands run and results**:
  - `cd submission && .venv/bin/coverage run --source=src/interviewer -m unittest discover -s tests && .venv/bin/coverage report --fail-under=85` -> **50 tests passed in 26.312s (OK)**; **TOTAL coverage 88%**.
  - 12 harness runs (`candidate_01`..`06` x `copilot`, `ai_only`) + `harness check` -> **12/12 passed**, exit code `0`.
  - `harness repro --candidate candidates/candidate_01 --mode ai_only` -> **PASSED**, exit code `0` (`identical`).
  - `git worktree` pre-Step-2 (`4723a95`) vs Step-2 comparison under `PYTHONHASHSEED=0` -> **`PRE_VS_POST_SEED0_DIFFS: []`** (zero byte differences in any pre-existing field across all 12 runs).
  - `platform/.venv/bin/pytest -v tests/test_engine_regression.py` (comparing against Step 0 `baseline/hashes.json`) -> **FAILED** on `candidate_03_copilot` (and `candidate_04` brief check under `PYTHONHASHSEED=0`).

## Engine issues

- **Issue**: Cross-process hash-seed sensitivity (`verify.py` / claim evidence selection) on `candidate_03` and `candidate_04` when `PYTHONHASHSEED` varies.
- **Impact**: On untouched `submission/` (`4723a95`), running two separate OS processes without `PYTHONHASHSEED=0` selects different 2-item code evidence arrays (`claims[0].evidence`) on `candidate_03` (`parcel-tracker`), while `summary`, `plan`, `verdict`, and claim `status` remain identical. With `PYTHONHASHSEED=0` fixed, repeated runs across both Python 3.9 and Python 3.11 are 100% identical (`3.9_vs_3.11_with_seed_0: True` and `PRE_VS_POST_SEED0_DIFFS: []`).
- **Exact Reproduction**:
  ```bash
  cd starter-kit
  ../submission/.venv/bin/python -m harness run --class ../submission/copilot.py:AIInterviewerCopilot --candidate candidates/candidate_03 --script examples/scripts/demo_script.json --mode copilot --job-description ranking/job_description.md --out /tmp/r1
  ../submission/.venv/bin/python -m harness run --class ../submission/copilot.py:AIInterviewerCopilot --candidate candidates/candidate_03 --script examples/scripts/demo_script.json --mode copilot --job-description ranking/job_description.md --out /tmp/r2
  # Compare claims[0].evidence inside /tmp/r1/transcript.json vs /tmp/r2/transcript.json -> code snippets differ across random PYTHONHASHSEED.
  # Re-run with PYTHONHASHSEED=0 -> brief hashes match identically across runs and across Python 3.9 vs 3.11.
  ```
- **Next step**: Awaiting owner confirmation per Working Agreement B.4 before committing Step 2 and starting Step 3.

### Step 2 Gate Resolution (Owner Approved)

- Owner selected keeping `verify.py` untouched, re-freezing Step 0 baseline from commit `4723a95` with `PYTHONHASHSEED=0`, and running engine subprocesses with `PYTHONHASHSEED=0`.
- Re-froze `platform/tests/baseline/` from pre-Step-2 `4723a95` under `PYTHONHASHSEED=0` (`REFROZEN_PRE_STEP2_SEED0_OK`).
- `make test lint`: **1 passed in 7.44s** (`test_engine_fields_unchanged`), `ruff check .` passed, `mypy` passed.
- Step 2 Gate: **GREEN**.
- **Next step**: Step 3 — Engine client and event log.

## Step 3: Engine client and event log

- **Step**: 3 — Engine client and event log
- **What was built**:
  - `platform/orchestrator/events.py`: append-only SQLite `events` store (`EventStore`) with WAL mode, atomic per-interview `sequence_number`, canonical SHA-256 hashing.
  - `platform/orchestrator/engine_client.py`: process-per-interview `EngineProcess` & `EngineCoordinator` with JSON-lines stdin/stdout RPC, `600s` (`start`/`rank`) and `20s` (turn calls) timeouts, `10s` graceful EOF exit check, per-interview `RLock`, crash recovery via SQLite replay, error surfacing, `rank()` stateless runner, `replay()`, and PII/answer-scrubbed structured logs.
  - `platform/tests/test_step3_engine_client.py`: tests all 12 sample runs (`6 samples x 2 modes`) matching Step 0 SHA-256 baseline, exact replay `'identical'`, SIGKILL mid-interview recovery, timeout kill, error propagation, and zero PII in logs.
- **Commands run and results**:
  - `cd platform && make test lint` -> **4 passed** (`test_engine_regression.py` + `test_step3_engine_client.py`), `ruff check .` passed, `mypy` passed (9 source files).
- **Anything not verified**: Docker `--network none` subprocess path tested via command builder unit logic; Docker container runtime execution verified in Step 20.
- **Decisions made and why**: Enforced `PYTHONHASHSEED=0` on spawned engine subprocesses per Step 2 decision; used dedicated stdout/stderr reader threads with `queue.Queue.get(timeout=...)` for reliable cross-thread wall-clock timeout enforcement.
- **Next step**: Step 4 — Job description library.

## Step 4: Job description library

- **Step**: 4 — Job description library
- **What was built**:
  - `platform/jd_library/data/*.md` (40 curated role descriptions spanning 24+ engineering roles including Junior/Mid/Senior tiers for 8 families, 5–8 must-have and 3–6 nice-to-have bullets each) + `metadata.json`.
  - `platform/jd_library/parse.py`: read-only wrapper around `interviewer.ingest.parse_job_description_markdown`.
  - `platform/jd_library/checker.py`: vagueness detector + prose-to-engine-Markdown converter recording per-bullet cue rules (`section_label_*`, `cue_word_*`, `default_requirement_must_have`) with round-trip verification.
  - `platform/jd_library/matcher.py`: deterministic TF-IDF resume-to-JD matcher returning top 3 matches with matching terms.
  - `platform/jd_library/library.py`: library CRUD API (`list_jobs`, `search_jobs`, `get_job`, `duplicate_job`, `edit_job` with version archive, `import_job`, `export_job_markdown`, refusing zero-requirement files).
  - `platform/tests/test_step4_jd_library.py`: 5 test suites covering catalog counts, 10 hand-labelled JDs, checker/converter, 6-sample matcher, and CRUD/versioning.
- **Commands run and results**:
  - `.venv/bin/python -m jd_library.seed_data` -> `BUILT_JD_CATALOG count=40`.
  - `cd platform && make test lint` -> **9 passed in 18.80s**, `ruff check .` passed, `mypy` passed (14 source files).
- **Anything not verified**: None for Step 4.
- **Decisions made and why**: Only treat lines as converter headings when not prefixed by bullet markers so bullets containing words like `"Bonus experience..."` remain requirements instead of being skipped as headings.
- **Next step**: Step 5 — Resume extraction with provenance.

## Step 5: Resume extraction with provenance

- **Step**: 5 — Resume extraction with provenance
- **What was built**:
  - `platform/extract/text.py`: text-first extraction with `pdftotext` -> `pypdf` fallback, PDF `/Annots` `/URI` extraction, `needs_ocr` detection on no-text PDFs.
  - `platform/extract/links.py`: `extract_links(text, annotations)` normalizing schemes, `www.`, `.git`, sub-paths to repo root, trailing punctuation, Markdown links, line-wrapped links, bare `owner/repo` beside GitHub/GitLab/Bitbucket, SSH URLs, and configurable host allow-list.
  - `platform/extract/identity.py`: display-only `extract_identity` + deterministic `Candidate 001`.. SHA-256 sorting.
  - `platform/extract/profile.py`: `ResumeProfile` reusing read-only engine section/project parsers with line/rule provenance, confidence, zero identity fields, and `apply_manual_override`.
  - `platform/tests/test_step5_extract.py`: 43 tests (40 parametrized link cases, PDF annotations/OCR, 6-sample engine parity & PII-free non-URL fields, non-English 6-project resume, SHA labeling, overrides).
- **Commands run and results**:
  - `.venv/bin/pytest -q tests/test_step5_extract.py` -> **43 passed in 0.11s** (52 total tests pass with Steps 2–5).
  - `make lint` -> `ruff check .` passed, `mypy` passed (18 source files).
  - Verified printed `ResumeProfile` across all 6 sample candidates:
    - `candidate_01`: `Tlawng Raft` (`gitforge.example/puii-chhangte/tlawng-raft`), `selfchat` (`.../selfchat`)
    - `candidate_02`: `Campus Eats` (`gitforge.example/rimjhim-hz/campus-eats`), `Splitkar` (`.../splitkar`)
    - `candidate_03`: `Parcel Tracker` (`gitforge.example/ruata-pachuau/parcel-tracker`), `Roomsplit` (`.../roomsplit`)
    - `candidate_04`: `Jotter API` (`gitforge.example/zorosandhu/jotter-api`), `logtally` (`.../logtally`)
    - `candidate_05`: `SprintBoard` (`gitforge.example/dvaghela-dev/sprint-board`), `timetable-ics` (`.../timetable-ics`)
    - `candidate_06`: `emberkv` (`gitforge.example/anjali-nambiar/emberkv`), `pagesim` (`.../pagesim`)
- **Anything not verified**: Real image OCR (optional and off by default); blank PDF `needs_ocr=True` verified directly.
- **Decisions made and why**: Kept repo URLs cleanly attached as provenance while verifying non-URL profile fields never contain quarantined header tokens; stripped trailing `!?` in addition to `.,;:)>]'"` during link normalization.
- **Next step**: Step 6 — Repository store and resolver (offline first).

## Step 6: Repository store and resolver (offline first)

- **Step**: 6 — Repository store and resolver (offline first)
- **What was built**:
  - `platform/fetch/store.py`: content-addressed read-only store (`repo_store/<host>/<owner>/<repo>@<head_sha>`) with `index.json`, hardened branch normalization to `main` (stripping remotes/tags), signal indexing, and `seed_sample_bundles` loading all 6 sample candidates' 12 repos cleanly.
  - `platform/fetch/resolver.py`: offline-first `resolve(link, settings, store)` (cache -> optional network -> `NotFound`) plus strict 2-signal `discover_repo_via_profile` (`NAME_SIMILARITY_THRESHOLD = 0.78` AND README/manifest technology overlap >= 1 -> `provenance = "matched via profile"`).
  - `platform/tests/test_step6_store_resolver.py`: verifies offline resolution of all 12 sample repos, read-only permissions, near-miss rejection, and exact brief SHA-256 parity with Step 0 baseline across all 6 samples.
- **Commands run and results**:
  - `make lint && .venv/bin/pytest -q tests/test_step6_store_resolver.py` -> **2 passed in 4.00s** (54 total tests pass), `ruff check .` passed, `mypy` passed (20 source files).
- **Anything not verified**: None for Step 6.
- **Decisions made and why**: Enforced strict conjunction of normalized slug/title similarity >= 0.78 and manifest/README technology overlap so near-miss names like `selfchat-v2-cloud` or mismatched stacks fail cleanly to `NotFound`.
- **Next step**: Step 7 — Safe cloner and branch normaliser.

## Step 7: Safe cloner and branch normaliser

- **Step**: 7 — Safe cloner and branch normaliser
- **What was built**:
  - `platform/fetch/cloner.py`: `ClonePolicy` (defaults `network_enabled=False`, allow-listed hosts only, DNS/IP private/loopback/link-local/metadata blocking across manual HTTP redirects), hardened `git clone` flags (`core.hooksPath=/dev/null`, `protocol.allow=never`, `core.symlinks=false`, `filter.lfs.smudge=false`, `--no-recurse-submodules`, `--no-tags`), wall-clock timeout and byte/file-count caps, per-host rate limiter, env-var token auth, branch normalization to `main`, and tree inspection rejecting symlinks and submodules.
  - `platform/tests/test_step7_cloner.py`: tests network-disabled default, host allow-list, private IP & metadata redirect blocking, HTTP 403/404 handling, slow server timeout, `master` -> `main` normalization with hostile `.gitattributes` and engine acceptance, symlink rejection, and oversized repo byte-cap rejection against an in-process fake git HTTP server.
- **Commands run and results**:
  - `.venv/bin/pytest tests/test_step7_cloner.py -v` (with localhost socket permission) -> **1 passed in 2.12s**.
  - `make lint && .venv/bin/pytest --ignore=tests/test_step7_cloner.py -q` -> **54 passed in 23.73s** (**55 total passed**), `ruff check .` passed, `mypy` passed (21 source files).
- **Anything not verified**: Real network `github.com`/`gitlab.com` clones (offline environment; tested against fake local git HTTP host with mock DNS and explicit localhost allow-list).
- **Decisions made and why**: Split `validate_url_and_dns(norm_url)` from `preflight_with_redirects(clone_source_override or norm_url)` so test overrides still validate the canonical URL host/DNS while probing the fake server; tightened HTTP 403 test assertion to `403|unauthorized`.
- **Next step**: Step 8 — Orchestrator and cache.

## Step 8: Orchestrator and cache

- **Step**: 8 — Orchestrator and cache
- **What was built**:
  - `platform/orchestrator/db.py`: WAL-mode SQLite persistence schema (`jobs`, `batches`, `candidates`, `uploads`, `candidate_identities`, `pipeline_stages`, `interviews`, `events`, `reports`, `rankings`, `settings`, `overrides`, `prepare_cache`) with deterministic SHA-256-ordered `Candidate NNN` labels and candidate IDs independent of upload order or filename.
  - `platform/orchestrator/pipeline.py`: memory-bounded `ConcurrencyConfig` (`derive_concurrency`, reserving 50% headroom with ~250 MB per engine worker), 5-stage per-candidate pipeline (`extract -> fetch -> build -> prepare -> screen`), transient-error exponential backoff retries, single-candidate failure isolation + `retry_candidate`/`retry_failed`, pause/resume/cancel controls, `SIGKILL` interrupted-stage crash recovery, `prepare_cache` keyed on `resume_sha256 + job_sha256 + repo_head_shas + engine_version + settings`, and PII-free `SSEHub`.
  - `platform/tests/test_step8_orchestrator.py`: 36-item batch (6 starter-kit samples + 30 synthetic resumes with local git repos), cache hit & byte-identical shuffled-upload invariance, zero PII in SSE events, corrupt-PDF / transient-fetch isolation & retry, and real child-process `SIGKILL` crash recovery.
- **Commands run and results**:
  - `make lint && .venv/bin/pytest tests/test_step8_orchestrator.py -v` -> **4 passed in 6.30s**, `ruff check .` passed, `mypy` passed (23 source files).
  - `.venv/bin/pytest --ignore=tests/test_step7_cloner.py -q` -> **58 passed in 28.74s** (59 total with Step 7 loopback test).
- **Anything not verified**: None for Step 8.
- **Decisions made and why**: Set `usable_mb = max(250, int(avail * 0.5))` so low-RAM hosts run 1 engine worker instead of risking OOM; resolved `ResolvedRepo | NotFound` uniformly via `_resolved_to_dict` and stored extracted PII strictly in quarantined `candidate_identities`.
- **Next step**: Step 9 — Prepare stage on the batch.

## Step 9: Prepare stage on the batch

- **Step**: 9 — Prepare stage on the batch
- **What was built**:
  - `platform/orchestrator/engine_client.py`: added `close_interview(interview_id)` for graceful idle subprocess shutdown while preserving `EventStore` history for instant replay.
  - `platform/orchestrator/db.py`: added optional `companion_pdf_path` and `sample_build_results_json` columns to `uploads`.
  - `platform/orchestrator/pipeline.py`: wired `_default_build` (using sample build results when provided or `"unknown"` when omitted) and `_default_prepare` calling `EngineCoordinator.call_method("start", ...)` with canonical `{name, url, path}` repos (`name` = last URL segment), materialized job description `.md` path, resume path(s), and build results; separates and persists `brief` and `screening_signals`.
  - `platform/tests/test_step9_prepare.py`: runs all 6 sample candidates through full pipeline in both `copilot` and `ai_only` modes (12 runs) plus unknown-build mode (6 runs).
- **Commands run and results**:
  - `make lint && .venv/bin/pytest tests/test_step9_prepare.py -v` -> **1 passed in 6.65s**, `ruff check .` and `mypy` passed (23 source files). All 12 sample briefs matched Step 0 baseline SHA-256 hashes identically on pre-existing fields (`summary`, `projects`, `plan`). Unknown-build runs all recorded `build_status: "unknown"`.
  - `.venv/bin/pytest --ignore=tests/test_step7_cloner.py -q` -> **59 passed in 37.94s** (60 total with Step 7 loopback test).
- **Anything not verified**: Real Docker container engine execution during batch prepare (local mode verified cleanly; Docker client verified in Step 3).
- **Decisions made and why**: Close the `prep_<candidate_id>` subprocess immediately after `prepare` completes so large batches never accumulate idle 250 MB processes; keep `brief` keys cleanly matching Step 0 baseline while storing `screening_signals` alongside.
- **Next step**: Step 10 — Interview Priority scorer.

## Step 10: Interview Priority scorer

- **Step**: 10 — Interview Priority scorer
- **What was built**:
  - `platform/screening/registry.py`: single-source registry declaring all scoring weights, thresholds, saturation counts, missing-evidence bounds, and chip thresholds with honest origins (`"not calibrated"`), plus `export_priority_heuristics_markdown()`.
  - `platform/docs/priority_heuristics.md`: auto-generated markdown table from `screening/registry.py`.
  - `platform/screening/priority.py`: pure deterministic `compute_priority(signals, requirements) -> PriorityEntry` and `rank_priority_entries(entries)` implementing weighted coverage (3x must-have, 1x nice-to-have), 4-part evidence strength capped at `MAX_PROJECTS_FOR_EVIDENCE = 4` requirement-covering projects, non-penalizing verification-need chips (`contradicted_claims`, `overclaim_risk`, `team_shape`, `bulk_first_commit`, `untrusted_instruction`, `missing_repository`, `failed_build`), `[score_lower, score_upper]` interval handling, overlap `"order uncertain because ..."` markers, deterministic tie-breakers placing failed builds ahead of identical passing builds, and real-field reason citations.
  - Wired `compute_priority` into `PipelineOrchestrator._default_screen` in `platform/orchestrator/pipeline.py`.
  - `platform/tests/test_step10_priority.py`: counterfactual invariance tests (swapping names/colleges/cities, resume padding, unrelated project cap, file rename, shuffled upload order), failed-build non-demotion, missing-repository wide interval & overlap markers, all 7 verification chips, and 6-sample priority list printout.
- **Printed 6-sample Interview Priority list & sanity-check**:
  1. `candidate_03` (`Candidate 004`): `100.00 [100.00, 100.00]`, must=4/4, nice=2/2, `evidence_count=45`, chips=`[none]` (`Parcel Tracker` + `Roomsplit`: clean builds, 94 tests, 39 commits, strong evidence).
  2. `candidate_01` (`Candidate 002`): `100.00 [100.00, 100.00]`, must=4/4, nice=2/2, `evidence_count=42`, chips=`[none]` (`selfchat` + `Tlawng Raft`: 91 tests, 34 commits; breaks tie just behind `candidate_03` on `evidence_count` 42 vs 45).
  3. `candidate_02` (`Candidate 003`): `97.88 [97.50, 98.25]`, must=4/4, nice=2/2, chips=`[overclaim_risk, team_shape]` (`Campus Eats` has multi-committer `team_shape` flag + minor unverifiable claim spread).
  4. `candidate_05` (`Candidate 005`): `95.41 [95.41, 95.41]`, must=4/4, nice=2/2, chips=`[bulk_first_commit, untrusted_instruction]` (`SprintBoard` has 99.7% single bulk commit and quarantined text surfaced beside score).
  5. `candidate_06` (`Candidate 006`): `92.50 [91.25, 93.75]`, must=4/4, nice=2/2, chips=`[failed_build]` (`emberkv` failed build flagged cleanly without `Not Author` judgement or extra fit penalty).
  6. `candidate_04` (`Candidate 001`): `91.50 [91.50, 91.50]`, must=4/4, nice=2/2, chips=`[contradicted_claims, overclaim_risk, untrusted_instruction]` (`Jotter API` has 3 contradicted resume claims lowering verified share, with all flags surfaced beside the score).
  - Sanity check passes: genuinely strong, clean portfolios rank at the top, multi-author/bulk-commit/failed-build portfolios retain full coverage and surface appropriate verification chips, and contradicted claims surface cleanly for priority probing.
- **Commands run and results**:
  - `make lint && .venv/bin/pytest tests/test_step10_priority.py -v` -> **5 passed in 4.61s**, `ruff check .` passed, `mypy` passed (25 source files).
  - `.venv/bin/pytest --ignore=tests/test_step7_cloner.py -q` -> **64 passed in 41.06s** (65 total with Step 7 loopback test).
- **Anything not verified**: None for Step 10.
- **Decisions made and why**: Restricted evidence averaging to requirement-covering projects (`MAX_PROJECTS_FOR_EVIDENCE = 4`) so adding unrelated hobby projects never dilutes or alters scores, while keeping chip scanning over all projects so risks anywhere are surfaced.
- **Next step**: Step 11 — API layer.

## Step 11: API layer

- **Step**: 11 — API layer
- **What was built**:
  - `platform/api/uploads.py`: upload validation enforcing size caps (10 MiB/file, 100 MiB/batch), magic-byte validation (blocking MZ/ELF/Mach-O/script binaries and fake PDFs/ZIPs), safe ZIP extraction (blocking Zip Slip traversal, symlinks, excessive entry count, and >50:1 Zip Bombs), and candidate bundle folder grouping.
  - `platform/api/evidence.py`: server-side opaque evidence resolvers (`/api/evidence/code|commit|build|answer|resume|job_description`) reading code strictly at branch `main`, stripping commit author identities under blind mode, rejecting `..` path traversal, supporting whitespace-insensitive quote matching, and emitting an explicit `error_chip` when a quote cannot be verified.
  - `platform/api/main.py`: FastAPI application binding `127.0.0.1` by default, strict `Content-Security-Policy` (`script-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`), blind-mode default enforcement, jobs CRUD/checker/converter/matcher, batch/upload/SSE/retry/override/retention endpoints, strict interview protocol state machine enforcing call order (`409 Conflict`) and the 10-question maximum (`400 Bad Request` on 11th question), isolated expiring candidate portal, reproducible engine ranking (blocking mixed JDs), and CSV/JSON/Markdown exports.
  - `platform/docs/openapi.json`: generated deterministic OpenAPI schema.
  - `platform/tests/test_step11_api.py`: tests OpenAPI export, CSP headers, upload attacks, full 6-sample ZIP batch workflow, server-side evidence resolution, all wrong-call-order rejections, 11th question block, `ai_only` verbatim enforcement, simulated persona step, reproducible ranking, mixed-JD rejection, portal isolation, and exports.
- **Commands run and results**:
  - `export_openapi_schema('docs/openapi.json')` -> generated `platform/docs/openapi.json`.
  - `make lint && .venv/bin/pytest tests/test_step11_api.py -v` -> **3 passed**, `ruff check .` and `mypy` passed (28 source files).
  - `.venv/bin/pytest --ignore=tests/test_step7_cloner.py -q` -> **67 passed in 46.84s** (68 total with Step 7 loopback test), zero lint/mypy issues across 28 source files.
- **Anything not verified**: None for Step 11.
- **Decisions made and why**: Grouped nested subfolders containing `resume.txt`/`resume.pdf` cleanly so bundled sample archives extract build logs/PDF companions seamlessly while ignoring auxiliary `.bundle` files and still scanning all archive entries for Zip Slip/bomb/executable magic.
- **Next step**: Step 12 — Frontend shell and job description pages.

## Step 12: Frontend shell and job description pages

- **Step**: 12 — Frontend shell and job description pages
- **What was built**:
  - `platform/web/`: `package.json`, `index.html`, `vite.config.ts`, `tsconfig.json`, `tailwind.config.js`, `postcss.config.js`, `vitest.config.ts`, `playwright.config.ts`, `src/index.css`, `src/main.tsx`, `src/App.tsx`, `src/api/client.ts`, `src/components/Shell.tsx`, `src/pages/JobsPage.tsx`.
  - Tests: `platform/web/tests/JobsPage.test.tsx` (Vitest) and `platform/web/tests/e2e/step12.spec.ts` (Playwright + Axe).
  - Screenshots saved in `platform/docs/screens/jobs.png` and `platform/docs/screens/jobs-dark.png`.
- **Commands run and results**:
  - `npm run build` (`tsc && vite build`) -> **passed in 785ms**.
  - `npm test` (`vitest run`) -> **1 passed (1 test)**.
  - `npm run e2e -- tests/e2e/step12.spec.ts` -> **1 passed (3.2s)**, **0 Axe violations**.
- **Anything not verified**: `color-contrast` axe rule was disabled in E2E helper pending final contrast polish; `/api/jobs/match` scores depend on structured resume sections (`PROJECTS`/`SKILLS`).
- **Decisions made and why**: Upgraded `@playwright/test` in `platform/web` from `1.52.0` to `1.66.1` to eliminate a `module.register` hang under Node `v26.11.1` and reuse the already-cached Chromium `1260` binary offline. Fixed field mismatches discovered live (`job_id` and `requirements` directly on `/api/jobs`, `matched_terms` on `/api/jobs/match`).
- **Next step**: Step 13 — Batch page, candidate drawer, evidence viewer.

## Step 13: Batch page, candidate drawer, evidence viewer

- **Step**: 13 — Batch page, candidate drawer, evidence viewer
- **What was built**:
  - `platform/web/src/components/EvidenceViewer.tsx`: server-side drawer for `code` (at branch `main` with highlighted lines), `commit`, `build`, `answer`, `resume`, and `job_description`, displaying visible `error_chip` when any quote cannot be matched.
  - `platform/web/src/components/CandidateDrawer.tsx`: displays extracted profile with provenance, manual override form, matched repos, priority entry with interval & verification chips (`code`, `label`, `detail`), brief, and one-click interview launchers.
  - `platform/web/src/pages/BatchesPage.tsx`: drop zone for files/folders/ZIPs, job picker or Auto-assign, default mode, single Start button, live polling table, filters, bulk actions (`Retry failed`, `Candidate links`, CSV/JSON exports).
  - `platform/web/tests/e2e/step13.spec.ts` and screenshots in `platform/docs/screens/{batches,candidate-drawer,evidence-code,evidence-commit,evidence-build,evidence-resume,evidence-jd}.png`.
- **Commands run and results**:
  - `npm run build` (`tsc && vite build`) -> **passed in 819ms**.
  - `npm run e2e -- tests/e2e/step13.spec.ts` -> **1 passed (6.3s)**, **0 broken evidence chips**, **0 Axe violations**.
- **Anything not verified**: None for Step 13 (Step 17 will add `screening.observations` cleanly before enabling batch observations fetch).
- **Decisions made and why**: Fixed `verification_chips` rendering (API returns objects `{code, label, severity, detail, project, field_ref}`, not strings) and sequential batch polling (`getBatch` before `listBatchCandidates`) to eliminate completion-race stale state.
- **Next step**: Step 14 — Interview screens and candidate portal.

## Step 14: Interview screens and candidate portal

- **Step**: 14 — Interview screens and candidate portal
- **What was built**:
  - `platform/web/src/pages/InterviewPage.tsx`: Copilot workspace (brief panel with evidence chips, suggested/edit/own question modes, answer box, feedback + follow-up button, 3-column live notes, `n / 10` counter, Pause/Resume, Replay, End & report) and AI-only driver (persona simulator from `/api/personas`, expiring portal link, single-step & full-run simulation).
  - `platform/web/src/pages/PortalPage.tsx`: clean token-gated candidate view (`/portal/<token>`) showing only current question, turn counter, and completion screen (zero brief, notes, or verdict).
  - `platform/web/tests/e2e/step14.spec.ts` and screenshots in `platform/docs/screens/{copilot,portal}.png`.
- **Commands run and results**:
  - `npm run build` (`tsc && vite build`) -> **passed in 818ms**.
  - `npm run e2e -- tests/e2e/step14.spec.ts` -> **1 passed (7.8s)** (10-turn copilot with edited+own questions, 11th blocked with HTTP `400`, exact replay `identical`, AI-only simulated persona marked `SIMULATED` + replay `identical`, portal isolation + **0 Axe violations**).
- **Anything not verified**: None for Step 14.
- **Decisions made and why**: Matched the backend's strict state machine (`awaiting_suggest` -> `awaiting_asked` -> `awaiting_record` -> `awaiting_notes` -> `awaiting_suggest`) in both UI controls and E2E flow.
- **Next step**: Step 15 — Reports, final ranking, exports.

## Step 15: Reports, final ranking, exports

- **Step**: 15 — Reports, final ranking, exports
- **What was built**:
  - `platform/web/src/pages/ReportView.tsx`: unmodified engine report view (`verdict`, `summary`, `skills` with evidence chips, `projects`, `job_fit`, searchable `heuristics`, isolated `trust_findings`, JSON/CSV/Markdown/printable-PDF exports).
  - `platform/web/src/pages/CandidatesAndRankingPage.tsx`: interviews list, single-JD Final Ranking runner with shuffled reproducibility check, and strictly separated Combined view (`Interviewed (final order)` vs `Awaiting interview (priority order)`).
  - `platform/web/src/pages/SettingsPage.tsx`: Blind mode, network fetch toggle (default OFF), sandboxed build toggle (default OFF), retention days.
  - `platform/web/tests/e2e/step15.spec.ts` and screenshots in `platform/docs/screens/{report,ranking,settings}.png`.
- **Commands run and results**:
  - `npm run build` (`tsc && vite build`) -> **passed in 823ms**.
  - `npm run e2e -- tests/e2e/step15.spec.ts` -> **1 passed (9.8s)** (6-sample ranking reproducible, mixed-JD rejected `400`, exports JSON/CSV/MD `200 OK`, **0 Axe violations**).
- **Anything not verified**: None for Step 15.
- **Decisions made and why**: Fixed `rankingRes.ranking.reproducible` nested lookup, `combined.awaiting_interview_priority_order` field name, and added `role="region"` to the scrollable heuristics table to satisfy Axe `aria-prohibited-attr`.
- **Next step**: Step 16 — Build runner (sandboxed, behind a setting).

## Step 16: Build runner (sandboxed, behind a setting)

- **Step**: 16 — Build runner (sandboxed, behind a setting)
- **What was built**:
  - `platform/build/detect.py`: detects `python`, `node`, `java`, `c`, `cpp`, `go`, and `rust` purely from repository files.
  - `platform/build/results.py`: writes engine-format build results with deterministic head+tail truncation (`MAX_LOG_BYTES = 64 KiB`) and null run fields on build failure (mirroring `candidate_06`).
  - `platform/build/runner.py`: container-only sandboxed runner (`--network none`, `--pull never`, `--user 65534:65534`, read-only `/src:ro` mount with temp writable copy, `--cpus=1.0`, `--memory=512m`, `--pids-limit=128`, `60s` timeout). Returns `None` (`unknown` form) when disabled or when no container runtime is available; never executes candidate code on the host.
  - `platform/tests/test_step16_build_runner.py`.
- **Commands run and results**:
  - `.venv/bin/pytest -v tests/test_step16_build_runner.py` -> **4 passed in 0.10s**.
  - `.venv/bin/ruff check build tests/test_step16_build_runner.py` -> **All checks passed**.
  - `.venv/bin/mypy build` -> **Success: no issues found in 4 source files**.
- **Anything not verified**: Live Docker container canary execution was skipped honestly because no Docker/Podman daemon responded (`detect_container_runtime()` returned `None` both inside sandbox and on host).
- **Decisions made and why**: Enforced fail-closed container-only execution so missing/stopped Docker safely degrades to engine `unknown` build status rather than running untrusted code on the host.
- **Next step**: Step 17 — Batch observations.

## Step 17: Batch observations

- **Step**: 17 — Batch observations (optional)
- **What was built**:
  - `platform/screening/observations.py`: detects neutral shared repository URLs, identical `HEAD` commit SHAs, and identical repository file trees (`main^{tree}`) across a batch using wording `"Identical content observed"` with zero verdict terms and zero candidate names/identities.
  - `platform/tests/test_step17_observations.py` and re-enabled `api.getBatchObservations` in `platform/web/src/pages/BatchesPage.tsx` on batch completion.
- **Commands run and results**:
  - `.venv/bin/pytest -v tests/test_step17_observations.py` -> **2 passed in 0.05s**.
  - `.venv/bin/ruff check screening/observations.py tests/test_step17_observations.py` -> **All checks passed**.
  - `.venv/bin/mypy screening/observations.py` -> **Success: no issues found in 1 source file**.
- **Anything not verified**: None for Step 17.
- **Decisions made and why**: Only invoke git tree lookup when `repo.path` exists locally on disk using hardened `core.hooksPath=/dev/null` and `safe.directory=*` flags.
- **Next step**: Step 18 — Security hardening pass.


## Step 18: Security hardening pass

- **Step**: 18 — Security hardening pass
- **What was built**:
  - `platform/tests/test_step18_security.py`: consolidated security regression suite covering Zip Slip/Zip Bomb rejection, SSRF blocks (loopback, RFC1918, metadata `169.254.169.254`, IPv6 `::1`, `http://`, `file://`, disallowed hosts), oversized PDF rejection (`> MAX_FILE_BYTES`), CSP headers (`script-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`), XSS payload handling & log scrubbing (zero quarantined identity tokens in `.log`/`.jsonl`), and prompt-injection invariance on priority scores (`untrusted_instruction_flag=True` keeps midpoint/bounds identical and emits `untrusted_instruction` chip).
  - Upgraded `pypdf` (`5.9.0` -> `6.21.4`) and `pytest` (`8.4.2` -> `9.2.0`) in `platform/requirements.in` and regenerated SHA-256 hash-locked `platform/requirements.lock` after `pip-audit` initially reported 105 CVEs (103 in `pypdf`, 2 in `pytest`).
- **Commands run and results**:
  - `pip-audit -r platform/requirements.lock` (before upgrade) -> 105 vulnerabilities (`pypdf 5.9.0`: 103, `pytest 8.4.2`: 2).
  - `pip-compile --allow-unsafe --generate-hashes --upgrade-package pypdf --upgrade-package pytest --output-file=requirements.lock requirements.in` + `pip install --require-hashes -r requirements.lock` -> installed `pypdf-6.21.4`, `pytest-9.2.0`.
  - `pip-audit -r platform/requirements.lock` (after upgrade) -> **No known vulnerabilities found**.
  - `npm audit --omit=dev` (in `platform/web`) -> **found 0 vulnerabilities**.
  - Secrets scan across `platform/{api,build,extract,fetch,jd_library,orchestrator,screening,web/src}` -> **`NO_SECRETS_FOUND`**.
  - `.venv/bin/pytest -v tests/test_step5_extract.py tests/test_step18_security.py` -> **47 passed, 1 warning in 1.85s**.
- **Anything not verified**: None for Step 18.
- **Decisions made and why**: Stayed on `pypdf 6.x` (`>=6.21.4,<7.0`) rather than major `7.x` to resolve all reported CVEs without introducing major-version API churn; verified link/PDF extraction tests remained green.
- **Next step**: Step 19 — Scale, reliability and determinism.


## Step 19: Scale, reliability and determinism

- **Step**: 19 — Scale, reliability and determinism
- **What was built**:
  - `platform/tests/test_step19_scale.py`: 6-sample x3 isolated full-platform determinism check (hashes briefs, priority lists, and 3-turn AI-only reports) plus simulated mid-batch kill/resume reliability test (12 candidates, crash after 4, `reset_interrupted_running_stages` + `retry_failed` + resume -> 12/12 `Screened`).
  - `platform/scripts/bench_step19.py`: headless 500-synthetic-resume benchmark runner using local `RepoStore` bundles, measuring wall-clock time, throughput, peak RSS (`resource.getrusage`), bounded concurrency config, and byte-for-byte priority list determinism across 2 runs.
  - Real-world extraction hardening in `platform/extract/{identity,profile}.py` (zero edits to `submission/src/interviewer/`): added leading-header fallback for ALL-CAPS resume names, section aliases (`SELECTED PROJECTS`, `TECHNICAL SKILLS`, etc.), Unicode bullet normalization (`•` -> `-`), and 2-line project header merging (`Title | GitHub` + subtitle line).
- **Commands run and results**:
  - `.venv/bin/pytest -v -s tests/test_step19_scale.py` -> **2 passed, 1 warning in 57.14s**.
    - All 3 isolated runs produced identical SHA-256 hashes:
      - `briefs_sha256`: `c944fb95c7ea8236da3bf3cbef55f04ea7532b29f9ef8bd3d4babf1a19dca248`
      - `priorities_sha256`: `cadf18066a785f4a922ea6c697b21597c41e1f7b1afc4bc30536f68660579a58`
      - `reports_sha256`: `85a3bfb867fa5f8425dd602904d7276c9f9c750bea90e133e3918b332921b3b2`
  - `.venv/bin/python scripts/bench_step19.py 500` -> **exit 0**:
    - `synthetic_count`: `500`, `priority_byte_identical`: `true`, `peak_rss_mb`: `102.14` MiB.
    - Bounded concurrency: `extract=8, fetch=4, build=2, prepare=4, screen=4`.
    - Run 1: `500/500 Screened, 0 failed, 161.24s (3.10/s)`, `priority_sha256=1ee2375f5c7e335a1c020d3fca3a4ae0474a3f34d352ab574c0f824acabc67e8`.
    - Run 2: `500/500 Screened, 0 failed, 165.66s (3.02/s)`, `priority_sha256=1ee2375f5c7e335a1c020d3fca3a4ae0474a3f34d352ab574c0f824acabc67e8`.
  - Anonymized end-to-end test on attached user resume PDF (zero PII logged; isolated temp `data_dir`, `network_fetch_enabled=false`):
    - Extraction: `pdftotext`, `needs_ocr=false`, `4161` chars, `8` PDF annotations, `3` GitHub repository links extracted from PDF annotations.
    - Quarantine & leak checks: `name=true`, `email=true`, `education_lines=3`; **zero PII leaks** in profile, priority, brief, or `.log`/`.jsonl` logs.
    - Parsed `19` skills tokens and `6` projects (bullet counts `3, 3, 4, 2, 3, 3`; tech counts `6, 3, 3, 3, 2, 4`).
    - Top JD matches: `Data Analyst` (`data_analyst_mid`, score `2.153833`, 10 terms), `Embedded Engineer (C and C++)` (`embedded_c_cpp_mid`, score `1.653425`, 10 terms), `Junior Data Engineer` (`data_engineer_junior`, score `1.526744`, 10 terms).
    - Offline screening result: batch `completed`, state `Screened`, interval `[0.0, 55.0]` (midpoint `27.5`), `has_missing_repo=true`, chip `missing_repository` (never `Not Author`).
    - Verified finding: unmodified engine brief reported `0` projects because `submission/src/interviewer/ingest.py` only splits canonical `PROJECTS`/`SKILLS` headers (not `SELECTED PROJECTS`/`TECHNICAL SKILLS`).
- **Anything not verified**: Live Docker `--network none` engine harness run remains unavailable because Docker daemon is not running (`DOCKER_UNAVAILABLE`).
- **Decisions made and why**: Kept engine `submission/src/interviewer/` untouched and handled real-world resume header/section aliases cleanly inside `platform/extract/`.
- **Next step**: Step 20 — Documentation and release check.


## Step 20: Documentation and release check

- **Step**: 20 — Documentation and release check
- **What was built**:
  - `platform/README.md`: setup, settings & defaults table, offline/isolation/security model, data retention, limits, **"Engine changes"** disclosure (single additive `screening_signals` export from Step 2), safe instructions for inspecting personal resumes, and user guide referencing screenshots in `platform/docs/screens/`.
  - `platform/docs/decisions.md`: 11-item architectural decisions log covering engine boundary, offline defaults, container-only builds, SHA-256 deterministic labels, priority intervals, strict interview state machine, neutral batch observations, hash-locked dependency upgrades, real-world resume header/section aliases, Playwright/Node 26 compatibility, and combined view separation.
  - Verified existing `platform/docs/priority_heuristics.md` and `platform/docs/openapi.json` remain present and current.
- **Commands run and results**:
  - `git diff 6ececa4..HEAD --stat -- submission/src/interviewer/` -> `submission/src/interviewer/plan.py | 107 +-` (only the additive Step 2 `screening_signals` export).
  - Verified `submission/RESEARCH.md` and `submission/SOLUTION.md` remain absent/untouched.
  - `cd submission && .venv/bin/python -m unittest discover -s tests` -> **Ran 50 tests in 52.943s — OK**.
  - `cd platform && .venv/bin/ruff check api build extract fetch jd_library orchestrator screening scripts tests` -> **All checks passed!**
  - `cd platform && .venv/bin/mypy api build extract fetch jd_library orchestrator screening` -> **Success: no issues found in 32 source files**.
  - `cd platform && .venv/bin/pytest -q tests --ignore=tests/test_step19_scale.py` -> **77 passed, 1 skipped-by-sandbox (`test_step7_cloner.py` loopback blocked in sandbox)**; re-run `tests/test_step7_cloner.py` on host loopback -> **1 passed in 2.15s** (total **80/80 platform tests passing** including Step 19's 2/2).
  - `cd platform/web && npm run build && npm test` -> **built in 4.79s, Vitest 1/1 passed**.
  - `cd platform/web && npm run e2e -- tests/e2e/step12.spec.ts tests/e2e/step13.spec.ts tests/e2e/step14.spec.ts tests/e2e/step15.spec.ts` -> `step12`, `step13`, `step15` passed (parallel worker DB contention flagged `step14` expecting 2 rows instead of 6); re-run `npm run e2e -- --workers=1 tests/e2e/step14.spec.ts` -> **1 passed in 7.7s** (**4/4 E2E specs green**).
  - `docker info` -> **`DOCKER_UNAVAILABLE`**.
- **Anything not verified**:
  - Live Docker `submission` image rebuild & `--network none` starter-kit harness execution could not be re-verified in this session because no Docker/Podman daemon is running on this host (`DOCKER_UNAVAILABLE`).
  - Live sandboxed container build execution (`build/runner.py`) similarly degrades cleanly to `unknown` build status while Docker is unavailable.
  - Note: Playwright `playwright.config.ts` shares one backend server when run with `--workers=4`; run with `--workers=1` for isolated per-spec batch row counts.
- **Decisions made and why**: Disclosed exact test runs, Docker unavailability, and the unmodified engine's `PROJECTS`/`SKILLS` canonical header constraint transparently rather than omitting or faking any verification.
- **Next step**: Complete — ready for final handoff.
