from abc import ABC, abstractmethod
from dataclasses import dataclass
import json
import os
import socket
from typing import Optional
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def _detect_container_ip() -> str:
    # Best-effort address of this container: Docker writes the container IP
    # into /etc/hosts, so the hostname lookup resolves it; fall back to the
    # UDP connect trick (no packet is actually sent), then to loopback.
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 53))
            return probe.getsockname()[0]
        finally:
            probe.close()
    except OSError:
        return "127.0.0.1"


# X-Real-IP sent on every SearXNG search request. SearXNG's ProxyFix
# middleware (searx/botdetection/trusted_proxies.py) logs "X-Forwarded-For
# nor X-Real-IP header is set!" once per process when a request carries
# neither header. There is no end-user IP behind this MCP server (Hermes is
# the client), so the container's own address is the honest peer value and
# clears the warning at the source. Computed once at module import.
SEARXNG_REAL_IP = _detect_container_ip()


@dataclass(frozen=True)
class SearchHit:
    title: str
    url: str
    snippet: str = ""


class SearchEngine(ABC):
    @abstractmethod
    def query(self, search: str, n: int, language: Optional[str] = None) -> list[SearchHit]:
        raise NotImplementedError


class SearxngSearchEngine(SearchEngine):
    def __init__(self, base_url: Optional[str] = None) -> None:
        self._base_url = (base_url or os.environ.get("SEARXNG_URL") or "http://searxng:8080").rstrip("/")
        # SearXNG waits for its slowest selected engine up to this many seconds
        # (capped by its outgoing.max_request_timeout), then answers with what it has.
        self._timeout_limit = float(os.environ.get("SEARXNG_TIMEOUT_LIMIT") or "12")
        self._engines = (os.environ.get("SEARXNG_ENGINES") or "").strip()
        self._categories = (os.environ.get("SEARXNG_CATEGORIES") or "").strip()
        # Search language sent on every query. Empty lets SearXNG apply its own
        # default (search.default_lang in settings.yml); a per-call language
        # override wins over this default.
        self._language = (os.environ.get("SEARCH_DEFAULT_LANGUAGE") or "").strip()
        # SearXNG merges URL parameters into the request's preferences, so
        # disabled_engines turns engines off for these queries only. Its keys
        # are "<engine>__<category>"; unknown names are ignored.
        categories = [c.strip() for c in self._categories.split(",") if c.strip()] or ["general"]
        self._disabled = ",".join(
            f"{name}__{category}"
            for name in (n.strip() for n in (os.environ.get("SEARXNG_DISABLED_ENGINES") or "").split(","))
            if name
            for category in dict.fromkeys(categories + ["web"])
        )

    def query(self, search: str, n: int, language: Optional[str] = None) -> list[SearchHit]:
        if n < 1:
            return []
        params: dict[str, str] = {"q": search, "format": "json"}
        lang = (language or self._language or "").strip()
        if lang:
            params["language"] = lang
        if self._timeout_limit > 0:
            params["timeout_limit"] = f"{self._timeout_limit:g}"
        if self._engines:
            params["engines"] = self._engines
        if self._categories:
            params["categories"] = self._categories
        if self._disabled:
            params["disabled_engines"] = self._disabled
        request = Request(
            f"{self._base_url}/search?{urlencode(params)}",
            headers={
                "Accept": "application/json",
                "User-Agent": "web-search-mcp",
                # Our own container address as the peer IP (see SEARXNG_REAL_IP
                # above): clears SearXNG's ProxyFix "X-Forwarded-For nor
                # X-Real-IP header is set!" warning. Search requests only.
                "X-Real-IP": SEARXNG_REAL_IP,
            },
        )
        timeout = self._timeout_limit + 5 if self._timeout_limit > 0 else 20
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.load(response)
        except (URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            raise RuntimeError(f"SearXNG query failed: {exc}") from exc

        hits: list[SearchHit] = []
        for item in payload.get("results") or []:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            if not isinstance(url, str) or not url.startswith(("http://", "https://")):
                continue
            title = item.get("title") if isinstance(item.get("title"), str) else url
            snippet = item.get("content") if isinstance(item.get("content"), str) else ""
            hits.append(SearchHit(title=title.strip() or url, url=url, snippet=snippet.strip()))
            if len(hits) >= n:
                break
        return hits