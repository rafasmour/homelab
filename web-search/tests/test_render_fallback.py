"""PageReader render-fallback integration: detection-gated (normal pages never
touch the renderer), excerpts never render, renderer failures come back as
classified fetch errors, and a wall that survives rendering is blocked."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.fetch_website import FetchBlocked, FetchResult, FetchTimeout, FetchWebsite
from app.web_search_tool import FetchUrlTool, Page, PageReader

WALL = FetchResult(
    url="https://wall.example/watch",
    content_type="text/html; charset=utf-8",
    body=(
        b"<html><head><title>Verifying your browser\xe2\x80\xa6</title></head><body>"
        b"<p>Verifying your browser\xe2\x80\xa6 this only takes a few seconds</p></body></html>"
    ),
)
NORMAL = FetchResult(
    url="https://docs.example/guide",
    content_type="text/html; charset=utf-8",
    body=(
        b"<html><head><title>Guide</title></head><body><article>"
        b"<h1>Guide</h1><p>" + b"real page text. " * 400 + b"</p></article></body></html>"
    ),
)
RENDERED = FetchResult(
    url="https://wall.example/watch",
    content_type="text/html; charset=utf-8",
    body=(
        b"<html><head><title>Watch page</title></head><body><article>"
        b"<h1>Video title</h1><p>rendered channel content with a video list</p>"
        b"</article></body></html>"
    ),
)
STILL_WALL = FetchResult(
    url="https://wall.example/watch",
    content_type="text/html; charset=utf-8",
    body=b"<html><head><title>Just a moment...</title></head><body>Just a moment...</body></html>",
)


class StubFetcher(FetchWebsite):
    def __init__(self, result: FetchResult) -> None:
        self._result = result
        self.calls: list[str] = []

    def fetch(self, url: str, time_budget=None) -> FetchResult:
        self.calls.append(url)
        return self._result


class StubRenderer:
    def __init__(self, result: FetchResult | None = None, exc: Exception | None = None) -> None:
        self.calls: list[tuple[str, float | None]] = []
        self._result = result
        self._exc = exc

    def render(self, url: str, timeout=None) -> FetchResult:
        self.calls.append((url, timeout))
        if self._exc is not None:
            raise self._exc
        return self._result


class StubExtractor:
    def title(self, text: str) -> str:
        return "Title"

    def extract(self, text: str) -> str:
        return text


class StubMarkdown:
    def format(self, text: str) -> str:
        return text


def _reader(result: FetchResult, renderer=None) -> tuple[PageReader, StubFetcher, StubRenderer | None]:
    fetcher = StubFetcher(result)
    stub = renderer if renderer is not None else None
    reader = PageReader(fetcher, StubExtractor(), StubMarkdown(), renderer=stub)
    return reader, fetcher, stub


def test_wall_page_triggers_render_and_returns_rendered_content():
    renderer = StubRenderer(result=RENDERED)
    reader, fetcher, _ = _reader(WALL, renderer)
    page = reader.read("https://wall.example/watch", allow_render=True)
    assert renderer.calls == [("https://wall.example/watch", None)]
    assert "Video title" in page.markdown
    assert "Verifying" not in page.markdown
    assert page.url == RENDERED.url


def test_normal_page_never_touches_the_renderer():
    renderer = StubRenderer(result=RENDERED)
    reader, _, _ = _reader(NORMAL, renderer)
    page = reader.read("https://docs.example/guide", allow_render=True)
    assert renderer.calls == []
    assert "real page text" in page.markdown


def test_excerpt_path_never_renders():
    renderer = StubRenderer(result=RENDERED)
    reader, _, _ = _reader(WALL, renderer)
    # read_many (web_search excerpts) never passes allow_render.
    pages = reader.read_many(["https://wall.example/watch"])
    assert renderer.calls == []
    assert not isinstance(pages[0], Exception)  # served unrendered by plain fetch
    # A plain read with excerpt=True (no opt-in) also stays on plain fetch.
    reader.read("https://wall.example/watch", excerpt=True)
    assert renderer.calls == []


def test_renderer_disabled_returns_plain_result():
    reader, _, _ = _reader(WALL, None)
    page = reader.read("https://wall.example/watch", allow_render=True)
    assert "Verifying" in page.markdown  # the wall text itself, unrendered


def test_renderer_timeout_is_classified():
    renderer = StubRenderer(exc=FetchTimeout("headless rendering timed out"))
    reader, _, _ = _reader(WALL, renderer)
    with pytest.raises(FetchTimeout, match="timed out"):
        reader.read("https://wall.example/watch", allow_render=True)


def test_wall_surviving_render_is_blocked():
    renderer = StubRenderer(result=STILL_WALL)
    reader, _, _ = _reader(WALL, renderer)
    with pytest.raises(FetchBlocked, match="kept its"):
        reader.read("https://wall.example/watch", allow_render=True)


def test_fetch_url_tool_opts_in_and_documents_do_not():
    calls: list[dict] = []

    class RecordingReader:
        def read(self, url, time_budget=None, excerpt=False, allow_render=False):
            calls.append({"read": url, "allow_render": allow_render})
            return Page(url=url, title="t", markdown="x")

        def read_many(self, urls, deadline=None, excerpt=False):
            calls.append({"read_many": urls})
            return [Page(url=u, title="t", markdown="x") for u in urls]

    tool = FetchUrlTool(RecordingReader())
    tool.run("https://example.org/x")
    tool.documents(["https://example.org/y"])
    assert {"read": "https://example.org/x", "allow_render": True} in calls
    assert {"read_many": ["https://example.org/y"]} in calls
    # documents() must not opt in to rendering.
    assert not any(c.get("allow_render") for c in calls if "read" in c and c["read"].endswith("/y"))