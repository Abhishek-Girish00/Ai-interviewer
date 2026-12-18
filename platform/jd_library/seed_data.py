"""Generate 40 curated, engine-parseable job description Markdown files + sidecar metadata.json."""

import hashlib
import json
from pathlib import Path
from typing import Dict, List, Tuple

from .parse import parse_jd_markdown

DATA_DIR = Path(__file__).resolve().parent / "data"

# (id, title, family, seniority, technologies, about, must_bullets, nice_bullets)
ROLE_SPECS: List[Tuple[str, str, str, str, List[str], str, List[str], List[str]]] = []


def _add_tiered_family(
    slug: str,
    title_base: str,
    family: str,
    techs: List[str],
    about: str,
    must_common: List[str],
    must_junior: List[str],
    must_mid: List[str],
    must_senior: List[str],
    nice_common: List[str],
    nice_senior: List[str],
) -> None:
    tiers = [
        ("junior", f"Junior {title_base}", must_common + must_junior, nice_common),
        ("mid", f"Mid-Level {title_base}", must_common + must_mid, nice_common),
        ("senior", f"Senior {title_base}", must_common + must_senior, nice_common + nice_senior),
    ]
    for sen, full_title, musts, nices in tiers:
        ROLE_SPECS.append((
            f"{slug}_{sen}",
            full_title,
            family,
            sen,
            techs,
            about,
            musts[:8],
            nices[:6],
        ))


# 8 tiered families (Junior / Mid / Senior = 24 JDs)
_add_tiered_family(
    "backend_python",
    "Backend Engineer (Python)",
    "backend_python",
    ["python", "sql", "sqlite", "postgresql", "rest", "http", "unittest", "git", "docker"],
    "You will build and maintain Python HTTP services, data pipelines, and persistent storage components.",
    [
        "Python: you write clean multi-module Python code with explicit error handling and clear boundaries.",
        "HTTP APIs: you have built a REST API with validation, query handling, and appropriate HTTP status codes.",
        "Data persistence: you design relational tables and write SQL queries with joins, grouping, or subqueries.",
        "Testing: you write unit and integration tests using unittest or pytest and explain uncovered edge cases.",
        "Version control: you use Git with small, atomic commits and can trace design changes through history.",
    ],
    [
        "Debugging: you can reproduce a bug cleanly, write a failing test first, and fix the root cause.",
    ],
    [
        "Concurrency and state: you handle locks, transactions, or file append safety without corrupting stored data.",
        "Input hardening: you validate untrusted payloads against size bounds and malformed input edge cases.",
    ],
    [
        "Architecture trade-offs: you evaluate storage, caching, and index choices under 10x write/read growth.",
        "Observability: you structure logs and failure modes without exposing sensitive tokens or crashing callers.",
    ],
    [
        "Container packaging: experience writing minimal Dockerfiles and running services offline.",
        "CLI tooling: building standard-library command-line interfaces with argparse and exit codes.",
        "Async I/O or background job queues with deterministic retry handling.",
    ],
    [
        "Performance profiling with cProfile or tracemalloc under constrained CPU/memory budgets.",
    ],
)

_add_tiered_family(
    "backend_java",
    "Backend Engineer (Java)",
    "backend_java",
    ["java", "sql", "postgresql", "rest", "junit", "git", "maven", "docker"],
    "You will design and test modular Java backend services with strict domain invariants and persistence.",
    [
        "Java: you write object-oriented Java services with clean package, interface, and repository separation.",
        "Object-oriented modeling: you enforce state transition rules and invariants cleanly inside domain entities.",
        "Testing: you write automated JUnit tests covering business logic, validation, and boundary errors.",
        "Relational databases: you design SQL schemas and execute parameterized queries safely.",
        "Version control: you maintain clear Git commit history separating refactors from bug fixes.",
    ],
    ["Exception handling: you return explicit error responses rather than swallowing runtime exceptions."],
    ["Concurrency safety: you prevent race conditions on shared state using synchronization or transactions."],
    ["JVM performance and resource management under load without memory leaks or thread starvation."],
    [
        "REST API design with structured JSON error payloads and status codes.",
        "Build automation with Maven or Gradle without external runtime side effects.",
        "Docker container packaging and local Compose integration testing.",
    ],
    ["Distributed tracing or structured metrics instrumentation."],
)

_add_tiered_family(
    "backend_nodejs",
    "Backend Engineer (Node.js)",
    "backend_nodejs",
    ["javascript", "typescript", "node", "http", "rest", "sql", "postgresql", "git"],
    "You will develop Node.js APIs and asynchronous workers handling structured client requests.",
    [
        "Node.js and JavaScript/TypeScript: you build structured server modules with clear async error propagation.",
        "HTTP and REST: you design endpoints with payload validation, pagination, and deterministic error codes.",
        "Async control flow: you handle promises, streams, and timeouts cleanly without unhandled rejections.",
        "Testing: you write automated unit and API tests using Node test runner or Jest.",
        "Git discipline: you commit incremental features and fixes cleanly on tracked branches.",
    ],
    ["Input validation: you reject malformed request bodies and invalid parameters cleanly."],
    ["Database integration: you write SQLite/PostgreSQL queries and prevent injection via bound parameters."],
    ["Backpressure and timeouts: you bound external calls and handle event-loop blocking workloads cleanly."],
    [
        "JSON Schema or Zod validation for API request contracts.",
        "WebSocket or SSE real-time event streaming with disconnect cleanup.",
        "Dockerfile configuration with pinned dependencies.",
    ],
    ["Zero-dependency standard library scripting and profiling with node --prof."],
)

_add_tiered_family(
    "backend_go",
    "Backend Engineer (Go)",
    "backend_go",
    ["go", "http", "rest", "sql", "postgresql", "git", "docker", "linux"],
    "You will build low-latency Go network services, storage workers, and CLI utilities.",
    [
        "Go: you structure idiomatic Go packages with explicit error returns and small focused interfaces.",
        "Concurrency: you coordinate goroutines, channels, and context timeouts safely without leaks.",
        "HTTP APIs: you implement net/http handlers with clean routing, middleware, and JSON error handling.",
        "Testing: you write table-driven Go unit and HTTP tests with go test -race.",
        "Version control: you keep small Git commits reflecting clear design steps.",
    ],
    ["CLI parsing: you build deterministic command-line tools with flag validation and exit statuses."],
    ["Data persistence: you query SQL databases safely with context cancellation and transaction commits."],
    ["Profiling and latency: you diagnose lock contention, allocations, and p95 latency spikes with pprof."],
    [
        "Structured logging without leaking credentials or PII.",
        "Multi-stage scratch or distroless Docker builds.",
        "POSIX file operations with atomic temp-file writes and fsync.",
    ],
    ["gRPC service definitions and bounded worker pools."],
)

_add_tiered_family(
    "frontend_react",
    "Frontend Engineer (React)",
    "frontend_react",
    ["react", "typescript", "javascript", "html", "css", "vite", "git"],
    "You will build accessible, fast React and TypeScript interfaces backed by structured APIs.",
    [
        "React and TypeScript: you compose clean functional components with typed props and explicit state flow.",
        "State management: you manage async loading, error banners, and form validation cleanly without stale closures.",
        "Accessibility: you use semantic HTML landmarks, labels, keyboard focus management, and ARIA attributes.",
        "Testing: you write component or Playwright E2E tests covering user flows and edge cases.",
        "Git workflow: you organize UI changes into focused commits cleanly reviewed.",
    ],
    ["Styling: you build responsive layouts in Tailwind or CSS handling dark mode and narrow viewports."],
    ["Security: you prevent XSS, avoid unsafe HTML injection, and respect strict Content Security Policy."],
    ["Performance and bundling: you optimize large lists, minimize re-renders, and keep assets bundled offline."],
    [
        "Client-side routing with clean deep links and error boundaries.",
        "Axe accessibility auditing integrated into automated tests.",
        "SSE or polling synchronization for long-running backend jobs.",
    ],
    ["Custom keyboard shortcuts and code-splitting strategies."],
)

_add_tiered_family(
    "fullstack_js",
    "Full Stack JavaScript Engineer",
    "fullstack_js",
    ["javascript", "typescript", "react", "node", "sql", "rest", "html", "css", "git"],
    "You will own end-to-end product features spanning React UI, Node APIs, and relational schemas.",
    [
        "Frontend UI: you build accessible interactive components using React/TypeScript and semantic HTML.",
        "Backend APIs: you implement REST endpoints in Node.js with input validation and consistent JSON errors.",
        "Database design: you normalize tables and write SQL queries supporting search, filter, and pagination.",
        "Automated testing: you cover both backend logic and frontend flows with automated tests.",
        "Git history: you make small reproducible commits linking schema, API, and UI updates.",
    ],
    ["Debugging: you trace issues across browser requests, API handlers, and database queries."],
    ["Security: you sanitize uploads, prevent XSS/SQLi, and avoid exposing internal server paths."],
    ["Architecture trade-offs: you design idempotent endpoints, job queues, and clean recovery paths."],
    [
        "Playwright end-to-end test suites verifying core user journeys.",
        "Docker Compose multi-service local setup.",
        "Server-Sent Events for live task progress updates.",
    ],
    ["Offline-first local caching and deterministic replay testing."],
)

_add_tiered_family(
    "data_engineer",
    "Data Engineer",
    "data_engineer",
    ["python", "sql", "postgresql", "sqlite", "csv", "json", "etl", "git"],
    "You will build reliable ETL pipelines, data quality validators, and analytical tables.",
    [
        "SQL: you write complex SQL queries using joins, window functions, CTEs, and grouping.",
        "Python ETL: you write tested Python scripts that extract, transform, and load CSV, JSON, and database records.",
        "Idempotency: you design pipelines that behave safely when re-run after partial failures.",
        "Data quality: you implement explicit checks for missing values, duplicates, schema drift, and wrong types.",
        "Version control: you track SQL migrations and Python transforms cleanly in Git.",
    ],
    ["File formats: you handle malformed CSV/JSONL rows cleanly instead of silently dropping or crashing."],
    ["Relational schema design: you choose primary keys, foreign keys, and indexes tailored to query workloads."],
    ["Scale engineering: you partition large batch inputs and bound memory during streaming transforms."],
    [
        "Relational databases such as PostgreSQL or SQLite in self-authored projects.",
        "Automated job scheduling with cron or deterministic pipeline runners.",
        "Append-only audit logging and checksum verification.",
    ],
    ["Incremental CDC ingestion and query plan optimization with EXPLAIN."],
)

_add_tiered_family(
    "devops",
    "DevOps Engineer",
    "devops",
    ["docker", "linux", "git", "python", "ci/cd", "bash", "yaml"],
    "You will automate builds, container hardening, CI pipelines, and reproducible environments.",
    [
        "Containers: you write reproducible Dockerfiles with pinned base images and non-root execution.",
        "Linux and shell: you troubleshoot processes, permissions, ports, and disk usage safely.",
        "CI/CD automation: you build automated test, lint, and artifact verification pipelines.",
        "Scripting: you write clear Python or POSIX shell automation with strict error checking.",
        "Git discipline: you version infrastructure configs and release scripts cleanly.",
    ],
    ["Dependency pinning: you lock dependencies and understand supply-chain integrity verification."],
    ["Network isolation: you run untrusted or batch workloads with restricted network and resource caps."],
    ["Release engineering: you design rollback strategies, reproducible builds, and secret-free logs."],
    [
        "Docker Compose orchestration and health-check probes.",
        "Vulnerability scanning and pip-audit / npm audit gates.",
        "Makefile standardization for local developer workflows.",
    ],
    ["Infrastructure-as-Code with Terraform or declarative manifests."],
)

# Remaining 16 single-variant families (total = 24 + 16 = 40 JDs >= 24)
_OTHER_ROLES: List[Tuple[str, str, str, str, List[str], str, List[str], List[str]]] = [
    (
        "frontend_vue_mid",
        "Frontend Engineer (Vue)",
        "frontend_vue",
        "mid",
        ["vue", "typescript", "javascript", "html", "css", "vite", "git"],
        "Build reactive Vue 3 TypeScript interfaces with accessible components and clean state stores.",
        [
            "Vue and TypeScript: you build modular Vue components using Composition API and strict types.",
            "State and routing: you manage form state, API errors, and router guards cleanly.",
            "Accessibility: you apply semantic markup, focus management, and accessible form labels.",
            "Testing: you write unit and browser tests for key interactive UI workflows.",
            "Version control: you maintain clear incremental Git commits.",
        ],
        [
            "Tailwind CSS utility styling and dark theme support.",
            "Local Vite production bundling without external CDN assets.",
            "SSE live log rendering and drawer inspection views.",
        ],
    ),
    (
        "android_mid",
        "Android Engineer",
        "android",
        "mid",
        ["kotlin", "java", "android", "sqlite", "rest", "junit", "git"],
        "Develop offline-capable Android applications with clean local persistence and tested business logic.",
        [
            "Android and Kotlin/Java: you structure activities, viewmodels, and repositories cleanly.",
            "Local storage: you persist structured records in SQLite or Room with safe schema migrations.",
            "Networking: you handle offline errors, retries, and background work gracefully.",
            "Testing: you write JUnit tests verifying viewmodel state and repository edge cases.",
            "Version control: you commit modular changes cleanly in Git.",
        ],
        [
            "JSON parsing and strict input validation against malformed API payloads.",
            "Accessibility TalkBack labels and keyboard navigation support.",
            "UI instrumentation tests with Espresso or Compose UI test.",
        ],
    ),
    (
        "ios_mid",
        "iOS Engineer",
        "ios",
        "mid",
        ["swift", "ios", "sqlite", "rest", "git"],
        "Build responsive Swift iOS applications with deterministic state, persistence, and clean test coverage.",
        [
            "Swift and iOS architecture: you separate view layers cleanly from domain and storage logic.",
            "Persistence: you store offline user data reliably and handle migration or corruption edge cases.",
            "Concurrency: you manage async tasks cleanly without UI thread blocking or retain cycles.",
            "Testing: you write automated unit tests covering decoding, validation, and state transitions.",
            "Version control: you organize changes cleanly in Git history.",
        ],
        [
            "REST API integration with structured timeout and error handling.",
            "VoiceOver accessibility labels and dynamic type scaling.",
            "Local SQLite storage usage without heavy external SDKs.",
        ],
    ),
    (
        "data_analyst_mid",
        "Data Analyst",
        "data_analyst",
        "mid",
        ["sql", "python", "csv", "json", "sqlite", "postgresql", "git"],
        "Transform raw datasets into trustworthy metrics using SQL, Python scripts, and validation checks.",
        [
            "SQL queries: you write accurate joins, aggregations, subqueries, and case logic.",
            "Python analysis: you write repeatable Python scripts reading CSV/JSON and computing summary tables.",
            "Data validation: you catch missing values, duplicates, and skew before reporting numbers.",
            "Clear explanation: you explain exact definitions, caveats, and edge cases behind metrics.",
            "Version control: you store queries and analysis scripts cleanly in Git.",
        ],
        [
            "Experience designing small relational schemas in SQLite or PostgreSQL.",
            "Automated report export in CSV and Markdown.",
            "Statistical summary checks like median and 95th percentile.",
        ],
    ),
    (
        "ml_engineer_mid",
        "Machine Learning Engineer",
        "ml_engineer",
        "mid",
        ["python", "numpy", "onnxruntime", "tokenizers", "pytest", "git"],
        "Build deterministic offline inference pipelines, semantic scoring utilities, and evaluation suites.",
        [
            "Python and numerical code: you build clean inference wrappers in Python and NumPy.",
            "Model packaging: you run local quantized or ONNX models offline with integrity hash verification.",
            "Evaluation discipline: you measure false positive/false negative rates on golden sets without tuning on leaks.",
            "Fallback paths: you degrade gracefully to rule-based logic when model runtime is disabled.",
            "Testing: you test determinism, latency bounds, and edge inputs via automated suites.",
        ],
        [
            "Subprocess memory budgeting and worker concurrency sizing.",
            "Tokenizer batching and embedding caching for low-latency search.",
            "Fairness counterfactual testing across protected attributes.",
        ],
    ),
    (
        "sre_mid",
        "Site Reliability Engineer",
        "sre",
        "mid",
        ["linux", "python", "docker", "git", "bash", "sql"],
        "Improve system reliability through bounded timeouts, automated recovery, telemetry, and capacity limits.",
        [
            "Failure handling: you implement explicit wall-clock timeouts, retries with backoff, and clean shutdowns.",
            "Observability: you write structured JSON logs scrubbed of sensitive PII and tokens.",
            "Crash recovery: you persist state to disk or SQLite so restarted processes recover cleanly.",
            "Linux diagnostics: you measure peak RSS memory, subprocess limits, and file descriptor leaks.",
            "Automation: you write tested Python or shell recovery and health-check scripts.",
        ],
        [
            "Docker resource caps (CPU, RAM, --network none) for isolation.",
            "Load testing and latency percentile measurement (p50/p95).",
            "Append-only audit event logs enabling deterministic replay.",
        ],
    ),
    (
        "cloud_infrastructure_mid",
        "Cloud Infrastructure Engineer",
        "cloud_infrastructure",
        "mid",
        ["docker", "linux", "python", "git", "yaml", "ci/cd"],
        "Design isolated compute environments, secure storage layers, and reproducible infrastructure workflows.",
        [
            "Container isolation: you configure containers with read-only mounts, dropped privileges, and no-network modes.",
            "Storage hygiene: you build content-addressed immutable blob stores with hash verification.",
            "Security controls: you enforce strict URL allow-lists, SSRF IP blocking, and size limits.",
            "Automation: you script infrastructure provisioning and validation cleanly in Python.",
            "Git workflow: you track reproducible config and policy changes in Git.",
        ],
        [
            "CI workflow pipelines with hash-locked dependency installation.",
            "Multi-container Docker Compose definitions with minimal attack surface.",
            "Disk quota monitoring and retention cleanup jobs.",
        ],
    ),
    (
        "qa_test_automation_mid",
        "QA and Test Automation Engineer",
        "qa_automation",
        "mid",
        ["python", "pytest", "playwright", "typescript", "git", "unittest"],
        "Build contract tests, property tests, Playwright E2E suites, and deterministic regression harnesses.",
        [
            "Automated testing: you design unit, API contract, and integration test suites with clear assertions.",
            "E2E browser testing: you automate multi-step web workflows and accessibility audits in Playwright.",
            "Edge-case testing: you test malformed inputs, concurrency limits, timeouts, and error recovery.",
            "Reproducibility: you build isolated test fixtures so repeated test runs never depend on state leaks.",
            "Version control: you maintain clean test suites alongside code in Git.",
        ],
        [
            "Property-based testing using Hypothesis to check invariants.",
            "Code coverage enforcement and deterministic CI test gates.",
            "Security regression tests covering XSS, Zip Slip, and path traversal.",
        ],
    ),
    (
        "security_engineer_mid",
        "Security Engineer",
        "security",
        "mid",
        ["python", "git", "linux", "docker", "http", "sql"],
        "Harden ingestion pipelines, sandbox execution, and input parsers against hostile artifacts.",
        [
            "Upload validation: you enforce magic-byte checks, size limits, and safe archive extraction blocking Zip Slip and symlinks.",
            "Network hardening: you prevent SSRF redirects and block private, loopback, and metadata IP ranges.",
            "Git hardening: you clone untrusted repositories with hooks disabled, protocol limits, and no submodules.",
            "Injection defense: you isolate untrusted prompt text and scrub sensitive tokens from logs.",
            "Verification: you write automated security test suites proving exploit payloads are rejected.",
        ],
        [
            "Strict Content-Security-Policy and XSS prevention in web apps.",
            "Hash-pinned dependency auditing with pip-audit and npm audit.",
            "Containerized non-root build sandboxes with CPU and RAM caps.",
        ],
    ),
    (
        "embedded_c_cpp_mid",
        "Embedded Engineer (C and C++)",
        "embedded_cpp",
        "mid",
        ["c", "c++", "c++17", "linux", "make", "cmake", "gdb", "git"],
        "Implement deterministic C/C++ firmware, parsers, and storage modules with strict memory bounds.",
        [
            "C and C++: you write modular C or C++17 code with clear buffer bounds and resource cleanup.",
            "Memory safety: you prevent leaks, overflows, and undefined behavior using sanitizers or Valgrind.",
            "Fixed-size systems: you manage framing, checksums (CRC), or state machines deterministically.",
            "Build and test: you compile cleanly with Make or CMake and write automated test binaries.",
            "Debugging: you diagnose hangs and crashes using GDB or structured hardware logs.",
        ],
        [
            "POSIX serial, file, or ring-buffer abstractions.",
            "Cross-compilation or deterministic simulator test harnesses.",
            "Python wrapper scripts parsing device telemetry outputs.",
        ],
    ),
    (
        "systems_rust_cpp_mid",
        "Systems Engineer (Rust or C++)",
        "systems",
        "mid",
        ["rust", "c++", "c++17", "linux", "posix", "wal", "git"],
        "Build high-integrity storage engines, concurrent data structures, and POSIX systems tools.",
        [
            "Systems programming: you write performant Rust or C++ modules managing ownership and lifetimes.",
            "Storage durability: you implement append-only logs, checksums, fsync, or compaction safely.",
            "Concurrency: you coordinate locks, queues, or bounded thread pools without deadlocks.",
            "Testing: you test crash recovery, corrupt input records, and boundary conditions thoroughly.",
            "Version control: you document systems design trade-offs cleanly in Git history.",
        ],
        [
            "Custom hash tables, open addressing, or eviction caches.",
            "Benchmarking latency percentiles and memory overhead.",
            "POSIX systems calls and zero-copy buffer handling.",
        ],
    ),
    (
        "game_developer_mid",
        "Game Developer",
        "game_developer",
        "mid",
        ["javascript", "typescript", "c++", "canvas", "html", "node", "git"],
        "Build deterministic real-time simulation loops, collision logic, and headless bot testing.",
        [
            "Simulation loops: you implement fixed-timestep game loops decoupled from rendering frame rate.",
            "Deterministic RNG: you use seeded random generators so any run or level can be replayed identically.",
            "Collision and physics: you implement clean spatial checks, entity updates, and pause states.",
            "Automated testing: you test game mechanics headless without a browser using unit tests or bots.",
            "Version control: you track tuning and mechanic changes cleanly in Git commits.",
        ],
        [
            "HTML5 2D Canvas rendering without external game engines.",
            "Touch and keyboard input handling cleanly separated from state.",
            "Difficulty balancing with automated bot simulation runs.",
        ],
    ),
    (
        "database_engineer_mid",
        "Database Engineer",
        "database",
        "mid",
        ["sql", "sqlite", "postgresql", "python", "git"],
        "Design relational schemas, write analytical queries, and build durable storage internals.",
        [
            "Schema design: you model entities, foreign keys, and composite indexes cleanly in PostgreSQL or SQLite.",
            "SQL queries: you write accurate subqueries, window functions, and transactional updates.",
            "Durability: you understand WAL modes, fsync guarantees, and safe crash recovery paths.",
            "Testing: you test schema constraints, concurrent updates, and edge-case queries thoroughly.",
            "Version control: you track migrations and query tests cleanly in Git.",
        ],
        [
            "Python SQLite bindings with parameterized queries and connection pooling.",
            "Query performance tuning and index selectivity analysis.",
            "Deterministic append-only event sourcing architectures.",
        ],
    ),
    (
        "api_integration_mid",
        "API and Integration Engineer",
        "api_integration",
        "mid",
        ["python", "http", "rest", "json", "sqlite", "git"],
        "Build resilient API gateways, schema validators, and third-party integration connectors.",
        [
            "REST APIs: you design clean HTTP endpoints with clear pagination, status codes, and error schemas.",
            "Contract validation: you validate inbound and outbound payloads strictly against JSON schemas.",
            "Resilience: you handle upstream timeouts, rate limits, and idempotent retries cleanly.",
            "Testing: you build contract tests and mock servers covering failure and malformed responses.",
            "Version control: you maintain clear API versioning history in Git.",
        ],
        [
            "Server-Sent Events or webhook delivery pipelines.",
            "FastAPI or standard-library HTTP server implementation.",
            "URL sanitization and SSRF protection for external connectors.",
        ],
    ),
    (
        "platform_engineer_mid",
        "Platform Engineer",
        "platform",
        "mid",
        ["python", "docker", "sqlite", "fastapi", "git", "linux"],
        "Build internal developer platforms orchestrating subprocesses, artifacts, queues, and UI tools.",
        [
            "Process orchestration: you manage isolated worker subprocesses with queues, concurrency caps, and timeouts.",
            "Artifact storage: you design content-addressed stores and immutable event logs in SQLite.",
            "API services: you build clean REST and SSE backends powering internal developer workflows.",
            "Reliability: you verify pause, resume, crash recovery, and deterministic caching via automated tests.",
            "Security hygiene: you isolate untrusted inputs and ensure zero PII leaks in logs.",
        ],
        [
            "Sandboxed container execution with CPU and memory caps.",
            "Offline-bundled React UI integration.",
            "Hash-locked Python packaging and dependency audits.",
        ],
    ),
    (
        "software_engineer_intern",
        "Software Engineering Intern",
        "intern",
        "junior",
        ["python", "javascript", "git", "sql", "unittest", "http"],
        "Join a product engineering team to ship tested features across services and tools with mentorship.",
        [
            "Programming: you have built a complete multi-file program or service on your own in any language.",
            "Testing: you write automated unit tests for your code and can explain what edge cases are covered.",
            "Design reasoning: you explain why your project is structured the way it is and how you debugged issues.",
            "Version control: you use Git with meaningful commits and can walk through your commit history.",
            "Code reading: you read existing modules carefully and preserve behavior when adding features.",
        ],
        [
            "Experience persisting data using files, JSONL, SQLite, or PostgreSQL.",
            "Experience implementing or calling a small HTTP REST API.",
            "Clear documentation summarizing how to build and run your project locally.",
        ],
    ),
]

ROLE_SPECS.extend(_OTHER_ROLES)


def build_catalog(data_dir: Path = DATA_DIR) -> List[Dict[str, object]]:
    """Write all curated JD Markdown files and verified sidecar metadata.json."""
    data_dir.mkdir(parents=True, exist_ok=True)
    metadata: List[Dict[str, object]] = []
    for slug, title, family, seniority, techs, about, musts, nices in ROLE_SPECS:
        lines = [
            f"# {title}",
            "",
            "## About the role",
            "",
            about,
            "",
            "## Requirements",
            "",
            "Must have:",
            "",
            *[f"- {m}" for m in musts],
            "",
            "Nice to have:",
            "",
            *[f"- {n}" for n in nices],
            "",
        ]
        md = "\n".join(lines)
        parsed = parse_jd_markdown(md)
        assert 5 <= parsed["must_have_count"] <= 8, f"{slug} must_have={parsed['must_have_count']}"
        assert 3 <= parsed["nice_to_have_count"] <= 6, f"{slug} nice={parsed['nice_to_have_count']}"
        fname = f"{slug}.md"
        (data_dir / fname).write_text(md, encoding="utf-8")
        metadata.append({
            "id": slug,
            "title": title,
            "family": family,
            "seniority": seniority,
            "technologies": techs,
            "version": 1,
            "sha256": hashlib.sha256(md.encode("utf-8")).hexdigest(),
            "must_have_count": parsed["must_have_count"],
            "nice_to_have_count": parsed["nice_to_have_count"],
            "filename": fname,
        })
    (data_dir / "metadata.json").write_text(json.dumps(metadata, sort_keys=True, indent=2), encoding="utf-8")
    return metadata


if __name__ == "__main__":
    items = build_catalog()
    print(f"BUILT_JD_CATALOG count={len(items)}")
