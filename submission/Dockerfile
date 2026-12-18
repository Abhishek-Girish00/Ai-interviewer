# Deterministic AI Technical Interviewer container
FROM python:3.11.18-slim-trixie@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '*'

ENV PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=0 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    TOKENIZERS_PARALLELISM=false \
    INTERVIEWER_NO_MODEL=0

WORKDIR /app

COPY requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir --require-hashes -r /app/requirements.lock

COPY copilot.py /app/copilot.py
COPY src /app/src
COPY schemas /app/schemas
COPY models /app/models

RUN cd /app/models/bge-small-en-v1.5 && grep -v '^revision=' SHA256SUMS | sha256sum -c -
RUN python -m compileall -q /app/copilot.py /app/src

ENTRYPOINT ["python", "/app/copilot.py"]
