#!/bin/sh
# Applies PUID/PGID/UMASK (Unraid defaults 99/100/002), then drops privileges and execs the app.
set -e

PUID="${PUID:-99}"
PGID="${PGID:-100}"
UMASK="${UMASK:-002}"

if [ "$(id -u)" != "0" ]; then
    # already unprivileged (e.g. `--user` was given): just run
    umask "$UMASK"
    exec "$@"
fi

# Only /config is ours to own; /source and /export keep their host ownership.
mkdir -p "${FLACFLOW_CONFIG:-/config}"
chown "$PUID:$PGID" "${FLACFLOW_CONFIG:-/config}" 2>/dev/null || true

umask "$UMASK"
exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups "$@"
