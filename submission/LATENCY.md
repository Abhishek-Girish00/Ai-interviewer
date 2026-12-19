# Latency, Memory, and Efficiency Report

- **Platform**: `darwin` (`arm64`, `10` CPU cores, `Python 3.9.6`)
- **Model backend**: `onnx_bge_small_en_v1.5_q8` (hash-pinned `Xenova/bge-small-en-v1.5` quantized ONNX on CPU when `INTERVIEWER_NO_MODEL!=1`)
- **Peak RSS**: `358.73 MB`
- **Peak VRAM**: `0 MB (no NVIDIA GPU detected)`
- **Stateless `rank()` (6 candidates)**: `0.38 ms` (limit: 600,000 ms)

## Per-Method Latency Percentiles (ms)

| Method | Calls | p50 (ms) | p95 (ms) | max (ms) | Limit (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `start` | 12 | 401.8 | 475.0 | 491.2 | 600000 |
| `suggest` | 120 | 1.35 | 2.73 | 3.37 | 20000 |
| `asked` | 119 | 0.01 | 0.01 | 0.01 | 20000 |
| `record` | 119 | 5.26 | 39.7 | 51.08 | 20000 |
| `notes` | 119 | 0.0 | 0.0 | 0.0 | 20000 |
| `report` | 12 | 9.4 | 12.1 | 12.8 | 20000 |

## Per-Candidate Breakdown

| Candidate | Mode | Turns | `start` (ms) | `suggest` max (ms) | `record` max (ms) | `report` (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `candidate_01` | `copilot` | 10 | 409.8 | 2.14 | 7.83 | 9.4 |
| `candidate_01` | `ai_only` | 10 | 425.4 | 2.34 | 10.78 | 9.9 |
| `candidate_02` | `copilot` | 10 | 491.2 | 3.37 | 38.61 | 12.8 |
| `candidate_02` | `ai_only` | 9 | 475.0 | 3.05 | 37.41 | 12.1 |
| `candidate_03` | `copilot` | 10 | 397.5 | 2.04 | 9.54 | 10.6 |
| `candidate_03` | `ai_only` | 10 | 410.0 | 2.09 | 9.33 | 10.8 |
| `candidate_04` | `copilot` | 10 | 313.5 | 1.68 | 30.92 | 8.6 |
| `candidate_04` | `ai_only` | 10 | 316.1 | 1.63 | 30.82 | 8.5 |
| `candidate_05` | `copilot` | 10 | 377.9 | 1.69 | 45.93 | 9.3 |
| `candidate_05` | `ai_only` | 10 | 401.8 | 1.55 | 46.73 | 9.1 |
| `candidate_06` | `copilot` | 10 | 356.0 | 1.41 | 50.49 | 9.4 |
| `candidate_06` | `ai_only` | 10 | 355.9 | 1.44 | 51.08 | 9.4 |
