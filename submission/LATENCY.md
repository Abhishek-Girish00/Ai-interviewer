# Latency, Memory, and Efficiency Report

- **Platform**: `darwin` (`arm64`, `10` CPU cores, `Python 3.9.6`)
- **Model backend**: `onnx_bge_small_en_v1.5_q8` (hash-pinned `Xenova/bge-small-en-v1.5` quantized ONNX on CPU when `INTERVIEWER_NO_MODEL!=1`)
- **Peak RSS**: `335.61 MB`
- **Peak VRAM**: `0 MB (no NVIDIA GPU detected)`
- **Stateless `rank()` (6 candidates)**: `0.37 ms` (limit: 600,000 ms)

## Per-Method Latency Percentiles (ms)

| Method | Calls | p50 (ms) | p95 (ms) | max (ms) | Limit (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `start` | 12 | 390.2 | 437.3 | 437.7 | 600000 |
| `suggest` | 120 | 1.33 | 2.71 | 3.01 | 20000 |
| `asked` | 119 | 0.01 | 0.01 | 0.01 | 20000 |
| `record` | 119 | 5.29 | 39.91 | 51.19 | 20000 |
| `notes` | 119 | 0.0 | 0.0 | 0.0 | 20000 |
| `report` | 12 | 9.6 | 12.6 | 13.0 | 20000 |

## Per-Candidate Breakdown

| Candidate | Mode | Turns | `start` (ms) | `suggest` max (ms) | `record` max (ms) | `report` (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `candidate_01` | `copilot` | 10 | 403.1 | 2.22 | 8.25 | 9.6 |
| `candidate_01` | `ai_only` | 10 | 390.6 | 2.15 | 8.08 | 9.6 |
| `candidate_02` | `copilot` | 10 | 437.7 | 3.01 | 37.58 | 13.0 |
| `candidate_02` | `ai_only` | 9 | 437.3 | 2.98 | 37.92 | 12.6 |
| `candidate_03` | `copilot` | 10 | 390.2 | 2.07 | 10.03 | 10.7 |
| `candidate_03` | `ai_only` | 10 | 395.7 | 2.17 | 9.58 | 10.9 |
| `candidate_04` | `copilot` | 10 | 302.8 | 1.69 | 30.84 | 8.6 |
| `candidate_04` | `ai_only` | 10 | 297.8 | 1.66 | 30.97 | 8.8 |
| `candidate_05` | `copilot` | 10 | 357.1 | 1.66 | 45.66 | 9.3 |
| `candidate_05` | `ai_only` | 10 | 366.5 | 1.64 | 46.38 | 9.5 |
| `candidate_06` | `copilot` | 10 | 353.3 | 1.41 | 51.19 | 9.7 |
| `candidate_06` | `ai_only` | 10 | 366.8 | 1.41 | 50.57 | 9.4 |
