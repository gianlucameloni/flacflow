# syntax=docker/dockerfile:1
# Build:  podman build -f Containerfile -t flacflow:latest .

# ---- frontend build -------------------------------------------------------
# Base images are pinned by digest of the multi-arch index (reproducible builds). Tags resolved on
# 2026-12-06; to update:  podman pull <tag>; podman image inspect --format '{{.RepoDigests}}' <tag>
# and use the digest whose manifest is an *index* (podman manifest inspect <ref>@<digest>).
# node:22-slim
FROM docker.io/library/node@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/scripts ./scripts
COPY frontend/src ./src
RUN npm run build

# ---- python environment (uv stays in this stage, not in the final image) ---
# python:3.12-slim, uv:0.13
FROM docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS py
COPY --from=ghcr.io/astral-sh/uv@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/flacflow ./flacflow
RUN uv sync --frozen --no-dev --no-editable \
    && rm -rf /app/flacflow   # the installed copy in the venv is the one that runs

# ---- static ffmpeg (the Debian package drags in ~400 MB of video/GPU libraries) -----
# (built with libsoxr: the MP3 export uses aresample=resampler=soxr)
# mwader/static-ffmpeg:7.1
FROM docker.io/mwader/static-ffmpeg@sha256:a8090df5f5608daef387e1b2e93b98aaacb4d92153ad904e7d715c725724fca4 AS ffmpeg

# ---- runtime --------------------------------------------------------------
# python:3.12-slim
FROM docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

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
    && apt-get install -y --no-install-recommends flac lame util-linux ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/*

WORKDIR /app
COPY --from=ffmpeg /ffmpeg /ffprobe /usr/local/bin/
COPY --from=py /app/.venv /app/.venv
COPY --from=web /web/dist /app/static
COPY container/entrypoint.sh container/healthcheck.sh /usr/local/bin/
RUN chmod 0755 /usr/local/bin/entrypoint.sh /usr/local/bin/healthcheck.sh && mkdir -p /source /export/flac /export/mp3 /config

# Keep per-build values after the last filesystem layer.
ARG FLACFLOW_VERSION=0.0.0-dev
ARG FLACFLOW_COMMIT=""
ARG FLACFLOW_BUILD_DATE=""
ENV FLACFLOW_VERSION=${FLACFLOW_VERSION} \
    FLACFLOW_COMMIT=${FLACFLOW_COMMIT} \
    FLACFLOW_BUILD_DATE=${FLACFLOW_BUILD_DATE}
LABEL org.opencontainers.image.source="https://github.com/gianlucameloni/flacflow" \
      org.opencontainers.image.version="${FLACFLOW_VERSION}"

EXPOSE 8080
VOLUME ["/config"]
# Note: podman's default OCI image format drops HEALTHCHECK; compose.yaml repeats it.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
    CMD ["/usr/local/bin/healthcheck.sh"]

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["uvicorn", "flacflow.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--timeout-graceful-shutdown", "5"]
