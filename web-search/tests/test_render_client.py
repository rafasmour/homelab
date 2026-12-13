"""RenderClient unit tests: every renderer response maps to a classified fetch
error; success maps to a FetchResult of the rendered HTML. All network access
goes through httpx.MockTransport."""
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.fetch_website import (
    FetchBlocked,
    FetchError,
    FetchResult,
    FetchServerError,
    FetchTimeout,
    FetchTooLarge,
)
from app.render_client import RenderClient

URL = "https://wall.example/watch"
HTML = "<html><head><title>Done</title></head><body><p>rendered</p></body></html>"


def _client(handler, token="") -> tuple[RenderClient, list]:
    seen: list = []

    def recording(request):
        seen.append(request)
        return handler(request)

    client = RenderClient(
        "http://render.test/", token=token, timeout=40.0,
        transport=httpx.MockTransport(recording),
    )
    return client, seen


def test_success_maps_to_fetch_result():
    def handler(request):
        return httpx.Response(200, json={"url": URL + "?final=1", "title": "Done", "html": HTML})

    client, _ = _client(handler)
    result = client.render(URL)
    assert isinstance(result, FetchResult)
    assert result.url == URL + "?final=1"
    assert result.body.decode() == HTML
    assert result.media_type == "text/html"


def test_success_without_final_url_keeps_the_original():
    def handler(request):
        return httpx.Response(200, json={"title": "Done", "html": HTML})

    client, _ = _client(handler)
    assert client.render(URL).url == URL


def test_empty_html_is_an_error():
    def handler(request):
        return httpx.Response(200, json={"url": URL, "title": "", "html": "  "})

    client, _ = _client(handler)
    with pytest.raises(FetchError, match="no HTML"):
        client.render(URL)


def test_refused_maps_to_fetch_error():
    def handler(request):
        return httpx.Response(403, json={"error": "refusing example: non-public", "kind": "refused"})

    client, _ = _client(handler)
    with pytest.raises(FetchError, match="refused"):
        client.render(URL)


def test_timeout_maps_to_fetch_timeout():
    def handler(request):
        return httpx.Response(504, json={"error": "timed out after 40s", "kind": "timeout"})

    client, _ = _client(handler)
    with pytest.raises(FetchTimeout, match="timed out"):
        client.render(URL)


@pytest.mark.parametrize("kind", ["consent", "blocked"])
def test_wall_kinds_map_to_blocked(kind):
    def handler(request):
        return httpx.Response(422, json={"error": f"the {kind} wall survived", "kind": kind})

    client, _ = _client(handler)
    with pytest.raises(FetchBlocked, match="blocked by anti-bot"):
        client.render(URL)


def test_too_large_maps_to_fetch_too_large():
    def handler(request):
        return httpx.Response(413, json={"error": "exceeds the limit", "kind": "too-large"})

    client, _ = _client(handler)
    with pytest.raises(FetchTooLarge, match="size limit"):
        client.render(URL)


def test_busy_maps_to_fetch_error():
    def handler(request):
        return httpx.Response(429, json={"error": "queue is full", "kind": "busy"})

    client, _ = _client(handler)
    with pytest.raises(FetchError, match="busy"):
        client.render(URL)


def test_server_error_maps_to_fetch_server_error():
    def handler(request):
        return httpx.Response(502, json={"error": "browser crashed", "kind": "error"})

    client, _ = _client(handler)
    with pytest.raises(FetchServerError, match="browser crashed"):
        client.render(URL)


def test_unreachable_renderer_is_classified():
    def handler(request):
        raise httpx.ConnectError("connection refused")

    client, _ = _client(handler)
    with pytest.raises(FetchError, match="unreachable"):
        client.render(URL)


def test_bearer_token_is_sent_when_set():
    def handler(request):
        return httpx.Response(200, json={"url": URL, "html": HTML})

    client, seen = _client(handler, token="secret")
    client.render(URL)
    assert seen[0].headers["authorization"] == "Bearer secret"


def test_no_auth_header_when_token_empty():
    def handler(request):
        return httpx.Response(200, json={"url": URL, "html": HTML})

    client, seen = _client(handler)
    client.render(URL)
    assert "authorization" not in seen[0].headers


def test_caller_timeout_cannot_raise_the_server_cap():
    def handler(request):
        return httpx.Response(200, json={"url": URL, "html": HTML})

    client, seen = _client(handler)
    client.render(URL, timeout=100)
    import json

    assert json.loads(seen[0].content) == {"url": URL, "timeout": 40.0}


def test_no_timeout_key_when_not_asked():
    def handler(request):
        return httpx.Response(200, json={"url": URL, "html": HTML})

    client, seen = _client(handler)
    client.render(URL)
    import json

    assert json.loads(seen[0].content) == {"url": URL}