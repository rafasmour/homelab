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

Only the three Piraeus workflows in `workflows/` are tracked in git. Credentials are created in the n8n UI.

### Piraeus statements to ezBookkeeping

This replaces the Firefly III import removed on 2026-11-18, and the statement parsing is unchanged. Each step is a separate piece:

| Piece | File | Does |
| --- | --- | --- |
| Statement reader | `scripts/lib/piraeus-statement.cjs` | Opens the password-protected zip with `adm-zip` (BusyBox `unzip` cannot) and decodes the CSV from Windows-1253 (override with `PIRAEUS_CSV_ENCODING`). Returns neutral entries `{date, type: expense\|income, cents, comment}`. The comment is "reason — merchant \| reference \| card \| MCC", cut to 255 characters. |
| ezBookkeeping inserter | `scripts/lib/ezbookkeeping.cjs` | Adds entries to one account at 12:00 Europe/Athens, through `POST /api/v1/transactions/add_batch.json` (10 per request) on `http://ezbookkeeping:8080` (shared `mcp` network). It skips entries the account already has with the same date, type and amount, including hand-entered ones; a manual entry on a different day than the bank date is not matched. It knows nothing about Piraeus. |
| Runner | `scripts/piraeus-ezbookkeeping.cjs [--dry-run] ZIP...` | Runs the reader, then the inserter, for each zip in turn. Overlapping statements never add a line twice. It deletes imported zips (set `PIRAEUS_KEEP_ZIP=1` to keep them), reports and keeps failed ones, and exits 1 if any failed. |
| `Piraeus statements – insert into ezBookkeeping` | `workflows/piraeus-ezbookkeeping-insert.json` | Shared sub-workflow: takes one item with `zipPaths` and runs the runner on all of them. |
| `Piraeus statements – daily` | `workflows/piraeus-ezbookkeeping-import.json` | At 02:00 the Gmail trigger finds new statement mail from the last two days. The workflow saves each zip to `/tmp/piraeus-<message id>.zip`, collects the paths, and calls the insert sub-workflow. |
| `Piraeus statements – all time (setup)` | `workflows/piraeus-ezbookkeeping-all-time.json` | Run once by hand. Finds every statement mail in Gmail, saves each zip, and calls the insert sub-workflow. Safe to re-run. |

Entries go to the account `PIRAEUS_EZBOOKKEEPING_ACCOUNT` (default `Piraeus`, must be EUR). The sub-categories are `PIRAEUS_EZBOOKKEEPING_EXPENSE_CATEGORY` (default `Other Expense`) and `PIRAEUS_EZBOOKKEEPING_INCOME_CATEGORY` (default `Other Income`). Re-categorise them in ezBookkeeping or through Hermes. A statement with no transactions is not an error. The scripts are bind-mounted at `/scripts` and `/scripts/lib`; the image provides `/scripts/node_modules`.

The bank schedule is set up in Piraeus e-banking: frequency Καθημερινά, format Microsoft excel (.csv), and the same password as `PIRAEUS_ZIP_PASSWORD`. Daily, weekly and monthly statements all work. A zip with a different password (for example an older statement) or one that is not a statement is reported as failed. The other zips still import. Both workflows search Gmail for `has:attachment filename:zip subject:"Account Statement"`; the bank's mails are titled "Εlectronic Account Statement" (the first letter is a Greek Ε). Forwarded copies match too, and the duplicate check makes them harmless.

Setup:

1. ezBookkeeping: create the EUR account `Piraeus`. Signed in as the owner, open User Settings > Security > Generate Token, choose an API token, and put it in `.env` as `EZBOOKKEEPING_API_TOKEN`. API tokens are enabled by `EBK_SECURITY_ENABLE_API_TOKEN` in `ezbookkeeping/docker-compose.yml`. If the dialog only offers an MCP token, the browser still has the server settings from before API tokens were enabled. Reload the page fully, or clear the site data. Alternatively, create the token on the command line (it is printed once): `docker exec -w /ezbookkeeping ezbookkeeping ./ezbookkeeping userdata user-session-new -n <username> -t api -e 0`.
2. Set `PIRAEUS_ZIP_PASSWORD` in `.env`, then run `docker compose --env-file .env up -d n8n` so n8n picks up the variables and the script mounts.
3. Import the workflows (they stay inactive; re-importing overwrites them by id):

   ```bash
   for w in insert import all-time; do
     docker cp n8n/workflows/piraeus-ezbookkeeping-$w.json n8n:/tmp/piraeus.json
     docker exec n8n n8n import:workflow --input=/tmp/piraeus.json
   done
   docker exec n8n rm /tmp/piraeus.json
   ```

4. In the n8n UI, create a Gmail OAuth2 credential and select it on the Gmail nodes of the daily and all-time workflows.
5. Publish the insert sub-workflow (see step 6), then open `Piraeus statements – all time (setup)` and click Execute workflow. The summary is in the `Import statements` node of the sub-workflow execution. From the CLI, while n8n is running: `docker exec -e N8N_RUNNERS_BROKER_PORT=5691 n8n n8n execute --id=piraeus-ezbookkeeping-all-time` (the second port avoids a clash with the running instance's task broker).
6. Activate `Piraeus statements – daily`. The insert sub-workflow must be published too, because n8n 2 does not call an unpublished sub-workflow (`Workflow is not active and cannot be executed`). From the CLI: `docker exec n8n n8n publish:workflow --id=piraeus-ezbookkeeping-insert`, the same for `piraeus-ezbookkeeping-import`, then `docker compose --env-file .env restart n8n`.

To try a zip by hand without adding anything: `docker cp statement.zip n8n:/tmp/s.zip && docker exec n8n node /scripts/piraeus-ezbookkeeping.cjs --dry-run /tmp/s.zip`. Drop `--dry-run` to import. The zips hold bank data; the reader deletes its extracted CSV after every run.

The Execute Command node needs `NODES_EXCLUDE` to omit `executeCommand` (n8n 2 disables it by default), and the zip paths need `/tmp` in `N8N_RESTRICT_FILE_ACCESS_TO`. Both are set in Compose. Rebuild the image (`docker compose --env-file .env build n8n`) after changing `scripts/package.json`.

The n8n container joins `hermes-mcp` to reach `nextcloud-mcp` and `wger-mcp`; llama-server is reached on `webgateway`.

## Backup and important notes

Back up `.env`, `data`, and a consistent copy or dump of `postgres`.

## Database (since 2026-11-13)

The database runs in the shared [databases](../databases/README.md) stack: PostgreSQL (`postgres`, database `n8n`) on the `databases` network. Start that stack first. The old `postgres` folder is the pre-move copy, kept for rollback; older notes in this README that mention the stack's own database container refer to the setup before the move.
