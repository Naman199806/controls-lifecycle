# syntax=docker/dockerfile:1
# Live connection collector image (docs/connect/collector.md). Build context = repo root:
#   docker build -f services/collector/Dockerfile -t controls/collector .
# Read-only toward plant systems; outbound HTTPS only, so no EXPOSE. Secrets (COLLECTOR_API_KEY, source
# passwords) come from the host's environment at `docker run -e ...`; nothing secret is baked into the image.

FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /src
# exact versions, the same ones CI tests (brief 320)
COPY constraints.txt ./
ENV PIP_CONSTRAINT=/src/constraints.txt
COPY packages/parser ./packages/parser
COPY services/collector ./services/collector
RUN pip install ./packages/parser "./services/collector[opcua]"

FROM python:3.12-slim
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    COLLECTOR_CONNECTIONS_DIR=/etc/collector/connections
RUN useradd --system --uid 10001 collector \
    && mkdir -p /etc/collector/connections /var/lib/collector \
    && chown collector:collector /var/lib/collector
COPY --from=build /opt/venv /opt/venv
USER collector
WORKDIR /var/lib/collector
# connections: one .toml per line (mount read-only); state: store-and-forward buffers (set state_dir under it)
VOLUME ["/etc/collector/connections", "/var/lib/collector"]
ENTRYPOINT ["python", "-m", "collector.mapping.service", "--config", "/etc/collector/connections", "foreground"]
