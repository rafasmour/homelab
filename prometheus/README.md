# Prometheus

## Description

Metrics collection and querying at `https://prometheus.${DOMAIN}`.

## Setup

Ensure `webgateway` exists, copy `.env.example` to `.env`, and set `UPTIME_KUMA_API_KEY` to an API key generated under Uptime Kuma's **Settings > Security > API Keys**. Set `LLAMA_API_KEY` to the value in `llama-swap/.env` (`scripts/setup-env.sh prometheus` copies it). Start the llama-swap stack once first: it creates the `llama-swap_backend` network this stack joins. Run `docker compose --env-file .env up -d`. Both API keys are mounted as Compose secrets; they are not stored in `prometheus.yml` or exposed as container environment variables.

The tracked configuration scrapes Prometheus itself, `node-exporter:9100`, and Uptime Kuma's authenticated `/metrics` endpoint over `webgateway`. Uptime Kuma provides monitor status, response-time, and certificate metrics. Grafana receives Prometheus as its default provisioned data source.

Two jobs cover the local AI models:

- `llama-swap`: CPU, RAM and GPU of this server (`llama-swap:8080/metrics`). GPU values exist only while a model is loaded.
- `radiance`: token speeds, waiting times and cache use of each engine, scraped directly from its container. An unloaded model shows as a down target; that is normal. Do not scrape through llama-swap's `/upstream` path, which would load the model. Add a new Radiance container's name to this job's targets.

The `hermes` job reads the health of the Hermes gateway from the OpenTelemetry Collector (`otel-collector:8889`).

## Backup and important notes

Prometheus has no local authentication in this stack; protect its Traefik route or remove it when only Grafana needs access. Back up `.env`, `prometheus.yml`, and `data`.
