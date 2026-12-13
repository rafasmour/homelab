import os

from app.extract_main import ExtractMainContent, TrafilaturaMainContent
from app.fetch_headers import CurlRecommendedHeaders, FetchHeaders
from app.fetch_website import FetchWebsite, HttpxFetchWebsite
from app.html_to_markdown import HTMLToMarkdown, MarkdownifyHtmlToMarkdown
from app.ocr import OcrExtractor
from app.render_client import RenderClient
from app.search_engine import SearchEngine, SearxngSearchEngine
from app.url_guard import AllowPrivateGuard, PublicOnlyGuard, UrlGuard
from app.web_search_tool import FetchUrlTool, PageReader, WebSearchTool, WebTools

_HEADERS: dict[str, type[FetchHeaders]] = {
    "curl_recommended": CurlRecommendedHeaders,
}
_FETCHERS: dict[str, type[FetchWebsite]] = {
    "httpx": HttpxFetchWebsite,
    # Legacy selector: existing .env files still say curl, but the subprocess
    # curl client is gone — the name now selects the httpx client.
    "curl": HttpxFetchWebsite,
}
_ENGINES: dict[str, type[SearchEngine]] = {
    "searxng": SearxngSearchEngine,
}
_EXTRACTORS: dict[str, type[ExtractMainContent]] = {
    "trafilatura": TrafilaturaMainContent,
}
_MARKDOWNERS: dict[str, type[HTMLToMarkdown]] = {
    "markdownify": MarkdownifyHtmlToMarkdown,
}


def _select(env_name: str, default: str, table: dict) -> type:
    key = os.environ.get(env_name) or default
    try:
        return table[key]
    except KeyError:
        expected = ", ".join(sorted(table))
        raise SystemExit(f"Unknown {env_name}={key!r}; expected {expected}") from None


def _guard_from_env() -> UrlGuard:
    value = (os.environ.get("FETCH_ALLOW_PRIVATE") or "false").strip().lower()
    if value in {"1", "true", "yes"}:
        return AllowPrivateGuard()
    if value in {"0", "false", "no"}:
        return PublicOnlyGuard()
    raise SystemExit(f"Unknown FETCH_ALLOW_PRIVATE={value!r}; expected true or false")


def _renderer_from_env() -> RenderClient | None:
    """Headless-render fallback for fetch_url (web-render stack). Detection-
    gated: only JS walls reach the renderer; normal pages never do."""
    value = (os.environ.get("WEB_RENDER_ENABLED") or "true").strip().lower()
    if value in {"1", "true", "yes"}:
        return RenderClient(
            base_url=os.environ.get("WEB_RENDER_URL") or "http://web-render:8080",
            token=os.environ.get("WEB_RENDER_TOKEN") or "",
            timeout=float(os.environ.get("WEB_RENDER_TIMEOUT") or "40"),
        )
    if value in {"0", "false", "no"}:
        return None
    raise SystemExit(f"Unknown WEB_RENDER_ENABLED={value!r}; expected true or false")


def _ocr_from_env() -> OcrExtractor | None:
    """OCR extractor for scanned PDFs (no text layer). Gated by OCR_ENABLED;
    only fetch_url triggers OCR, web_search excerpts skip it entirely."""
    value = (os.environ.get("OCR_ENABLED") or "true").strip().lower()
    if value in {"1", "true", "yes"}:
        return OcrExtractor(
            languages=os.environ.get("OCR_LANG") or "eng+ell",
            max_pages=int(os.environ.get("OCR_MAX_PAGES") or "20"),
            timeout=float(os.environ.get("OCR_TIMEOUT") or "60"),
        )
    if value in {"0", "false", "no"}:
        return None
    raise SystemExit(f"Unknown OCR_ENABLED={value!r}; expected true or false")


def build_from_env() -> WebTools:
    headers = _select("FETCH_HEADERS", "curl_recommended", _HEADERS)()
    fetcher = _select("FETCH_WEBSITE", "httpx", _FETCHERS)(headers, _guard_from_env())
    engine = _select("SEARCH_ENGINE", "searxng", _ENGINES)()
    extractor = _select("EXTRACT_MAIN_CONTENT", "trafilatura", _EXTRACTORS)()
    markdown = _select("HTML_TO_MARKDOWN", "markdownify", _MARKDOWNERS)()
    reader = PageReader(
        fetcher, extractor, markdown,
        renderer=_renderer_from_env(),
        ocr=_ocr_from_env(),
    )
    return WebTools(search=WebSearchTool(engine, reader), fetch=FetchUrlTool(reader))
