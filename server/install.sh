#!/usr/bin/env bash
# Installs or updates the OnlyGuarder server on Debian as a systemd service.
# Run it from a clone of the repository:  sudo ./server/install.sh [--port 8000]
# Settings are changed later in the admin panel, not in files.
set -euo pipefail

PORT=8000
while [ $# -gt 0 ]; do
    case "$1" in
        --port) PORT="${2:?--port needs a number}"; shift 2 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done

TOTAL_STEPS=7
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
if [ ! -f "$REPO_ROOT/server/app/main.py" ] || [ ! -d "$REPO_ROOT/viewer" ]; then
    echo "Run this script from a clone of the OnlyGuarder repository." >&2
    exit 1
fi
echo "Debian detected, repository found at $REPO_ROOT"

INSTALL_DIR=/opt/onlyguarder
DATA_DIR=/var/lib/onlyguarder
SERVICE_USER=onlyguarder
SERVICE=onlyguarder

step 2 "Installing system packages (Python and curl)"
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv curl

step 3 "Creating the service user and the data folder"
if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$DATA_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
    echo "Created user $SERVICE_USER"
else
    echo "User $SERVICE_USER already exists"
fi
install -d -m 750 -o "$SERVICE_USER" -g "$SERVICE_USER" "$DATA_DIR"
echo "Footage and settings will be kept in $DATA_DIR"

step 4 "Copying the server to $INSTALL_DIR"
install -d -m 755 "$INSTALL_DIR"
rm -rf "$INSTALL_DIR/server" "$INSTALL_DIR/viewer"
tar -C "$REPO_ROOT" \
    --exclude='__pycache__' --exclude='.pytest_cache' --exclude='.venv' --exclude='tests' --exclude='data' \
    -cf - server viewer | tar -C "$INSTALL_DIR" -xf -
echo "Copied the server and the viewer"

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

step 7 "Starting the server and waiting until it answers"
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
echo "Open http://$LAN_ADDRESS:$PORT/admin on a device in your home network."

if echo "$STATUS" | grep -q '"configured":false'; then
    # The setup code is the last one logged, because each start prints a new code until the password is set
    SETUP_CODE="$(journalctl -u "$SERVICE" --no-pager -n 200 | grep 'setup code' | tail -n 1 | awk '{print $NF}' || true)"
    echo "First start: enter this setup code to set the admin password: $SETUP_CODE"
else
    echo "The admin password is already set. Log in with it."
fi
