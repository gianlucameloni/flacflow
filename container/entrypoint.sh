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
CFG="${FLACFLOW_CONFIG:-/config}"
mkdir -p "$CFG"
# Cheap ownership check on one representative file (the DB, else the directory itself): the
# recursive chown (pictures, thumbnails, WAL files...) only runs when PUID/PGID changed.
probe="$CFG"
[ -e "$CFG/flacflow.db" ] && probe="$CFG/flacflow.db"
if [ "$(stat -c '%u:%g' "$probe")" != "$PUID:$PGID" ] || [ "$(stat -c '%u:%g' "$CFG")" != "$PUID:$PGID" ]; then
    find "$CFG" -path "$CFG/hooks" -prune -o -exec chown -h "$PUID:$PGID" {} + 2>/dev/null || echo "entrypoint: warning: could not chown $CFG" >&2
fi

# The administrator controls hooks. Never change ownership of existing scripts.
if [ ! -e "$CFG/hooks" ] && [ ! -L "$CFG/hooks" ]; then
    mkdir -m 755 "$CFG/hooks"
fi
mkdir -p "$CFG/tmp"
chown -h "$PUID:$PGID" "$CFG/tmp"

# Optional staging volume for extracted ZIPs (FLACFLOW_STAGING): make its root writable for the app
if [ -n "${FLACFLOW_STAGING:-}" ]; then
    mkdir -p "$FLACFLOW_STAGING" 2>/dev/null || true
    chown "$PUID:$PGID" "$FLACFLOW_STAGING" 2>/dev/null || echo "entrypoint: warning: could not chown $FLACFLOW_STAGING" >&2
fi

umask "$UMASK"
# Supplementary groups: root's own are always dropped. When PUID is a known user, its groups are
# initialised from /etc/group (initgroups); otherwise only the primary group PGID is kept.
if getent passwd "$PUID" >/dev/null 2>&1; then
    exec setpriv --reuid="$PUID" --regid="$PGID" --init-groups "$@"
fi
exec setpriv --reuid="$PUID" --regid="$PGID" --groups="$PGID" "$@"
