#!/usr/bin/env bash
# Copy the lattice image to a panel and run it there as systemd services: the
# connectivity (USB gadget, bridge, lattice.local) and the root shell, which
# runs the instrument and the gateway.
#
#   embedded/deploy.sh <ip>
#
# Builds nothing: build the image first (see the Dockerfile). Logs in as root,
# which /etc/systemd/system and rootful Podman need. The panel needs rsync.
set -euo pipefail

if [ $# -ne 1 ]; then
    echo "usage: $0 <ip>" >&2
    exit 1
fi

TARGET="root@$1"
HERE="$(cd "$(dirname "$0")" && pwd)"
UNITS="lattice-connectivity.service lattice-root.service"
# Kept on the panel between deploys, so rsync sends only what changed.
REMOTE_TAR=/var/lib/lattice/lattice.tar

LOCAL=$(mktemp -d)
trap 'rm -rf "$LOCAL"' EXIT

echo "saving image"
docker save -o "$LOCAL/lattice.tar" lattice

echo "copying image to $TARGET"
ssh "$TARGET" "mkdir -p $(dirname $REMOTE_TAR)"
rsync --compress --partial --progress "$LOCAL/lattice.tar" "$TARGET:$REMOTE_TAR"
ssh "$TARGET" "podman load -i $REMOTE_TAR"

echo "installing the connectivity script and its NetworkManager and avahi config"
ssh "$TARGET" "cat > /usr/local/sbin/lattice-connectivity && chmod 755 /usr/local/sbin/lattice-connectivity" \
    < "$HERE/lattice-connectivity"
ssh "$TARGET" "cat > /etc/NetworkManager/conf.d/lattice.conf" < "$HERE/networkmanager-lattice.conf"
ssh "$TARGET" "cat > /etc/avahi/avahi-daemon.conf" < "$HERE/avahi-daemon.conf"
ssh "$TARGET" "systemctl reload NetworkManager && systemctl restart avahi-daemon"

for UNIT in $UNITS; do
    echo "installing $UNIT"
    ssh "$TARGET" "cat > /etc/systemd/system/$UNIT" < "$HERE/$UNIT"
done

echo "starting $UNITS"
ssh "$TARGET" "systemctl daemon-reload && systemctl enable $UNITS && systemctl restart $UNITS && systemctl --no-pager status $UNITS"
