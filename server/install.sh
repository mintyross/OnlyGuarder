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

INSTALL_DIR=/opt/onlyguarder
DATA_DIR=/var/lib/onlyguarder
SERVICE_USER=onlyguarder
SERVICE=onlyguarder

echo "Installing system packages..."
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv curl >/dev/null

if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$DATA_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
fi

echo "Copying the server to $INSTALL_DIR..."
install -d -m 755 "$INSTALL_DIR"
rm -rf "$INSTALL_DIR/server" "$INSTALL_DIR/viewer"
tar -C "$REPO_ROOT" \
    --exclude='__pycache__' --exclude='.pytest_cache' --exclude='.venv' --exclude='tests' --exclude='data' \
    -cf - server viewer | tar -C "$INSTALL_DIR" -xf -

echo "Installing Python packages..."
if [ ! -x "$INSTALL_DIR/venv/bin/python" ]; then
    python3 -m venv "$INSTALL_DIR/venv"
fi
"$INSTALL_DIR/venv/bin/pip" install -q --upgrade pip
"$INSTALL_DIR/venv/bin/pip" install -q -r "$INSTALL_DIR/server/requirements.txt"

install -d -m 750 -o "$SERVICE_USER" -g "$SERVICE_USER" "$DATA_DIR"

echo "Registering the $SERVICE service..."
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
systemctl enable "$SERVICE" >/dev/null
systemctl restart "$SERVICE"

echo "Waiting for the server to start..."
STATUS=""
for _ in $(seq 1 30); do
    if STATUS="$(curl -fsS "http://127.0.0.1:$PORT/admin/status" 2>/dev/null)"; then
        break
    fi
    sleep 1
done
if [ -z "$STATUS" ]; then
    echo "The server did not start. Check the log with: journalctl -u $SERVICE" >&2
    exit 1
fi

LAN_ADDRESS="$(hostname -I | awk '{print $1}')"
echo
echo "The OnlyGuarder server is running on port $PORT and starts at boot."
echo "Open http://$LAN_ADDRESS:$PORT/admin on a device in your home network."

if echo "$STATUS" | grep -q '"configured":false'; then
    # The setup code is the last one logged, because each start prints a new code until the password is set
    SETUP_CODE="$(journalctl -u "$SERVICE" --no-pager -n 200 | grep 'setup code' | tail -n 1 | awk '{print $NF}' || true)"
    echo "First start: enter this setup code to set the admin password: $SETUP_CODE"
else
    echo "The admin password is already set. Log in with it."
fi
