#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
export FLACFLOW_STATIC="$root/frontend/dist"
export FLACFLOW_SAMPLE_SCRIPT="$root/scripts/make_samples.py"
export FLACFLOW_VERSION="$(cat "$root/VERSION")"
export UV_PROJECT_ENVIRONMENT="$root/backend/.venv"
exec uv run --project "$root/backend" --frozen --no-dev python -m flacflow "$@"
