# Latency, Memory, and Efficiency Report

- **Platform**: `darwin` (`arm64`, `10` CPU cores, `Python 3.9.6`)
- **Model backend**: `onnx_bge_small_en_v1.5_q8` (hash-pinned `Xenova/bge-small-en-v1.5` quantized ONNX on CPU when `INTERVIEWER_NO_MODEL!=1`)
- **Peak RSS**: `328.14 MB`
- **Peak VRAM**: `0 MB (no NVIDIA GPU detected)`
- **Stateless `rank()` (6 candidates)**: `0.68 ms` (limit: 600,000 ms)

## Per-Method Latency Percentiles (ms)

| Method | Calls | p50 (ms) | p95 (ms) | max (ms) | Limit (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `start` | 12 | 746.2 | 897.4 | 903.4 | 600000 |
| `suggest` | 118 | 2.37 | 4.55 | 5.35 | 20000 |
| `asked` | 116 | 0.01 | 0.02 | 0.03 | 20000 |
| `record` | 116 | 14.02 | 70.49 | 100.64 | 20000 |
| `notes` | 116 | 0.0 | 0.0 | 0.0 | 20000 |
| `report` | 12 | 16.2 | 18.7 | 19.3 | 20000 |

## Per-Candidate Breakdown

| Candidate | Mode | Turns | `start` (ms) | `suggest` max (ms) | `record` max (ms) | `report` (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `candidate_01` | `copilot` | 10 | 903.4 | 4.4 | 80.07 | 17.4 |
| `candidate_01` | `ai_only` | 10 | 897.4 | 3.83 | 70.49 | 16.2 |
| `candidate_02` | `copilot` | 10 | 839.8 | 5.35 | 73.2 | 19.3 |
| `candidate_02` | `ai_only` | 9 | 800.2 | 4.69 | 64.83 | 18.7 |
| `candidate_03` | `copilot` | 10 | 704.0 | 3.59 | 22.97 | 18.6 |
| `candidate_03` | `ai_only` | 7 | 802.2 | 4.11 | 26.08 | 18.7 |
| `candidate_04` | `copilot` | 10 | 746.2 | 3.27 | 62.19 | 14.9 |
| `candidate_04` | `ai_only` | 10 | 673.4 | 2.87 | 54.61 | 14.7 |
| `candidate_05` | `copilot` | 10 | 744.9 | 2.86 | 50.2 | 15.6 |
| `candidate_05` | `ai_only` | 10 | 714.5 | 2.82 | 50.28 | 15.4 |
| `candidate_06` | `copilot` | 10 | 706.3 | 2.61 | 93.15 | 15.8 |
| `candidate_06` | `ai_only` | 10 | 719.3 | 2.52 | 100.64 | 16.0 |
