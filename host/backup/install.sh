#!/bin/bash
# Installs the nightly backup and starts the first one. Run as root; safe to repeat.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run this as root"; exit 1; }
cd "$(dirname "$(readlink -f "$0")")"
MOUNT=$(sed -n 's/^MOUNT=//p' homelab-backup.sh)
PASS=/root/.config/homelab-backup/restic.pass
REPO="$MOUNT/homelab-backup/restic"
mountpoint -q "$MOUNT" || { echo "$MOUNT is not mounted"; exit 1; }
command -v restic >/dev/null || { echo "restic is not installed"; exit 1; }

install -d -m 700 "$(dirname "$PASS")" "$MOUNT/homelab-backup"
if [ ! -s "$PASS" ]; then (umask 077; openssl rand -base64 32 > "$PASS"); echo "new restic password: $PASS"; fi
[ -f "$REPO/config" ] || restic -r "$REPO" --password-file "$PASS" init
restic -r "$REPO" --password-file "$PASS" cat config >/dev/null   # the password fits the repository

install -m 755 homelab-backup.sh /usr/local/sbin/
install -m 644 homelab-backup.service homelab-backup.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now homelab-backup.timer
systemctl start --no-block homelab-backup.service
echo "Installed. First backup is running: journalctl -fu homelab-backup"
echo "Copy the password in $PASS to your password manager AND somewhere outside this server."
