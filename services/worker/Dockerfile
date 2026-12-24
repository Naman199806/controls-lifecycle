# syntax=docker/dockerfile:1
# Worker image (Celery). Build context = repo root:
#   docker build -f services/worker/Dockerfile -t controls-worker .
# Ships only parser, rules, ai, jobqueue, store, cad and the worker service (never other services).
# Machine models and CAD parts (briefs 83, 314) also need the Open CASCADE kernel, which is large, so it is opt-in:
#   docker build --build-arg CAD_KERNEL=1 ...
# Without it those jobs fail with CAD_BUILD_UNAVAILABLE and everything else works.

FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /src
# exact versions, the same ones CI tests (brief 320)
COPY constraints.txt ./
ENV PIP_CONSTRAINT=/src/constraints.txt
COPY packages/parser ./packages/parser
COPY packages/rules ./packages/rules
COPY packages/ai ./packages/ai
COPY packages/jobqueue ./packages/jobqueue
COPY packages/store ./packages/store
COPY packages/integrations ./packages/integrations
COPY packages/cad ./packages/cad
COPY services/worker ./services/worker
ARG CAD_KERNEL=0
RUN pip install ./packages/parser ./packages/rules "./packages/ai[anthropic,openai]" \
        ./packages/jobqueue[s3] ./packages/store ./packages/integrations/copia ./packages/integrations/sparetech ./services/worker \
    && pip install "./packages/cad$([ "$CAD_KERNEL" = 1 ] && echo '[build]')"

FROM python:3.12-slim
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    WORKER_CONCURRENCY=2
# Tesseract reads scanned manuals inside this worker (brief 332): no outside service.
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
ARG CAD_KERNEL=0
RUN if [ "$CAD_KERNEL" = 1 ]; then apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libxrender1 libxext6 libsm6 \
    && rm -rf /var/lib/apt/lists/*; fi
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /data/documents && chown app:app /data/documents
COPY --from=build /opt/venv /opt/venv
USER app
WORKDIR /home/app
# Celery answers a broadcast ping only when it is connected to the broker and consuming.
HEALTHCHECK --interval=30s --timeout=15s --start-period=30s --retries=3 \
    CMD ["sh", "-c", "celery -A worker.app:app inspect ping -d celery@$(hostname) --timeout 10 >/dev/null"]
CMD ["sh", "-c", "exec celery -A worker.app:app worker --loglevel=INFO --hostname=celery@$(hostname) --concurrency=${WORKER_CONCURRENCY} --prefetch-multiplier=1"]
