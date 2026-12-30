#!/usr/bin/env bash
# Registers the service that sets up the introducer from the viewer, and the one sudo rule that starts it.
# install.sh and update.sh run this as root. If anything is wrong, both are removed and the button stays off.
# The service runs programs from the internet, so it gets a user of its own that exists only while it runs and
# cannot reach the footage, the database or the keys. tests/separation/prove.py checks this on a real system.
set -euo pipefail

INSTALL_DIR="${ONLYGUARDER_INSTALL_DIR:-/opt/onlyguarder}"
DATA_DIR="${ONLYGUARDER_DATA_DIR:-/var/lib/onlyguarder}"
SERVICE="${ONLYGUARDER_SERVICE:-onlyguarder}"
PORT="${ONLYGUARDER_PORT:-8000}"

NAME=onlyguarder-introducer
PROGRAM="$INSTALL_DIR/introducer/service.py"
UNIT_FILE="/etc/systemd/system/$NAME.service"
SUDO_RULE="/etc/sudoers.d/$NAME"
# The server writes the one-time code into this file. systemd reads it as root, so the server must not be able to
# put a link to another file in its place, and only root can change the folder
CODE_DIR="${DATA_DIR%/}-introducer"
CODE_FILE="$CODE_DIR/code"

# The line service has a script of its own. It is started here, because the updater of older versions knows only this one,
# and what goes wrong there changes nothing here
if [ -f "$INSTALL_DIR/server/line-service.sh" ]; then
    ONLYGUARDER_INSTALL_DIR="$INSTALL_DIR" ONLYGUARDER_DATA_DIR="$DATA_DIR" ONLYGUARDER_SERVICE="$SERVICE" \
        bash "$INSTALL_DIR/server/line-service.sh" || true
fi

WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

remove() {
    rm -f "$SUDO_RULE" "$UNIT_FILE"
    systemctl daemon-reload || true
}

refuse() {
    echo "The setup of the introducer from the viewer stays off: $1" >&2
    remove
    exit 1
}
trap 'refuse "an unexpected error in line $LINENO"' ERR

if [ ! -f "$PROGRAM" ]; then
    echo "This version has no setup of the introducer from the viewer."
    remove
    exit 0
fi

# Whoever can change the program could use the login at Cloudflare
if [ -n "$(find "$INSTALL_DIR/introducer" \( ! -uid 0 -o -perm /022 \) ! -type l -print -quit)" ]; then
    refuse "others than root can change $INSTALL_DIR/introducer"
fi

SERVICE_USER="$(systemctl show --property=User --value "$SERVICE.service")"
[ -n "$SERVICE_USER" ] || refuse "the user of $SERVICE.service is not known"

install -d -m 755 -o root -g root "$CODE_DIR"
if [ -L "$CODE_FILE" ] || [ ! -f "$CODE_FILE" ]; then
    rm -rf "$CODE_FILE"
    install -m 600 -o "$SERVICE_USER" -g "$SERVICE_USER" /dev/null "$CODE_FILE"
fi

# Other devices at home are blocked, but the name server is often the router
NAME_SERVERS="$(awk '$1 == "nameserver" && $2 ~ /^[0-9a-fA-F:.]+$/ { printf " %s", $2 }' /etc/resolv.conf)"

cat > "$WORK_DIR/$NAME.service" <<UNIT
[Unit]
Description=OnlyGuarder setup of the introducer, started from the viewer
StartLimitIntervalSec=0

[Service]
Type=exec
ExecStart=/usr/bin/python3 -I $PROGRAM run
# Runs after every kind of end, before the folders are removed
ExecStopPost=/usr/bin/python3 -I $PROGRAM logout
WorkingDirectory=$INSTALL_DIR/introducer
Environment=ONLYGUARDER_PORT=$PORT
LoadCredential=code:$CODE_FILE
RuntimeMaxSec=20min
TimeoutStopSec=60

# The login is kept in /run, which is only in memory. The tools go to /var/tmp, because /tmp may be in memory too
DynamicUser=yes
RuntimeDirectory=$NAME
RuntimeDirectoryMode=0700
PrivateTmp=yes
UMask=0077

InaccessiblePaths=$DATA_DIR $CODE_DIR -/mnt -/media -/srv -/run/dbus
ProtectSystem=strict
ProtectHome=yes
ProtectProc=invisible
PrivateDevices=yes
PrivateUsers=yes
PrivateIPC=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes

NoNewPrivileges=yes
CapabilityBoundingSet=
RestrictSUIDSGID=yes
RestrictNamespaces=yes
RestrictRealtime=yes
LockPersonality=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
SystemCallArchitectures=native
SystemCallFilter=@system-service
SystemCallFilter=~@privileged @resources
SystemCallErrorNumber=EPERM

# An extra protection. A device with a public IPv6 address is not covered
IPAddressAllow=localhost$NAME_SERVERS
IPAddressDeny=10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 100.64.0.0/10 fc00::/7 fe80::/10 multicast

# Recording is more important
MemoryMax=1536M
TasksMax=256
Nice=10
CPUWeight=20
IOWeight=20
OOMScoreAdjust=500
UNIT

# systemd starts a service also when it does not know one of its protections
FOUND="$(systemd-analyze verify "$WORK_DIR/$NAME.service" 2>&1)" || refuse "systemd does not accept the service: $FOUND"
if grep -qiE 'unknown|ignoring|failed to' <<< "$FOUND"; then
    refuse "systemd does not know a part of the service: $FOUND"
fi
printf '%s\n' "$SERVICE_USER ALL=(root) NOPASSWD: /usr/bin/systemctl start --no-block $NAME.service" > "$WORK_DIR/rule"
visudo -cf "$WORK_DIR/rule" > /dev/null || refuse "the sudo rule did not pass the check"

install -m 644 -o root -g root "$WORK_DIR/$NAME.service" "$UNIT_FILE"
systemctl daemon-reload
# What systemd has understood, also with changes that somebody made in a folder of their own
for wanted in DynamicUser=yes ProtectSystem=strict NoNewPrivileges=yes CapabilityBoundingSet= "FragmentPath=$UNIT_FILE" DropInPaths=; do
    found="$(systemctl show --property="${wanted%%=*}" "$NAME.service")"
    [ "$found" = "$wanted" ] || refuse "systemd reports $found instead of $wanted"
done

# Last, so that nothing can be started before everything was checked
install -m 440 -o root -g root "$WORK_DIR/rule" "$SUDO_RULE"
echo "The introducer can be set up from the viewer."
