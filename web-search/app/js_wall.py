"""Decide whether a plain-fetch result looks like a JS wall, bot challenge,
consent interstitial or a JS-rendered shell — i.e. only a real browser can
render it. Detection is conservative: normal pages must never trigger the
headless renderer, and known walls are caught by their marker phrases so the
answer does not depend on locale-specific text alone.
"""

import re

from app.fetch_website import FetchResult

_HTML_TYPES = {"text/html", "application/xhtml+xml"}

# Phrases that appear on interstitial and challenge pages rather than on real
# content. Kept deliberately narrow: a false positive costs a render, so only
# phrases that essentially never appear in ordinary prose are listed.
_WALL_MARKERS = (
    "checking your browser",
    "verifying your browser",
    "checking you are not a bot",
    "just a moment",
    "attention required",
    "verify you are human",
    "you have been blocked",
    "press here to redirect",
    "click here if you are not redirected",
    "enable javascript",
    "javascript is required",
    "requires javascript",
    "javascript is disabled",
    "you need to enable javascript",
    "before you continue to youtube",
    # Observed 2026-12-13: the Greek-locale YouTube consent wall (this host's
    # fetches land on the el-locale interstitial). The density rule below is
    # locale-independent and also catches it.
    "πριν συνεχίσετε",
)

_SCRIPT_STYLE = re.compile(r"<(script|style|noscript)\b[^>]*>.*?</\1\s*>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")

# A JS shell keeps most of its bytes in scripts; a real page's static text is a
# much larger share. Measured 2026-12-13: the YouTube consent interstitial is
# 580 KB of HTML with ~3 KB of static text (0.5%); Wikipedia and documentation
# pages sit at 10-25%.
_MIN_SHELL_BYTES = 50_000
_MAX_SHELL_TEXT = 4_000
_MAX_SHELL_RATIO = 0.02
# A 200 HTML page that is almost entirely scripts is a shell even when small.
# example.com (577 bytes, ~190 characters of text) stays above the text floor.
_MIN_TINY_BYTES = 1_500
_MAX_TINY_TEXT = 100


def _visible_text(html: str) -> str:
    return _TAG.sub(" ", _SCRIPT_STYLE.sub(" ", html))


def is_html(result: FetchResult) -> bool:
    media = result.media_type
    if media in _HTML_TYPES:
        return True
    return not media and result.text().lstrip()[:1] == "<"


def wall_reason(result: FetchResult) -> str | None:
    """The marker phrase this result shows, or None.

    Used both for detection and to re-check rendered output: a rendered JS page
    is still script-heavy, so only marker phrases (not the density rule) are
    meaningful after a render — a successfully rendered page does not contain
    challenge text.
    """
    low = result.text().lower()
    for marker in _WALL_MARKERS:
        if marker in low:
            return marker
    return None


def needs_render(result: FetchResult) -> str | None:
    """Why this plain-fetch result needs a browser, or None when plain fetch
    is enough. Markers first (known walls), then the tiny-body and shell-density
    heuristics for pages carrying no known marker."""
    if not is_html(result):
        return None
    marker = wall_reason(result)
    if marker:
        return f"bot-wall marker {marker!r}"
    text = result.text()
    html_len = len(text)
    visible = len(_visible_text(text))
    if html_len < _MIN_TINY_BYTES and visible < _MAX_TINY_TEXT:
        return "suspiciously short body with almost no text"
    if (
        html_len >= _MIN_SHELL_BYTES
        and visible < _MAX_SHELL_TEXT
        and visible < _MAX_SHELL_RATIO * html_len
    ):
        return "JS-rendered shell: too little static text"
    return None