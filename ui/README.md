# AI Interviewer Studio (Local Offline Web UI)

A complete, offline, privacy-first web interface for the AI Interviewer engine (`../submission/`), keeping `submission/src/interviewer/` completely unmodified.

## How to Run Locally

```bash
cd ai-interviewer/ui
make dev
```

Then open **http://127.0.0.1:8000**.

- **First-time sample data**: click **Load sample candidates** on the Dashboard (or run `make seed`) to load all 6 starter-kit sample candidates (`candidate_01`..`candidate_06`) and `ranking/job_description.md`.
- **Docker Compose**:
  ```bash
  cd ai-interviewer/ui
  make build
  docker compose up --build
  ```
  (Binds strictly to `127.0.0.1:8000` and mounts `../submission` and `../starter-kit` read-only.)

## Adding a Candidate & Job Description

1. Open **New interview** (`/new`).
2. Select an existing Job Description or upload/paste Markdown to preview exact extracted `must-have` and `nice-to-have` requirements.
3. Upload a PDF/text resume (extracted via `pdftotext` with `pypdf` fallback and sanitized; header lines are blurred when Blind Mode is ON and never sent to the engine).
4. Add project repositories via `.zip`, git `.bundle`, or local folder path (validated with hardened git flags on `main`; Zip Slip, Zip Bombs, symlinks, and bad magic bytes are rejected).
5. Provide build results (uploaded JSON/logs, manual entry, skipped -> `build_status: "unknown"`, or off-by-default isolated Docker sandbox).
6. Choose **Copilot** or **AI-only** mode and launch.

## Screens

- **Dashboard (`/`)**: Candidate & interview list filtered by job, mode, status, and verdict; sample loader; candidate data deletion.
- **Intake Wizard (`/new`)**: 6-step staged setup with live engine `start` SSE log streaming and cancel button.
- **Copilot Workspace (`/interviews/:id/copilot`)**: 3-pane layout with Interviewer Brief + evidence drawer triggers, suggested/modified/custom question turns (`X / 10` limit blocking turn 11), `Use this follow-up` action, and live 3-column Verified/Contradicted/Unclear notes.
- **AI-Only Driver (`/interviews/:id/ai-only`) & Candidate Portal (`/portal/:id?token=...`)**: Supports Human manual/token portal answers (showing only question & progress), Simulated Personas/Scripts (`SIMULATED` badge), optional off-by-default local Ollama, and Pause/Resume crash recovery.
- **Report & Evidence Drawer (`/interviews/:id/report`)**: Unmodified engine summary, Verdict, Skill levels (1–4 or Not established), Job Fit, Projects, searchable Heuristics audit, isolated Trust Findings panel, validation error banner, JSON/Markdown/Printable-PDF exports, and server-side evidence viewer (`code`, `commit`, `build`, `answer`, `resume`, `job_description`).
- **Ranking (`/ranking`)**: Enforces single identical JD, ranks finished reports via engine `rank`, highlights overlapping uncertainty intervals & `Inconclusive != Not Author`, runs a shuffled reproducibility double-check, and offers a side-by-side Compare view.
- **Transcript & Exact Replay (`/interviews/:id/replay`)**: Shows origin per turn and re-executes recorded protocol events in a fresh engine process to verify `identical` determinism.
- **Evaluation Lab (`/lab`) & Settings (`/settings`)**: Runs `submission/eval/{scorers,attacks,redteam}.py` read-only and configures Blind Mode, Local vs Docker execution, model toggles, and retention.

## Hard Limits & Privacy Defaults

- Max **10 questions** per interview (turn 11 blocked server-side and in UI).
- Timeouts: **600s** for `start` and `rank`, **20s** for other calls, **10s** graceful shutdown on EOF.
- Uploads capped at **25 MiB** per file / **100 MiB** per candidate / **5,000 files** / **60 MiB** uncompressed archive size.
- Strict Content Security Policy (`default-src 'self'`, zero CDNs, zero external fonts, zero analytics).
- **Blind Mode ON** by default; personal names, education, and pronouns never participate in engine scoring.

## Surprising Engine Behaviors Observed

1. **Skipped Build Results**: `submission/schemas/start_params.schema.json` only allows `"success"` or `"failure"` in `build_results[].status`. When an operator skips build checks, omitting the repo entry from `build_results` cleanly produces `build_status: "unknown"` inside engine planning.
2. **Engine JSON-Lines Parameter Names**: `AIInterviewerCopilot.start` expects `{resume, repos, job_description: {"path": ...}, build_results, mode}` (using `build_command`, `build_log_path`, `run_output_path`), `asked` expects `{"question": ...}`, `record` expects `{"candidate_answer": ...}`, and `rank` expects `reports: [{"candidate": ..., "report": ...}]` returning `{"ranking": [...]}`.
3. **Engine Stopping Signal**: `suggest()` returns `{"question": null, "reason": "..."}` when finished rather than a `stop` boolean flag, and may attach an optional `"answer_key_hint"`.

## Open Risks / Not Implemented

- Running the **Evaluation Lab** (`scorers.py` / `redteam.py`) or **Docker engine isolation** requires `submission/.venv` and/or Docker Desktop with the `submission` image built (`docker build -t submission ../submission`).
- Optional **Risky Isolated Container Build Runner** (`Step 4`) requires Docker Desktop and explicit user opt-in per run.
- Because the backend maintains per-interview engine subprocess handles and SSE subscriber queues in-process, `uvicorn` must run single-worker (`--workers 1`).
