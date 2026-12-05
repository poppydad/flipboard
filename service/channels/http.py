"""
Shared outbound HTTP helper for channels that call an external API.

Explicitly pins certifi's CA bundle rather than relying on the host
Python's default SSL trust store — some environments (notably
python.org-installed Python on macOS) don't have that wired to the
system keychain the way `curl` is, and fail with
CERTIFICATE_VERIFY_FAILED even though the same URL works fine outside
Python. Pinning certifi works the same way everywhere, including
whatever Python ends up on the Pi.
"""
from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

import certifi

_SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


def get_json(url: str, **params: object) -> dict | list | None:
    """GETs a URL (optionally with query params) and returns parsed JSON,
    or None on any network/parse failure — channels are expected to treat
    that as "nothing to post this cycle," not crash the scheduler."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(url, timeout=10, context=_SSL_CONTEXT) as resp:
            return json.load(resp)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return None


# Some feed hosts (TheFreeDictionary, notably) answer 403 to urllib's default
# "Python-urllib/x.y" agent while serving the identical URL to anything that
# names itself. Being identifiable is also just polite for an hourly poll.
_USER_AGENT = "flipboard/1.0 (home display; hourly feed poll)"


def get_text(url: str) -> str | None:
    """GETs a URL and returns the body as text, or None on any failure —
    the same "nothing to post this cycle" contract as `get_json`, for feeds
    that are XML rather than JSON."""
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=10, context=_SSL_CONTEXT) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None
