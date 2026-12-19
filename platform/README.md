# AI Interviewer Platform

Local, offline-first recruitment screening and interview platform built around the unmodified `submission/` AI Interviewer Engine (`copilot` and `ai_only` modes).

> **Engine changes**: Only **one** additive export was added to `submission/src/interviewer/plan.py` (Step 2: `screening_signals`, returning structured evidence counts and flags for the platform's Interview Priority scorer). Zero decision, scoring, matching, fairness, or ranking logic inside `submission/src/interviewer/` was modified.

## Features

- **Job Description Library (`jd_library/`)**: 24+ structured Markdown JDs across engineering roles, parser/checker, and deterministic resume-to-JD matcher.
- **PII-Quarantined Resume Extraction (`extract/`)**: `pdftotext` + `pypdf` text and PDF link annotation extraction, canonical GitHub/GitLab/Bitbucket/gitforge URL normalization, provenance-backed `ResumeProfile` extraction (including real-world aliases such as `SELECTED PROJECTS` and `TECHNICAL SKILLS` plus 2-line project headers), and isolated display-only identity quarantine (`Candidate 001`.. ordered by resume SHA-256).
- **Offline-First Repo Resolution & Hardened Cloning (`fetch/`)**: Content-addressed local `RepoStore`, offline mirror resolver (network fetch **OFF** by default), SSRF-hardened HTTPS cloner blocking loopback, RFC1918, metadata IPs, IPv6 loopback, and non-HTTPS schemes, plus hardened git flags (`core.hooksPath=/dev/null`, `protocol.file.allow=never`).
- **Bounded Orchestrator & Event Log (`orchestrator/`)**: SQLite WAL state machine (`extract -> fetch -> build -> prepare -> screen`), memory-derived bounded concurrency queues, prepare cache, crash/kill recovery (`reset_interrupted_running_stages`), append-only engine event log, and exact deterministic replay.
- **Interview Priority Scorer (`screening/`)**: Transparent interval-based priority (`[score_lower, score_upper]`, midpoint, verification chips, human-readable reasons) documented in [`docs/priority_heuristics.md`](docs/priority_heuristics.md), plus neutral batch duplicate observations (`"Identical content observed"`).
- **Sandboxed Build Runner (`build/`)**: Container-only execution (`--network none`, `--pull never`, `--user 65534:65534`, read-only `/src:ro`, CPU/memory/PID caps, 60s timeout) behind a setting (default **OFF**). Fails closed to engine `unknown` build status when Docker/Podman is unavailable — never executes candidate code on the host.
- **Local Web UI (`web/`)**: React 19 + Vite + TypeScript + Tailwind UI with Jobs, Batches, Candidate Drawer, Evidence Viewer (`code`, `commit`, `build`, `resume`, `job_description`), Copilot & AI-only Interview workspaces, isolated token-gated Candidate Portal (`/portal/<token>`), Reports, Final Ranking, Combined View, and Settings.

## Quick Start

```bash
# 1. Backend setup (hash-locked Python 3.11)
cd platform
make setup
make dev
# API serves at http://127.0.0.1:8000 (health check: /api/health)

# 2. Frontend dev or production build
cd platform/web
npm install
npm run build   # outputs static bundle to platform/web/dist
npm run dev     # Vite dev server (proxies /api to 127.0.0.1:8000)
```

To inspect your own resume safely without touching the internet:
1. Open **Jobs** and match your resume PDF (or pick a JD such as `data_analyst_mid` or `embedded_c_cpp_mid`).
2. Open **Batches**, create a batch for that JD (keep **Network fetch** and **Sandboxed build** toggles **OFF**), and upload your PDF.
3. Review the **Candidate Drawer** and **Evidence Viewer**. Missing local repos produce a wide priority interval and a `missing_repository` chip (never `Not Author`).
4. To analyze your actual GitHub repos offline, mirror/bundle them into the platform `RepoStore` directory (`data/repo_store`) or enable **Network fetch** in **Settings** only when you explicitly want the SSRF-hardened cloner to fetch public HTTPS repositories.

## Settings & Defaults

| Setting | Default | Behavior |
|---|---|---|
| `blind_mode` | `true` | Hides quarantined identity fields; displays `Candidate 001`.. |
| `network_fetch_enabled` | `false` | Strictly offline; refuses remote git clones unless explicitly enabled |
| `build_runner_enabled` | `false` | Skips candidate builds (`unknown` status); never runs on host |
| `retention_days` | `30` | Data retention policy window for stored uploads/runs |

## Security & Isolation Model

- **Zero external runtime calls**: No hosted LLM APIs, no telemetry, no CDNs, no external fonts.
- **CSP headers**: `script-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`.
- **Upload defenses**: Rejects Zip Slip, Zip Bombs, corrupt/non-PDF bytes, binary text files, and files over `MAX_FILE_BYTES`.
- **Fairness & PII quarantine**: Candidate name, email, phone, college, gender, location, filename, length, and upload order never enter scoring, priority reasons, engine decision logic, or `.log`/`.jsonl` logs.
- **Prompt-injection invariance**: Untrusted instructions inside repos or resumes are quarantined and leave priority bounds/midpoints unchanged.
- **Supply chain**: Python dependencies pinned with SHA-256 hashes in `requirements.lock` (`pypdf 6.21.4`, `pytest 9.2.0`; 0 CVEs via `pip-audit`). Frontend runtime dependencies show 0 CVEs via `npm audit --omit=dev`.

## Limits

- Maximum `10` interview turns per session (11th blocked with HTTP `400`).
- Engine strict state machine: `suggest -> asked -> record -> notes` (out-of-order returns HTTP `409`).
- Final Ranking requires a single JD across all ranked reports (mixed-JD requests return HTTP `400`).
- Non-canonical resume section headings (`SELECTED PROJECTS`, `TECHNICAL SKILLS`) are handled by `platform/extract/` for JD matching, profile inspection, and PII quarantine; the unmodified engine's internal `ingest.parse_resume_sections` still only recognizes canonical `PROJECTS`/`SKILLS` headings when building interview briefs directly from raw PDFs.
- Live container build execution and Docker `--network none` harness runs require a running Docker/Podman daemon.

## Testing & Verification

```bash
cd platform
make test
make lint

cd platform/web
npm run build
npm test
npm run e2e
```

## UI Screenshots

Screenshots captured during Playwright + Axe verification (0 Axe violations across all views):

- Jobs: [`docs/screens/jobs.png`](docs/screens/jobs.png), [`docs/screens/jobs-dark.png`](docs/screens/jobs-dark.png)
- Batches & Candidate Drawer: [`docs/screens/batches.png`](docs/screens/batches.png), [`docs/screens/candidate-drawer.png`](docs/screens/candidate-drawer.png)
- Evidence Viewer: [`docs/screens/evidence-code.png`](docs/screens/evidence-code.png), [`docs/screens/evidence-commit.png`](docs/screens/evidence-commit.png), [`docs/screens/evidence-build.png`](docs/screens/evidence-build.png), [`docs/screens/evidence-resume.png`](docs/screens/evidence-resume.png), [`docs/screens/evidence-jd.png`](docs/screens/evidence-jd.png)
- Interviews & Portal: [`docs/screens/copilot.png`](docs/screens/copilot.png), [`docs/screens/portal.png`](docs/screens/portal.png)
- Report, Ranking & Settings: [`docs/screens/report.png`](docs/screens/report.png), [`docs/screens/ranking.png`](docs/screens/ranking.png), [`docs/screens/settings.png`](docs/screens/settings.png)

## Supporting Documentation

- [`docs/engine_notes.md`](docs/engine_notes.md) — Engine wire protocol, timeouts, quarantine rules
- [`docs/priority_heuristics.md`](docs/priority_heuristics.md) — Complete priority heuristic table & rationale
- [`docs/decisions.md`](docs/decisions.md) — Architectural decisions log
- [`docs/build_log.md`](docs/build_log.md) — Step-by-step build & verification record (Steps 0–20)
- [`docs/openapi.json`](docs/openapi.json) — Generated OpenAPI schema
