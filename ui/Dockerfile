FROM python:3.11.18-slim-trixie@sha256:7032841967d07aa3353905945dc186901c89b6d3f12826c68173be590e3c4743

RUN apt-get update \
    && apt-get install -y --no-install-recommends git poppler-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/ui/backend

COPY backend/requirements.lock /app/ui/backend/requirements.lock
RUN pip install --no-cache-dir --require-hashes -r /app/ui/backend/requirements.lock

COPY backend/app /app/ui/backend/app
COPY frontend/dist /app/ui/frontend/dist

ENV UI_DATA_DIR=/app/ui/data
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
