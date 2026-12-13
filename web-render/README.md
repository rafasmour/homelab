# Headless renderer (web-render)

Self-hosted headless Chromium sidecar that renders pages plain HTTP cannot
serve: JavaScript-rendered shells, bot challenges ("Checking your browser",
proof-of-work walls), and consent interstitials. It is the fallback behind
`fetch_url` in the `web-search` stack — **detection-gated**: the caller only
asks for a render when the plain fetch result looks like a wall, so normal
pages never pay the rendering cost and `web_search` excerpts never touch the
renderer.

There is no Traefik route, no published port and no Homepage entry: the
container sits only on the internal `mcp` network and is called by
`web-search-mcp` at `http://web-render:8080`.

## How it works

- `POST /render` `{"url": str, "timeout": float (optional)}` →
  `200 {"url": final_url, "title": str, "html": str}`, or a classified error:
  `{"error": str, "kind": ...}` with status `400` bad-request, `403` refused
  (SSRF guard), `413` too-large, `422` consent/blocked, `429` busy (queue
  full), `502` error, `504` timeout.
- `GET /healthz` → `200 ok` while the browser is ready, `503` otherwise (the
  browser launches at startup, so a failed launch shows up as unhealthy).
- One shared Chromium process, one **fresh browser context per render** (no
  cookie or storage carry-over between pages). Renders are serialized by
  `RENDER_CONCURRENCY` (default 1) with a bounded queue (`RENDER_MAX_QUEUE`,
  default 16); requests beyond that are refused with `429` instead of piling
  up. Every render is capped by `RENDER_TIMEOUT` (default 40 s).
- Consent walls are passed two ways: known consent domains get their consent
  cookie pre-set (YouTube's EU wall is skipped by `SOCS=CAI`, observed
  2026-12-13), and any page still on a `consent.*` host afterwards gets a
  click-through of its choice form. A wall that survives is reported as
  `kind: consent` instead of being returned as content.
- After load, the page settles for `RENDER_SETTLE_MS` (default 2500 ms) so
  client-side challenges and lazy content finish before the DOM is captured.
- The rendered HTML is capped at `RENDER_MAX_HTML` bytes (default 8 MB);
  larger pages come back `too-large`.

## Resource ceiling

The container is capped in `docker-compose.yml`:

| Setting | Default | Env override |
| --- | --- | --- |
| Memory | `1g` | `WEB_RENDER_MEM_LIMIT` |
| CPUs | `2` | `WEB_RENDER_CPU_LIMIT` |
| Concurrent renders | `1` | `RENDER_CONCURRENCY` |

One Chromium render fits comfortably inside 1 g. If you raise
`RENDER_CONCURRENCY` to 2, raise `WEB_RENDER_MEM_LIMIT` to about `1.5g` with
it — two simultaneous renders can otherwise hit the cap and get OOM-killed
(the render then fails as a classified error, not a crash loop).

## Security

- **SSRF guard**: every target is resolved and checked before the browser
  touches it (`app/url_guard.py`, a mirror of `web-search/app/url_guard.py` —
  keep the two in sync). Private, loopback, link-local, CGNAT, multicast and
  reserved addresses are refused with `403 refused` (`RENDER_ALLOW_PRIVATE`
  overrides this; leave it `false`). Note: redirects *inside* the browser are
  not re-checked — the guard covers the requested target, as it does for the
  plain fetch client's first hop.
- **Internal only**: the container is on the `mcp` network with no published
  port, so nothing outside Docker can reach it. An optional bearer token
  (`RENDER_TOKEN`, shared with `web-search/.env WEB_RENDER_TOKEN`) adds
  defense in depth; empty means no auth.
- Chromium runs as a non-root user. If the kernel blocks Chromium's sandbox
  (unprivileged user namespaces), the launch fails and the container reports
  unhealthy — check `docker logs web-render`.

## Configure and start

No `.env` is required (every setting has a compose default). To customize:

```bash
cp web-render/.env.example web-render/.env   # optional; edit values
docker compose --env-file web-render/.env -f web-render/docker-compose.yml up -d --build
```

Without a local `.env`:

```bash
docker compose -f web-render/docker-compose.yml up -d --build
```

Stop it with `docker compose -f web-render/docker-compose.yml down`. `web-search`
keeps working while the renderer is down — plain fetch serves everything that
does not need JavaScript, and JS-wall pages come back with a classified
"headless renderer unreachable" message instead of interstitial junk.

## Validation

```bash
docker compose -f web-render/docker-compose.yml config --quiet
docker compose -f web-render/docker-compose.yml ps   # web-render ... healthy
docker exec web-render python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/healthz').read())"
# SSRF guard: private targets are refused
docker exec web-search-mcp python -c "import httpx; r = httpx.post('http://web-render:8080/render', json={'url': 'http://127.0.0.1:8000/'}); print(r.status_code, r.json())"
```

Unit tests (mocked, no browser launched; Python 3.12 + the runtime
requirements plus httpx for the test client):

```bash
docker run --rm -v "$PWD/web-render":/src -w /src python:3.12-slim \
  sh -c "pip install -q -r requirements.txt pytest httpx && python -m pytest tests -q"
```