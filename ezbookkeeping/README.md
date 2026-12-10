# ezBookkeeping

## Description

Self-hosted manual-entry personal finance tracker at `https://ezbookkeeping.${DOMAIN}`. SQLite storage; the built-in MCP server is enabled for Hermes. AI receipt recognition is left unconfigured. Exchange rates use the ECB data source (the default).

## Setup

1. Copy `.env.example` to `.env` and set `EZBOOKKEEPING_SECRET_KEY` (`openssl rand -base64 32`).
2. The image runs as UID/GID 1000. Create the bind-mount folders owned by that user:
   `mkdir -p data storage log && sudo chown 1000:1000 data storage log`
3. Ensure the external `webgateway` and `mcp` networks exist, then `docker compose up -d`.
4. Open the site and register the first account (this is the owner). Registration is enabled by default only for this step.
5. Set `EZBOOKKEEPING_ENABLE_REGISTER=false` in `.env` and run `docker compose up -d` to recreate the container.

There is no administrator environment variable; accounts are created through the registration page.

## MCP for Hermes

The MCP endpoint is `http://ezbookkeeping:8080/mcp` on the `mcp` network. No IP allowlist is set; the per-user token is the authentication. In the UI open User Settings > Security > Generate Token (MCP), then put the token in `hermes/.env` as `EZBOOKKEEPING_MCP_TOKEN`.

## API token for the Piraeus import

`EBK_SECURITY_ENABLE_API_TOKEN` is on, so the owner can create an API token (User Settings > Security > Generate Token). The n8n Piraeus workflows (daily and a one-off all-time import) use one to add the bank statements to the EUR account `Piraeus`. See [n8n/README.md](../n8n/README.md#piraeus-statements-to-ezbookkeeping). An API token has full read/write access to the owner's data. Revoke it under the same page.

## Import and export

Transactions can be imported from CSV, Excel and OFX (and other supported formats) and exported again under Data management.

## Authentication notes

Authentication is the application's own login (optional two-factor is available in the user settings). The site is intended for the VPN only.

## Backup and important notes

Back up `.env`, `data` (SQLite database), `storage` (uploaded pictures) and optionally `log`. Changing the secret key invalidates existing sessions and tokens.
