import importlib
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO

import openpyxl
import pytest
from calendar_types import WARSAW_TZ, Event, SourceRef
from cmuj_sources import Source

from cmuj_sync import cli as cli_module
from cmuj_sync.cli import main
from cmuj_sync.student_config import StudentConfig

GROUPS = ("8A", "8B", "8C", "11A", "11B", "11C")

FIXED_NOW = datetime(2026, 9, 1, 12, 0, tzinfo=WARSAW_TZ)


@pytest.fixture(autouse=True)
def pinned_now(monkeypatch):
    monkeypatch.setattr(cli_module, "warsaw_now", lambda: FIXED_NOW)


def stub_student(monkeypatch, year, group, interna_subgroup=None):
    monkeypatch.setattr(
        cli_module,
        "load_student_config",
        lambda path=None: StudentConfig(
            year=year, group=group, interna_subgroup=interna_subgroup
        ),
    )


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

    def __init__(self, stored, calendar_pages=None):
        self._stored = stored
        self.calendar_pages: list[list[dict]] = (
            calendar_pages
            if calendar_pages is not None
            else [[{"id": "cmuj-id", "summary": "CMUJ"}]]
        )
        self.calls: list[str] = []
        self.calendar_inserts: list[dict] = []
        self.used_calendar_ids: list[str] = []

    def events(self):
        return self._Events(self)

    def calendarList(self):
        service = self

        class _List:
            def list(self, maxResults=250, fields=None, pageToken=None):
                service.calls.append("calendarList.list")
                index = int(pageToken) if pageToken else 0
                items = (
                    service.calendar_pages[index]
                    if index < len(service.calendar_pages)
                    else []
                )
                result: dict = {"items": items}
                if index + 1 < len(service.calendar_pages):
                    result["nextPageToken"] = str(index + 1)
                return FakeRequest(result)

        return _List()

    def calendars(self):
        service = self

        class _Calendars:
            def insert(self, body):
                service.calls.append("calendars.insert")
                service.calendar_inserts.append(body)
                return FakeRequest({"id": "cal-1", **body})

        return _Calendars()

    class _Events:
        def __init__(self, service):
            self._service = service
            self._stored = service._stored

        def list(self, calendarId, timeMin=None, **kwargs):
            self._service.used_calendar_ids.append(calendarId)
            return FakeRequest({"items": []})

        def insert(self, calendarId, body):
            self._service.used_calendar_ids.append(calendarId)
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
    stub_student(monkeypatch, "IV", "8A")
    assert main(["run", "--dry-run"]) == 0
    assert "would upsert 4 events for group 8A" in capsys.readouterr().out


def test_run_rejects_unknown_year(monkeypatch, capsys):
    monkeypatch.setattr(
        cli_module, "list_sources", lambda: sources("https://example.invalid")
    )
    stub_student(monkeypatch, "III", "8A")
    assert main(["run"]) == 1
    err = capsys.readouterr().err
    assert "unknown year 'III'" in err
    assert "IV" in err


def test_run_rejects_unknown_group(monkeypatch, capsys):
    monkeypatch.setattr(
        cli_module, "list_sources", lambda: sources("https://example.invalid")
    )
    stub_student(monkeypatch, "IV", "99")
    assert main(["run"]) == 1
    err = capsys.readouterr().err
    assert "unknown group '99'" in err
    assert "for year 'IV'" in err


def test_run_skips_non_covering_sources(monkeypatch, capsys):
    matrix = Source(
        key="matrix-iv",
        url="https://example.invalid/matrix.pdf",
        kind="rotation-matrix",
        academic_year="2026/2027",
        year="IV",
        groups=(),
        current=True,
    )
    rozpis = Source(
        key="neuro-wl-8-11",
        url="https://example.invalid/rozpis.xlsx",
        kind="neurology-rozpis",
        academic_year="2026/2027",
        year="IV",
        groups=GROUPS,
        current=True,
    )
    monkeypatch.setattr(cli_module, "list_sources", lambda: [matrix, rozpis])
    fetched: list[str] = []
    monkeypatch.setattr(
        cli_module, "fetch_url", lambda url: fetched.append(url) or b"matrix"
    )
    event = Event(
        title="Neurologia (blok 2)",
        start=datetime(2026, 12, 1, 8, 0, tzinfo=WARSAW_TZ),
        end=datetime(2026, 12, 1, 13, 30, tzinfo=WARSAW_TZ),
        source_ref=SourceRef(url=matrix.url),
        group="2C",
        year="IV",
        subject="Neurologia",
    )

    def fake_matrix(data, source):
        assert source.key == "matrix-iv"
        assert data == b"matrix"
        return [event]

    def fake_rozpis(data, source):
        raise AssertionError("non-covering source must not be fetched")

    monkeypatch.setattr(
        cli_module,
        "PARSERS",
        {"rotation-matrix": fake_matrix, "neurology-rozpis": fake_rozpis},
    )
    stub_student(monkeypatch, "IV", "2C")
    assert main(["run", "--dry-run"]) == 0
    assert fetched == [matrix.url]
    assert "would upsert 1 events for group 2C" in capsys.readouterr().out


def test_run_accepts_dean_parent_group(monkeypatch, capsys, stub_url):
    monkeypatch.setattr(cli_module, "list_sources", lambda: sources(stub_url))
    stub_student(monkeypatch, "IV", "8")
    assert main(["run", "--dry-run"]) == 0
    assert "would upsert 0 events for group 8" in capsys.readouterr().out


def test_run_upserts_through_fake_service(monkeypatch, capsys, stub_url):
    push_module = importlib.import_module("gcal_push.push")
    stored = {}
    service = FakeService(stored)
    monkeypatch.setattr(push_module, "get_service", lambda: service)
    monkeypatch.setattr(cli_module, "list_sources", lambda: sources(stub_url))
    stub_student(monkeypatch, "IV", "8A")
    assert main(["run"]) == 0
    assert len(stored) == 4
    assert "inserted=4" in capsys.readouterr().out
    assert "calendarList.list" in service.calls
    assert set(service.used_calendar_ids) == {"cmuj-id"}


def test_run_explicit_calendar_id_bypasses_lookup(monkeypatch, capsys, stub_url):
    push_module = importlib.import_module("gcal_push.push")
    stored = {}
    service = FakeService(stored)
    monkeypatch.setattr(push_module, "get_service", lambda: service)
    monkeypatch.setattr(cli_module, "list_sources", lambda: sources(stub_url))
    stub_student(monkeypatch, "IV", "8A")
    assert main(["run", "--calendar-id", "foo"]) == 0
    assert len(stored) == 4
    assert "calendarList.list" not in service.calls
    assert service.calendar_inserts == []
    assert set(service.used_calendar_ids) == {"foo"}


def test_run_dry_run_without_id_makes_no_service_calls(monkeypatch, capsys, stub_url):
    push_module = importlib.import_module("gcal_push.push")

    def no_service():
        raise AssertionError("dry-run must not authenticate")

    monkeypatch.setattr(push_module, "get_service", no_service)
    monkeypatch.setattr(cli_module, "list_sources", lambda: sources(stub_url))
    stub_student(monkeypatch, "IV", "8A")
    assert main(["run", "--dry-run"]) == 0
    assert "would upsert 4 events for group 8A" in capsys.readouterr().out


def test_run_suppresses_overlapped_matrix_placeholders(monkeypatch, capsys):
    matrix = Source(
        key="matrix-iv",
        url="https://example.invalid/matrix.pdf",
        kind="rotation-matrix",
        academic_year="2026/2027",
        year="IV",
        groups=(),
        current=True,
    )
    neuro = Source(
        key="neuro-wl-8-11",
        url="https://example.invalid/rozpis.xlsx",
        kind="neurology-rozpis",
        academic_year="2026/2027",
        year="IV",
        groups=GROUPS,
        current=True,
    )
    monkeypatch.setattr(cli_module, "list_sources", lambda: [matrix, neuro])
    monkeypatch.setattr(cli_module, "fetch_url", lambda url: b"data")

    def matrix_events(data, source):
        assert source.key == "matrix-iv"
        return [
            Event(
                title="Neurologia (blok 8A)",
                start=datetime(2026, 10, 6, 8, 0, tzinfo=WARSAW_TZ),
                end=datetime(2026, 10, 6, 13, 30, tzinfo=WARSAW_TZ),
                source_ref=SourceRef(url=matrix.url),
                group="8A",
                year="IV",
                subject="Neurologia",
            ),
            Event(
                title="Evidence-based medicine (blok 8A)",
                start=datetime(2026, 10, 6, 14, 30, tzinfo=WARSAW_TZ),
                end=datetime(2026, 10, 6, 16, 45, tzinfo=WARSAW_TZ),
                source_ref=SourceRef(url=matrix.url),
                group="8A",
                year="IV",
                subject="Evidence-based medicine",
            ),
            Event(
                title="Neurologia (blok 8A)",
                start=datetime(2026, 10, 7, 8, 0, tzinfo=WARSAW_TZ),
                end=datetime(2026, 10, 7, 13, 30, tzinfo=WARSAW_TZ),
                source_ref=SourceRef(url=matrix.url),
                group="8A",
                year="IV",
                subject="Neurologia",
            ),
        ]

    def neuro_events(data, source):
        assert source.key == "neuro-wl-8-11"
        return [
            Event(
                title="Neurologia seminarium: Temat",
                start=datetime(2026, 10, 6, 8, 30, tzinfo=WARSAW_TZ),
                end=datetime(2026, 10, 6, 10, 0, tzinfo=WARSAW_TZ),
                source_ref=SourceRef(url=neuro.url),
                group="8A",
                year="IV",
                subject="Neurologia",
            ),
        ]

    monkeypatch.setattr(
        cli_module,
        "PARSERS",
        {"rotation-matrix": matrix_events, "neurology-rozpis": neuro_events},
    )
    stub_student(monkeypatch, "IV", "8A")
    assert main(["run", "--dry-run"]) == 0
    assert "would upsert 3 events for group 8A" in capsys.readouterr().out


def interna_source():
    return Source(
        key="interna-iv",
        url="https://example.invalid/interna.pdf",
        kind="interna",
        academic_year="2026/2027",
        year="IV",
        groups=("8",),
        current=True,
    )


def test_run_interna_without_subgroup_fails_before_fetch(monkeypatch, capsys):
    monkeypatch.setattr(cli_module, "list_sources", lambda: [interna_source()])

    def no_fetch(url):
        raise AssertionError("missing subgroup must fail before any fetch")

    monkeypatch.setattr(cli_module, "fetch_url", no_fetch)
    stub_student(monkeypatch, "IV", "8A")
    assert main(["run", "--dry-run"]) == 1
    err = capsys.readouterr().err
    assert "interna_subgroup" in err
    assert "interna-iv" in err
    assert "8A" in err


def test_run_interna_with_subgroup_parses_only_that_podgrupa(monkeypatch, capsys):
    source = interna_source()
    monkeypatch.setattr(cli_module, "list_sources", lambda: [source])
    monkeypatch.setattr(cli_module, "fetch_url", lambda url: b"data")

    def fake_interna(data, source, subgroup=None):
        assert source.key == "interna-iv"
        assert subgroup == "8.1.1"
        return [
            Event(
                title="Choroby wewnętrzne KChSN (blok 8)",
                start=datetime(2026, 10, 6, 8, 0, tzinfo=WARSAW_TZ),
                end=datetime(2026, 10, 6, 13, 30, tzinfo=WARSAW_TZ),
                source_ref=SourceRef(url=source.url),
                group="8",
                year="IV",
                subject="Choroby wewnętrzne",
                description="8.1.1 collapsed to dean 8",
            ),
            Event(
                title="Choroby wewnętrzne seminarium (blok 8)",
                start=datetime(2026, 10, 2, 8, 0, tzinfo=WARSAW_TZ),
                end=datetime(2026, 10, 2, 13, 30, tzinfo=WARSAW_TZ),
                source_ref=SourceRef(url=source.url),
                group="8",
                year="IV",
                subject="Choroby wewnętrzne",
            ),
        ]

    monkeypatch.setattr(cli_module, "parse_interna", fake_interna)
    stub_student(monkeypatch, "IV", "8A", "8.1.1")
    assert main(["run", "--dry-run"]) == 0
    assert "would upsert 2 events for group 8A" in capsys.readouterr().out


def test_run_interna_with_prefix_parses_whole_cwiczeniowa_group(monkeypatch, capsys):
    source = interna_source()
    monkeypatch.setattr(cli_module, "list_sources", lambda: [source])
    monkeypatch.setattr(cli_module, "fetch_url", lambda url: b"data")

    def fake_interna(data, source, subgroup=None):
        assert source.key == "interna-iv"
        assert subgroup == "8.1"
        return [
            Event(
                title="Choroby wewnętrzne KChSN (blok 8)",
                start=datetime(2026, 10, 6, 8, 0, tzinfo=WARSAW_TZ),
                end=datetime(2026, 10, 6, 13, 30, tzinfo=WARSAW_TZ),
                source_ref=SourceRef(url=source.url),
                group="8",
                year="IV",
                subject="Choroby wewnętrzne",
                description="8.1 union collapsed to dean 8",
            ),
        ]

    monkeypatch.setattr(cli_module, "parse_interna", fake_interna)
    stub_student(monkeypatch, "IV", "8A", "8.1")
    assert main(["run", "--dry-run"]) == 0
    assert "would upsert 1 events for group 8A" in capsys.readouterr().out


def test_run_interna_prefix_with_wrong_dean_fails(monkeypatch, capsys):
    dean_two = Source(
        key="interna-iv",
        url="https://example.invalid/interna.pdf",
        kind="interna",
        academic_year="2026/2027",
        year="IV",
        groups=("2",),
        current=True,
    )
    monkeypatch.setattr(cli_module, "list_sources", lambda: [dean_two])
    monkeypatch.setattr(cli_module, "fetch_url", lambda url: b"data")
    stub_student(monkeypatch, "IV", "2C", "8.1")
    assert main(["run", "--dry-run"]) == 1
    assert "8.1" in capsys.readouterr().err


def test_run_interna_subgroup_with_wrong_dean_fails(monkeypatch, capsys):
    dean_two = Source(
        key="interna-iv",
        url="https://example.invalid/interna.pdf",
        kind="interna",
        academic_year="2026/2027",
        year="IV",
        groups=("2",),
        current=True,
    )
    monkeypatch.setattr(cli_module, "list_sources", lambda: [dean_two])
    monkeypatch.setattr(cli_module, "fetch_url", lambda url: b"data")
    stub_student(monkeypatch, "IV", "2C", "8.1.1")
    assert main(["run", "--dry-run"]) == 1
    assert "8.1.1" in capsys.readouterr().err


def test_run_dry_run_counts_only_future(monkeypatch, capsys):
    source = Source(
        key="matrix-iv",
        url="https://example.invalid/matrix.pdf",
        kind="rotation-matrix",
        academic_year="2026/2027",
        year="IV",
        groups=(),
        current=True,
    )
    monkeypatch.setattr(cli_module, "list_sources", lambda: [source])
    monkeypatch.setattr(cli_module, "fetch_url", lambda url: b"data")

    def matrix_events(data, parsed_source):
        assert parsed_source.key == "matrix-iv"
        return [
            Event(
                title="Past block",
                start=datetime(2026, 10, 2, 8, 0, tzinfo=WARSAW_TZ),
                end=datetime(2026, 10, 2, 13, 30, tzinfo=WARSAW_TZ),
                source_ref=SourceRef(url=source.url),
                group="8A",
                year="IV",
                subject="Neurologia",
            ),
            Event(
                title="Future block",
                start=datetime(2026, 10, 6, 8, 0, tzinfo=WARSAW_TZ),
                end=datetime(2026, 10, 6, 13, 30, tzinfo=WARSAW_TZ),
                source_ref=SourceRef(url=source.url),
                group="8A",
                year="IV",
                subject="Neurologia",
            ),
        ]

    monkeypatch.setattr(cli_module, "PARSERS", {"rotation-matrix": matrix_events})
    monkeypatch.setattr(
        cli_module, "warsaw_now", lambda: datetime(2026, 10, 3, 12, 0, tzinfo=WARSAW_TZ)
    )
    stub_student(monkeypatch, "IV", "8A")
    assert main(["run", "--dry-run"]) == 0
    assert "would upsert 1 events for group 8A" in capsys.readouterr().out
