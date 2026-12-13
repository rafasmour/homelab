"""Unit tests for the httpx fetch client: error classification, redirects with
re-checking and address pinning, size caps, time budgets and retry backoff.
All network access goes through httpx.MockTransport — no real sites, no flakiness."""
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from typing import Any

from app.fetch_headers import FetchConfig, FetchHeaders
from app.fetch_website import (
    FetchBlocked,
    FetchError,
    FetchNotFound,
    FetchRateLimited,
    FetchServerError,
    FetchTimeout,
    FetchTooLarge,
    HttpxFetchWebsite,
    _pinned_url,
)
from app.url_guard import Target, UrlGuard, UrlRefused

WIRE = "https://example.com/page"
PINNED_IP = "93.184.216.34"


class StubHeaders(FetchHeaders):
    def __init__(self, **overrides):
        self._overrides: dict[str, Any] = overrides

    def headers(self) -> FetchConfig:
        o = self._overrides
        return FetchConfig(
            user_agent=str(o.get("user_agent", "test-agent/1.0")),
            accept=str(o.get("accept", "text/html")),
            accept_language=str(o.get("accept_language", "en-US,en;q=0.9")),
            max_time=int(o.get("max_time", 30)),
            max_redirs=int(o.get("max_redirs", 5)),
            retry=int(o.get("retry", 2)),
            max_filesize=int(o.get("max_filesize", 50_000_000)),
        )


class RecordingGuard(UrlGuard):
    """Allows every URL except the ones listed in `refuse`, and pins to `address`."""

    def __init__(self, address=PINNED_IP, refuse=()):
        self.address = address
        self.refuse = list(refuse)
        self.checked: list[str] = []

    def check(self, url: str) -> Target:
        self.checked.append(url)
        if url in self.refuse:
            raise UrlRefused(f"refusing {url}: test refusal")
        parts = urlsplit(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        return Target(host=parts.hostname or "", port=port, address=self.address)


def make_client(handler, overrides=None, refuse=(), address=PINNED_IP):
    transport = httpx.MockTransport(handler)
    headers = StubHeaders(**(overrides or {}))
    return HttpxFetchWebsite(headers, RecordingGuard(address, refuse), transport=transport)


def test_success_returns_body_and_media_type():
    def handler(request):
        return httpx.Response(
            200,
            content=b"<html><body>hi</body></html>",
            headers={"content-type": "text/html; charset=utf-8"},
        )

    result = make_client(handler).fetch(WIRE)
    assert result.url == WIRE
    assert result.media_type == "text/html"
    assert result.text() == "<html><body>hi</body></html>"
    assert result.body == b"<html><body>hi</body></html>"


def test_404_is_classified_as_not_found():
    def handler(request):
        return httpx.Response(404, content=b"nope")

    with pytest.raises(FetchNotFound, match="not found"):
        make_client(handler).fetch(WIRE)


def test_403_is_classified_as_blocked():
    def handler(request):
        return httpx.Response(403, content=b"forbidden")

    with pytest.raises(FetchBlocked, match="blocked"):
        make_client(handler).fetch(WIRE)


def test_429_is_classified_as_rate_limited_with_retry_after():
    def handler(request):
        return httpx.Response(429, headers={"retry-after": "30"}, content=b"slow down")

    with pytest.raises(FetchRateLimited, match=r"retry after 30s"):
        make_client(handler).fetch(WIRE)


def test_long_retry_after_is_reported_not_waited(monkeypatch):
    slept = []
    monkeypatch.setattr("app.fetch_website.time.sleep", slept.append)

    def handler(request):
        return httpx.Response(429, headers={"retry-after": "60"}, content=b"slow down")

    with pytest.raises(FetchRateLimited, match=r"retry after 60s"):
        make_client(handler).fetch(WIRE)
    # a 60 s wait exceeds the 10 s retry cap: give up immediately, report it
    assert slept == []


def test_500_is_classified_as_server_error_and_retried(monkeypatch):
    slept = []
    monkeypatch.setattr("app.fetch_website.time.sleep", slept.append)
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(503, content=b"unavailable")

    with pytest.raises(FetchServerError, match="server error"):
        make_client(handler).fetch(WIRE)
    assert calls["n"] == 3  # initial attempt + 2 retries
    assert slept == [1.0, 2.0]  # exponential backoff between attempts


def test_declared_content_length_over_cap_is_too_large():
    def handler(request):
        return httpx.Response(200, content=b"x" * 200, headers={"content-length": "500"})

    with pytest.raises(FetchTooLarge, match="size limit"):
        make_client(handler, overrides={"max_filesize": 300}).fetch(WIRE)


def test_body_over_cap_aborts_streaming():
    def handler(request):
        return httpx.Response(200, content=b"y" * 400)

    with pytest.raises(FetchTooLarge, match="size limit"):
        make_client(handler, overrides={"max_filesize": 300}).fetch(WIRE)


def test_redirects_are_rechecked_and_pinned():
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "https://example.com/next"})
        return httpx.Response(200, content=b"final page", headers={"content-type": "text/plain"})

    fetcher = make_client(handler)
    result = fetcher.fetch("https://example.com/start")
    assert result.url == "https://example.com/next"
    assert result.text() == "final page"
    # every hop passed the guard
    assert fetcher._guard.checked == ["https://example.com/start", "https://example.com/next"]
    # each request pinned to the checked address: the wire URL connects to the
    # IP while the Host header and TLS SNI stay on the original hostname
    for request in seen:
        assert request.url.host == PINNED_IP
        assert request.headers["host"] == "example.com"
        assert request.extensions.get("sni_hostname") == "example.com"


def test_redirect_to_refused_url_is_refused():
    def handler(request):
        return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})

    fetcher = make_client(handler, refuse=["http://127.0.0.1/secret"])
    with pytest.raises(FetchError, match="refusing"):
        fetcher.fetch(WIRE)


def test_too_many_redirects():
    def handler(request):
        return httpx.Response(302, headers={"location": "https://example.com/loop"})

    with pytest.raises(FetchError, match="too many redirects"):
        make_client(handler).fetch(WIRE)


def test_timeout_maps_to_fetch_timeout(monkeypatch):
    slept = []
    monkeypatch.setattr("app.fetch_website.time.sleep", slept.append)

    def handler(request):
        raise httpx.ReadTimeout("too slow")

    with pytest.raises(FetchTimeout, match=r"timed out after 30s"):
        make_client(handler, overrides={"retry": 0}).fetch(WIRE)
    assert slept == []


def test_connect_errors_are_fetch_errors(monkeypatch):
    slept = []
    monkeypatch.setattr("app.fetch_website.time.sleep", slept.append)

    def handler(request):
        raise httpx.ConnectError("connection refused")

    with pytest.raises(FetchError, match="request to"):
        make_client(handler, overrides={"retry": 0}).fetch(WIRE)


def test_small_budget_fails_before_any_request():
    called = []

    def handler(request):
        called.append(request)
        return httpx.Response(200, content=b"ok")

    with pytest.raises(FetchTimeout, match=r"timed out after 0.1s"):
        make_client(handler).fetch(WIRE, time_budget=0.1)
    assert called == []


def test_budget_bounds_the_body_read():
    def handler(request):
        time.sleep(0.6)
        return httpx.Response(200, content=b"ok")

    with pytest.raises(FetchTimeout, match="timed out"):
        make_client(handler).fetch(WIRE, time_budget=0.3)


def test_retries_are_disabled_under_a_time_budget(monkeypatch):
    slept = []
    monkeypatch.setattr("app.fetch_website.time.sleep", slept.append)
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        raise httpx.ReadTimeout("too slow")

    with pytest.raises(FetchTimeout, match="timed out"):
        make_client(handler).fetch(WIRE, time_budget=10)
    assert calls["n"] == 1
    assert slept == []


def test_retry_then_success(monkeypatch):
    slept = []
    monkeypatch.setattr("app.fetch_website.time.sleep", slept.append)
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ReadTimeout("too slow")
        return httpx.Response(200, content=b"ok on retry")

    result = make_client(handler).fetch(WIRE)
    assert result.text() == "ok on retry"
    assert calls["n"] == 2
    assert slept == [1.0]


def test_rate_limit_retry_after_within_cap_is_honoured(monkeypatch):
    slept = []
    monkeypatch.setattr("app.fetch_website.time.sleep", slept.append)
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "5"}, content=b"slow down")
        return httpx.Response(200, content=b"ok")

    result = make_client(handler).fetch(WIRE)
    assert result.text() == "ok"
    assert slept == [5.0]


def test_pinned_url_ipv6_uses_brackets():
    wire, host_header = _pinned_url(
        WIRE, Target(host="example.com", port=443, address="2001:db8::1")
    )
    assert str(wire) == "https://[2001:db8::1]/page"
    assert host_header == "example.com"


def test_pinned_url_keeps_non_default_port():
    wire, host_header = _pinned_url(
        "http://example.com:8080/x", Target(host="example.com", port=8080, address=PINNED_IP)
    )
    assert wire.host == PINNED_IP
    assert wire.port == 8080
    assert host_header == "example.com:8080"


def test_pinned_url_without_address_is_unchanged():
    wire, host_header = _pinned_url(WIRE, Target(host="example.com", port=443))
    assert str(wire) == WIRE
    assert host_header == "example.com"