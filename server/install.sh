#!/usr/bin/env bash
# Installs or updates the OnlyGuarder server on Debian as a systemd service.
# Run it from the unpacked package of a release, or from a clone:  sudo ./server/install.sh [--port 8000]
# Settings are changed later in the admin panel, not in files.
set -euo pipefail

PORT=8000
while [ $# -gt 0 ]; do
    case "$1" in
        --port) PORT="${2:?--port needs a number}"; shift 2 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done

TOTAL_STEPS=8
CURRENT_STEP="starting"

step() {
    CURRENT_STEP="$2"
    printf '\n[%s/%s] %s\n' "$1" "$TOTAL_STEPS" "$2"
}

# Tells the owner where it stopped, so a failed run can be sent in with its last step
on_error() {
    echo >&2
    echo "The installation stopped during: $CURRENT_STEP" >&2
    echo "The lines above show the error. Running the script again is safe." >&2
}
trap on_error ERR

echo "OnlyGuarder server installer"

step 1 "Checking the system"
if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo." >&2
    exit 1
fi
if [ ! -f /etc/debian_version ]; then
    echo "This installer is for Debian." >&2
    exit 1
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ ! -f "$REPO_ROOT/server/app/main.py" ] || [ ! -d "$REPO_ROOT/viewer" ] || [ ! -d "$REPO_ROOT/introducer" ]; then
    echo "This folder is not complete. Unpack the package of the release again, and run the script from there." >&2
    exit 1
fi
echo "Debian detected, OnlyGuarder found at $REPO_ROOT"

INSTALL_DIR=/opt/onlyguarder
DATA_DIR=/var/lib/onlyguarder
# The updater runs as root and works here, so the service user must not be able to change it
UPDATE_DIR=/var/lib/onlyguarder-update
SERVICE_USER=onlyguarder
SERVICE=onlyguarder
UPDATE_SERVICE=onlyguarder-update

step 2 "Installing system packages (Python, curl, git, sudo and ffmpeg for footage)"
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y \
    python3 python3-venv curl git sudo ffmpeg fonts-dejavu-core

step 3 "Creating the service user and the data folders"
if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$DATA_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
    echo "Created user $SERVICE_USER"
else
    echo "User $SERVICE_USER already exists"
fi
install -d -m 750 -o "$SERVICE_USER" -g "$SERVICE_USER" "$DATA_DIR"
# The server notes here that it has started the updater
install -d -m 750 -o "$SERVICE_USER" -g "$SERVICE_USER" "$DATA_DIR/update"
install -d -m 755 -o root -g root "$UPDATE_DIR"
echo "Footage and settings will be kept in $DATA_DIR"

step 4 "Copying the server to $INSTALL_DIR"
# Root runs some of these files, so they must not stay with the user who made the clone
umask 022
install -d -m 755 "$INSTALL_DIR"
rm -rf "$INSTALL_DIR/server" "$INSTALL_DIR/viewer" "$INSTALL_DIR/introducer"
tar -C "$REPO_ROOT" \
    --exclude='__pycache__' --exclude='.pytest_cache' --exclude='.venv' --exclude='tests' --exclude='data' \
    --exclude='node_modules' --exclude='.wrangler' --exclude='introducer/test' \
    -cf - server viewer introducer | tar -C "$INSTALL_DIR" --no-same-owner --no-same-permissions -xf -
chmod 755 "$INSTALL_DIR/server/update.sh"
echo "Copied the server, the viewer and the introducer"

step 5 "Installing Python packages (this can take a few minutes the first time)"
if [ ! -x "$INSTALL_DIR/venv/bin/python" ]; then
    python3 -m venv "$INSTALL_DIR/venv"
    echo "Created the Python environment"
fi
"$INSTALL_DIR/venv/bin/pip" install --progress-bar on --upgrade pip
"$INSTALL_DIR/venv/bin/pip" install --progress-bar on -r "$INSTALL_DIR/server/requirements.txt"

step 6 "Registering the $SERVICE service"
cat > "/etc/systemd/system/$SERVICE.service" <<EOF
[Unit]
Description=OnlyGuarder server
After=network-online.target
Wants=network-online.target

[Service]
User=$SERVICE_USER
Group=$SERVICE_USER
WorkingDirectory=$INSTALL_DIR/server
ExecStart=$INSTALL_DIR/venv/bin/python -m app.serve --data-dir $DATA_DIR --port $PORT
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable "$SERVICE"
echo "The service starts at every boot"

step 7 "Setting up the Update button in the admin panel"
# What this copy was made from, so the viewer can show it and the updater never goes back to something older
rm -f "$UPDATE_DIR/installed_version" "$UPDATE_DIR/installed_time"
if [ -f "$REPO_ROOT/release.json" ]; then
    about() { "$INSTALL_DIR/venv/bin/python" -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$REPO_ROOT/release.json" "$1"; }
    about version > "$UPDATE_DIR/installed_version"
    about commit > "$UPDATE_DIR/installed_commit"
    about time > "$UPDATE_DIR/installed_time"
    REPO_URL="$(about repository)"
else
    if git -C "$REPO_ROOT" rev-parse --verify HEAD >/dev/null 2>&1; then
        git -C "$REPO_ROOT" rev-parse HEAD > "$UPDATE_DIR/installed_commit"
        git -C "$REPO_ROOT" log -1 --format=%ct > "$UPDATE_DIR/installed_time"
    fi
    REPO_URL="$(git -C "$REPO_ROOT" remote get-url origin 2>/dev/null || true)"
fi
if [ -z "$REPO_URL" ]; then
    echo "It is not known where this copy came from, so the Update button stays off."
    echo "Install from the package of a release to turn it on."
else
    # The updater runs as root and is started only by one exact command, written here
    cat > "/etc/systemd/system/$UPDATE_SERVICE.service" <<EOF
[Unit]
Description=OnlyGuarder server updater, started from the admin panel

[Service]
Type=oneshot
User=root
Environment=ONLYGUARDER_REPO_URL=$REPO_URL
Environment=ONLYGUARDER_INSTALL_DIR=$INSTALL_DIR
Environment=ONLYGUARDER_DATA_DIR=$DATA_DIR
Environment=ONLYGUARDER_SERVICE=$SERVICE
Environment=ONLYGUARDER_PORT=$PORT
ExecStart=/bin/bash $INSTALL_DIR/server/update.sh
TimeoutStartSec=1800
EOF
    SUDO_RULE="/etc/sudoers.d/onlyguarder-update"
    printf '%s\n' "$SERVICE_USER ALL=(root) NOPASSWD: /usr/bin/systemctl start --no-block onlyguarder-update.service" > "$SUDO_RULE.tmp"
    if ! visudo -cf "$SUDO_RULE.tmp" >/dev/null; then
        rm -f "$SUDO_RULE.tmp"
        echo "The sudo rule did not pass the check, so the Update button stays off." >&2
        exit 1
    fi
    chmod 440 "$SUDO_RULE.tmp"
    mv "$SUDO_RULE.tmp" "$SUDO_RULE"
    systemctl daemon-reload
    echo "The Update button is set up. It installs released versions from GitHub."
fi

if ! ONLYGUARDER_INSTALL_DIR="$INSTALL_DIR" ONLYGUARDER_DATA_DIR="$DATA_DIR" ONLYGUARDER_SERVICE="$SERVICE" \
    ONLYGUARDER_PORT="$PORT" bash "$INSTALL_DIR/server/introducer-service.sh"; then
    echo "Everything else works, and the introducer can be set up from a computer."
fi

step 8 "Starting the server and waiting until it answers"
systemctl restart "$SERVICE"
STATUS=""
START=$SECONDS
for _ in $(seq 1 30); do
    if STATUS="$(curl -fsS "http://127.0.0.1:$PORT/admin/status" 2>/dev/null)"; then
        break
    fi
    printf '.'
    sleep 1
done
echo
if [ -z "$STATUS" ]; then
    echo "The server did not answer after $((SECONDS - START)) seconds." >&2
    echo "Check the log with: sudo journalctl -u $SERVICE -n 50" >&2
    exit 1
fi
echo "The server answered after $((SECONDS - START)) seconds"

LAN_ADDRESS="$(hostname -I | awk '{print $1}')"
echo
echo "Installation complete. The OnlyGuarder server is running on port $PORT and starts at boot."
echo "Open http://$LAN_ADDRESS:$PORT/ on a device in your home network."

if echo "$STATUS" | grep -q '"configured":false'; then
    # The setup code is the last one logged, because each start prints a new code until the admin account exists
    SETUP_CODE="$(journalctl -u "$SERVICE" --no-pager -n 200 | grep 'setup code' | tail -n 1 | awk '{print $NF}' || true)"
    echo "First start: enter this setup code to create the admin account: $SETUP_CODE"
else
    echo "The admin account is already set up. Log in with it."
fi
