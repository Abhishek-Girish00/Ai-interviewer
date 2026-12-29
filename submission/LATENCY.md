# Latency, Memory, and Efficiency Report

- **Platform**: `darwin` (`arm64`, `10` CPU cores, `Python 3.9.6`)
- **Model backend**: `onnx_bge_small_en_v1.5_q8` (hash-pinned `Xenova/bge-small-en-v1.5` quantized ONNX on CPU when `INTERVIEWER_NO_MODEL!=1`)
- **Peak RSS**: `338.23 MB`
- **Peak VRAM**: `0 MB (no NVIDIA GPU detected)`
- **Stateless `rank()` (6 candidates)**: `0.52 ms` (limit: 600,000 ms)

## Per-Method Latency Percentiles (ms)

| Method | Calls | p50 (ms) | p95 (ms) | max (ms) | Limit (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `start` | 12 | 365.4 | 395.8 | 427.0 | 600000 |
| `suggest` | 116 | 1.8 | 3.64 | 4.09 | 20000 |
| `asked` | 114 | 0.01 | 0.02 | 0.03 | 20000 |
| `record` | 114 | 17.22 | 66.63 | 87.15 | 20000 |
| `notes` | 114 | 0.0 | 0.0 | 0.0 | 20000 |
| `report` | 12 | 13.4 | 14.6 | 16.2 | 20000 |

## Per-Candidate Breakdown

| Candidate | Mode | Turns | `start` (ms) | `suggest` max (ms) | `record` max (ms) | `report` (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `candidate_01` | `copilot` | 10 | 395.8 | 3.82 | 66.63 | 13.2 |
| `candidate_01` | `ai_only` | 10 | 389.0 | 3.64 | 61.62 | 13.4 |
| `candidate_02` | `copilot` | 10 | 427.0 | 3.84 | 63.96 | 16.2 |
| `candidate_02` | `ai_only` | 7 | 385.4 | 4.09 | 63.73 | 14.5 |
| `candidate_03` | `copilot` | 10 | 384.4 | 3.16 | 55.41 | 14.6 |
| `candidate_03` | `ai_only` | 7 | 365.4 | 2.99 | 55.75 | 14.1 |
| `candidate_04` | `copilot` | 10 | 335.6 | 2.64 | 49.34 | 11.2 |
| `candidate_04` | `ai_only` | 10 | 323.2 | 2.54 | 49.34 | 11.3 |
| `candidate_05` | `copilot` | 10 | 349.2 | 2.56 | 73.1 | 13.3 |
| `candidate_05` | `ai_only` | 10 | 350.6 | 2.33 | 72.46 | 12.6 |
| `candidate_06` | `copilot` | 10 | 358.9 | 1.84 | 87.15 | 13.1 |
| `candidate_06` | `ai_only` | 10 | 342.9 | 1.94 | 81.19 | 13.6 |

## Live NVIDIA Tesla T4 GPU Benchmark (`commit 6020e39`, Google Colab)

- **Platform**: `linux` (`x86_64`, `2` CPU cores, `Python 3.13.18`, `Tesla T4` `15,360 MiB`)
- **Model backend**: `onnx_bge_small_en_v1.5_q8` (CPU) + `gguf:instruct.gguf:gpu` (`Qwen/Qwen2.5-3B-Instruct-GGUF` `Q4_K_M`, `gpu_layers=-1`, `llama_supports_gpu_offload()=True`)
- **Peak VRAM (`nvidia-smi`)**: `2,367 MiB / 15,360 MiB` (`15.4%`; `eval/profile.py` sampled `2,331.0 MB`)
- **Peak RSS (`eval/profile.py`)**: `2,704.3 MB`
- **T4 throughput micro-benchmark**:
  - Plain chat completion: `227 ms` (`37` prompt / `9` completion tokens, **`39.6 tok/s`**)
  - `response_format={"type": "json_object"}` (CPU GBNF grammar over 152k vocab): `1,001 ms` (`28` prompt / `11` completion tokens, **`11.0 tok/s`**, `4.4×` slower) — disabled by default in `6020e39` (opt-in via `INTERVIEWER_LLM_JSON_MODE=1`)
  - Single `grade_and_phrase_json` (with `json_mode=True` before fix): `6,670.9 ms`, valid schema-checked JSON

### End-to-end 10-turn interview on T4 (`candidate_01`, `ai_only`, `INTERVIEWER_USE_LLM=1`, `6020e39`)

| Method | Measured (ms) | Limit (ms) |
| --- | ---: | ---: |
| `start` (includes SHA-256 + GPU load) | `10,347.2` | `600,000` |
| `suggest` (max) | `11.0` | `20,000` |
| `record` (avg / max across 10 turns) | `3,877.1` / `6,131.1` | `20,000` |
| `report` | `56.9` | `20,000` |

Per-turn `record()` latencies (ms): `[3298.6, 1574.7, 3167.3, 3844.5, 4174.9, 4080.1, 4928.5, 6131.1, 2391.2, 5180.3]` (verdict: `Author`, `10` turns).

> **Note:** On the initial `eval/profile.py` run before `6020e39`, `session.py` waited only `5.0 s` for background model load while SHA-256 + T4 load took `~5.7–7.3 s`, so simulated `record()` calls finished before `self._llm` was ready. Commit `6020e39` raised `wait_ready()` to `30.0 s` when `use_llm` is enabled so Turn 1 always has the GPU model ready.
