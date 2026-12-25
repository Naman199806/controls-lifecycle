# syntax=docker/dockerfile:1
# Free-tier staging image: the API with jobs run in-process (JOBS_MODE=inline), no Redis, no
# separate worker. Build context = repo root:
#   docker build -f infra/render/Dockerfile -t controls-staging .
# Same as services/api/Dockerfile plus the worker package, which the API loads by name
# (JOBS_INLINE_RUNNER=worker.local:run_inline), never by import. Production keeps the two images.
# Also ships db/migrations (SQL only, never run here) so the go-live doctor can tell whether the
# database is at the repo's latest migration (GET /admin/doctor, docs/runbooks/go-live.md).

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
COPY packages/reports ./packages/reports
COPY services/api ./services/api
COPY services/worker ./services/worker
# PyJWT[crypto]: Supabase sign-in with asymmetric keys (JWKS, ES256/RS256). The api package does
# not declare it yet (see the PR's integration notes), so this image adds it.
RUN pip install ./packages/parser ./packages/rules "./packages/ai[anthropic,openai]" \
        ./packages/jobqueue[s3] ./packages/store ./packages/cad ./packages/reports ./packages/integrations/copia ./packages/integrations/sparetech ./services/api ./services/worker \
        "PyJWT[crypto]>=2.8"

FROM python:3.12-slim
# Render sets PORT (10000 by default); 8000 is the local fallback.
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8000 \
    JOBS_MODE=inline JOBS_INLINE_RUNNER=worker.local:run_inline \
    JOBS_INLINE_WORKERS=2 JOBS_INLINE_MAX_PENDING=16 \
    SANDBOX_DATA_DIR=/srv/sandbox MIGRATIONS_DIR=/srv/migrations
# Tesseract reads scanned manuals in the inline jobs (brief 332): no outside service.
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 10001 app
COPY --from=build /opt/venv /opt/venv
COPY data/sandbox /srv/sandbox
COPY db/migrations /srv/migrations
USER app
WORKDIR /home/app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=20s --retries=5 \
    CMD ["python", "-c", "import os, urllib.request as u; u.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8000'), timeout=3)"]
# One uvicorn process: inline jobs and their status live in this process (one instance only).
CMD ["sh", "-c", "exec uvicorn api.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
