# Hermes

Docker Compose deployment of the [Hermes Agent](https://github.com/NousResearch/hermes-agent) with upstream defaults: one `default` profile, the image's own `config.yaml`, `SOUL.md` and bundled skills, plus a small homelab seed written on the first start.

- API: `https://hermes.<DOMAIN>/v1` (port 8642 inside the container); the full API server (for the Hermes-Relay app) at `https://hermes-api.<DOMAIN>`
- Hermes Desktop (browser webapp): `https://hermes.<DOMAIN>` (every other path, port 9120), see [Desktop and dashboard](#desktop-dashboard-and-relay)
- Hermes-Relay (Android app): web dashboard `https://hermes-dash.<DOMAIN>` (port 9119) and relay `wss://hermes-relay.<DOMAIN>` (port 8767)
- Inference: the `llama-cpp:8080` OpenAI-compatible router on `webgateway`; the model is picked in the dashboard / Desktop model picker
- Tools: Hermes' terminal and file toolsets (local backend) plus the MCP servers `nextcloud`, `wger`, `web_search`, `huggingface`, `n8n` and `ezbookkeeping`
- State: the bind-mounted `data/` folder (`/opt/data`, the image's `HERMES_HOME` and the `hermes` user's home)

## Requirements

- Docker Engine with Docker Compose, the external `webgateway` network, and Traefik
- A `llama-cpp` container reachable as `llama-cpp:8080` on `webgateway`
- The Nextcloud, n8n, wger, web-search and ezBookkeeping MCP services on the `mcp` network (this stack creates it; start Hermes first, recreate it after those services are healthy)

## Configure and start

Copy the environment template only if a local `.env` does not already exist, then replace every `CHANGE_ME`:

```bash
cp .env.example .env
```

- `API_SERVER_KEY`: at least 16 characters (`openssl rand -hex 32`); clients send it as the Bearer token on `/v1`.
- `WEB_SEARCH_MCP_TOKEN`, `N8N_MCP_AUTH_TOKEN`, `MCP_STATIC_TOKEN`: the same values as `web-search/.env`, `n8n/.env` and `wger/.env`.
- `EZBOOKKEEPING_MCP_TOKEN`: generated in the ezBookkeeping UI after its first account exists (desktop view, User Settings → Security → Generate Token); may stay empty until then. After setting it, `docker compose up -d` recreates Hermes with it.
- `LLAMA_API_KEY`: the same value as `llama-cpp/.env`.
- `HERMES_DASHBOARD_PASSWORD`: login of the dashboard and the Desktop; both stay off while it is unset or `CHANGE_ME`.

```bash
mkdir -p data
docker compose up -d
docker compose logs -f hermes
```

`data/` must belong to `HERMES_UID:HERMES_GID` (1000:1000 by default). The administrator account is the dashboard login above; Hermes itself has no other account.

## First-boot seed and agent-owned config

On the first start the image seeds `data/config.yaml` and `data/SOUL.md` (upstream defaults). `start.sh` then merges the homelab seed into that `config.yaml` once and writes the marker `data/.homelab-seeded`. From then on the agent and the owner own `config.yaml` and `SOUL.md`: `start.sh` never rewrites them, and changing the matching `.env` variables has no effect.

The seed sets:

- `custom_providers`: one named endpoint `llama-cpp` at `HERMES_INFERENCE_BASE_URL` (`api_mode: chat_completions`, `api_key: ${LLAMA_API_KEY}`, `request_timeout_seconds: 3600`) with no `models` list, so the model picker lists llama.cpp's live `/v1/models` catalog under "custom:llama-cpp".
- `model`: provider `custom:llama-cpp`, `context_length` = `HERMES_CONTEXT_LENGTH`, and **no default model**: after the first start, pick one in the dashboard or Desktop model picker (or `/model`, `hermes model`) before the first chat. The image's example model section (a cloud default) is replaced, not merged.
- `compression.enabled: true` and `compression.threshold` = `HERMES_COMPRESSION_THRESHOLD`; `timezone` = `HERMES_TIMEZONE`
- no data to cloud AI providers: `nous.guest: false`, `telemetry.shared_metrics` off, `fallback_providers: []`, `auxiliary.free_only: true`, and every `auxiliary.*` task set to `provider: main` with no model and an empty `fallback_chain`: titles, compression and the other side tasks use whatever main model is picked (no second model for llama.cpp to swap in), and nothing falls back to OpenRouter or Nous. Version checks (`updates.check`) stay at the upstream default.
- `mcp_servers`: `nextcloud` (15 calendar, to-do and notes tools), `wger` (11 nutrition tools plus exercise search), `web_search`, `huggingface` (`hub_repo_search`, `hub_repo_details`) `n8n` (11 read and build tools) and `ezbookkeeping` (all 8 tools: account, category, tag and exchange-rate lookups, `query_transactions`, `add_transaction`, `delete_transaction`), each with `connect_timeout: 60`, `timeout: 3600`, resources and prompts off. Bearer tokens are written as `Bearer ${MCP_STATIC_TOKEN}`, `${WEB_SEARCH_MCP_TOKEN}`, `${N8N_MCP_AUTH_TOKEN}` and `${EZBOOKKEEPING_MCP_TOKEN}`: Hermes expands `${VAR}` in `config.yaml` and in MCP headers from the container environment, so no token is stored in the file. A literal `${VAR}` that is not set stays verbatim and the server answers 401.
- `plugins.enabled: [hermes-relay]` and `plugins.load_timeout_seconds: 60` while the relay or the dashboard is enabled
- `webapp` (`enabled`, `0.0.0.0:9120`, `public_url` = `HERMES_WEBAPP_PUBLIC_URL`), `dashboard.trusted_proxies` = `HERMES_TRUSTED_PROXIES` and a random `dashboard.basic_auth.secret` (so logins survive restarts), only while the dashboard password is usable

Terminal and file toolsets are on by upstream default and nothing in the seed disables them; MCP servers join every platform's toolset automatically. Hermes' own dangerous-command approval is at its upstream default.

Because the dashboard password is read from the container environment, changing `HERMES_DASHBOARD_PASSWORD` takes effect on the next recreate without a re-seed.

### Re-seed

To apply new `.env` values or restore the seed, delete the marker and restart; the seed merges over the existing `config.yaml` (keys it sets are overwritten, everything else stays):

```bash
rm data/.homelab-seeded && docker compose restart hermes
```

For a full reset to the image defaults, stop the container, move `data/config.yaml` (and `SOUL.md` if wanted) aside together with the marker, and start again: the image re-seeds the files and `start.sh` re-applies the homelab seed.

## What start.sh does on every start

- Writes the relay launchers `data/relay/launch.py` and `data/relay/hermes_deps.py`.
- Downloads the plugin directory of Hermes-Relay `server-v1.13.1`, pinned by commit (`RELAY_REF` in `start.sh`), into `data/plugins/hermes-relay` when missing or when the pin changed. `hermes plugins install` cannot be used (its scanner rates the repository "dangerous"). It patches `pair.py` so pairing QR codes advertise `HERMES_RELAY_PAIR_API_URL` (the Traefik URL) instead of the container IP, and installs the relay's extra Python packages into `data/relay/deps` (`PYTHONPATH` in the compose file points there; needs internet on first start).
- Starts `hermes dashboard` (9119) and the relay (8767) as background processes in restart loops (`[dashboard]` and `[relay]` in `docker logs hermes`; a crash restarts them after 30 seconds and never affects the gateway), then `exec hermes gateway run`, which also serves the API and the Desktop.

## Docker socket and read-write repository

The container mounts `/var/run/docker.sock`, the host's `docker compose` plugin (read-only) and the repository root read-write at its host path (`HOMELAB_DIR`, default `/home/tom/docker/homelab`), and the default profile has the terminal and file toolsets, so it can change Hermes and every other stack. That is root-equivalent on the host and exposes every stack's `.env` (all passwords and tokens) to the agent. The image's startup hook adds the `hermes` user to the socket's group. The repository sits at the same path as on the host so `docker compose` run inside resolves relative bind mounts such as `./data` correctly.

Hermes cannot recreate its own container with `docker compose up` from inside: compose stops the old container first, which kills the compose process with it. To apply a change to this stack, `docker restart hermes` works from inside; a compose change needs a helper container that outlives Hermes, e.g. `docker run -d --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$HOMELAB_DIR:$HOMELAB_DIR" -w "$HOMELAB_DIR/hermes" docker:cli compose up -d`, or the owner running it on the host. Other stacks can be changed with `docker compose` directly.

`HERMES_WRITE_SAFE_ROOT` (`/opt/data` and the repository path) limits where `write_file` and `patch` may write; the terminal is not limited by it. No authentication is added beyond Hermes' own approvals and the login of the dashboard and the Desktop: the VPN (WireGuard) is the boundary. Keep every hostname of this stack behind it.

## Desktop, dashboard and relay

| Piece | Route | Inside the container |
| --- | --- | --- |
| Web dashboard (password login) | `https://hermes-dash.<DOMAIN>` | `0.0.0.0:9119` |
| Relay server (WebSocket) | `wss://hermes-relay.<DOMAIN>` | `0.0.0.0:8767`, no TLS (Traefik terminates it) |
| Hermes API (OpenAI-compatible) | `https://hermes.<DOMAIN>/v1` | `0.0.0.0:8642` |
| Hermes API (full surface, for the Hermes-Relay app) | `https://hermes-api.<DOMAIN>` | `0.0.0.0:8642` |
| Hermes Desktop (webapp) | `https://hermes.<DOMAIN>` (every other path) | `0.0.0.0:9120` |

On the shared `hermes.<DOMAIN>` hostname the `/v1` router has priority 100 over the Desktop's host-only rule; the Relay app's `/api/*` paths collide with the Desktop's, so it uses `hermes-api.<DOMAIN>`. The container's former name `hermes-api` stays a network alias for URLs stored in Open WebUI or n8n. No host ports are published; one Homepage entry. The Desktop and the dashboard share the login `HERMES_DASHBOARD_USERNAME`/`HERMES_DASHBOARD_PASSWORD`. Health: `docker exec hermes hermes webapp --status`.

`HERMES_RELAY_TERMINAL_ENABLED` (default `false`): the relay's terminal channel opens a PTY shell inside `hermes`; `data/relay/launch.py` replaces its handler with a refusal unless the variable is `true`. Enable it only if a paired phone may be as powerful as the agent (see above).

`PHONE_ENABLED` (`true` in `.env.example`): turns on the relay plugin's `phone` platform, so a cron job with `deliver: phone` (or `send_message` to `phone`) arrives in the paired app as a notification instead of as a Bot Chat turn. It is a Hermes-Relay feature, not upstream Hermes: delivery needs the relay running and the phone paired and connected over the VPN; while it is offline the send fails and the job records a delivery error.

### Pairing the app (needed again after a reset)

The paired-device list lives in `data/` (`hermes-relay-sessions.json`), so moving `data/` aside or starting with an empty folder requires pairing every device again.

1. Recreate the container once so the plugin and packages are installed, connect the phone to the VPN, open `https://hermes-dash.<DOMAIN>`, sign in, open **Relay** and choose **Pair new device**.
2. Scan the QR code in the app. It carries the dashboard origin, the relay session code and the Hermes API key; the relay is reached through `wss://hermes-dash.<DOMAIN>/api/plugins/hermes-relay/transport`.
3. From a shell instead: `docker exec -it -u hermes hermes hermes pair --mode public --public-url https://hermes-dash.<DOMAIN>`. Manual entry: API URL `https://hermes-api.<DOMAIN>` with `API_SERVER_KEY`, relay URL `wss://hermes-relay.<DOMAIN>` with the pairing code.
4. Check with `docker exec -u hermes hermes hermes relay doctor`. Devices are listed and revoked on the dashboard's Relay page.

## Storage and backups

Back up `data/` (bind mount, ignored by Git, private: it holds `config.yaml`, `SOUL.md`, skills, sessions, Kanban, cron jobs, `.env` and `auth.json`). `data/relay/` and `data/plugins/hermes-relay` are recreated by `start.sh`; the paired-device list is `data/hermes-relay-sessions.json`. `/opt/hermes` comes from the image: to upgrade, back up `data/` (the first start of a new release may migrate `config.yaml`; Hermes keeps copies in `data/backups/config/`), change `HERMES_AGENT_VERSION` in `.env`, then `docker compose pull && docker compose up -d`.

## Validation

```bash
docker compose --env-file .env -f docker-compose.yml config --quiet
sh -n start.sh
docker exec hermes hermes webapp --status
docker exec hermes hermes mcp list
```

## Upstream documentation

- [Hermes Agent](https://github.com/NousResearch/hermes-agent)
- [Hermes-Relay](https://github.com/Codename-11/hermes-relay)
