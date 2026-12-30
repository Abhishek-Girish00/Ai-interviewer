# Site Reliability Engineer

## About the role

Improve system reliability through bounded timeouts, automated recovery, telemetry, and capacity limits.

## Requirements

Must have:

- Failure handling: you implement explicit wall-clock timeouts, retries with backoff, and clean shutdowns.
- Observability: you write structured JSON logs scrubbed of sensitive PII and tokens.
- Crash recovery: you persist state to disk or SQLite so restarted processes recover cleanly.
- Linux diagnostics: you measure peak RSS memory, subprocess limits, and file descriptor leaks.
- Automation: you write tested Python or shell recovery and health-check scripts.

Nice to have:

- Docker resource caps (CPU, RAM, --network none) for isolation.
- Load testing and latency percentile measurement (p50/p95).
- Append-only audit event logs enabling deterministic replay.
