import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

import pytest

from cmuj_sources import FetchError, fetch, fetch_source, find_cached

BODY_V1 = b"first-version-bytes"
BODY_V2 = b"second-version-bytes"


class StubHandler(BaseHTTPRequestHandler):
    body = BODY_V1
    etag = '"v1"'
    seen_headers: ClassVar[list[dict[str, str]]] = []

    def do_GET(self):
        StubHandler.seen_headers.append(
            {
                "if-none-match": self.headers.get("If-None-Match") or "",
                "if-modified-since": self.headers.get("If-Modified-Since") or "",
            }
        )
        if self.path == "/missing.pdf":
            self.send_error(404)
            return
        if self.headers.get("If-None-Match") == StubHandler.etag:
            self.send_response(304)
            self.end_headers()
            return
        payload = StubHandler.body
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("ETag", StubHandler.etag)
        self.send_header("Last-Modified", "Mon, 30 Nov 2026 10:00:00 GMT")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture()
def stub():
    StubHandler.body = BODY_V1
    StubHandler.etag = '"v1"'
    StubHandler.seen_headers = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join()


def test_fetch_downloads_and_caches(stub, tmp_path):
    body = fetch(f"{stub}/IV-rok.pdf", cache_dir=tmp_path)
    assert body == BODY_V1
    assert list(tmp_path.iterdir()), "cache files must land in cache_dir"


def test_fetch_revalidates_with_etag(stub, tmp_path):
    assert fetch(f"{stub}/IV-rok.pdf", cache_dir=tmp_path) == BODY_V1
    assert fetch(f"{stub}/IV-rok.pdf", cache_dir=tmp_path) == BODY_V1
    assert StubHandler.seen_headers[-1]["if-none-match"] == '"v1"'


def test_fetch_picks_up_changed_version(stub, tmp_path):
    assert fetch(f"{stub}/IV-rok.pdf", cache_dir=tmp_path) == BODY_V1
    StubHandler.body = BODY_V2
    StubHandler.etag = '"v2"'
    assert fetch(f"{stub}/IV-rok.pdf", cache_dir=tmp_path) == BODY_V2


def test_fetch_failure_raises_with_url_and_status(stub, tmp_path, caplog):
    url = f"{stub}/missing.pdf"
    with caplog.at_level("ERROR"), pytest.raises(FetchError) as exc_info:
        fetch(url, cache_dir=tmp_path)
    assert exc_info.value.url == url
    assert exc_info.value.status == 404
    assert url in caplog.text and "404" in caplog.text


def test_fetch_connection_error_has_no_status(tmp_path):
    with pytest.raises(FetchError) as exc_info:
        fetch("http://127.0.0.1:1/unreachable.pdf", cache_dir=tmp_path)
    assert exc_info.value.status is None


def test_find_cached_locates_downloads_without_network(stub, tmp_path):
    url = f"{stub}/IV-rok.pdf"
    assert find_cached(url, cache_dir=tmp_path) is None
    fetch(url, cache_dir=tmp_path)
    cached = find_cached(url, cache_dir=tmp_path)
    assert cached is not None and cached.read_bytes() == BODY_V1


def test_fetch_source_resolves_registry_key(stub, tmp_path):
    registry = tmp_path / "sources.yaml"
    registry.write_text(
        "sources:\n"
        "  - key: year-IV\n"
        f"    url: {stub}/IV-rok.pdf\n"
        "    kind: rotation-matrix\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n',
        encoding="utf-8",
    )
    assert (
        fetch_source("year-IV", cache_dir=tmp_path, registry_path=registry) == BODY_V1
    )
