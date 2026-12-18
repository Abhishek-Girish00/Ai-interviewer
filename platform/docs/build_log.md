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
