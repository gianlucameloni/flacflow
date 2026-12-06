# syntax=docker/dockerfile:1
# Build:  podman build -f Containerfile -t flacflow:latest .

# ---- frontend build -------------------------------------------------------
FROM docker.io/library/node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- python environment (uv stays in this stage, not in the final image) ---
FROM docker.io/library/python:3.12-slim AS py
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/flacflow ./flacflow
RUN uv sync --frozen --no-dev --no-editable \
    && rm -rf /app/flacflow   # the installed copy in the venv is the one that runs

# ---- static ffmpeg (the Debian package drags in ~400 MB of video/GPU libraries) -----
FROM docker.io/mwader/static-ffmpeg:7.1 AS ffmpeg

# ---- runtime --------------------------------------------------------------
FROM docker.io/library/python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" \
    FLACFLOW_SOURCE=/source \
    FLACFLOW_EXPORT_FLAC=/export/flac \
    FLACFLOW_EXPORT_MP3=/export/mp3 \
    FLACFLOW_CONFIG=/config \
    FLACFLOW_STATIC=/app/static \
    HOME=/tmp \
    PUID=99 PGID=100 UMASK=002

# util-linux provides setpriv (privilege drop in the entrypoint)
RUN apt-get update \
    && apt-get install -y --no-install-recommends lame util-linux ca-certificates \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/*

WORKDIR /app
COPY --from=ffmpeg /ffmpeg /usr/local/bin/ffmpeg
COPY --from=py /app/.venv /app/.venv
COPY --from=web /web/dist /app/static
COPY container/entrypoint.sh container/healthcheck.sh /usr/local/bin/
RUN chmod 0755 /usr/local/bin/entrypoint.sh /usr/local/bin/healthcheck.sh && mkdir -p /source /export/flac /export/mp3 /config

EXPOSE 8080
VOLUME ["/config"]
# Note: podman's default OCI image format drops HEALTHCHECK; compose.yaml repeats it.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
    CMD ["/usr/local/bin/healthcheck.sh"]

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["uvicorn", "flacflow.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
