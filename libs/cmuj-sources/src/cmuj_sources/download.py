"""In-memory downloading of pinned CMUJ files."""

from __future__ import annotations

import logging
from urllib.error import HTTPError, URLError
from urllib.parse import quote as urlquote
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "cmuj-sync"


class FetchError(Exception):
    """A download failed; url and HTTP status (None when no response arrived)."""

    def __init__(self, url: str, status: int | None, message: str = "") -> None:
        if not message:
            detail = f"HTTP {status}" if status is not None else "no response"
            message = f"fetch failed: {url} ({detail})"
        super().__init__(message)
        self.url = url
        self.status = status


def fetch_url(url: str) -> bytes:
    """Download url into memory."""
    try:
        with urlopen(
            Request(_quote_url(url), headers={"User-Agent": USER_AGENT}), timeout=30
        ) as response:
            return response.read()
    except HTTPError as error:
        logger.error("fetch failed: %s (HTTP %s)", url, error.code)
        raise FetchError(url, error.code) from error
    except URLError as error:
        logger.error("fetch failed: %s (%s)", url, error.reason)
        raise FetchError(url, None) from error


def _quote_url(url: str) -> str:
    parts = urlsplit(url)
    path = urlquote(parts.path, safe="/%+")
    query = urlquote(parts.query, safe="=&%+")
    return urlunsplit((parts.scheme, parts.netloc, path, query, parts.fragment))
