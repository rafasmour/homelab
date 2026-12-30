#!/bin/sh
set -eu

# Hermes bootstrap. Close to upstream: Hermes' own config.yaml and SOUL.md
# (seeded by the image) are owned by the agent and the owner after the first
# start. This script only
#   1. on the FIRST start (no marker file): merges the homelab seed into the
#      image-seeded config.yaml (model provider, MCP servers, Webapp, ...);
#   2. on EVERY start: launches the web dashboard next to the gateway.
# Re-seed: delete ${HERMES_HOME}/.homelab-seeded (see README).

HERMES_HOME="${HERMES_HOME:-/opt/data}"
export HERMES_HOME
SEED_MARKER="${HERMES_HOME}/.homelab-seeded"

export HERMES_TIMEZONE="${HERMES_TIMEZONE:-Europe/Athens}"

flag_on() {
  case "$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]')" in
    1|true|yes|on) return 0 ;;
    *) return 1 ;;
  esac
}

DASHBOARD_PASSWORD_OK=0
DASHBOARD_PW="${HERMES_DASHBOARD_BASIC_AUTH_PASSWORD:-}"
if flag_on "${HERMES_DASHBOARD_ENABLED:-}"; then
  if [ -n "${DASHBOARD_PW}" ] && [ "${DASHBOARD_PW}" != "CHANGE_ME" ] \
     && [ -n "${HERMES_DASHBOARD_BASIC_AUTH_USERNAME:-}" ]; then
    DASHBOARD_PASSWORD_OK=1
  else
    echo "NOTICE: HERMES_DASHBOARD_PASSWORD is unset or CHANGE_ME: the web dashboard and the Desktop Webapp are not started." >&2
  fi
fi
export DASHBOARD_PASSWORD_OK

# ---------------------------------------------------------------------------
# First start only: homelab seed merged into config.yaml
# ---------------------------------------------------------------------------

if [ ! -f "${SEED_MARKER}" ]; then
  echo "First start: seeding ${HERMES_HOME}/config.yaml with the homelab defaults"
  # Secrets stay out of argv and, where Hermes expands ${VAR} (config.yaml
  # values, MCP headers), out of the file: the seed writes the reference.
  python - <<'PY'
import json
import os
import secrets
import shutil
import sys
from pathlib import Path

from hermes_yaml import roundtrip_yaml

env = os.environ
home = Path(env["HERMES_HOME"])
config_path = home / "config.yaml"
if not config_path.is_file():
    # The image seeds it before this script runs; this is only a safety net.
    shutil.copyfile("/opt/hermes/cli-config.yaml.example", config_path)

yaml = roundtrip_yaml()
data = yaml.load(config_path.read_text()) or {}


def merge(target, seed):
    """Recursively set seed values; dicts are merged, everything else replaced."""
    for key, value in seed.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            merge(target[key], value)
        else:
            target[key] = value


# --- model: llama.cpp through its OpenAI-compatible router ------------------
base_url = (env.get("HERMES_INFERENCE_BASE_URL") or "http://llama-cpp:8080/v1").rstrip("/")
# No model is seeded: pick one in the dashboard / Desktop model picker (or
# `/model`, `hermes model`) after the first start. The picker lists
# llama.cpp's live /v1/models catalog under "custom:llama-cpp".
model_cfg = {
    "provider": "custom:llama-cpp",
    "context_length": int(env.get("HERMES_CONTEXT_LENGTH") or 65536),
}

seed = {
    "model": model_cfg,
    # Named endpoint without a models list (live discovery), the main provider.
    # llama-server requires its key on every request; Hermes expands the reference.
    "custom_providers": [{
        "name": "llama-cpp",
        "base_url": base_url,
        "api_mode": "chat_completions",
        "api_key": "${LLAMA_API_KEY}",
        "request_timeout_seconds": 3600,
    }],
    "compression": {"enabled": True, "threshold": float(env.get("HERMES_COMPRESSION_THRESHOLD") or 0.8)},
    "timezone": env.get("HERMES_TIMEZONE") or "Europe/Athens",
    # Owner rule: no data to cloud AI providers. No Nous free tier, no usage
    # telemetry, no fallback provider. Version checks (updates.check) stay.
    "nous": {"guest": False},
    "telemetry": {"shared_metrics": {"enabled": False, "send": False}},
    "fallback_providers": [],
}

# --- auxiliary tasks follow the main model ----------------------------------
# provider "main" resolves to the main provider (custom:llama-cpp) and, with no
# model, to the main model, so a model picked in the dashboard is used for
# titles, compression, etc. too (no second model for llama.cpp to swap in).
# An explicit non-auto provider skips the "auto" chain (main -> OpenRouter ->
# Nous -> ...); with an empty fallback_chain nothing leaves the local endpoint.
# Task list: the image's own auxiliary.* defaults plus tasks that only exist in code.
tasks = {"vision", "compression", "skills_hub", "approval", "review", "mcp", "title_generation",
         "memory_query_rewrite", "tts_audio_tags", "triage_specifier", "kanban_decomposer",
         "kanban_estimator", "profile_describer", "goal_judge", "curator", "monitor",
         "background_review", "moa_reference", "moa_aggregator", "session_search", "web_extract",
         "video", "flush_memories", "group_router", "voice_chat"}
try:
    from hermes_cli.config import DEFAULT_CONFIG
    tasks |= {k for k, v in (DEFAULT_CONFIG.get("auxiliary") or {}).items() if isinstance(v, dict)}
except Exception as exc:
    print(f"NOTICE: image auxiliary defaults not readable, using the built-in task list: {exc}", file=sys.stderr)
auxiliary = {"free_only": True}
for task in sorted(tasks):
    auxiliary[task] = {"provider": "main", "fallback_chain": []}
seed["auxiliary"] = auxiliary

# --- MCP servers (tokens are ${VAR} references to the container environment) --
resources_off = {"resources": False, "prompts": False}
servers = {
    "nextcloud": {"url": "http://nextcloud-mcp:8000/mcp", "tools": {**resources_off, "include": [
        "nc_calendar_list_calendars", "nc_calendar_list_events", "nc_calendar_get_event",
        "nc_calendar_get_upcoming_events", "nc_calendar_create_event", "nc_calendar_update_event",
        "nc_calendar_delete_event", "nc_calendar_create_todo", "nc_calendar_update_todo",
        "nc_calendar_complete_todo", "nc_calendar_delete_todo", "nc_calendar_search_todos",
        "nc_notes_create_note", "nc_notes_search_notes", "nc_notes_append_content",
    ]}},
    "wger": {"url": "http://wger-mcp:8765/mcp",
             "headers": {"Authorization": "Bearer ${MCP_STATIC_TOKEN}"},
             "tools": {**resources_off, "include": [
                 "search_ingredients", "get_ingredient", "list_ingredient_units", "list_nutrition_plans",
                 "get_nutrition_plan", "create_meal", "log_ingredient", "list_log_items",
                 "update_log_item", "nutrition_summary", "search_exercises",
             ]}},
    "web_search": {"url": "http://web-search-mcp:8000/mcp",
                   "headers": {"Authorization": "Bearer ${WEB_SEARCH_MCP_TOKEN}"},
                   "tools": dict(resources_off)},
    # Official Hugging Face MCP; read-only Hub search works without a token.
    "huggingface": {"url": "https://huggingface.co/mcp",
                    "tools": {**resources_off, "include": ["hub_repo_search", "hub_repo_details"]}},
    "n8n": {"url": "http://n8n-mcp:3000/mcp",
            "headers": {"Authorization": "Bearer ${N8N_MCP_AUTH_TOKEN}"},
            "tools": {**resources_off, "include": [
                "search_nodes", "get_node", "validate_node", "validate_workflow",
                "n8n_list_workflows", "n8n_get_workflow", "n8n_create_workflow",
                "n8n_validate_workflow", "n8n_test_workflow", "n8n_executions", "n8n_health_check",
            ]}},
    # ezBookkeeping's built-in MCP; the token is created in its UI (README).
    "ezbookkeeping": {"url": "http://ezbookkeeping:8080/mcp",
                      "headers": {"Authorization": "Bearer ${EZBOOKKEEPING_MCP_TOKEN}"},
                      "tools": {**resources_off, "include": [
                          "query_all_accounts", "query_all_accounts_balance",
                          "query_all_transaction_categories", "query_all_transaction_tags",
                          "query_latest_exchange_rates", "query_transactions",
                          "add_transaction", "delete_transaction",
                      ]}},
}
mcp_servers = data.get("mcp_servers")
if not isinstance(mcp_servers, dict):
    mcp_servers = data["mcp_servers"] = {}
for name, entry in servers.items():
    mcp_servers[name] = {**entry, "connect_timeout": 60, "timeout": 3600, "enabled": True}

# --- Desktop Webapp and dashboard behind Traefik ----------------------------
# Only while a dashboard password is set. The login itself comes from the
# HERMES_DASHBOARD_BASIC_AUTH_USERNAME/_PASSWORD container variables; the
# signing secret is a random value stored here so logins survive restarts.
if env.get("DASHBOARD_PASSWORD_OK") == "1":
    import ipaddress

    proxies = []
    for item in (env.get("HERMES_TRUSTED_PROXIES") or "").replace(",", " ").split():
        try:
            bounded = ipaddress.ip_network(item, strict=False).prefixlen > 0
        except ValueError:
            bounded = False
        if bounded:
            proxies.append(item)
        else:
            print(f"WARNING: HERMES_TRUSTED_PROXIES entry {item!r} is not an IP or a bounded CIDR; ignored", file=sys.stderr)
    dashboard = {"basic_auth": {"secret": secrets.token_hex(32)}}
    if proxies:
        dashboard["trusted_proxies"] = proxies
    existing = (data.get("dashboard") or {}).get("basic_auth") or {}
    if existing.get("secret"):
        dashboard["basic_auth"] = {}
    seed["dashboard"] = dashboard
    seed["webapp"] = {
        "enabled": True,
        "host": "0.0.0.0",
        "port": 9120,
        "public_url": (env.get("HERMES_WEBAPP_PUBLIC_URL") or "").strip().rstrip("/"),
    }

merge(data, seed)
# Replace (not merge) the model section: the image's example config names a
# cloud default model ("anthropic/...") that must not survive the seed.
data["model"] = model_cfg
tmp = config_path.with_name(config_path.name + ".homelab-tmp")
with tmp.open("w") as handle:
    yaml.dump(data, handle)
os.chmod(tmp, 0o600)
os.replace(tmp, config_path)
PY
  date -u +%Y-%m-%dT%H:%M:%SZ > "${SEED_MARKER}"
fi

# ---------------------------------------------------------------------------
# Launch
# ---------------------------------------------------------------------------

# Web dashboard: a background process in a restart loop. A crash or a bad
# config only restarts it (logged here, prefixed); the gateway below never
# depends on it. The official Hermes Mobile app pairs through it.
supervise() {
  name="$1"
  shift
  (
    while :; do
      "$@" 2>&1 | sed -u "s/^/[${name}] /" || true
      echo "[${name}] exited, restarting in 30s"
      sleep 30
    done
  ) &
}

if [ "${DASHBOARD_PASSWORD_OK}" = 1 ]; then
  # The login comes from the HERMES_DASHBOARD_BASIC_AUTH_* container
  # variables and dashboard.basic_auth.secret in config.yaml.
  # --isolated: with the gateway running, a plain `hermes dashboard --port 9119`
  # refuses to start ("already served by the host backend", exit 78) instead of
  # binding.
  supervise dashboard hermes dashboard \
    --host 0.0.0.0 --port 9119 --no-open --skip-build --isolated
fi

exec hermes gateway run
