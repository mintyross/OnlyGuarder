#!/usr/bin/env bash
# Updates the installed OnlyGuarder server to the newest commit of main.
# The admin panel starts it through onlyguarder-update.service, which runs this script as root.
# Every step is written to the status file and the log, so the admin panel can show them.
# Nothing in the running server changes until the new version has passed the tests.
set -euo pipefail

REPO_URL="${ONLYGUARDER_REPO_URL:?the update service needs the repository address}"
INSTALL_DIR="${ONLYGUARDER_INSTALL_DIR:-/opt/onlyguarder}"
DATA_DIR="${ONLYGUARDER_DATA_DIR:-/var/lib/onlyguarder}"
SERVICE="${ONLYGUARDER_SERVICE:-onlyguarder}"
PORT="${ONLYGUARDER_PORT:-8000}"
PYTHON="${ONLYGUARDER_PYTHON:-$INSTALL_DIR/venv/bin/python}"
PIP="${ONLYGUARDER_PIP:-$INSTALL_DIR/venv/bin/pip}"
SYSTEMCTL="${ONLYGUARDER_SYSTEMCTL:-/usr/bin/systemctl}"
HEALTH_URL="${ONLYGUARDER_HEALTH_URL:-http://127.0.0.1:$PORT/admin/status}"
HEALTH_TRIES="${ONLYGUARDER_HEALTH_TRIES:-30}"
BRANCH=main

UPDATE_DIR="$DATA_DIR/update"
SOURCE_DIR="$UPDATE_DIR/source"
STATUS_FILE="$UPDATE_DIR/status.json"
LOG_FILE="$UPDATE_DIR/update.log"
COMMIT_FILE="$UPDATE_DIR/installed_commit"
PREVIOUS_DIR="$INSTALL_DIR/previous"

mkdir -p "$UPDATE_DIR"
# The log holds only the last run
: > "$LOG_FILE"
exec >> "$LOG_FILE" 2>&1

CURRENT_STEP="starting the update"
COPIED=0

write_status() {
    local state="$1" message="$2"
    printf '{"state":"%s","message":"%s","updated_at":%s}\n' "$state" "$message" "$(date +%s)" > "$STATUS_FILE.part"
    mv -f "$STATUS_FILE.part" "$STATUS_FILE"
}

step() {
    CURRENT_STEP="$1"
    echo
    echo "== $1 ($(date '+%Y-%m-%d %H:%M:%S'))"
    write_status running "$1"
}

wait_for_server() {
    local attempt
    for attempt in $(seq 1 "$HEALTH_TRIES"); do
        if curl -fsS "$HEALTH_URL" > /dev/null 2>&1; then
            return 0
        fi
        sleep 1
    done
    return 1
}

restore_previous() {
    rm -rf "$INSTALL_DIR/server" "$INSTALL_DIR/viewer"
    if [ -d "$PREVIOUS_DIR/server" ]; then
        mv "$PREVIOUS_DIR/server" "$INSTALL_DIR/server"
    fi
    if [ -d "$PREVIOUS_DIR/viewer" ]; then
        mv "$PREVIOUS_DIR/viewer" "$INSTALL_DIR/viewer"
    fi
    rm -rf "$PREVIOUS_DIR"
}

on_error() {
    local line="$1"
    echo "Stopped at line $line during: $CURRENT_STEP"
    if [ "$COPIED" -eq 1 ]; then
        echo "Restoring the previous version"
        restore_previous || true
        "$SYSTEMCTL" restart "$SERVICE" || true
        if wait_for_server; then
            write_status error "The update stopped during: $CURRENT_STEP. The previous version was restored and is running."
        else
            write_status error "The update stopped during: $CURRENT_STEP, and the previous version did not start. Check the log."
        fi
    else
        write_status error "The update stopped during: $CURRENT_STEP. Nothing on the running server was changed."
    fi
    exit 1
}
trap 'on_error $LINENO' ERR

echo "OnlyGuarder updater started"

exec 9> "$UPDATE_DIR/lock"
if ! flock -n 9; then
    write_status error "Another update is still running."
    exit 1
fi

step "Fetching the newest version from the repository"
if [ ! -d "$SOURCE_DIR/.git" ]; then
    rm -rf "$SOURCE_DIR"
    git clone --quiet --branch "$BRANCH" "$REPO_URL" "$SOURCE_DIR"
else
    git -C "$SOURCE_DIR" remote set-url origin "$REPO_URL"
    git -C "$SOURCE_DIR" fetch --quiet origin "$BRANCH"
    git -C "$SOURCE_DIR" reset --quiet --hard "origin/$BRANCH"
fi
NEW_COMMIT="$(git -C "$SOURCE_DIR" rev-parse HEAD)"
OLD_COMMIT="$(cat "$COMMIT_FILE" 2> /dev/null || echo none)"
echo "Installed: ${OLD_COMMIT:0:7}   Newest: ${NEW_COMMIT:0:7}"

if [ "$OLD_COMMIT" = "$NEW_COMMIT" ]; then
    write_status success "Already up to date at ${NEW_COMMIT:0:7}. Nothing was changed."
    echo "Already up to date"
    exit 0
fi

step "Running the server tests on the new version"
(cd "$SOURCE_DIR/server" && "$PYTHON" -m pytest -q -p no:cacheprovider)

step "Copying the new version into $INSTALL_DIR"
rm -rf "$PREVIOUS_DIR"
mkdir -p "$PREVIOUS_DIR"
if [ -d "$INSTALL_DIR/server" ]; then
    mv "$INSTALL_DIR/server" "$PREVIOUS_DIR/server"
fi
if [ -d "$INSTALL_DIR/viewer" ]; then
    mv "$INSTALL_DIR/viewer" "$PREVIOUS_DIR/viewer"
fi
COPIED=1
mkdir -p "$INSTALL_DIR"
tar -C "$SOURCE_DIR" \
    --exclude='__pycache__' --exclude='.pytest_cache' --exclude='.venv' --exclude='tests' --exclude='data' \
    -cf - server viewer | tar -C "$INSTALL_DIR" -xf -

step "Installing Python packages for the new version"
"$PIP" install --quiet -r "$INSTALL_DIR/server/requirements.txt"

step "Restarting the server"
"$SYSTEMCTL" restart "$SERVICE"
if ! wait_for_server; then
    false
fi

rm -rf "$PREVIOUS_DIR"
printf '%s\n' "$NEW_COMMIT" > "$COMMIT_FILE"
write_status success "Updated to ${NEW_COMMIT:0:7}. The server is running the new version."
echo "Update finished"
