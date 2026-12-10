#!/bin/sh
# Nightly restic snapshot of the homelab to the HTD drive (NTFS, /mnt/htd).
# Installed as /usr/local/sbin/homelab-backup.sh, run by homelab-backup.timer.
# Keeps: the homelab folder (minus model weights), all of /data/docker
# (images, volumes) and fresh SQL dumps of the running databases.
set -eu

MOUNT=/mnt/htd
export RESTIC_REPOSITORY="$MOUNT/homelab-backup/restic"
export RESTIC_PASSWORD_FILE=/root/.config/homelab-backup/restic.pass
export RESTIC_CACHE_DIR=/var/cache/restic
HOMELAB=/home/tom/docker/homelab
DUMPS=/var/backups/homelab-db

log() { echo "homelab-backup: $*"; }

# 1. The drive (fstab entry, nofail). Refuse to write into an empty mount point.
mountpoint -q "$MOUNT" || mount "$MOUNT"
on_htd() {  # the repository must be on the HTD filesystem, never the NVMe below it
  mountpoint -q "$MOUNT" && [ "$(findmnt -n -o SOURCE -T "$MOUNT/homelab-backup")" = "$(findmnt -n -o SOURCE "$MOUNT")" ] \
    && [ -f "$RESTIC_REPOSITORY/config" ] || { log "HTD is not mounted or the repository is missing"; exit 1; }
}
on_htd

# 2. Consistent database dumps (the live data folders are copied too, but a
#    copy of a running database is not guaranteed to start).
install -d -m 700 "$DUMPS"
dump() {  # name, command run inside the container
  if docker ps --format '{{.Names}}' | grep -qx "$1"; then
    docker exec "$1" sh -c "$2" | gzip -6 > "$DUMPS/$1.sql.gz.tmp" \
      && mv "$DUMPS/$1.sql.gz.tmp" "$DUMPS/$1.sql.gz" && log "dumped $1"
  else
    log "skip $1 (not running)"
  fi
}
dump postgres 'pg_dumpall -U postgres'
dump paperless-postgres 'pg_dumpall -U "$POSTGRES_USER"'
dump mariadb 'mariadb-dump --all-databases --single-transaction --routines --events -uroot -p"$MARIADB_ROOT_PASSWORD"'

# 3. Snapshot. Model weights are left out (they can be downloaded again);
#    their configs (router-config.ini, model-eval.md) stay.
nice -n 19 ionice -c 3 restic backup --one-file-system --tag nightly \
  --exclude '*.gguf' --exclude '*.onnx' --exclude '*.safetensors' \
  --exclude '*.pt' --exclude '*.pth' --exclude '*.ckpt' \
  --exclude "$HOMELAB/llama-cpp/models/cache" \
  --exclude "$HOMELAB/immich/model-cache" \
  --exclude "$HOMELAB/archive/speech/audiocpp/models/_archive" \
  --exclude "$HOMELAB/archive/speech/audiocpp/models/_asr-eval" \
  "$HOMELAB" /data/docker "$DUMPS"

# 4. The drive may have dropped off during the run (2026-11-18: SATA link
#    resets). Check again before pruning. Keep 7 daily, 4 weekly, 6 monthly snapshots.
on_htd
restic forget --tag nightly --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune

# 5. Read back 1% of the data on Sundays.
[ "$(date +%u)" = 7 ] && restic check --read-data-subset=1% || true
log "done"
