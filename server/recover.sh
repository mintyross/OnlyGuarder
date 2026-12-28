#!/usr/bin/env bash
# Prints a one-time code that lets an admin choose a new password. Run it on the home server:
#   sudo bash /opt/onlyguarder/server/recover.sh
# Nothing changes for any account until the code is used in the viewer.
set -euo pipefail

SERVER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${ONLYGUARDER_DATA_DIR:-/var/lib/onlyguarder}"
PYTHON="${ONLYGUARDER_PYTHON:-$SERVER_DIR/../venv/bin/python}"
DATABASE="$DATA_DIR/onlyguarder.sqlite3"

if [ ! -r "$DATABASE" ]; then
    if [ "$(id -u)" -ne 0 ]; then
        echo "Run this command with sudo." >&2
    else
        echo "No OnlyGuarder database was found in $DATA_DIR." >&2
    fi
    exit 1
fi

cd "$SERVER_DIR"
OWNER="$(stat -c %U "$DATABASE")"
if [ "$(id -un)" = "$OWNER" ]; then
    exec "$PYTHON" -m app.recover --data-dir "$DATA_DIR"
fi
if [ "$(id -u)" -ne 0 ]; then
    echo "Run this command with sudo." >&2
    exit 1
fi
# Files that SQLite creates beside the database must belong to the user the server runs as
exec runuser -u "$OWNER" -- "$PYTHON" -m app.recover --data-dir "$DATA_DIR"
