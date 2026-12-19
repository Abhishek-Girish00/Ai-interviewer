# Architectural Decisions Log

| # | Area | Decision | Why |
|---|---|---|---|
| 1 | Engine boundary | Keep `submission/src/interviewer/` decision logic strictly untouched; add only the Step 2 `screening_signals` export in `plan.py`. | Preserves audited fairness, determinism, and harness compatibility while giving the platform structured screening signals. |
| 2 | Offline-first defaults | `network_fetch_enabled=false` and `build_runner_enabled=false` by default. | Guarantees zero unexpected network calls or untrusted code execution out of the box. |
| 3 | Container-only builds | `build/runner.py` fails closed to `None` (`unknown` build status) when Docker/Podman is unavailable. | Never executes candidate repositories directly on the host machine. |
| 4 | Deterministic candidate IDs & labels | Hash-derived `candidate_id` and `Candidate 001`.. labels ordered by `resume_sha256`. | Eliminates upload-order and filename bias; guarantees reproducible batches and priority lists. |
| 5 | Interview Priority intervals | Report `[score_lower, score_upper]` + midpoint + verification chips instead of a single opaque score, and never drop missing-repo or failed-build candidates. | Makes missing evidence visually explicit as wide uncertainty intervals rather than silent rejection. |
| 6 | Strict interview state machine | Enforce `suggest -> asked -> record -> notes` (`409` out-of-order, `400` on 11th turn) and idempotent event-log replay. | Prevents protocol drift between UI, API, and engine stdio subprocesses. |
| 7 | Neutral batch observations | Report identical URLs, commit SHAs, or file trees solely as `"Identical content observed"` without verdicts or candidate names. | Surfaces legitimate overlap (e.g., team projects or forks) without making unverified plagiarism claims. |
| 8 | Hash-locked dependency upgrades | Upgraded `pypdf` (`5.9.0 -> 6.21.4`) and `pytest` (`8.4.2 -> 9.2.0`) and regenerated SHA-256 `requirements.lock` after `pip-audit` flagged 105 CVEs. | Resolved all reported CVEs without introducing `pypdf 7.x` major-version churn. |
| 9 | Real-world resume header/section aliases | Handled `SELECTED PROJECTS`, `TECHNICAL SKILLS`, Unicode bullets (`•`), 2-line project headers, and ALL-CAPS header names in `platform/extract/{identity,profile}.py` rather than modifying the engine. | Caught during end-to-end testing on an attached real PDF resume; preserves the engine untouched while fixing JD matching, profile extraction, and PII quarantine. |
| 10 | Playwright/Node 26 compatibility | Upgraded `platform/web` to `@playwright/test@1.66.1` reusing cached Chromium `1260`. | Avoided a Node `v26.11.1` hang inside Playwright `1.52.0` `module.register()` while keeping offline E2E green. |
| 11 | Combined view separation | Never merge un-interviewed priority scores with interviewed engine verdicts in one ranked list. | Prevents comparing pre-interview screening intervals against evidence-backed post-interview decisions. |
