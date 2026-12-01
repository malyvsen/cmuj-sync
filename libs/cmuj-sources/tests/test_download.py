import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

import pytest

import cmuj_sources.download as download_module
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


def test_fetch_file_url_reads_repo_relative_bytes(monkeypatch, tmp_path):
    target = tmp_path / "data" / "2026-2027" / "neurologia"
    target.mkdir(parents=True)
    (target / "rozpis-wl-1-2.xlsx").write_bytes(BODY)
    monkeypatch.setattr(download_module, "_repo_root", lambda: tmp_path)
    assert fetch_url("file:data/2026-2027/neurologia/rozpis-wl-1-2.xlsx") == BODY


def test_fetch_file_url_missing_names_the_path(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(download_module, "_repo_root", lambda: tmp_path)
    url = "file:data/2026-2027/neurologia/rozpis-wl-1-2.xlsx"
    with caplog.at_level("ERROR"), pytest.raises(FileNotFoundError) as exc_info:
        fetch_url(url)
    assert "rozpis-wl-1-2.xlsx" in str(exc_info.value)


def test_fetch_file_url_escape_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(download_module, "_repo_root", lambda: tmp_path)
    with pytest.raises(ValueError, match="escapes"):
        fetch_url("file:data/../../secret.xlsx")
