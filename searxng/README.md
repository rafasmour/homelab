# SearXNG

## Description

Privacy-respecting metasearch at `https://searxng.${DOMAIN}`.

## Setup

Copy `.env.example` to `.env`, replace `SEARXNG_SECRET`, ensure `webgateway` exists, and run `docker compose --env-file .env up -d`. Valkey is private and is used for rate limiting/cache state. The image is pinned via `SEARXNG_VERSION` (currently `2026.12.12-24d2ed53d`, the latest stable release as of 2026-12-13); bump it deliberately, not with `latest`.

The web-search MCP requires SearXNG's JSON response format. The live `config/settings.yml` is git-ignored because it holds the `secret_key`; the redacted reference copy `config/settings.yml.example` is tracked in git, so engine, timeout and language changes are reviewable — keep the two in sync. Current configuration (verified 2026-12-13 against 2026.12.12-24d2ed53d):

```yaml
general:
  contact_url: "mailto:54501936+rafasmour@users.noreply.github.com"
  # required since 2026.12.12 by the wikipedia/openstreetmap/wikidata engines
  # (Wikimedia API policy); sent as part of the User-Agent (mailto: stripped).
  # Swap for any contact you prefer.

search:
  formats:
    - html
    - json
  default_lang: el  # personal UI and API default language; the preferences
                    # dropdown still offers every locale (el and el-GR included)

outgoing:
  request_timeout: 12     # engines may use up to 12 s per query
  max_request_timeout: 12  # caps the ?timeout_limit= sent by web-search-mcp

engines:
  - name: google cse
    disabled: false    # interim primary (weight 1.5); sunsets 2027-01-01
    weight: 1.5
  - name: duckduckgo
    disabled: false    # intended keyless primary; intermittent CAPTCHA, auto-recovers
  - name: wikipedia
    disabled: false
  - name: hackernews
    disabled: false
  - name: huggingface
    disabled: false
  - name: bing
    disabled: true     # locale-skewed junk on Greek queries
  - name: mwmbl
    disabled: true     # low-quality hits
```

Engine notes (tested from this server's IP on 2026-12-13 with a 12 s budget):

- **google cse is the interim primary.** It is the only general engine
  answering cleanly from this IP: the Greek person query "Φραγκίσκος
  Κεραμόντε" returns the YouTube channel `@fragkiskoskeramonte` as #1 in
  ~0.7 s, and the locality query "Κεραμόντε Πάτρα" returns Greek-relevant
  results in ~0.2 s. In 2026.12.12 the engine scrapes the CSE frontend with
  a public CX — no API key needed (`searx/engines/google_cse.py`). The
  Google Custom Search JSON API closes 2027-01-01, so this engine must be
  removed before that date — but only after a replacement is verified
  answering from this IP. Liveness: `check-google-cse.sh` (see "Health
  checks and monitoring" below).
- **duckduckgo (the intended keyless replacement) shows intermittent CAPTCHA
  walls** (`kl=gr-el` warnings in `docker logs searxng`) but still answers:
  back-to-back DDG-only queries returned results on 2026-12-13 (evening).
  SearXNG raises DDG CAPTCHAs with `suspended_time=0` — the engine code
  comment reads "set suspend time to zero is OK --> ddg does not block the
  IP" (`searx/engines/duckduckgo.py`) — so the engine is never suspended and
  auto-recovers on the next query. It stays enabled as the keyless primary
  candidate; see "DDG CAPTCHA" below.
- `bing` and `mwmbl` produced locale-skewed junk on Greek queries (2026-12-13:
  bing returned Facebook login pages for the person query) and are disabled.
- `wikipedia` is keyless and answers without CAPTCHAs; it has no article for
  obscure persons but is useful for knowledge queries.
- `searx_engine` (query other public SearXNG instances) is NOT enabled: it
  requires explicit `instance_urls`, and every public instance probed on
  2026-12-13 rate-limited (429) or bot-walled (403) this server's IP.
  Revisit only with a trusted, self-hosted instance.
- `braveapi` is opt-in: put a Brave Search API key in its `api_key` field in
  the live `config/settings.yml` and enable it there. No key is configured,
  so it stays inactive. It is the most promising keyless replacement once a
  key is available (Brave free tier ≈ $5/mo credit).
- `piped` (videos category) stays inactive: google cse finds the YouTube
  channel in web results.
- `google` (scraping), qwant, yahoo, yep and mojeek remain blocked or empty
  from this IP (earlier tests, unchanged).

Locale (re-verified against 2026.12.12, 2026-12-13): `search.default_lang: el`
is the default language preference for sessions that have not chosen one —
queries with no `language` param (including the web-search MCP's defaults) get
Greek. The preferences page offers `el` and `el-GR` as search languages and
`el-GR` as the interface language. The homepage search form submits
`language=auto`, i.e. browser Accept-Language detection, so browser searches
follow the visitor's browser language; picking Greek in preferences pins it.
`?language=` overrides per query. The `language` param maps to each engine's
locale knobs (e.g. duckduckgo's `kl`); duckduckgo shows intermittent CAPTCHA
walls on `kl=gr-el` (auto-recovers — see "DDG CAPTCHA" below).

Check which engines respond with `/search?q=test&format=json`;
`unresponsive_engines` lists the failing ones. Engines that keep failing are
suspended by SearXNG for a cooldown; persistent offenders can be disabled in
`config/settings.yml` or via web-search's `SEARXNG_DISABLED_ENGINES`.

## Health checks and monitoring

### Docker HEALTHCHECK (searxng container)

The searxng service carries a Docker HEALTHCHECK against the instance's
built-in `/healthz` endpoint (plain `OK`; no engine or cache work — probing
`/search` instead would hit the upstream engines every interval):

    docker ps    # searxng ... Up ... (healthy)

Tunings: interval 30 s, timeout 5 s, retries 3, start_period 15 s. The check
sends `X-Real-IP: 127.0.0.1` — honest (the probe originates from the
container's loopback) and it keeps the botdetection warning below from firing
on the health check itself (`127.0.0.0/8` is trusted in
`config/limiter.toml`). The image ships GNU wget 1.25 (no curl); `--header`
requires wget >= 1.20. Valkey has its own healthcheck and the searxng service
waits for it (`depends_on: service_healthy`).

### Proxy headers and the botdetection warning

`searx.botdetection` logs, once per process, on the first request that carries
neither `X-Forwarded-For` nor `X-Real-IP`
(`ERROR:searx.botdetection: X-Forwarded-For nor X-Real-IP header is set!`).
The check lives in the always-installed ProxyFix middleware
(`searx/botdetection/trusted_proxies.py`), independent of whether the
rate-limiting limiter is active. Request paths to this instance:

- **Browser -> Traefik (`webgateway`) -> SearXNG.** Traefik forwards browser
  traffic with `X-Forwarded-For`; `config/limiter.toml` trusts the webgateway
  subnet (`172.20.1.0/24`), so SearXNG resolves the real client IP from it.
  No warning, no misattribution. No Traefik-side change was needed: Traefik
  adds `X-Forwarded-For` by default (reverse-proxy behavior) and its webgateway
  source IP falls in the trusted subnet above; its config lives outside this
  repo.
- **web-search MCP -> `http://searxng:8080` directly** (Docker network, no
  proxy in between). The MCP client (`web-search/app/search_engine.py`) sends
  only `Accept`/`User-Agent`, so the warning fires once after each
  (re)start, on the first MCP search. Benign: the real IP falls back to
  `REMOTE_ADDR` — the caller's container IP, which is correct for a direct
  connection — and searches are unaffected. This is the residual trigger of
  the warning; silencing it completely would require the MCP client to send
  proxy headers (tracked as follow-up work). Do not "fix" it by trusting
  untrusted networks or disabling bot detection.
- **Docker HEALTHCHECK** sends `X-Real-IP: 127.0.0.1` (see above) and never
  triggers the warning.

`config/limiter.toml` (tracked; secret-free) also resolves the startup
warning `missing config file: /etc/searxng/limiter.toml` and pins
`botdetection.trusted_proxies` explicitly.

### Rate limiting is deliberately OFF

The limiter's request filter is only installed when `settings.yml` sets
`server.limiter: true` (default `false`; `searx/limiter.py`). It stays off:
with it active, `botdetection.ip_limit` caps non-HTML (JSON API) requests at
`API_MAX = 4`/hour/source-IP — the web-search MCP shares one source IP, so
more than four MCP searches per hour would be answered with HTTP 429. Revisit
only if the instance becomes publicly exposed, and tune `ip_limit`/`pass_ip`
in `config/limiter.toml` first. ProxyFix's real-IP resolution
(`trusted_proxies`) works regardless of the limiter being active.

### DDG CAPTCHA behaviour (auto-recovers)

`docker logs searxng` shows intermittent
`WARNING:searx.engines.duckduckgo: ... CAPTCHA (gr-el) ...` lines. This is
expected and self-healing: the engine raises DDG CAPTCHAs with
`suspended_time=0` — the code comment says "set suspend time to zero is OK -->
ddg does not block the IP" (`searx/engines/duckduckgo.py`) — so the engine is
never suspended and answers again on the next query. Verified 2026-12-13
(evening): back-to-back DDG-only queries (`/search?engines=duckduckgo`)
returned results. Contrast: `google cse` suspensions use `suspended_time=180`
("Our systems have detected unusual traffic") — a DOWN verdict from
`check-google-cse.sh` during such a cooldown clears by itself after ~3 min.

### google-cse liveness probe

`searxng/check-google-cse.sh` queries the JSON API with `engines=google cse`
through the public path (DNS -> Traefik -> SearXNG -> Google CSE) and reports
UP/DOWN (exit 0/1/2; 2 = the SearXNG path itself is down). No API key is
needed — in 2026.12.12 the engine scrapes the CSE frontend with a public CX
(`searx/engines/google_cse.py`). Run manually or via cron (example every
10 min — keep the interval >= 5 min so the probe does not look like scraping
to Google):

    */10 * * * * /home/tom/docker/homelab/searxng/check-google-cse.sh >/dev/null 2>&1

A 0-result answer (HTTP 200) is reported DOWN: the engine was skipped —
suspended by Google rate-limit (180 s cooldown), blocked, or backend changed.
google cse remains the interim primary until the 2027-01-01 sunset; keep the
probe until the engine is migrated.

## Migration path off google cse (deadline 2027-01-01)

1. Fix the keyless replacement situation: duckduckgo now answers (intermittent
   CAPTCHA, auto-recovers — verify it reliably answers person/locality queries
   from this IP), or add a Brave Search API key and enable `braveapi` (opt-in,
   ~$5/mo credit free tier).
2. Verify the replacement answers Greek person/locality queries from this IP
   (`/search?q=...&format=json&engines=<name>`), then set `google cse` to
   `disabled: true` in `config/settings.yml` and restart.
3. Keep `searxng/config/settings.yml.example` in sync; the tracked copy makes
   the removal reviewable.

## Version bump 2026-12-13: 2026.8.22 → 2026.12.12

Latest stable release at the time (`2026.12.12-24d2ed53d`; its Docker digest
is identical to `searxng/searxng:latest` — verified via the Docker Hub tags
API; the project publishes no GitHub releases). Migration notes:

- **`general.contact_url` is now required** by the wikipedia, openstreetmap
  and wikidata engines (Wikimedia API policy): without it those engines fail
  to register at startup. Set in the live `config/settings.yml` (tracked
  example carries a placeholder); the value is sent as part of the User-Agent
  (`mailto:` prefix stripped).
- Search behavior re-verified against the pre-bump baseline: Greek person
  query returns the YouTube channel as #1 (3 results, ~1 s; `language=en`
  override: 2 results, same top hits — the count delta vs. the 3-result
  baseline is engine-side variability, not a regression), locality query
  returns 8 Greek-relevant hits, and the wikipedia engine answers via
  `el.wikipedia.org`. duckduckgo shows intermittent CAPTCHA walls (auto-recovers).
- Benign startup noise: `ahmia`/`torch` (Tor-only onion engines) fail to
  register and are marked inactive by the loader — not in the tuned engine
  set and unusable without Tor anyway. The `missing config file:
  /etc/searxng/limiter.toml` warning is now resolved by the tracked
  `config/limiter.toml` (see "Health checks and monitoring" below).
- Upstream default engine-set changes: `startpage`/`mojeek` became `inactive`
  upstream (Proof-of-Work CAPTCHA), matching this instance's config; several
  image engines toggled their `disabled` state. The tuned general-search set
  (google cse, duckduckgo, wikipedia, hackernews, huggingface) is unaffected.

## Backup and important notes

SearXNG has no local authentication in this stack; protect it upstream if it should not be public. Back up `.env` and `config`; `data` and `valkey` are generally rebuildable cache state.