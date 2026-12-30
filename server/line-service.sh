#!/usr/bin/env bash
# Registers the line service, which holds the connections with phones outside, and the service that loads its packages.
# introducer-service.sh runs this as root, because the updater of older versions starts only that script. If anything is
# wrong, everything is removed again and video from outside stays off. The line service talks to the internet, so it gets
# a user of its own that exists only while it runs and cannot reach the footage, the database, the keys or other devices at
# home. tests/separation/prove.py checks this on a real system.
set -euo pipefail

INSTALL_DIR="${ONLYGUARDER_INSTALL_DIR:-/opt/onlyguarder}"
DATA_DIR="${ONLYGUARDER_DATA_DIR:-/var/lib/onlyguarder}"
SERVICE="${ONLYGUARDER_SERVICE:-onlyguarder}"

NAME=onlyguarder-line
LOADER=onlyguarder-line-packages
PROGRAM_DIR="$INSTALL_DIR/server/line"
PACKAGES="$INSTALL_DIR/line-packages"
UNIT_DIR=/etc/systemd/system
SUDO_RULE="/etc/sudoers.d/$NAME"
# The server and the line service meet here. The server owns the folder, and new files in it belong to a group that only
# the line service gets. The group may not have the name of the service, because systemd would then use it for its user
MEETING_DIR="${DATA_DIR%/}-line"
GROUP=onlyguarder-entrance

WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

remove() {
    systemctl disable --quiet --now "$LOADER.service" 2> /dev/null || true
    rm -f "$SUDO_RULE" "$UNIT_DIR/$NAME.service" "$UNIT_DIR/$LOADER.service"
    systemctl daemon-reload || true
    systemctl stop "$NAME.service" 2> /dev/null || true
}

refuse() {
    trap - ERR
    echo "Video from outside stays off: $1" >&2
    remove
    exit 1
}
trap 'refuse "an unexpected error in line $LINENO"' ERR

/usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' || refuse "it needs Python 3.12, which Debian 13 brings"

# Whoever can change the program or its packages could change what it does
install -d -m 755 -o root -g root "$PACKAGES"
FOUND="$(find "$PROGRAM_DIR" "$PACKAGES" -path "$PACKAGES/new" -prune -o \( ! -uid 0 -o -perm /022 \) ! -type l -print -quit)" || true
[ -z "$FOUND" ] || refuse "others than root can change $FOUND"

SERVICE_USER="$(systemctl show --property=User --value "$SERVICE.service")"
[ -n "$SERVICE_USER" ] || refuse "the user of $SERVICE.service is not known"

getent group "$GROUP" > /dev/null || groupadd --system "$GROUP"
[ ! -L "$MEETING_DIR" ] || rm -f "$MEETING_DIR"
install -d -m 2750 -o "$SERVICE_USER" -g "$GROUP" "$MEETING_DIR"

cat > "$WORK_DIR/$NAME.service" <<UNIT
[Unit]
Description=OnlyGuarder connections with phones outside, started by the server
StartLimitIntervalSec=0

[Service]
Type=exec
ExecStart=/usr/bin/python3 -I $PROGRAM_DIR/service.py $MEETING_DIR $PACKAGES/current
WorkingDirectory=/
TimeoutStopSec=10

DynamicUser=yes
SupplementaryGroups=$GROUP
PrivateTmp=yes
UMask=0077

InaccessiblePaths=$DATA_DIR -${DATA_DIR%/}-introducer -${DATA_DIR%/}-update -/mnt -/media -/srv -/run/dbus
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

# Neither this computer nor other devices at home, and no name server either, because that is often the router. A device
# with a public IPv6 address is not covered
IPAddressDeny=localhost 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 100.64.0.0/10 fc00::/7 fe80::/10 multicast

# Recording is more important
MemoryMax=512M
TasksMax=64
Nice=10
CPUWeight=20
IOWeight=20
OOMScoreAdjust=500
UNIT

cat > "$WORK_DIR/$LOADER.service" <<UNIT
[Unit]
Description=OnlyGuarder packages for the connections with phones outside
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
# Not oneshot, because the start of the computer would wait for it
Type=exec
ExecStart=/bin/bash $PROGRAM_DIR/prepare.sh
Environment=ONLYGUARDER_INSTALL_DIR=$INSTALL_DIR
Restart=on-failure
RestartSec=10min
RuntimeMaxSec=1h

# Only the folder of the packages changes
ProtectSystem=strict
ReadWritePaths=$PACKAGES
InaccessiblePaths=$DATA_DIR
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
NoNewPrivileges=yes
Nice=10
CPUWeight=20
IOWeight=20

[Install]
WantedBy=multi-user.target
UNIT

# systemd starts a service also when it does not know one of its protections
for unit in "$NAME" "$LOADER"; do
    FOUND="$(systemd-analyze verify "$WORK_DIR/$unit.service" 2>&1)" || refuse "systemd does not accept the service: $FOUND"
    if grep -qiE 'unknown|ignoring|failed to' <<< "$FOUND"; then
        refuse "systemd does not know a part of the service: $FOUND"
    fi
done
printf '%s\n' "$SERVICE_USER ALL=(root) NOPASSWD: /usr/bin/systemctl start --no-block $NAME.service" > "$WORK_DIR/rule"
visudo -cf "$WORK_DIR/rule" > /dev/null || refuse "the sudo rule did not pass the check"

# One that runs with other protections ends. The server starts it again by itself
IS_CHANGED=no
cmp -s "$WORK_DIR/$NAME.service" "$UNIT_DIR/$NAME.service" || IS_CHANGED=yes
install -m 644 -o root -g root "$WORK_DIR/$NAME.service" "$WORK_DIR/$LOADER.service" "$UNIT_DIR/"
systemctl daemon-reload
# What systemd has understood, also with changes that somebody made in a folder of their own
for wanted in DynamicUser=yes ProtectSystem=strict NoNewPrivileges=yes CapabilityBoundingSet= IPAddressAllow= \
    "FragmentPath=$UNIT_DIR/$NAME.service" DropInPaths=; do
    found="$(systemctl show --property="${wanted%%=*}" "$NAME.service")"
    [ "$found" = "$wanted" ] || refuse "systemd reports $found instead of $wanted"
done
[ "$IS_CHANGED" = no ] || systemctl stop "$NAME.service"

# Last, so that nothing can be started before everything was checked
install -m 440 -o root -g root "$WORK_DIR/rule" "$SUDO_RULE"
systemctl enable --quiet "$LOADER.service"
systemctl restart --no-block "$LOADER.service"
echo "The service for video from outside is registered. Its packages are loaded in the background."
