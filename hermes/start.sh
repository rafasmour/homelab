#!/bin/sh
set -eu

# Hermes bootstrap. Close to upstream: Hermes' own config.yaml and SOUL.md
# (seeded by the image) are owned by the agent and the owner after the first
# start. This script only
#   1. on the FIRST start (no marker file): merges the homelab seed into the
#      image-seeded config.yaml (model provider, MCP servers, Webapp, ...);
#   2. on EVERY start: installs the Hermes-Relay plugin and its Python packages
#      when missing, then launches the dashboard, the relay and the gateway.
# Re-seed: delete ${HERMES_HOME}/.homelab-seeded (see README).

HERMES_HOME="${HERMES_HOME:-/opt/data}"
export HERMES_HOME
SEED_MARKER="${HERMES_HOME}/.homelab-seeded"

# Hermes-Relay (Android app) server release server-v1.13.1, pinned to its commit.
# `hermes plugins install` refuses it (the install scanner rates the repository
# "dangerous"), so the plugin directory is downloaded from that exact commit.
RELAY_REPO="Codename-11/hermes-relay"
RELAY_REF="da782a8d74eb6631ea2f097b3cc69c6452ec33de"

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
  RELAY_IN_CONFIG=0
  if flag_on "${HERMES_RELAY_ENABLED:-}" || [ "${DASHBOARD_PASSWORD_OK}" = 1 ]; then
    RELAY_IN_CONFIG=1
  fi
  export RELAY_IN_CONFIG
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

# --- relay plugin -----------------------------------------------------------
# The plugin itself is installed on every start (below); enabling it is a
# one-time config decision. Hermes >= 0.23 abandons a plugin that needs more
# than 10 s to import, so the limit is raised.
plugins = {"load_timeout_seconds": 60}
if env.get("RELAY_IN_CONFIG") == "1":
    enabled = list((data.get("plugins") or {}).get("enabled") or [])
    if "hermes-relay" not in enabled:
        enabled.append("hermes-relay")
    plugins["enabled"] = enabled
seed["plugins"] = plugins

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
# Every start: Hermes-Relay plugin, packages and launchers (idempotent)
# ---------------------------------------------------------------------------
# Optional: any failure only logs a warning and leaves the relay and the
# dashboard plugin off.
# - plugin: ${HERMES_HOME}/plugins/hermes-relay
# - packages (the image venv is read-only; PYTHONPATH in docker-compose.yml
#   points here): ${HERMES_HOME}/relay/deps
# - launcher: ${HERMES_HOME}/relay/launch.py, which refuses the terminal
#   channel unless HERMES_RELAY_TERMINAL_ENABLED is true (the relay itself has
#   no switch, and the terminal is a shell inside this container).
RELAY_PLUGIN=0
if flag_on "${HERMES_RELAY_ENABLED:-}" || [ "${DASHBOARD_PASSWORD_OK}" = 1 ]; then
  mkdir -p "${HERMES_HOME}/relay"
  cat > "${HERMES_HOME}/relay/launch.py" <<'PY'
import os

from plugin.relay._env_bootstrap import load_hermes_env

load_hermes_env()
if os.environ.get("HERMES_RELAY_TERMINAL_ENABLED", "").strip().lower() not in ("1", "true", "yes", "on"):
    from plugin.relay.channels import terminal as _terminal

    async def _refuse(self, ws, envelope):
        await _terminal._send(
            ws,
            _terminal._make_envelope(
                "terminal.error",
                {"message": "Terminal is disabled on this server (HERMES_RELAY_TERMINAL_ENABLED=false)"},
                envelope.get("id"),
            ),
        )

    _terminal.TerminalHandler.handle = _refuse

from plugin.relay.server import main

main()
PY
  # `hermes` (Hermes >= 0.23) unsets PYTHONPATH, so the relay packages in
  # relay/deps are invisible to it. The dashboard runs through this twin of
  # the launcher, which appends them to sys.path after Hermes' own packages.
  cat > "${HERMES_HOME}/relay/hermes_deps.py" <<'PY'
import glob
import os
import site
import sys

root = "/opt/hermes"
sites = sorted(glob.glob(os.path.join(root, ".venv", "lib", "python3*", "site-packages")))
if sites:
    os.environ["HERMES_SITE"] = sites[0]
    site.addsitedir(sites[0])
if root not in sys.path:
    sys.path.insert(0, root)
deps = os.path.join(os.environ.get("HERMES_HOME", ""), "relay", "deps")
if os.path.isdir(deps) and deps not in sys.path:
    sys.path.append(deps)
sys.argv[0] = "hermes"
from hermes_cli.main import main

sys.exit(main())
PY
  if python - "${RELAY_REPO}" "${RELAY_REF}" <<'PY'
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

repo, ref = sys.argv[1], sys.argv[2]
home = Path(os.environ["HERMES_HOME"])
plugin = home / "plugins" / "hermes-relay"
relay = home / "relay"
deps = relay / "deps"
# pyyaml: the relay server imports it, and Hermes >= 0.23 no longer ships PyYAML.
requirements = ["segno>=1.6.0,<2", "websocket-client>=1.8.0,<2", "pyyaml>=6.0,<7"]
YAML_SHIM = (
    '"""PyYAML stand-in written by hermes/start.sh when PyYAML could not be installed (Hermes >= 0.23).\n'
    'Uses Hermes\' own ruamel-based hermes_yaml; covers what Hermes-Relay calls."""\n'
    "from hermes_yaml import YAMLError, safe_dump, safe_load  # noqa: F401\n"
    "\n"
    "def dump(data, stream=None, **kwargs):\n"
    '    keep = ("default_flow_style", "sort_keys", "allow_unicode", "width")\n'
    "    return safe_dump(data, stream, **{k: v for k, v in kwargs.items() if k in keep})\n"
    "\n"
    "def load(stream, Loader=None):\n"
    "    return safe_load(stream)\n"
)
try:
    marker = plugin / ".relay-ref"
    if not (marker.is_file() and marker.read_text().strip() == ref):
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            archive = Path(tmp) / "src.tgz"
            url = f"https://codeload.github.com/{repo}/tar.gz/{ref}"
            with urllib.request.urlopen(url, timeout=120) as response, archive.open("wb") as out:
                shutil.copyfileobj(response, out)
            stage = Path(tmp) / "plugin"
            prefix = None
            with tarfile.open(archive) as tar:
                for member in tar:
                    parts = member.name.split("/")
                    if prefix is None:
                        prefix = parts[0]
                    if parts[0] != prefix or len(parts) < 2 or parts[1] != "plugin":
                        continue
                    rel = Path(*parts[2:]) if len(parts) > 2 else Path()
                    if rel.is_absolute() or ".." in rel.parts:
                        raise RuntimeError(f"unsafe path in archive: {member.name}")
                    target = stage / rel
                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                    elif member.isfile():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with tar.extractfile(member) as src, target.open("wb") as dst:
                            shutil.copyfileobj(src, dst)
            if not (stage / "plugin.yaml").is_file() or not (stage / "relay" / "server.py").is_file():
                raise RuntimeError("downloaded archive has no plugin/plugin.yaml")
            (stage / ".relay-ref").write_text(ref + "\n")
            plugin.parent.mkdir(parents=True, exist_ok=True)
            if plugin.exists():
                shutil.rmtree(plugin)
            shutil.copytree(stage, plugin)
    # Homelab patch (idempotent): read_server_config() derives the API address
    # in pairing QRs from the bind address (0.0.0.0 -> the container's Docker
    # IP, plain http), which a phone cannot reach. HERMES_RELAY_PAIR_API_URL
    # (the Traefik URL) replaces host, port and TLS for dashboard and CLI pairing.
    pair_py = plugin / "pair.py"
    src = pair_py.read_text()
    tag = "# homelab: HERMES_RELAY_PAIR_API_URL"
    anchor = "    if enabled is None:\n        enabled = bool(key)\n\n    return {\n        \"host\": host,"
    if tag not in src:
        if src.count(anchor) != 1:
            raise RuntimeError("pair.py changed upstream; HERMES_RELAY_PAIR_API_URL patch not applied")
        hook = (
            "    " + tag + "\n"
            "    _pub = os.getenv(\"HERMES_RELAY_PAIR_API_URL\", \"\").strip()\n"
            "    if _pub:\n"
            "        from urllib.parse import urlparse as _urlparse\n"
            "        _u = _urlparse(_pub)\n"
            "        if _u.hostname:\n"
            "            host = _u.hostname\n"
            "            tls = _u.scheme == \"https\"\n"
            "            port = _u.port or (443 if tls else 80)\n\n"
        )
        pair_py.write_text(src.replace(anchor, hook + anchor, 1))
    spec = deps / ".requirements"
    if not (spec.is_file() and spec.read_text().split() == requirements):
        # Hermes >= 0.23 keeps uv under /opt/hermes/tools instead of on PATH.
        uv = shutil.which("uv") or next(iter(sorted(Path("/opt/hermes/tools").glob("uv-*/uv"))), None)
        try:
            if not uv:
                raise RuntimeError("uv not found")
            subprocess.run(
                [str(uv), "pip", "install", "--quiet", "--python", sys.executable,
                 "--target", str(deps), "--upgrade", *requirements],
                check=True,
                timeout=300,
            )
            spec.write_text("\n".join(requirements) + "\n")
        except Exception as exc:
            # Offline restart: keep what is installed (segno, websocket-client) and
            # fall back to the yaml shim below; the next start retries.
            if not ((deps / "segno").is_dir() and (deps / "websocket").is_dir()):
                raise
            print(f"WARNING: Hermes-Relay dependency refresh failed, keeping the installed packages: {exc}", file=sys.stderr)
    if not (deps / "yaml").is_dir():
        shim = deps / "yaml.py"
        if not (shim.is_file() and shim.read_text() == YAML_SHIM):
            shim.write_text(YAML_SHIM)
    pkg = relay / "pkg"
    pkg.mkdir(exist_ok=True)
    link = pkg / "plugin"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(plugin)
except Exception as exc:
    print(f"WARNING: Hermes-Relay install failed, relay and dashboard plugin stay off: {exc}", file=sys.stderr)
    sys.exit(1)
PY
  then
    RELAY_PLUGIN=1
  fi
fi

# ---------------------------------------------------------------------------
# Launch
# ---------------------------------------------------------------------------

# Hermes-Relay dashboard and relay: background processes in restart loops. A
# crash or a bad config only restarts them (logged here, prefixed); the
# gateway below never depends on them.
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

if [ "${DASHBOARD_PASSWORD_OK}" = 1 ] && [ "${RELAY_PLUGIN}" = 1 ]; then
  (
    # The login comes from the HERMES_DASHBOARD_BASIC_AUTH_* container
    # variables and dashboard.basic_auth.secret in config.yaml.
    # --isolated: with the gateway running, a plain `hermes dashboard --port 9119`
    # refuses to start ("already served by the host backend", exit 78) instead of
    # binding. hermes_deps.py is the `hermes` launcher plus the relay packages.
    supervise dashboard python -P "${HERMES_HOME}/relay/hermes_deps.py" dashboard \
      --host 0.0.0.0 --port 9119 --no-open --skip-build --isolated
    wait
  ) &
fi
if flag_on "${HERMES_RELAY_ENABLED:-}" && [ "${RELAY_PLUGIN}" = 1 ]; then
  (
    PYTHONPATH="${HERMES_HOME}/relay/pkg:${PYTHONPATH:-}"
    RELAY_HOST=0.0.0.0
    RELAY_PORT=8767
    export PYTHONPATH RELAY_HOST RELAY_PORT
    supervise relay python "${HERMES_HOME}/relay/launch.py" --no-ssl
    wait
  ) &
fi

exec hermes gateway run
