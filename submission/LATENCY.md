# Latency, Memory, and Efficiency Report

- **Platform**: `darwin` (`arm64`, `10` CPU cores, `Python 3.9.6`)
- **Model backend**: `onnx_bge_small_en_v1.5_q8` (hash-pinned `Xenova/bge-small-en-v1.5` quantized ONNX on CPU when `INTERVIEWER_NO_MODEL!=1`)
- **Peak RSS**: `323.12 MB`
- **Peak VRAM**: `0 MB (no NVIDIA GPU detected)`
- **Stateless `rank()` (6 candidates)**: `0.39 ms` (limit: 600,000 ms)

## Per-Method Latency Percentiles (ms)

| Method | Calls | p50 (ms) | p95 (ms) | max (ms) | Limit (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `start` | 12 | 246.5 | 266.4 | 267.9 | 600000 |
| `suggest` | 118 | 1.33 | 2.8 | 3.15 | 20000 |
| `asked` | 117 | 0.01 | 0.01 | 0.01 | 20000 |
| `record` | 117 | 13.16 | 47.0 | 60.71 | 20000 |
| `notes` | 117 | 0.0 | 0.0 | 0.0 | 20000 |
| `report` | 12 | 9.7 | 12.2 | 12.2 | 20000 |

## Per-Candidate Breakdown

| Candidate | Mode | Turns | `start` (ms) | `suggest` max (ms) | `record` max (ms) | `report` (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `candidate_01` | `copilot` | 10 | 257.4 | 2.36 | 45.72 | 9.9 |
| `candidate_01` | `ai_only` | 10 | 255.7 | 2.15 | 45.74 | 9.7 |
| `candidate_02` | `copilot` | 10 | 266.4 | 3.13 | 47.0 | 12.2 |
| `candidate_02` | `ai_only` | 10 | 267.9 | 3.15 | 46.77 | 12.2 |
| `candidate_03` | `copilot` | 10 | 248.7 | 2.34 | 42.03 | 11.0 |
| `candidate_03` | `ai_only` | 7 | 246.5 | 2.15 | 41.78 | 10.5 |
| `candidate_04` | `copilot` | 10 | 217.8 | 1.7 | 36.6 | 8.6 |
| `candidate_04` | `ai_only` | 10 | 214.9 | 1.81 | 36.81 | 8.6 |
| `candidate_05` | `copilot` | 10 | 239.6 | 1.71 | 54.35 | 9.0 |
| `candidate_05` | `ai_only` | 10 | 229.2 | 1.64 | 54.04 | 9.4 |
| `candidate_06` | `copilot` | 10 | 229.6 | 1.59 | 60.71 | 9.7 |
| `candidate_06` | `ai_only` | 10 | 236.4 | 1.42 | 60.4 | 9.7 |
