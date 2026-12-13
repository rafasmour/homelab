"""Unit tests for JS-wall detection: marker phrases, shell density and tiny
bodies must trigger the headless renderer only for walls and shells — never for
normal pages. Sizes mirror pages measured live on 2026-12-13 (YouTube consent
interstitial 580 KB / ~3 KB visible text; Wikipedia and docs pages at 10-25%)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.fetch_website import FetchResult
from app.js_wall import is_html, needs_render, wall_reason

URL = "https://example.org/page"


def _html(body: str) -> FetchResult:
    return FetchResult(url=URL, content_type="text/html; charset=utf-8", body=body.encode())


def _shell(script_bytes: int, text_words: int) -> str:
    return (
        "<html><head><title>Shell</title></head><body>"
        "<script>var data = '" + "x" * script_bytes + "';</script>"
        "<p>" + "hello " * text_words + "</p>"
        "</body></html>"
    )


WALL_PAGES = [
    # Cloudflare-style challenge
    "<html><head><title>Just a moment...</title></head><body>"
    "<h1>Just a moment...</h1><p>Checking your browser...</p></body></html>",
    # Invidious/yewtu.be proof-of-work wall (observed 2026-12-13)
    "<html><head><title>Verifying your browser…</title></head><body>"
    "<p>Verifying your browser… this only takes a few seconds</p></body></html>",
    # nadeko.net-style bot check
    "<html><head><title>Invidious - Checking you are not a bot</title></head><body>"
    "<p>Checking you are not a bot</p></body></html>",
    # Google SERP redirect interstitial
    "<html><head><title>Redirect</title></head><body>press here to redirect</body></html>",
    # Enable-JS notice
    "<html><head><title>Notice</title></head><body>"
    "<p>This site requires JavaScript. Please enable JavaScript and reload.</p></body></html>",
    # YouTube consent wall, Greek locale (observed 2026-12-13)
    "<html><head><title>Πριν συνεχίσετε στο YouTube</title></head><body>"
    "<p>Πριν συνεχίσετε στο YouTube</p></body></html>",
]


@pytest.mark.parametrize("body", WALL_PAGES)
def test_wall_markers_trigger_render(body):
    reason = needs_render(_html(body))
    assert reason is not None
    assert "marker" in reason


@pytest.mark.parametrize("body", WALL_PAGES)
def test_wall_reason_reports_the_marker(body):
    assert wall_reason(_html(body)) is not None


def test_js_rendered_shell_triggers_on_density():
    # YouTube-consent proportions: big body, almost no static text.
    reason = needs_render(_html(_shell(script_bytes=570_000, text_words=500)))
    assert reason is not None
    assert "shell" in reason


def test_moderate_shell_triggers():
    # Above the 50 KB floor with visible text under both caps.
    reason = needs_render(_html(_shell(script_bytes=55_000, text_words=150)))
    assert reason is not None


def test_tiny_script_only_body_triggers():
    body = "<html><body><script>var a=1;</script></body></html>"
    reason = needs_render(_html(body))
    assert reason is not None
    assert "short" in reason


def test_wikipedia_like_page_does_not_trigger():
    # 200 KB body, 40 KB of visible text (20%) — a real article page.
    reason = needs_render(_html(_shell(script_bytes=10_000, text_words=8_000)))
    assert reason is None


def test_docs_like_page_does_not_trigger():
    # 74 KB body, ~15 KB visible text.
    reason = needs_render(_html(_shell(script_bytes=2_000, text_words=3_000)))
    assert reason is None


def test_example_com_like_small_page_does_not_trigger():
    # The real example.com shape: tiny body but real visible text above the floor.
    body = (
        "<!doctype html><html><head><title>Example Domain</title></head><body>"
        "<div><h1>Example Domain</h1>"
        "<p>This domain is for use in illustrative examples in documents. You may "
        "use this domain in literature without prior coordination or asking for "
        "permission.</p><p>More information...</p></div></body></html>"
    )
    assert len(body) < 1_500
    assert needs_render(_html(body)) is None


def test_large_static_page_never_triggers():
    # Even a big page is safe when its visible text share is healthy.
    reason = needs_render(_html(_shell(script_bytes=1_000, text_words=20_000)))
    assert reason is None


def test_non_html_results_are_ignored():
    plain = FetchResult(url=URL, content_type="text/plain", body=b"checking your browser")
    assert needs_render(plain) is None
    pdf = FetchResult(url=URL, content_type="application/pdf", body=b"%PDF-1.4 ...")
    assert needs_render(pdf) is None
    feed = FetchResult(url=URL, content_type="application/rss+xml", body=b"<rss/>")
    assert needs_render(feed) is None


def test_rendered_script_heavy_page_has_no_wall_reason():
    # A successfully rendered JS page is still script-heavy; only marker
    # phrases are meaningful in the post-render re-check.
    rendered = _html(_shell(script_bytes=570_000, text_words=2_000))
    assert wall_reason(rendered) is None


def test_is_html_detects_untyped_html():
    assert is_html(FetchResult(url=URL, content_type="", body=b"<html></html>"))
    assert not is_html(FetchResult(url=URL, content_type="", body=b"plain text"))