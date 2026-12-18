# Latency, Memory, and Efficiency Report

- **Platform**: `linux` (`aarch64`, `10` CPU cores, `Python 3.11.18`)
- **Docker image size**: `713.37 MB`
- **Container EOF exit time**: `158.63 ms` (limit: 10,000 ms)
- **Model backend**: `onnx_bge_small_en_v1.5_q8` (hash-pinned `Xenova/bge-small-en-v1.5` quantized ONNX on CPU when `INTERVIEWER_NO_MODEL!=1`)
- **Peak RSS**: `168.15 MB`
- **Peak VRAM**: `0 MB (no NVIDIA GPU detected)`
- **Stateless `rank()` (6 candidates)**: `0.5 ms` (limit: 600,000 ms)

## Per-Method Latency Percentiles (ms)

| Method | Calls | p50 (ms) | p95 (ms) | max (ms) | Limit (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `start` | 12 | 106.6 | 121.6 | 223.3 | 600000 |
| `suggest` | 120 | 0.99 | 2.08 | 2.32 | 20000 |
| `asked` | 119 | 0.0 | 0.01 | 0.02 | 20000 |
| `record` | 119 | 3.89 | 22.02 | 27.58 | 20000 |
| `notes` | 119 | 0.0 | 0.0 | 0.0 | 20000 |
| `report` | 12 | 7.1 | 9.0 | 9.6 | 20000 |

## Per-Candidate Breakdown

| Candidate | Mode | Turns | `start` (ms) | `suggest` max (ms) | `record` max (ms) | `report` (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `candidate_01` | `copilot` | 10 | 223.3 | 1.56 | 5.99 | 7.1 |
| `candidate_01` | `ai_only` | 10 | 121.6 | 1.59 | 5.68 | 7.3 |
| `candidate_02` | `copilot` | 10 | 107.1 | 2.28 | 21.89 | 9.6 |
| `candidate_02` | `ai_only` | 9 | 106.6 | 2.32 | 21.68 | 9.0 |
| `candidate_03` | `copilot` | 10 | 109.3 | 1.51 | 6.91 | 8.1 |
| `candidate_03` | `ai_only` | 10 | 108.3 | 1.5 | 6.95 | 8.2 |
| `candidate_04` | `copilot` | 10 | 80.1 | 1.26 | 16.92 | 6.4 |
| `candidate_04` | `ai_only` | 10 | 80.2 | 1.24 | 16.63 | 6.5 |
| `candidate_05` | `copilot` | 10 | 93.3 | 1.2 | 26.03 | 6.9 |
| `candidate_05` | `ai_only` | 10 | 93.0 | 1.14 | 25.34 | 6.9 |
| `candidate_06` | `copilot` | 10 | 96.0 | 1.03 | 27.58 | 7.1 |
| `candidate_06` | `ai_only` | 10 | 98.2 | 1.05 | 26.79 | 7.1 |
