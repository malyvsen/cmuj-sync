"""In-memory downloading of pinned CMUJ files."""

from __future__ import annotations

import logging
from pathlib import Path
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
    """Download url into memory, or read a repo-root-relative file: URL."""
    if url.startswith("file:"):
        return _read_local_file(url)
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


def _read_local_file(url: str) -> bytes:
    """Read a file: URL relative to the repo root, constrained under data/.

    Missing files raise FileNotFoundError naming the path, so fresh clones
    only fail when a query actually selects the local source. Anything
    outside data/ is a loud ValueError instead.
    """
    relative = url[len("file:") :]
    root = _repo_root()
    target = (root / relative).resolve()
    base = (root / "data").resolve()
    if target != base and base not in target.parents:
        raise ValueError(f"file: URL escapes the data/ folder: {url!r}")
    try:
        return target.read_bytes()
    except FileNotFoundError:
        logger.error("local file missing: %s", target)
        raise FileNotFoundError(f"local file missing: {target}") from None


def _repo_root() -> Path:
    """Innermost checkout root above this file, failing fast outside one."""
    for parent in Path(__file__).resolve().parents:
        if (parent / ".git").exists():
            return parent
    raise FileNotFoundError("cannot resolve file: URL outside a git checkout")


def _quote_url(url: str) -> str:
    parts = urlsplit(url)
    path = urlquote(parts.path, safe="/%+")
    query = urlquote(parts.query, safe="=&%+")
    return urlunsplit((parts.scheme, parts.netloc, path, query, parts.fragment))
