import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

import pytest

from cmuj_sources import FetchError, fetch_url

BODY = b"first-version-bytes"


class StubHandler(BaseHTTPRequestHandler):
    body = BODY
    seen_user_agents: ClassVar[list[str]] = []

    def do_GET(self):
        StubHandler.seen_user_agents.append(self.headers.get("User-Agent") or "")
        if self.path == "/missing.pdf":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(StubHandler.body)))
        self.end_headers()
        self.wfile.write(StubHandler.body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture()
def stub():
    StubHandler.body = BODY
    StubHandler.seen_user_agents = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join()


def test_fetch_url_downloads_bytes(stub):
    assert fetch_url(f"{stub}/IV-rok.pdf") == BODY
    assert StubHandler.seen_user_agents[-1] == "cmuj-sync"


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
