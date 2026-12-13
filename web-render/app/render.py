"""Headless Chromium rendering for the web-search fetch fallback.

One shared Chromium process, one fresh browser context per render, so cookies
and storage stay isolated between pages. Renders are serialized by a semaphore
(RENDER_CONCURRENCY) with a bounded queue (RENDER_MAX_QUEUE); every render is
capped by RENDER_TIMEOUT seconds. The URL guard checks every target before the
browser touches it, so private and link-local addresses are refused.

Consent interstitials are handled two ways: known consent domains get their
consent cookie pre-set (the browser then starts already consented), and any
page that still lands on a ``consent.*`` host gets a click-through of its
choice form. A wall that survives is reported as RenderConsent instead of being
returned as content.
"""

import asyncio
import logging
import os
from urllib.parse import urlsplit

from playwright.async_api import (
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from app.url_guard import AllowPrivateGuard, PublicOnlyGuard, UrlGuard, UrlRefused

_LOG = logging.getLogger("web_render")

# A real-browser user agent: the headless-shell default announces "HeadlessChrome",
# which some sites treat as a bot signal before any page JS runs.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Consent cookies for known consent walls, so the browser starts already
# consented instead of landing on the interstitial. Observed 2026-12-13:
# YouTube's EU consent wall (consent.youtube.com, reached by a redirect from
# any youtube.com URL) is skipped by SOCS=CAI over plain HTTP; the same cookie
# is pre-set here. Extend this table for other consent walls if needed.
_CONSENT_COOKIES = (
    ("youtube.com", "SOCS", "CAI"),
)


class RenderError(Exception):
    """Base class for render failures; the message is user-facing."""


class RenderTimeout(RenderError):
    pass


class RenderConsent(RenderError):
    """A consent wall stopped the render (the page is still on a consent host)."""


class RenderBlocked(RenderError):
    """The site refused the request or the navigation failed."""


class RenderTooLarge(RenderError):
    pass


class RenderBusy(RenderError):
    """The queue is full; the request was not started."""


def _is_consent_host(url: str) -> bool:
    return (urlsplit(url).hostname or "").lower().startswith("consent.")


def guard_from_env() -> UrlGuard:
    value = (os.environ.get("RENDER_ALLOW_PRIVATE") or "false").strip().lower()
    if value in {"1", "true", "yes"}:
        return AllowPrivateGuard()
    if value in {"0", "false", "no"}:
        return PublicOnlyGuard()
    raise SystemExit(f"Unknown RENDER_ALLOW_PRIVATE={value!r}; expected true or false")


def renderer_from_env() -> "Renderer":
    return Renderer(
        guard=guard_from_env(),
        timeout=float(os.environ.get("RENDER_TIMEOUT") or "40"),
        settle_ms=int(os.environ.get("RENDER_SETTLE_MS") or "2500"),
        max_html=int(os.environ.get("RENDER_MAX_HTML") or "8000000"),
        concurrency=max(1, int(os.environ.get("RENDER_CONCURRENCY") or "1")),
        max_queue=max(1, int(os.environ.get("RENDER_MAX_QUEUE") or "16")),
    )


class Renderer:
    def __init__(
        self,
        guard: UrlGuard,
        timeout: float,
        settle_ms: int,
        max_html: int,
        concurrency: int,
        max_queue: int,
    ) -> None:
        self._guard = guard
        self._timeout = timeout
        self._settle_ms = settle_ms
        self._max_html = max_html
        self._concurrency = concurrency
        self._max_queue = max_queue
        self._sem = asyncio.Semaphore(concurrency)
        self._pending = 0
        self._browser_lock = asyncio.Lock()
        self._pw = None
        self._browser = None

    async def start(self) -> None:
        """Launch the browser at startup so health and failures are visible."""
        await self._ensure_browser()
        _LOG.info(
            "headless chromium ready (concurrency=%d, timeout=%gs, settle=%dms)",
            self._concurrency,
            self._timeout,
            self._settle_ms,
        )

    async def stop(self) -> None:
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:  # a wedged browser must not block shutdown
                pass
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                pass

    def healthy(self) -> bool:
        return self._browser is not None and self._browser.is_connected()

    async def render(self, url: str, timeout: float | None = None) -> dict:
        """Guard-check url, queue it, render it. Returns {"url", "title", "html"}.

        A caller-supplied timeout can only lower the server cap. Raises
        UrlRefused for non-public targets and RenderError subclasses otherwise.
        """
        self._guard.check(url)  # UrlRefused propagates; the server maps it to 403
        limit = self._timeout if timeout is None else min(float(timeout), self._timeout)
        if limit <= 0:
            raise RenderError("render timeout must be positive")
        if self._pending >= self._max_queue:
            raise RenderBusy(f"renderer queue is full ({self._max_queue} waiting)")
        self._pending += 1
        try:
            async with self._sem:
                if self._pending > self._concurrency:
                    _LOG.debug("render queued (%d pending)", self._pending)
                try:
                    return await asyncio.wait_for(self._render_once(url), timeout=limit)
                except TimeoutError as exc:
                    raise RenderTimeout(f"rendering timed out after {limit:g}s") from exc
        finally:
            self._pending -= 1

    async def _render_once(self, url: str) -> dict:
        browser = await self._ensure_browser()
        context = await browser.new_context(user_agent=USER_AGENT)
        try:
            await self._preset_consent_cookies(context, url)
            page = await context.new_page()
            try:
                response = await page.goto(
                    url, wait_until="domcontentloaded", timeout=int(self._timeout * 1000)
                )
                status = response.status if response is not None else 0
                if status >= 400:
                    raise RenderBlocked(f"the page answered HTTP {status}")
                await self._pass_consent(page)
                # Settle: JS challenges and lazy content finish after load.
                await asyncio.sleep(self._settle_ms / 1000.0)
                html = await page.content()
                if len(html.encode("utf-8", errors="replace")) > self._max_html:
                    raise RenderTooLarge(
                        f"the rendered page exceeds the {self._max_html} byte limit"
                    )
                title = (await page.title() or "").strip()
                return {"url": page.url, "title": title, "html": html}
            except PlaywrightTimeoutError as exc:
                raise RenderTimeout(
                    f"the page did not finish loading within {self._timeout:g}s"
                ) from exc
            except PlaywrightError as exc:
                raise RenderBlocked(f"the browser could not load the page: {exc}") from exc
        finally:
            try:
                await asyncio.wait_for(context.close(), timeout=5)
            except Exception:
                # A wedged context is reclaimed when the browser is relaunched.
                pass

    async def _preset_consent_cookies(self, context, url: str) -> None:
        host = (urlsplit(url).hostname or "").lower()
        cookies = [
            {"name": name, "value": value, "domain": f".{suffix}", "path": "/"}
            for suffix, name, value in _CONSENT_COOKIES
            if host == suffix or host.endswith("." + suffix)
        ]
        if cookies:
            await context.add_cookies(cookies)

    async def _pass_consent(self, page) -> None:
        """Pass a consent interstitial by choosing (click or form submit).

        Consent walls are choice forms; any choice submits and continues to the
        requested page. If the page is still on a consent host afterwards, the
        wall survived and is reported instead of being returned as content.
        """
        if not _is_consent_host(page.url):
            return
        clicked = False
        try:
            await page.locator("form button:visible").first.click(timeout=5000)
            clicked = True
        except PlaywrightError:
            pass
        if not clicked:
            try:
                await page.locator('form input[type="submit"]:visible').first.click(timeout=3000)
                clicked = True
            except PlaywrightError:
                pass
        await self._wait_load(page)
        if _is_consent_host(page.url):
            # No usable control: submit the first form directly (its hidden
            # inputs carry the choice and the return URL).
            try:
                await page.evaluate("document.forms[0] && document.forms[0].submit()")
            except PlaywrightError:
                pass
            await self._wait_load(page)
        if _is_consent_host(page.url):
            raise RenderConsent("a consent wall stopped the render")

    async def _wait_load(self, page, timeout_ms: int = 10000) -> None:
        try:
            await page.wait_for_load_state("load", timeout=timeout_ms)
        except PlaywrightTimeoutError:
            pass

    async def _ensure_browser(self):
        async with self._browser_lock:
            if self._browser is not None and self._browser.is_connected():
                return self._browser
            if self._browser is not None:
                _LOG.warning("headless chromium died; relaunching")
            if self._pw is None:
                self._pw = await async_playwright().start()
            self._browser = await self._pw.chromium.launch(
                headless=True,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--disable-dev-shm-usage",
                ],
            )
            return self._browser