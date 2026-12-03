# n8n

## Description

Workflow automation at `https://n8n.${DOMAIN}`.

## Setup

Copy `.env.example` to `.env`, set the database password, keep `TZ=Europe/Athens` (schedule triggers use it) and a permanent `N8N_ENCRYPTION_KEY`, ensure `webgateway` exists, and run `docker compose --env-file .env up -d`. Create the owner account in the browser. Never change the encryption key after credentials have been stored.

To reset a forgotten password (no SMTP is configured, so the "Forgot password" email does not work), run `scripts/reset-n8n-password.sh [EMAIL]` from the repository root. It defaults to the owner account, asks for the new password silently (8-64 characters, at least one number and one capital letter), hashes it with bcrypt inside the `n8n` container, and updates the `user` table in `n8n-database`. Workflows, credentials and API keys are kept.

## Hermes MCP integration

The `mcp` service runs the official [n8n MCP server](https://github.com/czlonkowski/n8n-mcp) with workflow-management tools enabled. Containers on the `hermes-mcp` network use `http://n8n-mcp:3000/mcp`. Traefik also routes `https://n8n-mcp.${DOMAIN}/mcp` to it. There is no host port. Callers must send `Authorization: Bearer <N8N_MCP_AUTH_TOKEN>`.

Create an API key under **Settings > n8n API**, store it as `N8N_API_KEY`, and generate `N8N_MCP_AUTH_TOKEN` with `openssl rand -hex 32`. Put the same MCP token in `hermes/.env`; Hermes uses it as the Bearer token for `http://n8n-mcp:3000/mcp`.

Start the Hermes stack before this stack. Hermes creates the shared network, while this Compose file references it as external:

```bash
docker compose --env-file hermes/.env -f hermes/docker-compose.yml up -d
```

The MCP server can create, update, execute, and delete workflows. Back up production workflows and review changes before running them.

## Workflows

No workflows are tracked in git. Credentials are created in the n8n UI.

The n8n container joins `hermes-mcp` to reach `nextcloud-mcp` and `wger-mcp`; llama-server is reached on `webgateway`.

## Backup and important notes

Back up `.env`, `data`, and a consistent copy or dump of `postgres`.

## Database (since 2026-11-13)

The database runs in the shared [databases](../databases/README.md) stack: PostgreSQL (`postgres`, database `n8n`) on the `databases` network. Start that stack first. The old `postgres` folder is the pre-move copy, kept for rollback; older notes in this README that mention the stack's own database container refer to the setup before the move.
