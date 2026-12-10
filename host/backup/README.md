# Homelab backup to HTD

Nightly [restic](https://restic.net) snapshots of the homelab to the 2 TB HDD
labelled `HTD` (NTFS, mounted at `/mnt/htd` by `/etc/fstab`, `nofail`). The
drive also holds personal Windows files; the backup lives only in
`/mnt/htd/homelab-backup/`.

Why restic and not a plain copy: NTFS cannot store Linux owners and
permissions, so copied database folders would not start again. restic keeps
them inside its repository, deduplicates, and keeps old versions, so a
mistake or deletion is not copied over the only good copy.

## Safety against a missing drive

On 2026-11-18 the drive dropped off the SATA bus during the first run (`ata2:
SATA link down`, 1 UDMA CRC error, command timeouts; no bad sectors), and
restic went on writing 26 GB into the empty `/mnt/htd` on the NVMe. Now:

- the script checks before the backup and before pruning that the repository
  is on the HTD filesystem and its `config` exists;
- the service has `RequiresMountsFor=/mnt/htd`;
- the NVMe directory under the mount point is immutable (`chattr +i /mnt/htd`
  while unmounted), so nothing can be created there. Undo with `chattr -i`.

## What is backed up

- `~/docker/homelab`, without model weights (`*.gguf`, `*.onnx`,
  `*.safetensors`, `*.pt`, `*.pth`, `*.ckpt`) and model caches. Configs such
  as `llama-cpp/models/router-config.ini` stay.
- `/data/docker`: every image (including the locally built ones), named
  volumes and container layers.
- `/var/backups/homelab-db`: SQL dumps made just before each snapshot of
  `postgres` (shared), `paperless-postgres` and `mariadb`.

Retention: 7 daily, 4 weekly, 6 monthly. On Sundays 1% of the data is read
back (`restic check`).

## Password

`/root/.config/homelab-backup/restic.pass` (root only). A copy is on the drive
at `/mnt/htd/homelab-backup/RESTIC-PASSWORD.txt`, so the backup can be opened
when the NVMe is gone. Keep a third copy somewhere else (password manager).

## Install

```sh
sudo install -m 755 host/backup/homelab-backup.sh /usr/local/sbin/
sudo install -m 644 host/backup/homelab-backup.service host/backup/homelab-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now homelab-backup.timer
```

## Everyday commands

```sh
sudo systemctl start homelab-backup          # run now
journalctl -u homelab-backup -n 50           # last run
systemctl list-timers homelab-backup.timer   # next run
sudo env RESTIC_REPOSITORY=/mnt/htd/homelab-backup/restic \
  RESTIC_PASSWORD_FILE=/root/.config/homelab-backup/restic.pass restic snapshots
```

## Restore

```sh
export RESTIC_REPOSITORY=/mnt/htd/homelab-backup/restic
export RESTIC_PASSWORD_FILE=/root/.config/homelab-backup/restic.pass
sudo -E restic restore latest --target /tmp/restore --include /home/tom/docker/homelab/hermes
# Databases: load a dump into a fresh server, e.g.
zcat /tmp/restore/var/backups/homelab-db/postgres.sql.gz | docker exec -i postgres psql -U postgres
# Whole Docker root: stop docker, restore /data/docker, start docker.
```
