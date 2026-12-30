#!/usr/bin/env bash
# Loads the packages of the line service (see service.py), about 150 MB. line-service.sh registers this as a service of
# its own, because it can take longer than an update may wait. It runs as root, so it accepts only ready-made packages with
# the checksums in requirements.txt. Installing those runs none of their code.
# When it fails, for example without internet, systemd starts it again after ten minutes.
set -euo pipefail

INSTALL_DIR="${ONLYGUARDER_INSTALL_DIR:-/opt/onlyguarder}"
PYTHON="${ONLYGUARDER_PYTHON:-$INSTALL_DIR/venv/bin/python}"
SYSTEMCTL="${ONLYGUARDER_SYSTEMCTL:-/usr/bin/systemctl}"

WANTED="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/requirements.txt"
# app/main.py reads the status here, and the line service uses the folder that "current" points to
PACKAGES="$INSTALL_DIR/line-packages"

write_status() {
    printf '{"state":"%s"}\n' "$1" > "$PACKAGES/status.json.part"
    # A folder can hand on rights that count more than the umask, and line-service.sh accepts only root's changes
    chmod 644 "$PACKAGES/status.json.part"
    mv -f "$PACKAGES/status.json.part" "$PACKAGES/status.json"
}

umask 022
mkdir -p "$PACKAGES"
# Another Python needs other files
NAME="$({ cat "$WANTED"; "$PYTHON" -c 'import sys; print(sys.version_info[:2])'; } | sha256sum | cut -c 1-16)"

if [ "$(readlink "$PACKAGES/current" || true)" != "$NAME" ] || [ ! -d "$PACKAGES/$NAME" ]; then
    write_status loading
    trap 'write_status failed' ERR
    # Closed to everybody else until its rights are set, so line-service.sh does not look into it
    rm -rf "$PACKAGES/new"
    mkdir "$PACKAGES/new"
    chmod 700 "$PACKAGES/new"
    "$PYTHON" -I -m pip install --quiet --isolated --disable-pip-version-check --no-cache-dir --no-input \
        --only-binary=:all: --require-hashes --target "$PACKAGES/new/files" -r "$WANTED"
    chmod -R u=rwX,go=rX "$PACKAGES/new/files"
    rm -rf "${PACKAGES:?}/$NAME"
    mv "$PACKAGES/new/files" "$PACKAGES/$NAME"
    ln -sfn "$NAME" "$PACKAGES/current.part"
    mv -fT "$PACKAGES/current.part" "$PACKAGES/current"
    # A running one still uses the old packages. The server starts it again by itself
    "$SYSTEMCTL" stop onlyguarder-line.service || true
    find "$PACKAGES" -mindepth 1 -maxdepth 1 -type d ! -name "$NAME" -exec rm -rf {} +
    echo "The packages for video from outside are loaded."
fi
write_status ready
