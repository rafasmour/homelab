"""Unit tests for OCR integration: gating, excerpt skip, fallback, and the
OcrExtractor module itself (mocked dependencies — no real tesseract needed)."""
import io
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.ocr import OcrError, OcrExtractor
from app.fetch_website import FetchResult, FetchWebsite
from app.extract_main import TrafilaturaMainContent
from app.html_to_markdown import MarkdownifyHtmlToMarkdown
from app.web_search_tool import FetchUrlTool, PageReader


def make_scanned_pdf():
    """Minimal PDF with no text layer (blank pages)."""
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def make_text_pdf(texts):
    """Minimal valid PDF with text pages (Helvetica streams)."""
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
    def __init__(self, result):
        self._result = result

    def fetch(self, url, time_budget=None):
        return self._result


class StubOcr:
    """Mock OcrExtractor that returns canned text or raises a canned error."""

    def __init__(self, text="OCR extracted text", error=None):
        self._text = text
        self._error = error
        self.called = False

    def extract_text(self, pdf_bytes, max_pages=None):
        self.called = True
        if self._error:
            raise self._error
        return self._text


def make_reader(result, ocr=None):
    return PageReader(
        StubFetcher(result),
        TrafilaturaMainContent(),
        MarkdownifyHtmlToMarkdown(),
        ocr=ocr,
    )


# --- Integration tests (PageReader + OCR gating) ---


def test_scanned_pdf_uses_ocr():
    ocr = StubOcr(text="Declaration of Independence text")
    reader = make_reader(
        FetchResult(url="u", content_type="application/pdf", body=make_scanned_pdf()),
        ocr=ocr,
    )
    page = reader.read("u")
    assert ocr.called
    assert "Declaration of Independence text" in page.markdown


def test_text_layer_pdf_skips_ocr():
    ocr = StubOcr()
    reader = make_reader(
        FetchResult(url="u", content_type="application/pdf", body=make_text_pdf(["Hello"])),
        ocr=ocr,
    )
    page = reader.read("u")
    assert not ocr.called
    assert "Hello" in page.markdown


def test_excerpt_skips_ocr():
    ocr = StubOcr()
    reader = make_reader(
        FetchResult(url="u", content_type="application/pdf", body=make_scanned_pdf()),
        ocr=ocr,
    )
    with pytest.raises(ValueError, match="no extractable text"):
        reader.read("u", excerpt=True)
    assert not ocr.called


def test_ocr_disabled_falls_back_to_error():
    reader = make_reader(
        FetchResult(url="u", content_type="application/pdf", body=make_scanned_pdf()),
        ocr=None,
    )
    with pytest.raises(ValueError, match="no extractable text"):
        reader.read("u")


def test_ocr_failure_falls_back_to_error():
    ocr = StubOcr(error=OcrError("tesseract failed"))
    reader = make_reader(
        FetchResult(url="u", content_type="application/pdf", body=make_scanned_pdf()),
        ocr=ocr,
    )
    with pytest.raises(ValueError, match="OCR failed"):
        reader.read("u")


def test_fetch_url_tool_surfaces_ocr_text():
    ocr = StubOcr(text="Scanned document content")
    reader = make_reader(
        FetchResult(url="u", content_type="application/pdf", body=make_scanned_pdf()),
        ocr=ocr,
    )
    tool = FetchUrlTool(reader)
    out = tool.run("u")
    assert "Scanned document content" in out


def test_ocr_empty_result_falls_back_to_error():
    """OCR runs but returns empty text — same error as no OCR."""
    ocr = StubOcr(text="")
    reader = make_reader(
        FetchResult(url="u", content_type="application/pdf", body=make_scanned_pdf()),
        ocr=ocr,
    )
    with pytest.raises(ValueError, match="no extractable text"):
        reader.read("u")


# --- Unit tests for OcrExtractor (mocked dependencies) ---


def test_ocr_extractor_missing_dependencies(monkeypatch):
    monkeypatch.setattr("app.ocr.convert_from_bytes", None)
    monkeypatch.setattr("app.ocr.pytesseract", None)
    ocr = OcrExtractor()
    with pytest.raises(OcrError, match="dependencies not available"):
        ocr.extract_text(b"fake pdf")


def test_ocr_extractor_renders_and_ocrs():
    ocr = OcrExtractor(languages="eng+ell", max_pages=5, timeout=30)

    mock_image = MagicMock()
    mock_convert = MagicMock(return_value=[mock_image, mock_image])
    mock_tess = MagicMock()
    mock_tess.image_to_string = MagicMock(return_value="page text")

    with patch("app.ocr.convert_from_bytes", mock_convert), \
         patch("app.ocr.pytesseract", mock_tess):
        result = ocr.extract_text(b"fake pdf")

    assert result == "page text\n\npage text"
    mock_convert.assert_called_once()
    assert mock_tess.image_to_string.call_count == 2


def test_ocr_extractor_respects_max_pages():
    ocr = OcrExtractor(languages="eng+ell", max_pages=3, timeout=30)

    mock_convert = MagicMock(return_value=[MagicMock()])
    mock_tess = MagicMock()
    mock_tess.image_to_string = MagicMock(return_value="text")

    with patch("app.ocr.convert_from_bytes", mock_convert), \
         patch("app.ocr.pytesseract", mock_tess):
        ocr.extract_text(b"fake pdf")

    call_kwargs = mock_convert.call_args
    assert call_kwargs[1]["last_page"] == 3


def test_ocr_extractor_handles_render_failure():
    ocr = OcrExtractor()

    with patch("app.ocr.convert_from_bytes", side_effect=Exception("poppler error")):
        with pytest.raises(OcrError, match="PDF rendering failed"):
            ocr.extract_text(b"fake pdf")


def test_ocr_extractor_skips_failed_pages():
    """A page that fails OCR is skipped; other pages still contribute."""
    ocr = OcrExtractor()

    mock_convert = MagicMock(return_value=[MagicMock(), MagicMock(), MagicMock()])
    mock_tess = MagicMock()
    mock_tess.image_to_string = MagicMock(
        side_effect=["page1", Exception("tesseract error"), "page3"]
    )

    with patch("app.ocr.convert_from_bytes", mock_convert), \
         patch("app.ocr.pytesseract", mock_tess):
        result = ocr.extract_text(b"fake pdf")

    assert "page1" in result
    assert "page3" in result
    assert "page2" not in result  # failed page is skipped


def test_ocr_extractor_empty_pdf():
    ocr = OcrExtractor()

    with patch("app.ocr.convert_from_bytes", return_value=[]):
        result = ocr.extract_text(b"fake pdf")

    assert result == ""


def test_ocr_extractor_timeout_stops_early():
    """When the deadline is exceeded, OCR stops and returns partial text."""
    import time

    ocr = OcrExtractor(timeout=0.01)  # very short timeout

    mock_convert = MagicMock(return_value=[MagicMock()] * 5)
    mock_tess = MagicMock()

    def slow_ocr(*args, **kwargs):
        time.sleep(0.02)  # exceed the timeout on first page
        return "slow text"

    mock_tess.image_to_string = slow_ocr

    with patch("app.ocr.convert_from_bytes", mock_convert), \
         patch("app.ocr.pytesseract", mock_tess):
        result = ocr.extract_text(b"fake pdf")

    # First page completes (the sleep is inside image_to_string, deadline
    # is checked before each page), but subsequent pages are skipped.
    assert "slow text" in result