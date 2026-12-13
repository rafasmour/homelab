"""Client for the self-hosted headless renderer (the web-render stack).

fetch_url calls this only when detection says the plain-fetch result is a JS
wall, bot challenge or JS-rendered shell; web_search excerpts never do. Every
renderer failure is mapped to a classified fetch error, so callers see a reason
instead of a stack.
"""

import httpx

from app.fetch_website import (
    FetchBlocked,
    FetchError,
    FetchResult,
    FetchServerError,
    FetchTimeout,
    FetchTooLarge,
)


class RenderClient:
    def __init__(
        self,
        base_url: str,
        token: str = "",
        timeout: float = 40.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout
        # trust_env=False: the renderer is an internal Docker service; ambient
        # proxy settings must not reroute it.
        self._client = httpx.Client(
            transport=transport or httpx.HTTPTransport(trust_env=False),
            timeout=httpx.Timeout(timeout + 5.0),
        )

    def render(self, url: str, timeout: float | None = None) -> FetchResult:
        """Render url in the headless browser. A caller timeout can only lower
        the server cap. Raises FetchError subclasses on any failure."""
        payload: dict = {"url": url}
        if timeout:
            payload["timeout"] = min(float(timeout), self._timeout)
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else {}
        try:
            response = self._client.post(f"{self._base}/render", json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise FetchError(
                f"headless renderer unreachable at {self._base}: {exc} — the page needs "
                "JavaScript, but the renderer could not be reached"
            ) from exc
        return self._to_result(response, url)

    def _to_result(self, response: httpx.Response, url: str) -> FetchResult:
        status = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        message = str(body.get("error") or f"HTTP {status}").strip()
        kind = str(body.get("kind") or "")
        if status == 200:
            html = body.get("html")
            if not isinstance(html, str) or not html.strip():
                raise FetchError(f"headless renderer returned no HTML for {url}")
            final = body.get("url")
            if not isinstance(final, str) or not final:
                final = url
            return FetchResult(url=final, content_type="text/html; charset=utf-8", body=html.encode("utf-8"))
        if kind == "refused" or status == 403:
            raise FetchError(f"headless renderer refused {url}: {message}")
        if kind == "timeout" or status == 504:
            raise FetchTimeout(f"headless rendering timed out for {url}: {message}")
        if kind in ("consent", "blocked") or status == 422:
            raise FetchBlocked(f"blocked by anti-bot: {url} — {message}")
        if kind == "too-large" or status == 413:
            raise FetchTooLarge(f"rendered page from {url} exceeds the renderer size limit: {message}")
        if kind == "busy" or status == 429:
            raise FetchError(f"headless renderer is busy: {message}")
        if status >= 500:
            raise FetchServerError(f"headless renderer failed for {url}: {message}")
        raise FetchError(f"headless renderer failed for {url}: {message}")