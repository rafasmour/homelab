#!/bin/bash
# Nightly restic snapshot of the homelab to a second disk.
# Installed by install.sh as /usr/local/sbin/homelab-backup.sh, run by
# homelab-backup.timer.
# Keeps: the homelab folder (minus model weights), all of /data/docker
# (images, volumes) and fresh dumps of the running databases.
set -euo pipefail

# The SATA SSD while the HTD drive is out of order (since 2026-11-18). To go
# back: MOUNT=/mnt/htd here and RequiresMountsFor=/mnt/htd in the service.
MOUNT=/mnt/ai-models
export RESTIC_REPOSITORY="$MOUNT/homelab-backup/restic"
export RESTIC_PASSWORD_FILE=/root/.config/homelab-backup/restic.pass
export RESTIC_CACHE_DIR=/var/cache/restic
HOMELAB=/home/tom/docker/homelab
DOCKER_ROOT=/data/docker
DUMPS=/var/backups/homelab-db
failed=0

log() { echo "homelab-backup: $*"; }

# 1. The drive (fstab entry, nofail). Refuse to write into an empty mount point.
mountpoint -q "$MOUNT" || mount "$MOUNT"
on_target() {  # the repository must be on the backup disk, never the NVMe below it
  mountpoint -q "$MOUNT" && [ "$(findmnt -n -o SOURCE -T "$MOUNT/homelab-backup")" = "$(findmnt -n -o SOURCE "$MOUNT")" ] \
    && [ -f "$RESTIC_REPOSITORY/config" ] || { log "$MOUNT is not mounted or the repository is missing"; exit 1; }
}
on_target

# 2. Consistent database dumps (the live data folders are copied too, but a
#    copy of a running database is not guaranteed to start). A failed dump
#    keeps the previous one, and the run ends as failed after the snapshot.
install -d -m 700 "$DUMPS"
dump() {  # container, command run inside it
  if [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" != true ]; then
    log "skip $1 (not running)"
  elif docker exec "$1" sh -c "$2" | gzip -6 > "$DUMPS/$1.sql.gz.tmp"; then
    mv "$DUMPS/$1.sql.gz.tmp" "$DUMPS/$1.sql.gz"; log "dumped $1"
  else
    rm -f "$DUMPS/$1.sql.gz.tmp"; log "DUMP FAILED: $1"; failed=1
  fi
}
dump_sqlite() {  # name, database file; SQLite's online backup, safe while the app runs
  [ -f "$2" ] || { log "skip $1 (no $2)"; return 0; }
  rm -f "$DUMPS/$1.sqlite3.tmp"
  if python3 -I - "$2" "$DUMPS/$1.sqlite3.tmp" <<'PY'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True, timeout=60)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
ok = dst.execute("pragma quick_check").fetchone()[0]
dst.close()
sys.exit(0 if ok == "ok" else f"quick_check: {ok}")
PY
  then
    mv "$DUMPS/$1.sqlite3.tmp" "$DUMPS/$1.sqlite3"; log "dumped $1"
  else
    rm -f "$DUMPS/$1.sqlite3.tmp"; log "DUMP FAILED: $1"; failed=1
  fi
}
dump postgres 'pg_dumpall -U postgres'
dump reactive-resume-database 'pg_dumpall -U "$POSTGRES_USER"'
dump mariadb 'mariadb-dump --all-databases --single-transaction --routines --events -uroot -p"$MARIADB_ROOT_PASSWORD"'
dump_sqlite vaultwarden "$HOMELAB/vaultwarden/data/db.sqlite3"
dump_sqlite ezbookkeeping "$HOMELAB/ezbookkeeping/data/ezbookkeeping.db"
dump_sqlite openwebui "$HOMELAB/openwebui/data/webui.db"
dump_sqlite hermes "$HOMELAB/hermes/data/state.db"

# 3. Snapshot. Model weights and saved model chats are left out (they can be
#    downloaded or made again); the configs next to them stay.
#    Exit code 3 = snapshot saved, but some files could not be read.
rc=0
nice -n 19 ionice -c 3 restic backup --one-file-system --tag nightly \
  --exclude '*.gguf' --exclude '*.onnx' --exclude '*.safetensors' --exclude '*.rad' \
  --exclude '*.pt' --exclude '*.pth' --exclude '*.ckpt' \
  --exclude "$HOMELAB/radiance/cache" \
  --exclude "$HOMELAB/llama-cpp/models/cache" \
  --exclude "$HOMELAB/immich/model-cache" \
  --exclude "$HOMELAB/archive/speech/audiocpp/models/_archive" \
  --exclude "$HOMELAB/archive/speech/audiocpp/models/_asr-eval" \
  "$HOMELAB" "$DOCKER_ROOT" "$DUMPS" || rc=$?
case $rc in
  0) ;;
  3) log "some files could not be read (see above)"; failed=1 ;;
  *) log "restic backup failed ($rc)"; exit "$rc" ;;
esac

# 4. The drive may have dropped off during the run (2026-11-18: SATA link
#    resets). Check again before pruning. Keep 7 daily, 4 weekly, 6 monthly snapshots.
on_target
restic forget --tag nightly --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune

# 5. Read back 1% of the data on Sundays.
if [ "$(date +%u)" = 7 ]; then restic check --read-data-subset=1%; fi
[ "$failed" = 0 ] || { log "finished with errors"; exit 1; }
log "done"
