# Deterministic AI Technical Interviewer container
# Default (includes pinned local Qwen2.5-3B-Instruct Q4_K_M GGUF for answer grading & follow-up phrasing):
#   python3 tools/setup_llm.py   # (or --use-ollama-blob --copy)
#   docker build -t submission .                         # Mac arm64 / CPU Linux
#   docker build --platform linux/amd64 --build-arg LLM_CUDA=1 -t submission .  # NVIDIA T4 GPU
# Lightweight CPU-only (ONNX embedder + deterministic rules, no GGUF required):
#   docker build --build-arg WITH_LLM=0 -t submission .
FROM python:3.11.18-slim-trixie@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

ARG WITH_LLM=1
ARG LLM_CUDA=0

RUN apt-get update \
    && apt-get install -y --no-install-recommends git poppler-utils \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '*'

ENV PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=0 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    TOKENIZERS_PARALLELISM=false \
    INTERVIEWER_NO_MODEL=0 \
    INTERVIEWER_USE_LLM=${WITH_LLM} \
    INTERVIEWER_LLM_TIMEOUT_S=8.0

WORKDIR /app

COPY requirements.lock /app/requirements.lock
COPY requirements-llm.txt /app/requirements-llm.txt
RUN pip install --no-cache-dir --require-hashes -r /app/requirements.lock

RUN if [ "$WITH_LLM" = "1" ]; then \
        if [ "$LLM_CUDA" = "1" ]; then \
            pip install --no-cache-dir --only-binary=llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu124 -r /app/requirements-llm.txt; \
        else \
            apt-get update \
            && apt-get install -y --no-install-recommends build-essential cmake \
            && rm -rf /var/lib/apt/lists/* \
            && pip install --no-cache-dir -r /app/requirements-llm.txt; \
        fi; \
    fi

COPY copilot.py /app/copilot.py
COPY src /app/src
COPY schemas /app/schemas
COPY models /app/models

RUN cd /app/models/bge-small-en-v1.5 && grep -v '^revision=' SHA256SUMS | sha256sum -c -
RUN if [ "$WITH_LLM" = "1" ]; then \
        test -f /app/models/llm/instruct.gguf \
        && test -f /app/models/llm/SHA256SUMS \
        && cd /app/models/llm && grep -v '^revision=' SHA256SUMS | sha256sum -c -; \
    fi
RUN python -m compileall -q /app/copilot.py /app/src

ENTRYPOINT ["python", "/app/copilot.py"]
