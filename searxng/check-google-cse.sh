#!/usr/bin/env bash
# google-cse liveness probe for the searxng stack.
#
# google cse is the interim primary search engine until the 2027-01-01 sunset
# (see searxng/config/settings.yml and README.md). This script queries
# SearXNG's JSON API with engines=google cse through the public path
# (DNS -> Traefik -> SearXNG -> Google CSE) and reports whether the engine is
# actually answering. No API key is needed: in 2026.12.12 the engine scrapes
# the CSE frontend with a public CX (searx/engines/google_cse.py).
#
# Usage:
#   searxng/check-google-cse.sh
#   SEARXNG_PROBE_URL=https://searxng.example.org searxng/check-google-cse.sh
#   PROBE_QUERY=searxng searxng/check-google-cse.sh
#
# Base URL: $SEARXNG_PROBE_URL, else https://searxng.$DOMAIN derived from the
# stack's .env (next to this script).
#
# Exit codes:
#   0  UP   - engine answered with >= 1 result
#   1  DOWN - engine unavailable: /search error, or HTTP 200 with 0 results
#             (engine skipped: suspended by Google rate-limit [180 s cooldown],
#             blocked, or CSE backend changed)
#   2  DOWN - searxng path down: /healthz failed (DNS/Traefik/container)
#
# Suggested cron (host), every 10 minutes — keep the interval >= 5 min so the
# probe itself does not look like scraping to Google:
#   */10 * * * * /home/tom/docker/homelab/searxng/check-google-cse.sh >/dev/null 2>&1
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

BASE_URL="${SEARXNG_PROBE_URL:-}"
if [[ -z "$BASE_URL" ]]; then
  domain="$(sed -n 's/^DOMAIN=//p' "${SCRIPT_DIR}/.env" | head -n 1)"
  if [[ -z "$domain" ]]; then
    echo "google-cse: DOWN - no SEARXNG_PROBE_URL and no DOMAIN in ${SCRIPT_DIR}/.env" >&2
    exit 2
  fi
  BASE_URL="https://searxng.${domain}"
fi

PROBE_QUERY="${PROBE_QUERY:-weather}"
HEALTHZ_TIMEOUT=10
SEARCH_TIMEOUT=20

# 1) Path check: is the SearXNG endpoint serving at all?
if ! curl -fsS -o /dev/null --max-time "$HEALTHZ_TIMEOUT" "${BASE_URL}/healthz"; then
  echo "google-cse: DOWN - searxng path unreachable (${BASE_URL}/healthz failed)"
  exit 2
fi

# 2) Engine check: does google cse actually answer?
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

meta="$(curl -sG --max-time "$SEARCH_TIMEOUT" -o "$tmp" \
  -w '%{http_code} %{time_total}' \
  "${BASE_URL}/search" \
  --data-urlencode "q=${PROBE_QUERY}" \
  --data-urlencode "format=json" \
  --data-urlencode "engines=google cse" || true)"
http_code="${meta%% *}"
time_total="${meta##* }"

if [[ "$http_code" != "200" ]]; then
  echo "google-cse: DOWN - /search returned HTTP ${http_code:-none} in ${time_total}s (${BASE_URL})"
  exit 1
fi

# Each result carries exactly one "url" key; 0 matches = the engine answered
# but returned nothing (suspended/blocked/backend change).
n="$(grep -o '"url"' "$tmp" | wc -l || true)"

if (( n > 0 )); then
  echo "google-cse: UP - ${n} results for \"${PROBE_QUERY}\" in ${time_total}s (${BASE_URL})"
  exit 0
fi

echo "google-cse: DOWN - HTTP 200 but 0 results for \"${PROBE_QUERY}\" in ${time_total}s (engine suspended by Google rate-limit [180 s cooldown], blocked, or backend changed)"
exit 1