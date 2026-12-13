"""Unit tests for page reading: PDF text extraction, content-type dispatch and
tool-level error surfacing. PDF fixtures are generated in memory — no network,
no real files."""
import io
import sys
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.extract_main import TrafilaturaMainContent
from app.fetch_website import (
    FetchBlocked,
    FetchNotFound,
    FetchRateLimited,
    FetchResult,
    FetchTimeout,
    FetchWebsite,
)
from app.html_to_markdown import MarkdownifyHtmlToMarkdown
from app.search_engine import SearchEngine, SearchHit
from app.web_search_tool import (
    FetchUrlTool,
    PageReader,
    UnsupportedContent,
    WebSearchTool,
    _EXCERPT_PDF_PAGES,
    _pdf_to_text,
)


def make_pdf(texts):
    """Minimal valid PDF with one text page per entry (Helvetica streams)."""
    writer = PdfWriter()
    for text in texts:
        page = writer.add_blank_page(width=612, height=792)
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii"))
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        page[NameObject("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class StubFetcher(FetchWebsite):
    """Returns a canned FetchResult or raises a canned FetchError."""

    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error

    def fetch(self, url: str, time_budget: float | None = None) -> FetchResult:
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


def make_reader(result=None, error=None):
    return PageReader(
        StubFetcher(result, error), TrafilaturaMainContent(), MarkdownifyHtmlToMarkdown()
    )


def test_pdf_text_is_extracted():
    body = make_pdf(["Hello PDF world", "Second page"])
    page = make_reader(
        FetchResult(url="https://example.com/doc.pdf", content_type="application/pdf", body=body)
    ).read("https://example.com/doc.pdf")
    assert "Hello PDF world" in page.markdown
    assert "Second page" in page.markdown
    assert page.title == "https://example.com/doc.pdf"


def test_pdf_page_cap_is_respected():
    body = make_pdf([f"Page {i} marker text" for i in range(5)])
    _, text = _pdf_to_text(body, 2)
    assert "Page 0 marker text" in text
    assert "Page 1 marker text" in text
    assert "Page 3 marker text" not in text


def test_excerpt_pdf_path_caps_pages():
    body = make_pdf([f"Excerpt page {i} marker" for i in range(_EXCERPT_PDF_PAGES + 5)])
    page = make_reader(
        FetchResult(url="u", content_type="application/pdf", body=body)
    ).read("u", excerpt=True)
    assert f"Excerpt page {_EXCERPT_PDF_PAGES - 1} marker" in page.markdown
    assert f"Excerpt page {_EXCERPT_PDF_PAGES + 4} marker" not in page.markdown


def test_pdf_without_text_raises_readable_error():
    body = make_pdf([""])
    with pytest.raises(ValueError, match="no extractable text"):
        make_reader(
            FetchResult(url="u", content_type="application/pdf", body=body)
        ).read("u")


def test_pdf_is_sniffed_when_content_type_is_octet_stream():
    body = make_pdf(["sniffed pdf text"])
    page = make_reader(
        FetchResult(url="u", content_type="application/octet-stream", body=body)
    ).read("u")
    assert "sniffed pdf text" in page.markdown


def test_image_is_rejected_with_classified_message():
    with pytest.raises(UnsupportedContent, match="unsupported content type 'image/png'"):
        make_reader(
            FetchResult(url="u", content_type="image/png", body=b"\x89PNG fake")
        ).read("u")


def test_html_page_is_converted_to_markdown():
    html = (
        "<html><head><title>Page Title</title></head>"
        "<body><p>Body text here.</p></body></html>"
    )
    page = make_reader(
        FetchResult(url="u", content_type="text/html", body=html.encode())
    ).read("u")
    assert "Body text here" in page.markdown
    assert page.title == "Page Title"


def test_json_is_returned_as_text():
    page = make_reader(
        FetchResult(url="u", content_type="application/json", body=b'{"a": 1}')
    ).read("u")
    assert page.markdown == '{"a": 1}'


def test_empty_body_raises():
    with pytest.raises(ValueError, match="empty page"):
        make_reader(
            FetchResult(url="u", content_type="text/plain", body=b"")
        ).read("u")


def test_fetch_url_tool_surfaces_classified_errors():
    cases = [
        (
            FetchNotFound("not found (HTTP 404): example.com has no page at this URL"),
            "not found",
        ),
        (
            FetchBlocked("blocked by example.com (HTTP 403): the site refused this request"),
            "blocked",
        ),
        (
            FetchRateLimited("rate-limited by example.com (HTTP 429); retry after 30s", 30.0),
            "rate-limited",
        ),
        (FetchTimeout("timed out after 30s for https://example.com/x"), "timed out"),
    ]
    for error, expected in cases:
        tool = FetchUrlTool(make_reader(error=error))
        out = tool.run("https://example.com/x")
        assert out.startswith("Could not fetch https://example.com/x:")
        assert expected in out


def test_fetch_url_tool_caps_output(monkeypatch):
    monkeypatch.setenv("WEB_FETCH_MAX_CHARS", "50")
    tool = FetchUrlTool(
        make_reader(
            FetchResult(url="u", content_type="text/plain", body=("word " * 100).encode())
        )
    )
    out = tool.run("u", max_chars=0)
    assert len(out) <= 50
    assert out.endswith("...")


def test_max_chars_only_lowers_the_cap(monkeypatch):
    monkeypatch.setenv("WEB_FETCH_MAX_CHARS", "20000")
    tool = FetchUrlTool(
        make_reader(FetchResult(url="u", content_type="text/plain", body=b"short"))
    )
    out = tool.run("u", max_chars=10)
    assert len(out) <= 10


class DummyEngine(SearchEngine):
    def query(self, search: str, n: int, language: str | None = None) -> list[SearchHit]:
        return []


def test_search_tool_deadline_defaults(monkeypatch):
    monkeypatch.delenv("WEB_SEARCH_FETCH_DEADLINE", raising=False)
    monkeypatch.delenv("WEB_SEARCH_TOTAL_BUDGET", raising=False)
    tool = WebSearchTool(DummyEngine(), make_reader())
    assert tool._deadline == 15.0
    assert tool._budget == 25.0


def test_search_tool_deadline_env_overrides(monkeypatch):
    monkeypatch.setenv("WEB_SEARCH_FETCH_DEADLINE", "7")
    monkeypatch.setenv("WEB_SEARCH_TOTAL_BUDGET", "11")
    tool = WebSearchTool(DummyEngine(), make_reader())
    assert tool._deadline == 7.0
    assert tool._budget == 11.0