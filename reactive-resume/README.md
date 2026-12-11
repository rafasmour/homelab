# Reactive Resume

## Description

Open-source resume builder (v6, <https://rxresu.me>) at `https://reactive-resume.${DOMAIN}`.
The app serves the web UI, API, MCP server and uploads from one process on port 3000;
PDF rendering is client-side, so no Browserless/Gotenberg service is needed. The stack
was removed on 2026-11-18 and restored on 2026-12-11 reusing the previous `.env`,
`postgres/` database and `data/` uploads; the old instance used `resume.${DOMAIN}` —
update bookmarks if you had any.

## Setup

For a fresh install: copy `.env.example` to `.env` (or run `scripts/setup-env.sh`),
generate `POSTGRES_PASSWORD` (alphanumeric) and `AUTH_SECRET`, derive `DATABASE_URL`
from the three database variables with a URL-encoded password (one-liner in
`.env.example`), ensure `webgateway` exists, and run
`docker compose --env-file .env up -d`. Create the owner account in the browser on
first launch, then set `FLAG_DISABLE_SIGNUPS=true` in `.env` and recreate the app
unless public registration is intentional.

## Notes

- Database migrations run automatically at startup; a schema drift is logged but not
  fatal unless `STRICT_SCHEMA_CHECK=true`.
- Without SMTP settings no email is sent: verification and password-reset emails do
  not work, and the address stays unverified, but the account is fully usable. See
  <https://docs.rxresu.me/self-hosting/environment-variables#email>.
- Optional: `ENCRYPTION_SECRET` (>= 32 chars, distinct from `AUTH_SECRET`) lets users
  save their own AI/Firecrawl keys. See
  <https://docs.rxresu.me/self-hosting/job-search-and-ai>.
- Signups are open (`FLAG_DISABLE_SIGNUPS=false`) until the owner account exists;
  close them afterwards as described above.

## Backup and important notes

Back up `.env` (session secret and database password), `data/` (uploads), and a
consistent dump of `postgres` (`docker exec reactive-resume-database pg_dump -U
<POSTGRES_USER> <POSTGRES_DB>`). A restored instance needs the same `AUTH_SECRET`
(and `ENCRYPTION_SECRET`, if used) or sessions and saved keys are lost.