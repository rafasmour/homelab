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
    disabled: false    # intended keyless primary; currently CAPTCHA-walls this IP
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
  results in ~0.2 s. The Google Custom Search JSON API closes 2027-01-01,
  so this engine must be removed before that date — but only after a
  replacement is verified answering from this IP.
- **duckduckgo (the intended keyless replacement) currently CAPTCHA-walls
  this server's IP on every query**, in every locale (no-language, `en` and
  `el` all fail; see `docker logs searxng`). It stays enabled so it recovers
  automatically if that changes. Until then it contributes no results and
  shows up as `unresponsive_engines: [['duckduckgo', 'CAPTCHA']]`.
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
locale knobs (e.g. duckduckgo's `kl`); duckduckgo CAPTCHA-walls this IP on
`kl=gr-el`, one reason its results are currently unavailable.

Check which engines respond with `/search?q=test&format=json`;
`unresponsive_engines` lists the failing ones. Engines that keep failing are
suspended by SearXNG for a cooldown; persistent offenders can be disabled in
`config/settings.yml` or via web-search's `SEARXNG_DISABLED_ENGINES`.

## Migration path off google cse (deadline 2027-01-01)

1. Fix the keyless replacement situation: either restore duckduckgo access
   for this IP (its CAPTCHA wall is IP-reputation based) or add a Brave
   Search API key and enable `braveapi` (opt-in, ~$5/mo credit free tier).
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
  `el.wikipedia.org`. duckduckgo still CAPTCHA-walls this IP.
- Benign startup noise: `ahmia`/`torch` (Tor-only onion engines) fail to
  register and are marked inactive by the loader — not in the tuned engine
  set and unusable without Tor anyway. The `missing config file:
  /etc/searxng/limiter.toml` warning is cosmetic — `limiter.py` is unchanged
  since 2026.8.22 and the bundled defaults apply.
- Upstream default engine-set changes: `startpage`/`mojeek` became `inactive`
  upstream (Proof-of-Work CAPTCHA), matching this instance's config; several
  image engines toggled their `disabled` state. The tuned general-search set
  (google cse, duckduckgo, wikipedia, hackernews, huggingface) is unaffected.

## Backup and important notes

SearXNG has no local authentication in this stack; protect it upstream if it should not be public. Back up `.env` and `config`; `data` and `valkey` are generally rebuildable cache state.