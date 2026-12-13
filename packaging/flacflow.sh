#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
export FLACFLOW_STATIC="$root/frontend/dist"
export FLACFLOW_SAMPLE_SCRIPT="$root/scripts/make_samples.py"
export FLACFLOW_VERSION="$(cat "$root/VERSION")"
if [ -x "$root/runtime/bin/python3.12" ]; then
    export PATH="$root/audio/bin:$PATH" PYTHONPATH="$root/backend" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
    exec "$root/runtime/bin/python3.12" -sP -m flacflow "$@"
fi
export UV_PROJECT_ENVIRONMENT="$root/backend/.venv"
exec uv run --project "$root/backend" --frozen --no-dev python -m flacflow "$@"
