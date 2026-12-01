from io import BytesIO
from typing import ClassVar

import openpyxl
import pytest
from cmuj_sources import Source

from cmuj_sync import cli as cli_module
from cmuj_sync.cli import default_key, main

GROUPS = ("8A", "8B", "8C", "11A", "11B", "11C")


def rozpis_bytes():
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append([2026, None, None, "Miejsce", *GROUPS, "Temat seminarium"])
    sheet.append(
        ["02.10 (pt)", "8.30-10.00", "Seminarium", "NSSU1", *["A. Nowak"] * 6, "Temat"]
    )
    sheet.append(
        [
            "05.10 (pon)",
            "8.30-10.00",
            "Ćwiczenia",
            None,
            "J. Kowalski (B3)",
            None,
            None,
            None,
            None,
            None,
            None,
        ]
    )
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


@pytest.fixture()
def rozpis_file(tmp_path):
    path = tmp_path / "rozpis.xlsx"
    path.write_bytes(rozpis_bytes())
    return path


def test_parse_lists_group_events(rozpis_file, capsys):
    assert (
        main(
            [
                "parse",
                "--source",
                "neurology",
                "--group",
                "8A",
                "--file",
                str(rozpis_file),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Neurologia seminarium: Temat" in out
    assert "2 events for group 8A" in out


def test_parse_rejects_unknown_group(rozpis_file, capsys):
    assert (
        main(
            [
                "parse",
                "--source",
                "neurology",
                "--group",
                "99",
                "--file",
                str(rozpis_file),
            ]
        )
        == 1
    )
    assert "unknown group '99'" in capsys.readouterr().err


def test_parse_accepts_dean_parent_group(rozpis_file, capsys):
    assert (
        main(
            [
                "parse",
                "--source",
                "neurology",
                "--group",
                "8",
                "--file",
                str(rozpis_file),
            ]
        )
        == 0
    )
    assert "0 events for group 8" in capsys.readouterr().out


def test_default_key_follows_current_marker(monkeypatch):
    old = Source(
        key="year-IV-2026-2027",
        url="https://example.test/old.pdf",
        kind="rotation-matrix",
        academic_year="2026/2027",
        year="IV",
    )
    new = Source(
        key="year-IV-2027-2028",
        url="https://example.test/new.pdf",
        kind="rotation-matrix",
        academic_year="2027/2028",
        year="IV",
        current=True,
    )
    monkeypatch.setattr(cli_module, "list_sources", lambda: [old, new])
    assert default_key("harmonogram") == "year-IV-2027-2028"


def test_default_key_rejects_missing_marker(monkeypatch):
    source = Source(
        key="year-IV-2026-2027",
        url="https://example.test/old.pdf",
        kind="rotation-matrix",
        academic_year="2026/2027",
        year="IV",
    )
    monkeypatch.setattr(cli_module, "list_sources", lambda: [source])
    with pytest.raises(ValueError, match="exactly one current"):
        default_key("harmonogram")


def test_parse_without_cache_or_file_errors(tmp_path, capsys):
    assert (
        main(
            [
                "parse",
                "--source",
                "neurology",
                "--group",
                "8A",
                "--cache-dir",
                str(tmp_path),
            ]
        )
        == 1
    )
    assert "run `cmuj-sync fetch` first" in capsys.readouterr().err


def test_push_dry_run_reports_without_touching_calendar(rozpis_file, capsys):
    assert (
        main(
            [
                "push",
                "--source",
                "neurology",
                "--group",
                "8A",
                "--file",
                str(rozpis_file),
                "--dry-run",
            ]
        )
        == 0
    )
    assert "would upsert 2 events for group 8A" in capsys.readouterr().out


def test_push_upserts_through_fake_service(rozpis_file, monkeypatch, capsys):
    import importlib

    push_module = importlib.import_module("gcal_push.push")
    monkeypatch.setattr(
        push_module, "get_service", lambda config_dir=None: FakeService()
    )
    stored: dict = {}

    class FakeEvents:
        def list(self, calendarId, privateExtendedProperty=None, **kwargs):
            return FakeRequest({"items": []})

        def insert(self, calendarId, body):
            stored[body["extendedProperties"]["private"]["cmujStableId"]] = body
            return FakeRequest({"id": "x"})

        def patch(self, calendarId, eventId, body):
            raise AssertionError("no patch expected")

    class FakeService:
        def events(self):
            return FakeEvents()

    assert (
        main(
            [
                "push",
                "--source",
                "neurology",
                "--group",
                "8A",
                "--file",
                str(rozpis_file),
            ]
        )
        == 0
    )
    assert len(stored) == 2
    assert "inserted=2" in capsys.readouterr().out


class FakeRequest:
    def __init__(self, result):
        self._result = result

    def execute(self):
        return self._result


def _run_stub_server(payload):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class RunStubHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), RunStubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _run_sources(base_url):
    return [
        Source(
            key="neuro-a",
            url=f"{base_url}/a.xlsx",
            kind="neurology-rozpis",
            academic_year="2026/2027",
            year="IV",
            groups=GROUPS,
            current=True,
        ),
        Source(
            key="neuro-b",
            url=f"{base_url}/b.xlsx",
            kind="neurology-rozpis",
            academic_year="2026/2027",
            year="IV",
            groups=GROUPS,
            current=True,
        ),
        Source(
            key="neuro-v",
            url=f"{base_url}/v.xlsx",
            kind="neurology-rozpis",
            academic_year="2026/2027",
            year="V",
            groups=GROUPS,
            current=True,
        ),
        Source(
            key="kalendarz-iv",
            url="https://example.invalid/kalendarz.pdf",
            kind="kalendarz",
            academic_year="2026/2027",
            year="IV",
            current=True,
            groups=(),
        ),
    ]


def test_run_dry_run_aggregates_same_year_sources(monkeypatch, capsys):
    payload = rozpis_bytes()
    server, thread = _run_stub_server(payload)
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr(cli_module, "list_sources", lambda: _run_sources(base_url))
        assert main(["run", "--year", "IV", "--group", "8A", "--dry-run"]) == 0
        assert "would upsert 4 events for group 8A" in capsys.readouterr().out
    finally:
        server.shutdown()
        thread.join()


def test_run_rejects_unknown_year(monkeypatch, capsys):
    payload = rozpis_bytes()
    server, thread = _run_stub_server(payload)
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr(cli_module, "list_sources", lambda: _run_sources(base_url))
        assert main(["run", "--year", "III", "--group", "8A"]) == 1
        err = capsys.readouterr().err
        assert "unknown year 'III'" in err
        assert "IV" in err
    finally:
        server.shutdown()
        thread.join()


def test_run_rejects_unknown_group(monkeypatch, capsys):
    payload = rozpis_bytes()
    server, thread = _run_stub_server(payload)
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr(cli_module, "list_sources", lambda: _run_sources(base_url))
        assert main(["run", "--year", "IV", "--group", "99"]) == 1
        assert "unknown group '99'" in capsys.readouterr().err
    finally:
        server.shutdown()
        thread.join()


def test_run_upserts_through_fake_service(monkeypatch, capsys):
    import importlib

    push_module = importlib.import_module("gcal_push.push")
    monkeypatch.setattr(
        push_module, "get_service", lambda config_dir=None: _RunFakeService()
    )
    payload = rozpis_bytes()
    server, thread = _run_stub_server(payload)
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr(cli_module, "list_sources", lambda: _run_sources(base_url))
        assert main(["run", "--year", "IV", "--group", "8A"]) == 0
        assert len(_RunFakeService.stored) == 4
        assert "inserted=4" in capsys.readouterr().out
    finally:
        server.shutdown()
        thread.join()


class _RunFakeService:
    stored: ClassVar[dict] = {}

    def __init__(self):
        type(self).stored = {}

    def events(self):
        return self._Events()

    class _Events:
        def list(self, calendarId, **kwargs):
            return FakeRequest({"items": []})

        def insert(self, calendarId, body):
            _RunFakeService.stored[
                body["extendedProperties"]["private"]["cmujStableId"]
            ] = body
            return FakeRequest({"id": "x"})

        def patch(self, calendarId, eventId, body):
            raise AssertionError("no patch expected")
