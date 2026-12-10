# Pushgateway

## Description

Prometheus Pushgateway at `https://pushgateway.${DOMAIN}`. Devices and batch
jobs that Prometheus cannot scrape push their metrics here; Prometheus scrapes
`pushgateway:9091` over `webgateway` (job `pushgateway`, `honor_labels: true`).

Current pushers:

- **Phone media backup** (`job="phone_media_backup"`): a nightly Termux job on
  the phone uploads photos/videos with the Immich CLI, then checks every file's
  SHA-1 against Immich's `bulk-upload-check` API. It pushes only counts and
  timestamps (no file names). Alerts live in
  `grafana/provisioning/alerting/phone-backup-rules.yml`.

## Setup

Ensure `webgateway` exists, copy `.env.example` to `.env`, and set
`PUSHGATEWAY_BASIC_AUTH` to an htpasswd line (`htpasswd -nbB phone '<password>'`),
single-quoted. Run `docker compose --env-file .env up -d`.

## Authentication and important notes

Pushgateway has no authentication of its own. The public route is protected by
a Traefik basic-auth middleware; anyone with those credentials can push or
delete metrics. Metrics persist in `data/metrics` across restarts; back up
`.env` and `data`.
