"""HTTP fetch client (httpx) with address pinning, retries and classified errors.

Every request passes the URL guard, and the connection is pinned to the checked
address: the wire URL's host is rewritten to the resolved IP, the original Host
header is kept, and TLS still verifies the certificate against the original
hostname (the httpx equivalent of curl --resolve). A DNS rebinding between the
guard check and the connect therefore cannot swap in an internal address.

Failures are raised as FetchError subclasses with user-facing messages so
callers can tell timeout / blocked / rate-limited / not-found / server-error /
too-large apart instead of seeing one opaque failure.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
import time
from urllib.parse import urljoin, urlsplit

import httpx

from app.fetch_headers import FetchConfig, FetchHeaders
from app.url_guard import Target, UrlGuard, UrlRefused

_LOG = logging.getLogger("web_search")

# Retry backoff: waits grow exponentially between attempts and are capped, so
# one fetch call never sleeps longer than this. A longer Retry-After is
# reported to the caller instead of being waited out.
_BACKOFF_BASE = 1.0
_RETRY_WAIT_CAP = 10.0
# Bodies are read in chunks so oversized downloads abort early.
_CHUNK = 65_536


class FetchError(Exception):
    """Base class for fetch failures; the message is user-facing."""


class FetchTimeout(FetchError):
    pass


class FetchBlocked(FetchError):
    """The site refused the request (401/403 or another anti-bot rejection)."""


class FetchRateLimited(FetchError):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class FetchNotFound(FetchError):
    pass


class FetchServerError(FetchError):
    pass


class FetchTooLarge(FetchError):
    pass


@dataclass(frozen=True)
class FetchResult:
    url: str
    content_type: str
    body: bytes

    @property
    def media_type(self) -> str:
        return self.content_type.split(";", 1)[0].strip().lower()

    def text(self) -> str:
        charset = "utf-8"
        for param in self.content_type.split(";")[1:]:
            key, _, value = param.partition("=")
            if key.strip().lower() == "charset" and value.strip():
                charset = value.strip().strip("\"'")
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


class FetchWebsite(ABC):
    @abstractmethod
    def fetch(self, url: str, time_budget: float | None = None) -> FetchResult:
        """Fetch url. A time_budget (seconds) bounds the whole fetch, redirects included, and disables retries."""
        raise NotImplementedError


class HttpxFetchWebsite(FetchWebsite):
    """Follows redirects itself so every hop passes the URL guard and is
    pinned to the checked address. Timeout, 5xx and 429 responses are retried
    with backoff (honouring Retry-After) when no time_budget is given."""

    def __init__(
        self, headers: FetchHeaders, guard: UrlGuard, transport: httpx.BaseTransport | None = None
    ) -> None:
        self._headers = headers
        self._guard = guard
        # trust_env=False: no ambient proxy settings, so the address pinning
        # below is always honoured (a proxy would reconnect where the guard looked).
        self._transport = transport or httpx.HTTPTransport(trust_env=False)
        # The app logs one timing line per page read; httpx's own per-request
        # INFO line would duplicate it (with full URLs) at the default level.
        logging.getLogger("httpx").setLevel(logging.WARNING)

    def fetch(self, url: str, time_budget: float | None = None) -> FetchResult:
        config = self._headers.headers()
        deadline = None if time_budget is None else time.monotonic() + time_budget
        # The deadline bounds the whole fetch (redirects included), so it gets
        # one attempt per hop; retries only apply when no budget is given.
        retry = 0 if deadline is not None else config.retry
        current = url
        # A fresh client per call keeps fetches stateless (no cookie carry-over
        # between calls); the shared transport keeps connections pooled.
        client = httpx.Client(transport=self._transport, follow_redirects=False)
        for _hop in range(config.max_redirs + 1):
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining < 0.2:
                    raise FetchTimeout(f"timed out after {time_budget:g}s for {url}")
            status, content_type, body, location = self._hop_with_retries(
                current, config, client, deadline, retry
            )
            if 300 <= status < 400 and location:
                current = urljoin(current, location)
                continue
            return FetchResult(url=current, content_type=content_type, body=body)
        raise FetchError(f"too many redirects for {url}")

    def _hop_with_retries(
        self,
        url: str,
        config: FetchConfig,
        client: httpx.Client,
        deadline: float | None,
        retry: int,
    ) -> tuple[int, str, bytes, str]:
        for attempt in range(retry + 1):
            try:
                return self._attempt(url, config, client, deadline)
            except (FetchTimeout, FetchServerError, FetchRateLimited) as exc:
                if attempt >= retry:
                    raise
                wait = _retry_wait(exc, attempt)
                if wait is None:
                    raise
                _LOG.debug("retry %s in %.1fs after %s", url, wait, type(exc).__name__)
                time.sleep(wait)
        raise FetchError(f"fetch failed for {url}")  # pragma: no cover

    def _attempt(
        self, url: str, config: FetchConfig, client: httpx.Client, deadline: float | None
    ) -> tuple[int, str, bytes, str]:
        try:
            target = self._guard.check(url)
        except UrlRefused as exc:
            raise FetchError(str(exc)) from exc
        host = urlsplit(url).hostname or ""
        max_time = config.timeout_for(host) or config.max_time
        if deadline is not None:
            max_time = min(max_time, deadline - time.monotonic())
        wire_url, host_header = _pinned_url(url, target)
        request = client.build_request(
            "GET",
            wire_url,
            headers={
                "Host": host_header,
                "User-Agent": config.user_agent_for(host),
                "Accept": config.accept,
                "Accept-Language": config.accept_language,
            },
            timeout=httpx.Timeout(max_time),
            # TLS SNI and certificate verification stay on the original
            # hostname even though the wire URL connects to the pinned IP.
            extensions={"sni_hostname": host},
        )
        response = None
        try:
            response = client.send(request, stream=True)
            status = response.status_code
            content_type = response.headers.get("content-type") or ""
            location = response.headers.get("location") or ""
            if 300 <= status < 400 and location:
                return status, content_type, b"", location
            if status >= 400:
                raise _status_error(status, host, response.headers)
            declared = response.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > config.max_filesize:
                raise FetchTooLarge(_too_large_message(host, config.max_filesize))
            return status, content_type, self._read_body(response, host, config, deadline), ""
        except httpx.TimeoutException as exc:
            raise FetchTimeout(f"timed out after {max_time:g}s for {url}") from exc
        except httpx.HTTPError as exc:
            raise FetchError(f"request to {url} failed: {exc}") from exc
        finally:
            if response is not None:
                response.close()

    def _read_body(
        self, response: httpx.Response, host: str, config: FetchConfig, deadline: float | None
    ) -> bytes:
        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_bytes(_CHUNK):
            if deadline is not None and time.monotonic() >= deadline:
                raise FetchTimeout(f"timed out reading the response from {host}")
            total += len(chunk)
            if total > config.max_filesize:
                raise FetchTooLarge(_too_large_message(host, config.max_filesize))
            chunks.append(chunk)
        return b"".join(chunks)


def _pinned_url(url: str, target: Target) -> tuple[httpx.URL, str]:
    """Return (wire URL, Host header). When the guard pinned an address the wire
    URL connects to that IP, while the Host header keeps the original hostname;
    the caller passes the hostname as the TLS SNI, so the certificate is still
    verified against it (curl --resolve semantics)."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    default_port = 443 if parts.scheme == "https" else 80
    port = parts.port or default_port
    host_header = host if port == default_port else f"{host}:{port}"
    if target.address is None:
        return httpx.URL(url), host_header
    wire_host = f"[{target.address}]" if ":" in target.address else target.address
    return httpx.URL(url).copy_with(host=wire_host), host_header


def _status_error(status: int, host: str, headers: httpx.Headers) -> FetchError:
    if status == 429:
        retry_after = _retry_after_seconds(headers)
        if retry_after is not None:
            return FetchRateLimited(
                f"rate-limited by {host} (HTTP 429); retry after {retry_after:g}s", retry_after
            )
        return FetchRateLimited(f"rate-limited by {host} (HTTP 429)")
    if status in (401, 403):
        return FetchBlocked(
            f"blocked by {host} (HTTP {status}): the site refused this request "
            "(login wall, anti-bot protection or an IP block list)"
        )
    if status in (404, 410):
        return FetchNotFound(f"not found (HTTP {status}): {host} has no page at this URL")
    if status >= 500:
        return FetchServerError(f"server error (HTTP {status}) from {host}")
    # Other 4xx (e.g. 400/406 from anti-bot walls): the site refused the request.
    return FetchBlocked(f"rejected by {host} (HTTP {status}): the site refused this request")


def _too_large_message(host: str, max_filesize: int) -> str:
    return f"response from {host} exceeds the {max_filesize / 1_000_000:g} MB size limit"


def _retry_wait(exc: FetchError, attempt: int) -> float | None:
    """Seconds to wait before the next attempt, or None to give up now."""
    if isinstance(exc, FetchRateLimited) and exc.retry_after is not None:
        if exc.retry_after > _RETRY_WAIT_CAP:
            return None  # longer than the cap: report it instead of sleeping
        return max(0.0, exc.retry_after)
    return _BACKOFF_BASE * (2**attempt)


def _retry_after_seconds(headers: httpx.Headers) -> float | None:
    raw = (headers.get("retry-after") or "").strip()
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(raw)
    except (ValueError, TypeError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())