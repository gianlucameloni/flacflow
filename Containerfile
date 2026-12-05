# syntax=docker/dockerfile:1

# ---- frontend build -------------------------------------------------------
FROM docker.io/library/node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- runtime --------------------------------------------------------------
FROM docker.io/library/python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=0 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    FLACFLOW_SOURCE=/source \
    FLACFLOW_EXPORT_FLAC=/export/flac \
    FLACFLOW_EXPORT_MP3=/export/mp3 \
    FLACFLOW_CONFIG=/config \
    FLACFLOW_STATIC=/app/static \
    HOME=/tmp \
    PUID=99 PGID=100 UMASK=002

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg lame util-linux ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/flacflow ./flacflow
RUN uv sync --frozen --no-dev --no-editable

COPY --from=web /web/dist /app/static
COPY container/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/entrypoint.sh && mkdir -p /source /export/flac /export/mp3 /config

EXPOSE 8080
VOLUME ["/config"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/health', timeout=3)" || exit 1

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["uvicorn", "flacflow.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
