"""Self-hosted OCR for scanned PDFs (no text layer).

Uses pdf2image (poppler) to render PDF pages to images and pytesseract
(Tesseract OCR engine) to extract text. Only invoked when pypdf finds no
text layer — text-layer PDFs never touch OCR. Gated by OCR_ENABLED env var;
web_search excerpts skip OCR entirely to keep search latency unaffected.

Dependencies: tesseract-ocr, tesseract-ocr-eng, tesseract-ocr-ell,
poppler-utils (system packages) and pytesseract, pdf2image (Python).
"""

import logging
import time

_LOG = logging.getLogger("web_search")

try:
    from pdf2image import convert_from_bytes
    import pytesseract
except ImportError:  # deps not installed (e.g. test env without tesseract)
    convert_from_bytes = None  # type: ignore[assignment]
    pytesseract = None  # type: ignore[assignment]

# Cap total OCR characters (mirrors _PDF_MAX_CHARS in web_search_tool).
_OCR_MAX_CHARS = 500_000


class OcrError(Exception):
    """OCR failed, timed out, or dependencies are not available."""


class OcrExtractor:
    """Extract text from scanned PDFs using Tesseract OCR.

    Renders PDF pages to images at the given DPI, then runs Tesseract on
    each page. Returns the concatenated text. Raises OcrError on failure.
    """

    def __init__(
        self,
        languages: str = "eng+ell",
        max_pages: int = 20,
        timeout: float = 60.0,
        dpi: int = 200,
    ) -> None:
        self._languages = languages
        self._max_pages = max_pages
        self._timeout = timeout
        self._dpi = dpi

    def extract_text(self, pdf_bytes: bytes, max_pages: int | None = None) -> str:
        """OCR the PDF and return extracted text.

        Renders up to *max_pages* (capped by the constructor's max_pages)
        pages at self._dpi, then OCRs each with Tesseract. Stops early on
        timeout or when the character cap is reached. Raises OcrError if
        dependencies are missing or rendering fails.
        """
        if convert_from_bytes is None or pytesseract is None:
            raise OcrError(
                "OCR dependencies not available: install pytesseract and "
                "pdf2image with tesseract-ocr and poppler-utils"
            )

        pages = min(max_pages or self._max_pages, self._max_pages)

        try:
            images = convert_from_bytes(
                pdf_bytes,
                dpi=self._dpi,
                first_page=1,
                last_page=pages,
            )
        except Exception as exc:
            raise OcrError(f"PDF rendering failed: {exc}") from exc

        if not images:
            return ""

        deadline = time.monotonic() + self._timeout
        parts: list[str] = []
        total = 0

        for i, image in enumerate(images):
            if time.monotonic() >= deadline:
                _LOG.warning("OCR timed out after %d/%d pages", i, len(images))
                break

            try:
                text = pytesseract.image_to_string(image, lang=self._languages)
            except Exception as exc:
                _LOG.warning("OCR failed on page %d: %s", i + 1, exc)
                continue

            parts.append(text)
            total += len(text)

            if total >= _OCR_MAX_CHARS:
                break

        return "\n\n".join(parts).strip()