import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

import pytest

from cmuj_sources import FetchError, fetch_source_bytes, fetch_url

BODY_V1 = b"first-version-bytes"


class StubHandler(BaseHTTPRequestHandler):
    body = BODY_V1
    seen_headers: ClassVar[list[dict[str, str]]] = []

    def do_GET(self):
        StubHandler.seen_headers.append(
            {
                "user-agent": self.headers.get("User-Agent") or "",
            }
        )
        if self.path == "/missing.pdf":
            self.send_error(404)
            return
        payload = StubHandler.body
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture()
def stub():
    StubHandler.body = BODY_V1
    StubHandler.seen_headers = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join()


def test_fetch_url_downloads_bytes(stub):
    assert fetch_url(f"{stub}/IV-rok.pdf") == BODY_V1
    assert StubHandler.seen_headers[-1]["user-agent"] == "cmuj-sync"


def test_fetch_url_failure_raises_with_url_and_status(stub, caplog):
    url = f"{stub}/missing.pdf"
    with caplog.at_level("ERROR"), pytest.raises(FetchError) as exc_info:
        fetch_url(url)
    assert exc_info.value.url == url
    assert exc_info.value.status == 404
    assert url in caplog.text and "404" in caplog.text


def test_fetch_url_connection_error_has_no_status():
    with pytest.raises(FetchError) as exc_info:
        fetch_url("http://127.0.0.1:1/unreachable.pdf")
    assert exc_info.value.status is None


def test_fetch_source_bytes_resolves_registry_key(stub, tmp_path):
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
    source, body = fetch_source_bytes("year-IV", registry_path=registry)
    assert source.key == "year-IV"
    assert body == BODY_V1
