# Homelab backup to a second disk

Nightly [restic](https://restic.net) snapshots of the homelab, at 03:30.

**Current target: the SATA SSD** (`/mnt/ai-models`, ext4), in
`/mnt/ai-models/homelab-backup/`. It protects against a dead NVMe, a bad
upgrade or a deleted folder, not against losing the whole server: both disks
are in the same machine.

**Intended target: the 2 TB HDD labelled `HTD`** (NTFS, `/mnt/htd`), out of
order since 2026-11-18. It also holds personal Windows files; the backup lives
only in `/mnt/htd/homelab-backup/`. To go back once the drive works, set
`MOUNT=/mnt/htd` in `homelab-backup.sh` and `RequiresMountsFor=/mnt/htd` in
`homelab-backup.service`, then run `install.sh` again.

Why restic and not a plain copy: it keeps Linux owners and permissions (NTFS
cannot, so copied database folders would not start again), deduplicates, and
keeps old versions, so a mistake or deletion is not copied over the only good
copy.

## Safety against a missing drive

On 2026-11-18 HTD dropped off the SATA bus during the first run (`ata2:
SATA link down`, 1 UDMA CRC error, command timeouts; no bad sectors), and
restic went on writing 26 GB into the empty `/mnt/htd` on the NVMe. Now:

- the script checks before the backup and before pruning that the repository
  is on the backup disk's filesystem and its `config` exists;
- the service has `RequiresMountsFor=` the backup disk;
- the NVMe directory under `/mnt/htd` is immutable (`chattr +i /mnt/htd`
  while unmounted), so nothing can be created there. Undo with `chattr -i`.

## What is backed up

- `~/docker/homelab`, without model weights (`*.rad`, `*.gguf`, `*.onnx`,
  `*.safetensors`, `*.pt`, `*.pth`, `*.ckpt`), model caches and the chats
  Radiance saves in `radiance/cache`. The configs next to them stay.
- `/data/docker`: every image (including the locally built ones), named
  volumes and container layers.
- `/var/backups/homelab-db`: dumps made just before each snapshot. SQL for
  `postgres` (shared), `reactive-resume-database` and `mariadb`; SQLite copies
  for Vaultwarden, ezBookkeeping, Open WebUI and Hermes. If a dump fails, the
  previous one is kept, the snapshot is still made and the run ends as failed.

Retention: 7 daily, 4 weekly, 6 monthly. On Sundays 1% of the data is read
back (`restic check`).

## Password

`/root/.config/homelab-backup/restic.pass` (root only); `install.sh` creates it
when it is missing. **Keep a copy outside this server.** Without it the backup
cannot be opened, and a copy in Vaultwarden alone is inside the same backup.

## Install

As root, safe to repeat. It creates the password and the repository when they
are missing, installs the script and the units, enables the timer and starts
the first backup:

```sh
/home/tom/docker/homelab/host/backup/install.sh
```

## Everyday commands

```sh
sudo systemctl start homelab-backup          # run now
journalctl -u homelab-backup -n 50           # last run
systemctl list-timers homelab-backup.timer   # next run
sudo env RESTIC_REPOSITORY=/mnt/ai-models/homelab-backup/restic \
  RESTIC_PASSWORD_FILE=/root/.config/homelab-backup/restic.pass restic snapshots
```

## Restore

```sh
export RESTIC_REPOSITORY=/mnt/ai-models/homelab-backup/restic
export RESTIC_PASSWORD_FILE=/root/.config/homelab-backup/restic.pass
sudo -E restic restore latest --target /tmp/restore --include /home/tom/docker/homelab/hermes --include /var/backups/homelab-db
# Databases: load a dump into a fresh server, e.g.
zcat /tmp/restore/var/backups/homelab-db/postgres.sql.gz | docker exec -i postgres psql -U postgres
# SQLite: stop the app, replace its database, delete the old -wal and -shm files, start it.
cp /tmp/restore/var/backups/homelab-db/vaultwarden.sqlite3 /home/tom/docker/homelab/vaultwarden/data/db.sqlite3
# Whole Docker root: stop docker, restore /data/docker, start docker.
```
