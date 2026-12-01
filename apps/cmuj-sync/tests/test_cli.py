import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO

import openpyxl
import pytest
from cmuj_sources import Source

from cmuj_sync import cli as cli_module
from cmuj_sync.cli import main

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


class FakeRequest:
    def __init__(self, result):
        self._result = result

    def execute(self):
        return self._result


class FakeService:
    """Stand-in Calendar client recording inserts keyed by stable id."""

    def __init__(self, stored):
        self._stored = stored

    def events(self):
        return self._Events(self._stored)

    class _Events:
        def __init__(self, stored):
            self._stored = stored

        def list(self, calendarId, **kwargs):
            return FakeRequest({"items": []})

        def insert(self, calendarId, body):
            self._stored[body["extendedProperties"]["private"]["cmujStableId"]] = body
            return FakeRequest({"id": "x"})

        def patch(self, calendarId, eventId, body):
            raise AssertionError("no patch expected")


@pytest.fixture()
def payload():
    return rozpis_bytes()


@pytest.fixture()
def stub_url(payload):
    class StubHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join()


def sources(base_url):
    """Two current year-IV rozpis files, one year-V file, and one unparsable kind.

    The kalendarz entry points at an unreachable URL on purpose: the run must
    skip kinds without a parser before downloading anything.
    """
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


def test_run_dry_run_aggregates_same_year_sources(monkeypatch, capsys, stub_url):
    monkeypatch.setattr(cli_module, "list_sources", lambda: sources(stub_url))
    assert main(["run", "--year", "IV", "--group", "8A", "--dry-run"]) == 0
    assert "would upsert 4 events for group 8A" in capsys.readouterr().out


def test_run_rejects_unknown_year(monkeypatch, capsys):
    monkeypatch.setattr(
        cli_module, "list_sources", lambda: sources("https://example.invalid")
    )
    assert main(["run", "--year", "III", "--group", "8A"]) == 1
    err = capsys.readouterr().err
    assert "unknown year 'III'" in err
    assert "IV" in err


def test_run_rejects_unknown_group(monkeypatch, capsys):
    monkeypatch.setattr(
        cli_module, "list_sources", lambda: sources("https://example.invalid")
    )
    assert main(["run", "--year", "IV", "--group", "99"]) == 1
    assert "unknown group '99'" in capsys.readouterr().err


def test_run_accepts_dean_parent_group(monkeypatch, capsys, stub_url):
    monkeypatch.setattr(cli_module, "list_sources", lambda: sources(stub_url))
    assert main(["run", "--year", "IV", "--group", "8", "--dry-run"]) == 0
    assert "would upsert 0 events for group 8" in capsys.readouterr().out


def test_run_upserts_through_fake_service(monkeypatch, capsys, stub_url):
    import importlib

    push_module = importlib.import_module("gcal_push.push")
    stored = {}
    monkeypatch.setattr(
        push_module, "get_service", lambda config_dir=None: FakeService(stored)
    )
    monkeypatch.setattr(cli_module, "list_sources", lambda: sources(stub_url))
    assert main(["run", "--year", "IV", "--group", "8A"]) == 0
    assert len(stored) == 4
    assert "inserted=4" in capsys.readouterr().out
