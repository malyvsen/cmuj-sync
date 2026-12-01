"""Cached downloading of pinned CMUJ files into data/raw/."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote as urlquote
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

from .registry import Source, get_source

logger = logging.getLogger(__name__)

DEFAULT_CACHE_DIR = Path("data/raw")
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


def fetch_source_bytes(
    key: str,
    *,
    registry_path: Path | None = None,
) -> tuple[Source, bytes]:
    """Download one registry source into memory without touching the disk cache."""
    source = get_source(key, registry_path)
    return source, fetch_url(source.url)


def fetch_url(url: str) -> bytes:
    """Download url into memory with no cache files or revalidation."""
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


def fetch_source(
    key: str,
    *,
    cache_dir: Path | None = None,
    registry_path: Path | None = None,
) -> bytes:
    """Download the pinned source registered under key."""
    return fetch(get_source(key, registry_path).url, cache_dir=cache_dir)


def fetch(url: str, *, cache_dir: Path | None = None) -> bytes:
    """Download url once, then serve it from the on-disk cache with revalidation."""
    directory = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE_DIR
    directory.mkdir(parents=True, exist_ok=True)
    target = _cache_path(url, directory)
    headers = {"User-Agent": USER_AGENT}
    headers.update(_revalidation_headers(target))
    try:
        with urlopen(Request(_quote_url(url), headers=headers), timeout=30) as response:
            body = response.read()
            target.write_bytes(body)
            _write_meta(
                target,
                url,
                response.headers.get("ETag"),
                response.headers.get("Last-Modified"),
            )
            return body
    except HTTPError as error:
        if error.code == 304 and target.exists():
            return target.read_bytes()
        logger.error("fetch failed: %s (HTTP %s)", url, error.code)
        raise FetchError(url, error.code) from error
    except URLError as error:
        logger.error("fetch failed: %s (%s)", url, error.reason)
        raise FetchError(url, None) from error


def find_cached(
    url: str,
    *,
    cache_dir: Path | None = None,
) -> Path | None:
    """Locate cached bytes for url without touching the network, if present."""
    directory = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE_DIR
    target = _cache_path(url, directory)
    return target if target.exists() else None


def _revalidation_headers(target: Path) -> dict[str, str]:
    try:
        meta = json.loads(target.with_name(target.name + ".meta.json").read_text())
    except OSError, ValueError:
        return {}
    headers: dict[str, str] = {}
    if isinstance(meta, dict):
        if meta.get("etag"):
            headers["If-None-Match"] = str(meta["etag"])
        if meta.get("last_modified"):
            headers["If-Modified-Since"] = str(meta["last_modified"])
    return headers


def _write_meta(
    target: Path, url: str, etag: str | None, last_modified: str | None
) -> None:
    target.with_name(target.name + ".meta.json").write_text(
        json.dumps({"url": url, "etag": etag, "last_modified": last_modified}),
        encoding="utf-8",
    )


def _cache_path(url: str, directory: Path) -> Path:
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    segment = urlsplit(url).path.rsplit("/", 1)[-1] or "download"
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", segment).strip("._")[:80] or "download"
    return directory / f"{digest}-{safe}"


def _quote_url(url: str) -> str:
    parts = urlsplit(url)
    path = urlquote(parts.path, safe="/%+")
    query = urlquote(parts.query, safe="=&%+")
    return urlunsplit((parts.scheme, parts.netloc, path, query, parts.fragment))
