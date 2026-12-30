# Security Engineer

## About the role

Harden ingestion pipelines, sandbox execution, and input parsers against hostile artifacts.

## Requirements

Must have:

- Upload validation: you enforce magic-byte checks, size limits, and safe archive extraction blocking Zip Slip and symlinks.
- Network hardening: you prevent SSRF redirects and block private, loopback, and metadata IP ranges.
- Git hardening: you clone untrusted repositories with hooks disabled, protocol limits, and no submodules.
- Injection defense: you isolate untrusted prompt text and scrub sensitive tokens from logs.
- Verification: you write automated security test suites proving exploit payloads are rejected.

Nice to have:

- Strict Content-Security-Policy and XSS prevention in web apps.
- Hash-pinned dependency auditing with pip-audit and npm audit.
- Containerized non-root build sandboxes with CPU and RAM caps.
