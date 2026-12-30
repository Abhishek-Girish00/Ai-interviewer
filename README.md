# AI Technical Interviewer

Offline, evidence-backed AI technical interviewer built for the **AI Interviewer Harness** (`copilot` and `ai_only` modes) with a companion local browser platform (`platform/`).

Every judgment, skill level, and verdict is anchored to real repository code, commit history, build logs, and candidate answers — with strict PII/prompt-injection quarantine and reproducible candidate ranking.

## Repository Layout

| Path | Description |
| --- | --- |
| `submission/` | Core competition engine (`copilot.py`, self-contained `Dockerfile`, `src/interviewer/`, `schemas/`, `tests/`, `eval/`, `bonus/`) |
| `starter-kit/` | Official text harness (`python3 -m harness`) and 6 synthetic sample candidates |
| `platform/` | Local offline-first recruitment web platform (FastAPI backend + React/Vite browser UI) |

## Quick Start — Docker Hub Image (Recommended)

The published image (`linux/amd64`) bundles pinned CUDA 12.4 runtime libraries, `llama-cpp-python==0.3.16`, **`Xenova/bge-small-en-v1.5`** (INT8 ONNX embedder), and **`Qwen/Qwen2.5-3B-Instruct-GGUF`** (Q4_K_M), all SHA-256-verified at build time. Runtime requires **zero network access**.

```bash
# 1. Pull the prebuilt image
docker pull abhishek8851/ai-interviewer:latest
docker tag abhishek8851/ai-interviewer:latest submission

# 2. Run a scripted offline smoke test through the harness
cd starter-kit
python3 -m harness run \
  --docker-image submission \
  --candidate candidates/candidate_01 \
  --script examples/scripts/demo_script.json \
  --mode copilot
```

Add `--gpus all` on a Linux/WSL2 machine with an NVIDIA GPU (e.g. T4) to offload Qwen2.5-3B to CUDA:

```bash
python3 -m harness run \
  --docker-image submission \
  --gpus all \
  --candidate candidates/candidate_01 \
  --script examples/scripts/demo_script.json \
  --mode copilot
```

## Build Docker Image From Source

From a fresh clone (works from the **repo root** or `submission/`; downloads and SHA-256-verifies both pinned models automatically):

```bash
docker build -t submission .
```

- On `linux/amd64`: auto-installs the prebuilt CUDA 12.4 wheel plus `nvidia-cuda-runtime-cu12` / `nvidia-cublas-cu12`.
- On `linux/arm64` (Apple Silicon): auto-builds CPU `llama-cpp-python`.
- Lightweight CPU-only override (ONNX embedder + deterministic rules, no GGUF):
  ```bash
  docker build --build-arg WITH_LLM=0 -t submission-cpu .
  ```

## Run the Harness (Copilot, AI-Only, Repro & Ranking)

Run from `starter-kit/`:

```bash
# Interactive Copilot mode (human interviewer: Enter asks suggested question, or type your own)
python3 -m harness run \
  --docker-image submission \
  --candidate candidates/candidate_01 \
  --mode copilot

# Interactive AI-only mode (system asks its own questions and decides when to stop)
python3 -m harness run \
  --docker-image submission \
  --candidate candidates/candidate_04 \
  --mode ai_only

# Re-validate a finished run folder
python3 -m harness check --run runs/<run-folder>

# Check byte-identical reproducibility across two runs
python3 -m harness repro \
  --docker-image submission \
  --candidate candidates/candidate_01 \
  --script examples/scripts/demo_script.json

# Rank multiple finished interviews for one shared job description
for c in candidate_01 candidate_02 candidate_03 candidate_04; do
  python3 -m harness run \
    --docker-image submission \
    --candidate "candidates/$c" \
    --job-description ranking/job_description.md \
    --script examples/scripts/demo_script.json \
    --out "runs/rank_$c"
done

python3 -m harness rank \
  --docker-image submission \
  --runs runs/rank_candidate_01 runs/rank_candidate_02 runs/rank_candidate_03 runs/rank_candidate_04 \
  --out runs/ranking
```

To verify CUDA GPU offload in any finished Docker run folder, inspect `runs/<run-folder>/stderr.log` for:

```text
[model] verified GGUF LLM SHA256 626b4a6678b86442 (gguf:instruct.gguf:gpu, gpu_layers=-1)
```

## Run Locally Without Docker (Fast CPU / ONNX Mode)

```bash
cd starter-kit
python3 -m harness run \
  --cmd "python3 ../submission/copilot.py" \
  --candidate candidates/candidate_01 \
  --mode copilot
```

- When `llama-cpp-python` or `models/llm/instruct.gguf` is absent locally, `copilot.py` logs one notice to `stderr` and falls back cleanly to `onnx_bge_small_en_v1.5_q8` + deterministic rules.
- Force deterministic-only mode anytime with `INTERVIEWER_NO_LLM=1`.

## Run the Local Browser UI (`platform/`)

Open two terminals from the repository root:

**Terminal 1 — Backend API (`http://127.0.0.1:8000`):**

```bash
cd platform
make setup
make dev
```

**Terminal 2 — Frontend Browser UI (`http://127.0.0.1:5173`):**

```bash
cd platform/web
npm install
npm run dev
```

Then open `http://127.0.0.1:5173` in your browser. See [`platform/README.md`](platform/README.md) for settings, security model, and production build commands (`npm run build`).

## Testing & Evaluation (`submission/`)

```bash
cd submission

# Unit, fairness, style-invariance, golden-set, and regression tests
INTERVIEWER_NO_LLM=1 python3 -m unittest discover -s tests -p "test_*.py"

# Full CI gate (tests + harness run/check/repro/rank + personas + attacks + red-team + latency)
python3 eval/ci.py
```

Key verified artifacts:
- [`RESEARCH.md`](RESEARCH.md) — background research, design trade-offs, verified citations, and public-data sourcing notes
- [`SOLUTION.md`](SOLUTION.md) — system architecture diagram, modules, testing, live red-team results, and known limits
- [`submission/LATENCY.md`](submission/LATENCY.md) — verified live NVIDIA Tesla T4 GPU (`p95 1.99 s`, `2,367 MiB` VRAM, `27/27` valid JSON) and CPU/ONNX benchmarks
- [`submission/docs/eval_results.json`](submission/docs/eval_results.json) — 108 persona runs, `92/92` tests, 260-item golden set (`0.9462` accuracy / `0.9459` macro-F1), attack & red-team breakdown
- [`submission/docs/heuristics.md`](submission/docs/heuristics.md) — declared thresholds and provenance

## Credits & Licenses

Pre-trained models and key open-source dependencies used by `submission/` (pinned in `submission/Dockerfile` and `submission/requirements.lock`):

| Component | Source | License / Notes |
| --- | --- | --- |
| `BAAI/bge-small-en-v1.5` | [huggingface.co/BAAI/bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5) | MIT License (`33.4M` params, base embedding model) |
| `Xenova/bge-small-en-v1.5` | [huggingface.co/Xenova/bge-small-en-v1.5](https://huggingface.co/Xenova/bge-small-en-v1.5) | Quantized ONNX conversion of `BAAI/bge-small-en-v1.5` (pinned rev `ea104dacec62c0de699686887e3f920caeb4f3e3`) |
| `Qwen/Qwen2.5-3B-Instruct-GGUF` | [huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF) | `qwen-research` license (`Q4_K_M`, SHA-256 `626b4a6678b8...`) |
| `ggml-org/llama.cpp` / `llama-cpp-python` | [github.com/ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) | MIT License (`llama-cpp-python==0.3.16`, CUDA 12.4 wheel on `linux/amd64`) |
| `onnxruntime`, `tokenizers`, `numpy`, `jsonschema`, `referencing`, `tree-sitter` | PyPI (hash-locked in `submission/requirements.lock`) | Open-source packages for local inference, schema validation, and AST parsing |
| `poppler-utils` (`pdftotext`), `git` | Debian `trixie` system packages | PDF text extraction and read-only repository inspection |
| Official harness & sample candidates | `starter-kit/` | Provided by the competition organizers |
