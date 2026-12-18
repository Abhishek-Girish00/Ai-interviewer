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
