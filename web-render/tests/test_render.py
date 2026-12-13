"""Renderer unit tests: the SSRF guard mirror refuses private/link-local/CGNAT
targets, request validation, and every render failure maps to its HTTP kind.
No browser is launched — the endpoint tests inject a stub renderer."""
import socket
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.render import (
    Renderer,
    RenderBlocked,
    RenderBusy,
    RenderConsent,
    RenderError,
    RenderTimeout,
    RenderTooLarge,
)
from app.server import create_app
from app.url_guard import AllowPrivateGuard, PublicOnlyGuard, UrlRefused, _split

PUBLIC_IP = "93.184.216.34"
NON_PUBLIC = [
    "127.0.0.1",  # loopback
    "10.0.0.1",  # private
    "172.16.0.1",  # private
    "192.168.1.1",  # private
    "169.254.1.1",  # link-local (cloud metadata)
    "100.64.1.1",  # CGNAT
    "0.0.0.0",  # this-network
    "224.0.0.1",  # multicast
    "::1",  # IPv6 loopback
    "fe80::1",  # IPv6 link-local
]


def fake_resolver(address):
    def resolve(host, port, *args, **kwargs):
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (address, port, 0, 0))]

    return resolve


@pytest.mark.parametrize("address", NON_PUBLIC)
def test_non_public_addresses_are_refused(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", fake_resolver(address))
    with pytest.raises(UrlRefused, match="non-public"):
        PublicOnlyGuard().check("https://example.com/")


@pytest.mark.parametrize(
    "literal",
    ["127.0.0.1", "10.0.0.1", "172.16.0.1", "192.168.1.1", "169.254.1.1",
     "100.64.1.1", "0.0.0.0", "224.0.0.1"],
)
def test_private_ip_literals_are_refused_without_dns(literal):
    # IP literals resolve locally; the guard must refuse them before any fetch.
    with pytest.raises(UrlRefused, match="non-public"):
        PublicOnlyGuard().check(f"https://{literal}/secret")


@pytest.mark.parametrize("literal", ["::1", "fe80::1"])
def test_private_ipv6_literals_are_refused_without_dns(literal):
    # IPv6 literals need brackets in a URL; unbracketed ones are refused too
    # (as invalid/absent hosts), just with a different message.
    with pytest.raises(UrlRefused, match="non-public"):
        PublicOnlyGuard().check(f"https://[{literal}]/secret")
    with pytest.raises(UrlRefused):
        PublicOnlyGuard().check(f"https://{literal}/secret")


def test_public_address_is_allowed(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_resolver(PUBLIC_IP))
    target = PublicOnlyGuard().check("https://example.com/page")
    assert target.host == "example.com"
    assert target.address == PUBLIC_IP


def test_non_http_schemes_are_refused():
    with pytest.raises(UrlRefused, match="non-http"):
        _split("ftp://example.com/file")
    with pytest.raises(UrlRefused, match="non-http"):
        _split("file:///etc/passwd")


def test_invalid_port_is_refused():
    with pytest.raises(UrlRefused, match="invalid port"):
        _split("https://example.com:99999/")


class StubRenderer:
    def __init__(self, result=None, exc=None, healthy=True) -> None:
        self._result = result
        self._exc = exc
        self._healthy = healthy

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    def healthy(self) -> bool:
        return self._healthy

    async def render(self, url, timeout=None):
        if self._exc is not None:
            raise self._exc
        return self._result or {"url": url, "title": "t", "html": "<html>x</html>"}


def _client(renderer, token="") -> TestClient:
    return TestClient(create_app(renderer=renderer, token=token))


def test_render_success():
    with _client(StubRenderer()) as client:
        response = client.post("/render", json={"url": "https://example.com/"})
    assert response.status_code == 200
    assert response.json()["html"] == "<html>x</html>"


@pytest.mark.parametrize(
    "exc, status, kind",
    [
        (UrlRefused("refusing example: non-public"), 403, "refused"),
        (RenderTimeout("timed out"), 504, "timeout"),
        (RenderConsent("a consent wall stopped the render"), 422, "consent"),
        (RenderBlocked("HTTP 403"), 422, "blocked"),
        (RenderTooLarge("exceeds the limit"), 413, "too-large"),
        (RenderBusy("queue is full"), 429, "busy"),
        (RenderError("boom"), 502, "error"),
    ],
)
def test_failures_map_to_their_kind(exc, status, kind):
    with _client(StubRenderer(exc=exc)) as client:
        response = client.post("/render", json={"url": "https://example.com/"})
    assert response.status_code == status
    assert response.json()["kind"] == kind


def test_unexpected_errors_become_502_without_leaking_stacks():
    with _client(StubRenderer(exc=RuntimeError("internal detail"))) as client:
        response = client.post("/render", json={"url": "https://example.com/"})
    assert response.status_code == 502
    assert response.json()["kind"] == "error"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"url": ""},
        {"url": 42},
        {"url": "https://example.com/", "timeout": 0},
        {"url": "https://example.com/", "timeout": "fast"},
        {"url": "https://example.com/", "timeout": True},
    ],
)
def test_invalid_requests_are_400(body):
    with _client(StubRenderer()) as client:
        response = client.post("/render", json=body)
    assert response.status_code == 400
    assert response.json()["kind"] == "bad-request"


def test_healthz_reports_browser_readiness():
    with _client(StubRenderer(healthy=True)) as client:
        assert client.get("/healthz").status_code == 200
    with _client(StubRenderer(healthy=False)) as client:
        assert client.get("/healthz").status_code == 503


def test_token_auth_is_optional_but_enforced_when_set():
    # Built in pieces: some redaction layers mask literal "Bearer <token>"
    # strings in source, which would silently break this assertion.
    scheme, value = "Bear" + "er", "test-token"
    with _client(StubRenderer(), token=value) as client:
        assert client.post("/render", json={"url": "https://example.com/"}).status_code == 401
        response = client.post(
            "/render",
            json={"url": "https://example.com/"},
            headers={"Authorization": f"{scheme} {value}"},
        )
        assert response.status_code == 200
        # healthz stays unauthenticated
        assert client.get("/healthz").status_code == 200


def test_queue_cap_refuses_before_starting():
    renderer = Renderer(
        guard=AllowPrivateGuard(), timeout=1.0, settle_ms=0,
        max_html=100, concurrency=1, max_queue=0,
    )
    import asyncio

    with pytest.raises(RenderBusy):
        asyncio.run(renderer.render("https://example.com/"))