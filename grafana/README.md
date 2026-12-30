# Grafana

## Description

Observability dashboards at `https://grafana.${DOMAIN}`.

## Setup

Ensure `webgateway` exists, copy `.env.example` to `.env`, set the admin password, and run `docker compose --env-file .env up -d`. Prometheus and Loki are provisioned automatically as data sources and resolve over `webgateway`; start those stacks to make the data sources healthy.

The provisioned **Homelab / Container Health** dashboard shows every Uptime Kuma Docker monitor and maps its current `monitor_status` value to a color-coded health state.

The provisioned **Homelab / AI Models** dashboard (`provisioning/dashboards/ai-models.json`) shows the local language models: generation and prompt speed in tokens per second, time to first token, requests running and waiting, context memory, cache reuse and accepted draft tokens (from Radiance), and GPU use, memory, temperature and power (from llama-swap). Gaps mean no model was loaded.

The provisioned **Homelab / AI Agents** dashboard (`provisioning/dashboards/ai-agents.json`) shows what ran and when, from Loki: model calls, tokens read, cached and written, tools, scheduled jobs and failures per Hermes agent, and below that every request the engines answered for any app (Radiance, and the retired Strata and llama.cpp), model starts from llama-swap, and lists of the latest calls. The top row is live Hermes health from Prometheus. Hermes history starts on 2026-12-07 (loaded once from its log files, stream label `source="history"`); the main profile's older lines were already gone. Background calls such as titles and summaries are not in Hermes' log, but they are in the engine part.

## Alerting

Alerts are provisioned from `provisioning/alerting/`. Notifications go to the Nextcloud Talk room **Grafana**: Grafana's `Nextcloud Talk` webhook contact point posts each notification through the Talk chat API (`/ocs/v2.php/apps/spreed/api/v1/chat/<room token>`) as the Nextcloud user `grafana`, authenticated with an app password, with the header `OCS-APIRequest: true`. The message is Markdown from the `talk` template: firing alerts with severity and summary, resolved alerts, and a link to the Grafana alert list.

- `notifications.yml`: the `talk` template, the `Nextcloud Talk` contact point and the notification policy (every alert goes to Talk). It also deletes the rules of the removed n8n drift check from Grafana's database. Old unprovisioned contact points (`Self-heal`, `grafana-default-email`, `n8n drift runner`) remain in the database without any route; delete them in the UI if you like.
- `homelab-rules.yml`: 27 Grafana-managed rules in the **Homelab alerts** folder.

| Group | Rules |
|---|---|
| Temperatures | CPU Tdie (`k10temp` temp2; the 1800X Tctl reads 20 °C high) > 80 °C warning, > 90 °C critical; any sensor with a hardware critical limit (GPU edge/junction/memory, NVMe) within 15 °C (warning) or 8 °C (critical) of it |
| Storage | free space < 10 % / < 5 %, predicted full within 24 h, inodes < 10 %, filesystem read-only, I/O pressure > 30 % |
| Memory and CPU | available RAM < 10 % / < 5 %, swap > 80 %, any OOM kill, memory pressure > 10 %, 15-minute load > 1.5× threads |
| Containers (from `docker-state-exporter`) | a container with restart policy `always`/`unless-stopped` not running for 2 min, a one-shot container exiting non-zero, more than 2 restarts in 15 min, health check failing for 3 min, last stop was an OOM kill |
| Host and services | host rebooted, clock not NTP-synced, Prometheus target down (except the `radiance` job: unloaded models are down), Uptime Kuma monitor down |
| AI services (Loki) | Hermes cron jobs failing (`ERROR cron.scheduler: Job … failed`, > 5 lines in 1 h, i.e. at least two failed runs; warning); main Hermes gateway not running for about 10 min (Prometheus; critical) |

Not covered: EDAC memory errors and RAID (no such devices), and host network links (node-exporter runs in its own network namespace, so its `eth0` is the container's).

Rules, contact points and the template are file-provisioned, so they are read-only in the UI; edit the YAML and restart Grafana.

### Nextcloud Talk notifications

One-time setup (done on 2026-12-03). The account exists only to post alerts:

```bash
# 1. User (random login password; only the app password is used).
OC_PASS=$(openssl rand -base64 33) docker exec -e OC_PASS -u www-data nextcloud php occ user:add --password-from-env --display-name=Grafana grafana
# 2. App password: put the printed 72-character value in .env as NEXTCLOUD_TALK_APP_PASSWORD.
docker exec -u www-data nextcloud php occ user:auth-tokens:add grafana
# 3. Room with the owner and the grafana user; its token (last part of the room URL) is NEXTCLOUD_TALK_ROOM_TOKEN.
docker exec -u www-data nextcloud php occ talk:room:create --user pi.hole --user grafana --owner pi.hole --description "Grafana alert notifications" Grafana
```

Then recreate Grafana (`scripts/stack.sh up grafana`). Grafana's internal alertmanager picks up a changed policy within about a minute of starting.

## Backup and important notes

Back up `.env` and `data`. The tracked `provisioning` directory is declarative configuration and belongs in Git.
