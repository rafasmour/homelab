"""Unit tests for fetch configuration: defaults and per-host overrides."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.fetch_headers import CurlRecommendedHeaders

ENV_VARS = (
    "FETCH_USER_AGENT",
    "FETCH_ACCEPT",
    "FETCH_ACCEPT_LANGUAGE",
    "FETCH_MAX_TIME",
    "FETCH_MAX_REDIRS",
    "FETCH_RETRY",
    "FETCH_MAX_FILESIZE",
    "FETCH_HOST_USER_AGENTS",
    "FETCH_HOST_TIMEOUTS",
)
REDDIT_AGENT = "homelab-web-search/1.0 (personal feed reader)"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def headers_config():
    return CurlRecommendedHeaders().headers()


def test_defaults():
    config = headers_config()
    assert config.max_time == 30
    assert config.max_filesize == 50_000_000
    assert config.max_redirs == 5
    assert config.retry == 2
    assert "Mozilla/5.0" in config.user_agent
    assert config.timeout_for("philology.upatras.gr") is None
    assert config.timeout_for("example.com") is None


def test_default_host_user_agent_for_reddit():
    config = headers_config()
    assert config.user_agent_for("reddit.com") == REDDIT_AGENT
    assert config.user_agent_for("www.reddit.com") == REDDIT_AGENT
    assert config.user_agent_for("example.com") != REDDIT_AGENT


def test_env_overrides(monkeypatch):
    monkeypatch.setenv("FETCH_MAX_TIME", "12")
    monkeypatch.setenv("FETCH_MAX_FILESIZE", "1000")
    monkeypatch.setenv("FETCH_RETRY", "0")
    config = headers_config()
    assert config.max_time == 12
    assert config.max_filesize == 1000
    assert config.retry == 0


def test_host_timeout_parsing_and_subdomain_matching(monkeypatch):
    monkeypatch.setenv("FETCH_HOST_TIMEOUTS", "philology.upatras.gr=30|slow.example.org=12.5")
    config = headers_config()
    assert config.timeout_for("philology.upatras.gr") == 30.0
    assert config.timeout_for("www.philology.upatras.gr") == 30.0
    assert config.timeout_for("slow.example.org") == 12.5
    # suffix matching must not match a host that merely contains the name
    assert config.timeout_for("notphilology.upatras.gr") is None
    assert config.timeout_for("other.org") is None


def test_invalid_host_timeout_entries_are_skipped(monkeypatch):
    monkeypatch.setenv(
        "FETCH_HOST_TIMEOUTS", "bad=notanumber|noequals|=9|good.org=7|neg.org=-3"
    )
    config = headers_config()
    assert config.timeout_for("good.org") == 7.0
    assert config.timeout_for("bad") is None
    assert config.timeout_for("neg.org") is None
    assert len(config.host_timeouts) == 1


def test_host_user_agent_override_replaces_default(monkeypatch):
    monkeypatch.setenv("FETCH_HOST_USER_AGENTS", "example.com=test-agent/2.0")
    config = headers_config()
    assert config.user_agent_for("example.com") == "test-agent/2.0"
    # an explicit env value replaces the built-in reddit default entirely
    assert config.user_agent_for("reddit.com") != REDDIT_AGENT