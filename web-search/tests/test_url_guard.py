"""Unit tests for the SSRF URL guard: non-public addresses refused, public
addresses allowed and pinned, non-http schemes refused."""
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.url_guard import (
    AllowPrivateGuard,
    PublicOnlyGuard,
    Target,
    UrlRefused,
    _split,
)

PUBLIC_IP = "93.184.216.34"
NON_PUBLIC = [
    "127.0.0.1",  # loopback
    "10.0.0.1",  # private
    "172.16.0.1",  # private
    "192.168.1.1",  # private
    "169.254.1.1",  # link-local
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


def test_public_address_is_allowed_and_pinned(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_resolver(PUBLIC_IP))
    target = PublicOnlyGuard().check("https://example.com/some/path")
    assert target.host == "example.com"
    assert target.port == 443
    assert target.address == PUBLIC_IP


def test_ip_literal_urls_keep_no_pinned_address(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_resolver(PUBLIC_IP))
    target = PublicOnlyGuard().check(f"https://{PUBLIC_IP}/x")
    assert target.address is None


def test_unresolvable_host_is_refused(monkeypatch):
    def fail(host, port, *args, **kwargs):
        raise socket.gaierror("no such host")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    with pytest.raises(UrlRefused, match="cannot resolve"):
        PublicOnlyGuard().check("https://nowhere.invalid/")


def test_non_http_schemes_are_refused():
    with pytest.raises(UrlRefused, match="non-http"):
        _split("ftp://example.com/file")
    with pytest.raises(UrlRefused, match="non-http"):
        _split("file:///etc/passwd")


def test_invalid_port_is_refused():
    with pytest.raises(UrlRefused, match="invalid port"):
        _split("https://example.com:99999/")


def test_allow_private_guard_does_not_resolve(monkeypatch):
    def fail(host, port, *args, **kwargs):
        raise AssertionError("must not resolve")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    target = AllowPrivateGuard().check("http://127.0.0.1:8080/x")
    assert target.host == "127.0.0.1"
    assert target.port == 8080
    assert target.address is None


def test_target_curl_resolve_format():
    assert (
        Target(host="example.com", port=443, address=PUBLIC_IP).curl_resolve()
        == "example.com:443:93.184.216.34"
    )
    assert (
        Target(host="example.com", port=443, address="2001:db8::1").curl_resolve()
        == "example.com:443:[2001:db8::1]"
    )
    assert Target(host="example.com", port=443).curl_resolve() is None