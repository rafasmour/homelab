# Web search MCP

Private Streamable HTTP MCP server that searches the web or reads a known
URL, fetches pages with httpx, extracts the main article, and returns markdown.
Hermes and Open WebUI call `http://web-search-mcp:8000/mcp`. Open WebUI's
built-in web search can also use the REST endpoints `/search` and `/fetch`.
There is no Traefik route and no Homepage entry.

## Tools and endpoints

| Interface | Purpose |
| --- | --- |
| MCP `web_search(query: str, n: int = 0, language: str = "")` | Discover pages: search, read the top `n` hits in parallel, return title, URL, snippet and a short main-text excerpt per hit. `language` (e.g. `"el"` Greek, `"en"` English) overrides the server default language for this call. |
| MCP `fetch_url(url: str, max_chars: int = 0)` | Read one known URL in full. Returns `# {title}`, `URL: {final_url}`, then markdown. |
| `POST /search` `{"query": str, "count": int, "language": str}` | Returns `[{"link", "title", "snippet"}]` without fetching pages (at most 20). `language` is optional (e.g. `"el"`). |
| `POST /fetch` `{"urls": [str]}` | Returns `[{"page_content", "metadata": {"source", "title"}}]` (at most 20 URLs; failed URLs are omitted). |
| `GET /healthz` | Unauthenticated health check. |

HTML is converted to markdown. `text/plain`, `text/markdown` and JSON are
returned as-is. PDFs return their extracted text (first ~200 pages, still
capped at `WEB_FETCH_MAX_CHARS`); scanned PDFs (no text layer) are OCR'd
with Tesseract (see [OCR for scanned PDFs](#ocr-for-scanned-pdfs)). Images
and other binary types return a classified error. `fetch_url` and `/fetch`
documents are capped at `WEB_FETCH_MAX_CHARS` (default 20000); `max_chars`
can only lower that cap.

`web_search` returns only excerpts, so a model does not receive a page twice
when it later calls `fetch_url`. Each result carries the first
`WEB_SEARCH_EXCERPT_CHARS` (default 1200) characters of its main text, with
link targets and images removed, followed by
`[excerpt — call fetch_url for the full page]`, or by
`[complete page text, links omitted — no need to call fetch_url]` when the
page is that short. `WEB_SEARCH_EXCERPT_CHARS=0` skips reading pages and
returns snippets only.

Latency is bounded. SearXNG is queried with `timeout_limit` (default
`SEARXNG_TIMEOUT_LIMIT=12` seconds; `searxng/config/settings.yml` sets
`outgoing.request_timeout` and `max_request_timeout` to 12, so engines
answering later than 12 s are ignored), so a hanging or rate-limited engine cannot
hold a search for the full `outgoing.request_timeout`. The 12 s budget
replaced the old 2 s cap, which cut off engines that need 10+ s. Measured
2026-12-13: with the old engine set the 2 s cap hid the Greek person query's
YouTube-channel hit (13 results at 2 s vs 14 at 12 s); with the current set
google cse answers in under 1 s, so 2 s and 12 s return identical counts
(person 3, locality 8) — the 12 s budget is headroom against slow engines,
not a current difference. Result
pages are read in parallel (`WEB_SEARCH_FETCH_WORKERS`, default 8) with a single attempt and a
shared `WEB_SEARCH_FETCH_DEADLINE` (default 15 seconds, redirects included, shortened so search + pages stay
within `WEB_SEARCH_TOTAL_BUDGET`, default 25 seconds).
A page that misses the deadline is listed with its snippet and
`[page not read: ...]`. The SearXNG stage takes at most
`SEARXNG_TIMEOUT_LIMIT` seconds and is typically about 1 s; a full
`web_search` call adds the page-read budget on top (a few seconds typically).
Identical `web_search` calls within `WEB_SEARCH_CACHE_TTL`
(default 300 s) are answered from an in-process cache (SearXNG itself has no
result cache; its valkey only holds engine/limiter state). `fetch_url`
and `/fetch` keep the normal `FETCH_MAX_TIME` and `FETCH_RETRY` settings.
`SEARXNG_ENGINES` and `SEARXNG_CATEGORIES` optionally restrict which SearXNG
engines are queried. Every query carries `language` (default
`SEARCH_DEFAULT_LANGUAGE=el`; empty means SearXNG applies its own
`search.default_lang`); the MCP tool and `POST /search` accept a per-call
`language` override. Every SearXNG search request also sends `X-Real-IP` with
the container's own address (computed once at import in
`app/search_engine.py`), which keeps SearXNG's ProxyFix middleware from
logging `X-Forwarded-For nor X-Real-IP header is set!`; `fetch_url` requests
to arbitrary sites do not carry it.

### Open WebUI built-in web search

The REST endpoints match Open WebUI's `external` search engine and `external`
web loader. Set in **Admin > Settings > Web Search** (or the equivalent
environment variables):

- Search engine `external`: URL `http://web-search-mcp:8000/search`, API key
  `WEB_SEARCH_MCP_TOKEN`.
- Web loader `external`: URL `http://web-search-mcp:8000/fetch`, API key
  `WEB_SEARCH_MCP_TOKEN`.

Open WebUI must share a Docker network with this container.

The process is not tied to one search engine. A composition root wires
`SearchEngine`, `FetchHeaders`, `FetchWebsite`, `ExtractMainContent`, and
`HTMLToMarkdown` from environment selectors. Missing selectors use SearXNG,
the recommended browser-like headers, the httpx fetch client, trafilatura,
and markdownify. The legacy `FETCH_WEBSITE=curl` selector still works and
selects the httpx client (the subprocess curl client is gone).

The httpx fetch client bounds every request with `FETCH_MAX_TIME` (default
30 s per hop) and `FETCH_MAX_FILESIZE` (default 50 MB), and retries timeout,
5xx and 429 responses with backoff (`FETCH_RETRY`, default 2) when no deadline
is given; a `Retry-After` longer than 10 s is reported to the caller instead
of waited out. `FETCH_HOST_TIMEOUTS` raises the timeout for slow hosts, e.g.
`philology.upatras.gr=30`. Failures are classified and surfaced as readable
messages — timed out, blocked (401/403 or anti-bot walls), rate-limited (with
the retry-after time), not found, server error, too large — instead of one
opaque fetch failure.

### Headless-render fallback

`fetch_url` falls back to a self-hosted headless Chromium (`web-render` stack,
`http://web-render:8080`) for pages plain HTTP cannot serve — JavaScript
shells, bot challenges ("Checking your browser", proof-of-work walls) and
consent interstitials (YouTube's EU consent wall is passed with a pre-set
`SOCS` cookie). The fallback is **detection-gated**: the renderer is only
invoked when the plain-fetch result matches a wall marker or looks like a
JS-rendered shell (huge body, almost no static text). Normal pages are served
by plain fetch and never touch the renderer; `web_search` excerpts never
render, so search latency is unaffected. A wall that survives rendering comes
back classified as blocked, never as content. `WEB_RENDER_ENABLED=false`
turns the fallback off entirely. See `web-render/README.md` for the renderer
itself (endpoints, resource ceiling, run/stop).

### OCR for scanned PDFs

Scanned PDFs (no text layer — e.g. the archives.gov Declaration of
Independence scan) are OCR'd with Tesseract via `fetch_url`. The fallback is
**gated**: OCR only runs when pypdf finds zero extractable text; text-layer
PDFs never touch OCR. `web_search` excerpts skip OCR entirely to keep search
latency unaffected. OCR uses `pdf2image` (poppler) to render pages and
`pytesseract` (Tesseract) to extract text, with `OCR_LANG=eng+ell` (English
+ Greek) by default. `OCR_MAX_PAGES=20` caps the per-document cost;
`OCR_TIMEOUT=60` caps the wall-clock time. `OCR_ENABLED=false` disables OCR
entirely (scanned PDFs return the "no extractable text" error instead). The
container has a `mem_limit` (default 1g) and `cpus` (default 2) ceiling so
occasional OCR bursts don't starve the host's ~60 containers. System
dependencies: `tesseract-ocr`, `tesseract-ocr-eng`, `tesseract-ocr-ell`,
`poppler-utils` (installed in the Dockerfile). Python dependencies:
`pytesseract`, `pdf2image` (in `requirements.txt`).

## Requirements

- Docker Engine with Docker Compose
- The Compose-managed `mcp` network (start Hermes first)
- The external `webgateway` network
- SearXNG running as container `searxng` on `webgateway`
- Optional: the `web-render` stack (headless Chromium) for the detection-gated
  `fetch_url` fallback — see `web-render/README.md`. Without it, pages that
  need JavaScript come back with a classified renderer-unavailable message
  instead of interstitial junk; everything else is unaffected.

SearXNG must allow JSON responses. The live `searxng/config/settings.yml` is
user-owned and git-ignored; the redacted reference copy
`searxng/config/settings.yml.example` is tracked in git — keep the two in sync.
Merge `json` into the existing settings without replacing its other settings:

```yaml
search:
  formats:
    - html
    - json
```

Then restart SearXNG with `docker compose --env-file searxng/.env -f searxng/docker-compose.yml up -d`.

Engine configuration lives in the same file (measured 2026-12-13 at a 12 s
budget): `google cse` is the interim primary (weight 1.5; the Greek person
query "Φραγκίσκος Κεραμόντε" returns the YouTube channel as #1 in ~0.7 s and
the locality query "Κεραμόντε Πάτρα" returns Greek-relevant results in ~0.2 s).
The Custom Search JSON API sunsets 2027-01-01, so google cse must be removed
before that date — but only once a replacement is verified answering from
this IP. The intended keyless replacement `duckduckgo` currently CAPTCHA-walls
this server's IP on every query (all locales; see `docker logs searxng`) and
stays enabled so it recovers automatically. `bing` and `mwmbl` are disabled:
both produced locale-skewed junk on Greek queries. `wikipedia`,
`hackernews` and `huggingface` stay enabled. qwant, mojeek, brave and
searchmysite answer this host with access denied or rate limits, yahoo and
stackoverflow time out, and yandex works but sends queries to a Russian
provider, so none are enabled. See `searxng/README.md` for the full migration
path.

Engines that keep answering with CAPTCHAs or rate limits are suspended by
SearXNG, but each time a suspension expires the next search waits for them
again (up to `SEARXNG_TIMEOUT_LIMIT`). Check the `unresponsive_engines` field of
`/search?format=json` and add persistent offenders to
`SEARXNG_DISABLED_ENGINES` (default `brave,startpage,wikidata`),
which turns them off for this service's queries only, or disable them in
`settings.yml`. `duckduckgo` stays out of that list as the intended keyless
primary, though it currently CAPTCHA-walls this IP (google cse covers general
queries meanwhile); add it here to skip its CAPTCHA round-trips if the noise
bothers you. Every `web_search` call logs one
`search …s, pages …s, n/m pages read` line; `LOG_LEVEL=DEBUG` adds one line per
page read.

## Configure and start

Copy the environment template only if a local `.env` does not already exist:

```bash
cp .env.example .env
```

Generate `WEB_SEARCH_MCP_TOKEN` and put the same value in `web-search/.env`,
and `hermes/.env`:

```bash
openssl rand -hex 32
```

Start Hermes so it creates `mcp`, then this stack, then recreate Hermes:

```bash
docker compose --env-file hermes/.env -f hermes/docker-compose.yml up -d
docker compose --env-file web-search/.env -f web-search/docker-compose.yml up -d --build
docker compose --env-file searxng/.env -f searxng/docker-compose.yml restart searxng
docker compose --env-file hermes/.env -f hermes/docker-compose.yml up -d
```

Hermes discovers the tools as `mcp__web_search__web_search` and
`mcp__web_search__fetch_url` on specialist profiles. Open WebUI's
`hermes-agent` chat stays a dispatcher (`no_mcp`); direct llama.cpp chats use
the `web_search` and `fetch_url` MCP tools. If they do not
appear on an existing Open WebUI database, save **Admin > Integrations** once.

Existing Hermes cron jobs that still say Forage keep that wording until you
recreate them. New jobs and specialist soul templates use the MCP tool.

## Authentication and exposure

Bearer authentication is required even though the service is internal, because
`webgateway` is shared. Callers send `Authorization: Bearer <WEB_SEARCH_MCP_TOKEN>`.
`/healthz` is unauthenticated. Streamable HTTP also allowlists the Docker
`Host` header `web-search-mcp:8000`; without that, Hermes and Open WebUI get
HTTP 421. The Host allowlist applies only to `/mcp`; `/search` and `/fetch`
need only the bearer token. Do not add a public Traefik route without a
separate authentication and rate-limiting review: the tools fetch arbitrary
URLs.

### SSRF guard

The container sits on `mcp` and `webgateway`, so it can reach other
internal services. With `FETCH_ALLOW_PRIVATE=false` (the default), every URL
is resolved before fetching and refused if any address is private, loopback,
link-local, CGNAT, multicast, reserved or otherwise not globally routable.
The client does not follow redirects itself: the service follows each redirect
hop, checks it again, and pins the connection to the checked address (the wire
URL's host is rewritten to the resolved IP while the original Host header and
the TLS certificate check stay on the hostname — the httpx equivalent of curl
`--resolve`), so DNS rebinding cannot swap in an internal address. This applies
to `fetch_url`, `/fetch` and the pages `web_search` reads. SearXNG itself is
queried directly and is not affected. Set `FETCH_ALLOW_PRIVATE=true` only if
the tools must read internal hosts.

## Storage and backups

The service keeps no persistent application data. Back up `.env`.

Stop the old Forage stack after this service is up:

```bash
docker compose --env-file forage/.env -f forage/docker-compose.yml down
```

Leave a local ignored `forage/.env` on disk unless you choose to delete it.

## Validation

```bash
docker compose --env-file web-search/.env -f web-search/docker-compose.yml config --quiet
docker compose --env-file web-search/.env -f web-search/docker-compose.yml ps
docker compose --env-file hermes/.env -f hermes/docker-compose.yml exec hermes \
  hermes mcp test web_search
```

Unit tests (mocked network, no real sites; Python 3.12 + the runtime
requirements):

```bash
docker run --rm -v "$PWD":/src -w /src python:3.12-slim \
  sh -c "pip install -q -r requirements.txt pytest && python -m pytest tests -q"
```
