# Self-contained Deterministic AI Technical Interviewer container
# Bakes pinned SHA-256-verified models into the image at build time (zero network at runtime):
#   - Xenova/bge-small-en-v1.5 INT8 ONNX embedder (rev ea104dacec62c0de699686887e3f920caeb4f3e3)
#   - Qwen/Qwen2.5-3B-Instruct Q4_K_M GGUF (SHA-256 626b4a6678b86442...)
#
# Plain build (works directly from repo root or submission/, zero manual steps):
#   docker build -t submission .
#     - On linux/amd64 (NVIDIA T4 judge): auto-installs CUDA 12.4 wheel + runtime/cuBLAS libs.
#     - On linux/arm64 (Apple Silicon Mac): auto-builds CPU llama-cpp-python cleanly.
#
# Optional overrides:
#   docker build --build-arg WITH_LLM=0 -t submission-cpu .   # lightweight ONNX + rules only
#   docker build --build-arg LLM_CUDA=0 -t submission-cpu-llm . # force CPU LLM on amd64
FROM python:3.11.18-slim-trixie@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

ARG TARGETARCH
ARG WITH_LLM=1
ARG LLM_CUDA=auto

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates git poppler-utils tesseract-ocr \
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

COPY submission/requirements.lock /app/requirements.lock
COPY submission/requirements-llm.txt /app/requirements-llm.txt
RUN pip install --no-cache-dir --require-hashes -r /app/requirements.lock

RUN if [ "$WITH_LLM" = "1" ]; then \
        USE_CUDA="0"; \
        if [ "$LLM_CUDA" = "1" ] || { [ "$LLM_CUDA" = "auto" ] && [ "$TARGETARCH" = "amd64" ]; }; then \
            USE_CUDA="1"; \
        fi; \
        if [ "$USE_CUDA" = "1" ]; then \
            pip install --no-cache-dir --only-binary=llama-cpp-python \
                --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu124 \
                -r /app/requirements-llm.txt \
            && pip install --no-cache-dir \
                nvidia-cuda-runtime-cu12==12.4.127 \
                nvidia-cublas-cu12==12.4.5.8 \
            && python -c "import glob, os; dst='/usr/local/lib'; paths=[p for pat in ('/usr/local/lib/python3.11/site-packages/nvidia/cuda_runtime/lib/*.so*', '/usr/local/lib/python3.11/site-packages/nvidia/cublas/lib/*.so*') for p in glob.glob(pat)]; assert paths, 'NVIDIA CUDA libs not found'; [os.symlink(p, os.path.join(dst, os.path.basename(p))) for p in paths if not os.path.exists(os.path.join(dst, os.path.basename(p)))]" \
            && test -e /usr/local/lib/libcublas.so.12 \
            && test -e /usr/local/lib/libcudart.so.12 \
            && ldconfig; \
        else \
            apt-get update \
            && apt-get install -y --no-install-recommends build-essential cmake \
            && rm -rf /var/lib/apt/lists/* \
            && pip install --no-cache-dir -r /app/requirements-llm.txt; \
        fi; \
    fi

# Download and SHA-256-verify pinned ONNX embedder at build time (cached across code edits)
RUN mkdir -p /app/models/bge-small-en-v1.5/onnx \
    && curl -fsSL --retry 3 -o /app/models/bge-small-en-v1.5/onnx/model_quantized.onnx \
        "https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/ea104dacec62c0de699686887e3f920caeb4f3e3/onnx/model_quantized.onnx" \
    && curl -fsSL --retry 3 -o /app/models/bge-small-en-v1.5/tokenizer.json \
        "https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/ea104dacec62c0de699686887e3f920caeb4f3e3/tokenizer.json" \
    && curl -fsSL --retry 3 -o /app/models/bge-small-en-v1.5/config.json \
        "https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/ea104dacec62c0de699686887e3f920caeb4f3e3/config.json" \
    && printf '%s\n' \
        'revision=ea104dacec62c0de699686887e3f920caeb4f3e3' \
        '6c9c6101a956d62dfb5e7190c538226c0c5bb9cb27b651234b6df063ee7dbfe4  onnx/model_quantized.onnx' \
        'd241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66  tokenizer.json' \
        'fa73f90bf92c8cace1fbcb709626306f2bdbc9ea3e5b5f94b440df9b6aa56350  config.json' \
        > /app/models/bge-small-en-v1.5/SHA256SUMS \
    && cd /app/models/bge-small-en-v1.5 && grep -v '^revision=' SHA256SUMS | sha256sum -c -

# Download and SHA-256-verify pinned Qwen2.5-3B-Instruct Q4_K_M GGUF at build time
RUN if [ "$WITH_LLM" = "1" ]; then \
        mkdir -p /app/models/llm \
        && curl -fsSL --retry 3 -o /app/models/llm/instruct.gguf \
            "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf" \
        && printf '%s\n' \
            'revision=Qwen/Qwen2.5-3B-Instruct-GGUF@626b4a6678b8' \
            '626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d  instruct.gguf' \
            > /app/models/llm/SHA256SUMS \
        && cd /app/models/llm && grep -v '^revision=' SHA256SUMS | sha256sum -c -; \
    fi

COPY submission/copilot.py /app/copilot.py
COPY submission/src /app/src
COPY submission/schemas /app/schemas

RUN python -m compileall -q /app/copilot.py /app/src

ENTRYPOINT ["python", "/app/copilot.py"]
