from datetime import datetime

import pytest
from calendar_types import WARSAW_TZ, Event, SourceRef
from cmuj_sources import Source

import schedule_parse
from schedule_parse import parse_source


def make_source(kind="neurology-rozpis"):
    return Source(
        key="test-src",
        url="https://example.test/file.xlsx",
        kind=kind,
        academic_year="2026/2027",
        groups=("8A",),
        year="IV",
    )


def make_event(title, day, source):
    return Event(
        title=title,
        start=datetime(2026, 10, day, 8, 0, tzinfo=WARSAW_TZ),
        end=datetime(2026, 10, day, 13, 30, tzinfo=WARSAW_TZ),
        source_ref=SourceRef(url=source.url),
        group="8A",
        year="IV",
        subject="Neurologia",
    )


CUTOFF = datetime(2026, 10, 3, 12, 0, tzinfo=WARSAW_TZ)


def test_dispatches_over_parsers_table(monkeypatch):
    source = make_source()
    seen = {}

    def fake_parser(data, parsed, *, cutoff=None):
        seen["data"] = data
        seen["source"] = parsed
        seen["cutoff"] = cutoff
        return [make_event("Future", 6, source)]

    monkeypatch.setitem(schedule_parse.PARSERS, "neurology-rozpis", fake_parser)
    events = parse_source(source, b"data", cutoff=CUTOFF)
    assert seen == {"data": b"data", "source": source, "cutoff": CUTOFF}
    assert [event.title for event in events] == ["Future"]


def test_post_filter_enforces_current_only(monkeypatch):
    source = make_source()
    past = make_event("Past", 2, source)
    future = make_event("Future", 6, source)
    monkeypatch.setitem(
        schedule_parse.PARSERS,
        "neurology-rozpis",
        lambda data, src, *, cutoff=None: [past, future],
    )
    events = parse_source(source, b"data", cutoff=CUTOFF)
    assert [event.title for event in events] == ["Future"]


def test_forwards_subgroup_to_interna(monkeypatch):
    source = make_source(kind="interna")
    captured = {}

    def fake_interna(data, parsed, subgroup=None, *, cutoff=None):
        captured["subgroup"] = subgroup
        captured["cutoff"] = cutoff
        return [make_event("Future", 6, source)]

    monkeypatch.setattr(schedule_parse, "parse_interna", fake_interna)
    events = parse_source(source, b"data", subgroup="8.1.1", cutoff=CUTOFF)
    assert captured == {"subgroup": "8.1.1", "cutoff": CUTOFF}
    assert len(events) == 1


def test_none_cutoff_uses_warsaw_clock(monkeypatch):
    source = make_source()
    past = make_event("Past", 2, source)
    future = make_event("Future", 6, source)
    monkeypatch.setitem(
        schedule_parse.PARSERS,
        "neurology-rozpis",
        lambda data, src, *, cutoff=None: [past, future],
    )
    monkeypatch.setattr(schedule_parse, "warsaw_now", lambda: CUTOFF)
    assert [event.title for event in parse_source(source, b"data")] == ["Future"]


def test_naive_cutoff_fails_fast():
    with pytest.raises(ValueError, match="timezone-aware"):
        parse_source(make_source(), b"data", cutoff=datetime(2026, 10, 3, 12, 0))
