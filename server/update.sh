#!/usr/bin/env bash
# Updates the installed OnlyGuarder server to the newest released version, from its package at GitHub (release.py).
# An admin can choose the newest commit of main instead, which is meant for trying what is not released yet.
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

# Only root can change this folder, and the server only reads it. app/main.py finds it by the same rule
UPDATE_DIR="${DATA_DIR%/}-update"
SOURCE_DIR="$UPDATE_DIR/source"
STATUS_FILE="$UPDATE_DIR/status.json"
LOG_FILE="$UPDATE_DIR/update.log"
PACKAGE_DIR="$UPDATE_DIR/package"
COMMIT_FILE="$UPDATE_DIR/installed_commit"
# Both are missing in a home that was updated only by older versions of this script
VERSION_FILE="$UPDATE_DIR/installed_version"
TIME_FILE="$UPDATE_DIR/installed_time"
# The only thing that is read from the folder of the server. Nothing but one known word counts there
CHOICE_FILE="$DATA_DIR/update/source"
RELEASES="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/release.py"
PREVIOUS_DIR="$INSTALL_DIR/previous"
FOLDERS=(server viewer introducer)
INTRODUCER_SETUP="$INSTALL_DIR/server/introducer-service.sh"

mkdir -p "$UPDATE_DIR"
chmod 755 "$UPDATE_DIR"
# The log holds only the last run
: > "$LOG_FILE"
exec >> "$LOG_FILE" 2>&1

CURRENT_STEP="starting the update"
# How far the installation is: unchanged, moving the old version away, replacing it with the new one, or installed
STAGE=unchanged

write_status() {
    local state="$1" message="$2"
    printf '{"state":"%s","message":"%s","updated_at":%s}\n' "$state" "$message" "$(date +%s.%N)" > "$STATUS_FILE.part"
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
    local folder
    for folder in "${FOLDERS[@]}"; do
        if [ -d "$PREVIOUS_DIR/$folder" ]; then
            rm -rf "${INSTALL_DIR:?}/$folder"
            mv "$PREVIOUS_DIR/$folder" "$INSTALL_DIR/$folder"
        elif [ "$STAGE" = replacing ]; then
            # The previous version did not have this folder. While moving, it may only not have been moved yet
            rm -rf "${INSTALL_DIR:?}/$folder"
        fi
    done
    rm -rf "$PREVIOUS_DIR"
}

on_error() {
    local line="$1"
    echo "Stopped at line $line during: $CURRENT_STEP"
    if [ "$STAGE" = installed ]; then
        write_status error "The new version is running, but the update stopped during: $CURRENT_STEP. Check the log."
    elif [ "$STAGE" != unchanged ]; then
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

OLD_COMMIT="$(cat "$COMMIT_FILE" 2> /dev/null || echo none)"
OLD_VERSION="$(cat "$VERSION_FILE" 2> /dev/null || true)"

up_to_date() {
    write_status success "$1 Nothing was changed."
    echo "$1"
    exit 0
}

FROM=release
if [ -f "$CHOICE_FILE" ] && [ "$(head -c 5 "$CHOICE_FILE" | tr -d '\0')" = main ]; then
    FROM=main
else
    step "Looking for the newest released version"
    rm -rf "$PACKAGE_DIR"
    mkdir -p "$PACKAGE_DIR"
    CODE=0
    FOUND="$("$PYTHON" "$RELEASES" newest "$REPO_URL" "$PACKAGE_DIR")" || CODE=$?
    if [ "$CODE" = 3 ] && [ -z "$OLD_VERSION" ]; then
        # A home that never had a released version goes on as before
        echo "There is no released version yet, so the newest commit is used"
        FROM=main
    elif [ "$CODE" != 0 ]; then
        false
    fi
fi

if [ "$FROM" = release ]; then
    read -r NEW_VERSION NEW_COMMIT NEW_TIME <<< "$FOUND"
    NEW_NAME="$NEW_VERSION"
    NEW_DIR="$PACKAGE_DIR/new"
    # Homes from before released versions know only their commit, whose time is in the clone
    OLD_TIME="$(cat "$TIME_FILE" 2> /dev/null || git -C "$SOURCE_DIR" log -1 --format=%ct "$OLD_COMMIT" 2> /dev/null || echo 0)"
    echo "Installed: ${OLD_VERSION:-${OLD_COMMIT:0:7}}   Newest released: $NEW_VERSION"
    if [ "$OLD_COMMIT" = "$NEW_COMMIT" ]; then
        printf '%s\n' "$NEW_VERSION" > "$VERSION_FILE"
        up_to_date "Already up to date at $NEW_VERSION."
    fi
    # An older server may not understand the data of a newer one
    if [ "$OLD_TIME" -gt "$NEW_TIME" ]; then
        up_to_date "This server is already newer than $NEW_VERSION, the newest released version."
    fi
    step "Downloading version $NEW_VERSION"
    "$PYTHON" "$RELEASES" load "$REPO_URL" "$PACKAGE_DIR"
    mkdir "$NEW_DIR"
    tar -C "$NEW_DIR" --strip-components=1 --no-same-owner --no-same-permissions -xzf "$PACKAGE_DIR/OnlyGuarder-Server.tar.gz"
else
    step "Fetching the newest commit from the repository"
    if [ ! -d "$SOURCE_DIR/.git" ]; then
        rm -rf "$SOURCE_DIR"
        git clone --quiet --branch "$BRANCH" "$REPO_URL" "$SOURCE_DIR"
    else
        git -C "$SOURCE_DIR" remote set-url origin "$REPO_URL"
        git -C "$SOURCE_DIR" fetch --quiet origin "$BRANCH"
        git -C "$SOURCE_DIR" reset --quiet --hard "origin/$BRANCH"
    fi
    NEW_VERSION=""
    NEW_COMMIT="$(git -C "$SOURCE_DIR" rev-parse HEAD)"
    NEW_TIME="$(git -C "$SOURCE_DIR" log -1 --format=%ct)"
    NEW_NAME="${NEW_COMMIT:0:7}"
    NEW_DIR="$SOURCE_DIR"
    echo "Installed: ${OLD_COMMIT:0:7}   Newest: $NEW_NAME"
    if [ "$OLD_COMMIT" = "$NEW_COMMIT" ]; then
        up_to_date "Already up to date at $NEW_NAME."
    fi
fi

step "Running the server tests on the new version"
(cd "$NEW_DIR/server" && "$PYTHON" -m pytest -q -p no:cacheprovider)

step "Copying the new version into $INSTALL_DIR"
rm -rf "$PREVIOUS_DIR"
mkdir -p "$PREVIOUS_DIR"
STAGE=moving
for folder in "${FOLDERS[@]}"; do
    if [ -d "$INSTALL_DIR/$folder" ]; then
        mv "$INSTALL_DIR/$folder" "$PREVIOUS_DIR/$folder"
    fi
done
STAGE=replacing
tar -C "$NEW_DIR" \
    --exclude='__pycache__' --exclude='.pytest_cache' --exclude='.venv' --exclude='tests' --exclude='data' \
    --exclude='node_modules' --exclude='.wrangler' --exclude='introducer/test' \
    -cf - "${FOLDERS[@]}" | tar -C "$INSTALL_DIR" -xf -

step "Installing Python packages for the new version"
"$PIP" install --quiet -r "$INSTALL_DIR/server/requirements.txt"

step "Restarting the server"
"$SYSTEMCTL" restart "$SERVICE"
if ! wait_for_server; then
    false
fi

STAGE=installed
rm -rf "$PREVIOUS_DIR"
printf '%s\n' "$NEW_COMMIT" > "$COMMIT_FILE"
printf '%s\n' "$NEW_TIME" > "$TIME_FILE"
if [ -n "$NEW_VERSION" ]; then
    printf '%s\n' "$NEW_VERSION" > "$VERSION_FILE"
else
    rm -f "$VERSION_FILE"
fi
rm -rf "$PACKAGE_DIR"

# Prepares the setup of the introducer from the viewer. The server works without it, so a failure stops nothing
if [ -f "$INTRODUCER_SETUP" ]; then
    step "Preparing the setup of the outside connection"
    if ! ONLYGUARDER_INSTALL_DIR="$INSTALL_DIR" ONLYGUARDER_DATA_DIR="$DATA_DIR" ONLYGUARDER_SERVICE="$SERVICE" \
        ONLYGUARDER_PORT="$PORT" timeout 120 bash "$INTRODUCER_SETUP"; then
        echo "The setup of the outside connection could not be prepared. The setup from a computer still works."
    fi
fi

write_status success "Updated to $NEW_NAME. The server is running the new version."
echo "Update finished"
