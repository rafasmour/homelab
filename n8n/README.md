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

## Hermes digests

Seven workflows replace the former Hermes cron jobs. They are deterministic: HTTP Request nodes fetch, Code nodes filter, compute dates and format, and at most one LLM call (no tools) writes one-line summaries. Each composes a Markdown message and returns it in its execution result; nothing is delivered anywhere (the Nextcloud Talk delivery was removed), and the message is empty when there is nothing to report. The files `workflows/hermes-digest-<job>.json` are the source of truth; the workflow id equals the file name.

| Workflow | Athens time | Profile | Source | LLM |
| --- | --- | --- | --- | --- |
| Hermes digest – morning-digest | 08:00 | nextcloud | Nextcloud MCP `http://nextcloud-mcp:8000/mcp`: `nc_calendar_list_events` (`personal`, today) and `nc_calendar_search_todos` (all live task lists) | no |
| Hermes digest – ai-news | 08:02 | ai-news | Reddit Atom feed `r/LocalLLaMA/top/.rss?t=day`, last 24 h, up to 10 posts | one call: "why it matters" per post |
| Hermes digest – selfhosted | 08:06 | selfhosted | Reddit Atom feed `r/selfhosted+homelab/top/.rss?t=day`, last 24 h, up to 5 per subreddit | one call: one line per post |
| Hermes digest – hf-models | 08:10 | hf-models | Hugging Face API, top 50 trending `text-generation` and `gguf`; created today/yesterday and GGUF or >100 downloads; no image/audio/video | no |
| Hermes digest – llamacpp-vulkan | 08:14 | llamacpp-vulkan | GitHub search: issues/PRs updated and commits since yesterday mentioning Vulkan; merged PRs first | one call: change summary per item |
| Hermes digest – llamacpp-rocm | 08:18 | llamacpp-rocm | GitHub search for rocm/hip/hipblas/rocwmma; RDNA3/gfx1100/flash-attention first; merged PRs marked | one call |
| Hermes digest – calories-report | 22:00 | calories | wger MCP `http://wger-mcp:8765/mcp`, `nutrition_summary` for today | no |

Reddit, GitHub, and Hugging Face get a descriptive User-Agent.

The LLM jobs are staggered so only one model call runs at a time. The call goes to `http://llama-server:8080/v1/chat/completions` with Hermes' production model (a thinking model), temperature 0.2, bounded `max_tokens`, and no tools. Only `choices[0].message.content` is used; the reply is reduced to `<n>. <text>` lines for known item numbers (links, Markdown, and reasoning-looking lines are dropped). If the call fails or fewer than half of the items get a usable line, the message is built from the template alone (Reddit falls back to the post's first sentence).

The workflows name no model. Their `LLM request` node uses the Custom Auth credential `Hermes digest – llama.cpp production model`, which adds the bearer header and merges `model` and `id_slot` into the JSON body (credential values win over the node's body). `model` is `HERMES_MODEL` from `hermes/.env`; `id_slot` is the first slot of `HERMES_SLOT_OTHERS` from `hermes/.env` (default 2), the slot every Hermes profile other than ai-assistant (0) and Hindsight (1) uses, so the digests neither load a second model nor evict the assistant's warm prompt. `scripts/production-model.sh` re-runs `hermes-digests-setup.sh --credentials-only` after a switch. Until 2026-11-11 the four LLM digests asked for `qwen-3.6-35b-a3b`, so every morning at 08:02-08:18 the router unloaded the production model to load Qwen 3.6.


Entry points of every digest:

- Schedule trigger: delivers.
- Manual trigger in the editor: dry run. The composed message is the output of the `Result` node; nothing is posted.
- `Called by workflow` (Execute Workflow): dry run unless the input has `"dry_run": false`. Optional `"use_llm": false` and `"date": "YYYY-MM-DD"` (replaces today's date for testing).

Each workflow is its own error workflow: when a scheduled run fails (including a failed fetch that would otherwise look like "nothing new"), the `On failure` path posts one line to the room naming the node and the error. Partial failures (one of two searches) are noted in the message footer.

### Credentials

No secret is stored in the workflow files or passed to n8n as an environment variable (`N8N_BLOCK_ENV_ACCESS_IN_NODE` stays at its default). `scripts/hermes-digests-setup.sh` reads the secrets from the other stacks' ignored `.env` files and imports n8n credentials with fixed ids that the workflows reference:

| Credential | Type | Source |
| --- | --- | --- |
| Hermes digest – llama.cpp API key | Header Auth | `llama-cpp/.env` `LLAMA_API_KEY` (no longer used by the digests; kept for hand-built workflows) |
| Hermes digest – llama.cpp production model | Custom Auth: `Authorization: Bearer <LLAMA_API_KEY>` plus `model` and `id_slot` merged into the JSON body | `llama-cpp/.env` `LLAMA_API_KEY`, `hermes/.env` `HERMES_MODEL` and `HERMES_SLOT_OTHERS` |
| llama.cpp (local, OpenAI-compatible) | OpenAI | `llama-cpp/.env` `LLAMA_API_KEY`, base URL `http://llama-server:8080/v1`; use it in the OpenAI Chat Model and AI Agent nodes with any router model name (for example `qwen-3.6-35b-a3b`) |
| Hermes digest – wger MCP token | Header Auth | `wger/.env` `MCP_STATIC_TOKEN` |

Run it after changing a workflow file or one of those secrets (re-imports the credentials and the seven workflows, publishes them, and restarts n8n):

```bash
sh n8n/scripts/hermes-digests-setup.sh               # credentials + workflows + publish + restart
sh n8n/scripts/hermes-digests-setup.sh --credentials-only
```

The script uses the n8n CLI (`import:credentials`, `import:workflow`, `publish:workflow`), not the public API.

The n8n container joins `hermes-mcp` to reach `nextcloud-mcp` and `wger-mcp`; llama-server is reached on `webgateway`.

## Backup and important notes

Back up `.env`, `data`, and a consistent copy or dump of `postgres`.

## Database (since 2026-11-13)

The database runs in the shared [databases](../databases/README.md) stack: PostgreSQL (`postgres`, database `n8n`) on the `databases` network. Start that stack first. The old `postgres` folder is the pre-move copy, kept for rollback; older notes in this README that mention the stack's own database container refer to the setup before the move.
