# syntax=docker/dockerfile:1
# API image. Build context = repo root:
#   docker build -f services/api/Dockerfile -t controls-api .
# Ships only parser, rules, ai, jobqueue, store and the api service (never other services).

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
RUN pip install ./packages/parser ./packages/rules "./packages/ai[anthropic,openai]" \
        ./packages/jobqueue[s3] ./packages/store ./packages/cad ./packages/reports ./packages/integrations/copia ./packages/integrations/sparetech ./services/api

FROM python:3.12-slim
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8000
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /data/documents && chown app:app /data/documents
COPY --from=build /opt/venv /opt/venv
COPY data/sandbox /srv/sandbox
ENV SANDBOX_DATA_DIR=/srv/sandbox
USER app
WORKDIR /home/app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=10s --retries=5 \
    CMD ["python", "-c", "import os, urllib.request as u; u.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8000'), timeout=3)"]
CMD ["sh", "-c", "exec uvicorn api.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
