# OpenTelemetry Collector

## Description

Private Docker log collection and OTLP ingestion for Loki.

## Setup

Ensure `webgateway` exists, copy `.env.example` to `.env`, verify `DOCKER_LOG_ROOT` against `docker info`, and run `docker compose --env-file .env up -d`. A GET-only socket proxy discovers containers. The collector tails Docker `json-file` logs and exports them to `http://loki:3100/otlp` over `webgateway`.

It also handles two kinds of Hermes data:

- `filelog/hermes` reads each profile's `agent.log` (`../hermes/data/logs` and `../hermes/data/profiles`, mounted read-only) and keeps only model calls, turns, tool runs, failed calls and scheduled jobs, rewritten as `kind=... key=value` lines under `service_name="hermes-agents"` (`service_instance_id` is the profile). Chat text, tool arguments and error messages are dropped. The two folders must exist, so start Hermes once before this stack.
- Health metrics that Hermes sends over OTLP are served for Prometheus on `otel-collector:8889` (`webgateway` only, no login).

## Backup and important notes

There is no public route. Back up `.env` and `data` if preserving file offsets and the persistent export queue matters. Applications attached to `webgateway` may submit OTLP on ports 4317 or 4318 by container name `otel-collector`.
