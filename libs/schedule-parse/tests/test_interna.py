import logging
import re
from datetime import datetime

import pymupdf
import pytest
from calendar_types import WARSAW_TZ
from cmuj_sources import Source

from schedule_parse import ScheduleParser, parse_interna

CUTOFF = datetime(2026, 9, 1, 12, 0, tzinfo=WARSAW_TZ)

SUBJECTS = {
    "KChSN": "Klinika Chorób Serca i Naczyń",
    "Gastro": "Katedra Gastroenterologii",
}


@pytest.fixture()
def source():
    return Source(
        key="test-interna",
        url="https://example.test/interna.pdf",
        kind="interna",
        academic_year="2026/2027",
        year="IV",
        subject="Choroby wewnętrzne",
        groups=("1",),
        teaching_system="four_day",
        subject_codes=SUBJECTS,
    )


def table_page(rows, widths, title, height=460, row_height=40):
    """One ruled-grid page with a full-width title row, mirroring the real file."""
    doc = pymupdf.open()
    page = doc.new_page(width=sum(widths) + 40, height=height)
    total = sum(widths)
    rect = pymupdf.Rect(20, 20, 20 + total, 46)
    page.draw_rect(rect)
    page.insert_textbox(
        pymupdf.Rect(rect.x0 + 2, rect.y0 + 2, rect.x1 - 2, rect.y1 - 2), title
    )
    for i, line in enumerate(rows):
        x = 20.0
        for cell, width in zip(line, widths):
            rect = pymupdf.Rect(
                x, 46 + i * row_height, x + width, 46 + (i + 1) * row_height
            )
            page.draw_rect(rect)
            page.insert_textbox(
                pymupdf.Rect(rect.x0 + 2, rect.y0 + 2, rect.x1 - 2, rect.y1 - 2), cell
            )
            x += width
    return doc


def legend_text():
    return (
        "JEDNOSTKI\n"
        "KChSN\nKlinika Chorób Serca i Naczyń\n"
        "KSS JP II, Budynek M8\n2 przydzialow 2-dniowych\n"
        "Gastro\nKatedra Gastroenterologii\n"
        "SU, Budynek I\n2 przydzialow 2-dniowych\n"
    )


def with_legend(doc):
    page = doc.new_page(width=700, height=300)
    page.insert_textbox(pymupdf.Rect(20, 20, 680, 280), legend_text())
    return doc


@pytest.fixture()
def interna_bytes():
    widths = [60, 60, 60, 70, 70, 70, 70]
    head = [
        ["Gr. sem.", "Gr. ćwicz.", "Podgrupa", "I", "", "II", ""],
        ["", "", "", "02-07.10", "", "08-13.10", ""],
        ["", "", "", "1-2", "3-4", "1-2", "3-4"],
        ["1", "1.1", "1.1.1", "", "KChSN", "KChSN", "Gastro"],
        ["", "", "1.1.2", "", "Gastro", "Gastro", "Gastro"],
        ["", "", "1.1.3", "1.\nKChSN", "", "", ""],
    ]
    doc = table_page(head, widths, "SEMESTR ZIMOWY (7 semestr)")
    return with_legend(doc).tobytes()


def summer_bytes():
    widths = [60, 60, 60, 70, 70]
    head = [
        ["Gr. sem.", "Gr. ćwicz.", "Podgrupa", "I", ""],
        ["", "", "", "25.02-02.03", ""],
        ["", "", "", "1-2", "3-4"],
        ["9", "9.1", "9.1.1", "Gastro", "KChSN"],
    ]
    doc = table_page(head, widths, "SEMESTR LETNI (8 semestr)")
    return with_legend(doc).tobytes()


def test_parser_satisfies_the_shared_interface(source, interna_bytes):
    parser: ScheduleParser = parse_interna
    assert len(parser(interna_bytes, source, cutoff=CUTOFF)) == 13


def test_halves_expand_to_dated_events(source, interna_bytes):
    events = parse_interna(interna_bytes, source, cutoff=CUTOFF)
    kchsn = sorted(
        event.start
        for event in events
        if event.group == "1"
        and "KChSN" in event.title
        and "seminarium" not in event.title
    )
    assert kchsn == [
        datetime(2026, 10, 6, 8, 0, tzinfo=WARSAW_TZ),
        datetime(2026, 10, 7, 8, 0, tzinfo=WARSAW_TZ),
        datetime(2026, 10, 8, 8, 0, tzinfo=WARSAW_TZ),
        datetime(2026, 10, 9, 8, 0, tzinfo=WARSAW_TZ),
    ]
    first = next(
        event
        for event in events
        if event.start == datetime(2026, 10, 6, 8, 0, tzinfo=WARSAW_TZ)
        and "KChSN" in event.title
    )
    assert first.title == "Choroby wewnętrzne KChSN, blok 1"
    assert first.end == datetime(2026, 10, 6, 13, 30, tzinfo=WARSAW_TZ)
    assert first.location == "KSS JP II, Budynek M8"
    assert first.subject == "Choroby wewnętrzne"
    assert first.year == "IV"
    assert first.source_ref.page == 0
    assert first.source_ref.table == 0


def test_subgroups_collapse_to_dean(source, interna_bytes):
    events = parse_interna(interna_bytes, source, cutoff=CUTOFF)
    assert {event.group for event in events} == {"1"}
    collapsed = next(
        event
        for event in events
        if "KChSN" in event.title and "seminarium" not in event.title
    )
    assert "1.1.1 collapsed to dean 1" in collapsed.description
    assert "USOS order unknown" in collapsed.description
    assert "KChSN" in collapsed.description
    assert "Tydzień dydaktyczny 1" in collapsed.description
    assert "test-interna" not in collapsed.description
    assert "kod " not in collapsed.description


def test_seminar_cells_emit_whole_group_events(source, interna_bytes):
    events = parse_interna(interna_bytes, source, cutoff=CUTOFF)
    seminars = [event for event in events if "seminarium" in event.title]
    assert len(seminars) == 1
    (seminar,) = seminars
    assert seminar.group == "1"
    assert seminar.title == "Choroby wewnętrzne seminarium KChSN, blok 1"
    assert seminar.start == datetime(2026, 10, 2, 8, 0, tzinfo=WARSAW_TZ)
    assert seminar.location == "KSS JP II, Budynek M8"
    assert "dzień 1" in seminar.description
    assert "KChSN" in seminar.description
    assert "test-interna" not in seminar.description


def test_summer_semester_offsets_weeks(source):
    summer = Source(
        key="test-interna-summer",
        url="https://example.test/interna-summer.pdf",
        kind="interna",
        academic_year="2026/2027",
        year="IV",
        subject="Choroby wewnętrzne",
        groups=("9",),
        teaching_system="four_day",
        subject_codes=SUBJECTS,
    )
    events = parse_interna(summer_bytes(), summer, cutoff=CUTOFF)
    starts = sorted(event.start for event in events if "Gastro" in event.title)
    assert starts == [
        datetime(2027, 2, 25, 8, 0, tzinfo=WARSAW_TZ),
        datetime(2027, 2, 26, 8, 0, tzinfo=WARSAW_TZ),
    ]


def test_unknown_code_fails_fast_with_hints(source):
    doc = table_page(
        [
            ["Gr. sem.", "Gr. ćwicz.", "Podgrupa", "I", ""],
            ["", "", "", "02-07.10", ""],
            ["", "", "", "1-2", "3-4"],
            ["1", "1.1", "1.1.1", "KChXX", ""],
        ],
        [60, 60, 60, 70, 70],
        "SEMESTR ZIMOWY (7 semestr)",
    )
    with pytest.raises(ValueError, match="unrecognized unit code") as exc_info:
        parse_interna(with_legend(doc).tobytes(), source, cutoff=CUTOFF)
    assert "'KChSN'" in str(exc_info.value)


def test_unknown_week_numeral_fails_fast(source):
    doc = table_page(
        [
            ["Gr. sem.", "Gr. ćwicz.", "Podgrupa", "XIX", ""],
            ["", "", "", "02-07.10", ""],
            ["", "", "", "1-2", "3-4"],
            ["1", "1.1", "1.1.1", "KChSN", ""],
        ],
        [60, 60, 60, 70, 70],
        "SEMESTR ZIMOWY (7 semestr)",
    )
    with pytest.raises(ValueError, match="week"):
        parse_interna(with_legend(doc).tobytes(), source, cutoff=CUTOFF)


def test_group_mismatch_fails_fast(interna_bytes):
    other = Source(
        key="test-interna-other",
        url="https://example.test/interna.pdf",
        kind="interna",
        academic_year="2026/2027",
        year="IV",
        subject="Choroby wewnętrzne",
        groups=("2",),
        teaching_system="four_day",
        subject_codes=SUBJECTS,
    )
    with pytest.raises(ValueError, match="do not match"):
        parse_interna(interna_bytes, other, cutoff=CUTOFF)


def test_subgroup_filter_keeps_seminars_drops_other_podgrupy(source, interna_bytes):
    events = parse_interna(interna_bytes, source, subgroup="1.1.1", cutoff=CUTOFF)
    assert len(events) == 7
    halves = [event for event in events if "seminarium" not in event.title]
    assert len(halves) == 6
    assert all("1.1.1 collapsed to dean 1" in event.description for event in halves)
    assert all(event.group == "1" for event in events)
    (seminar,) = [event for event in events if "seminarium" in event.title]
    assert seminar.group == "1"


def test_union_subgroup_keeps_union_and_seminars(source, interna_bytes, caplog):
    with caplog.at_level(logging.WARNING, logger="schedule_parse.interna"):
        events = parse_interna(interna_bytes, source, subgroup="1.1", cutoff=CUTOFF)
    halves = [event for event in events if "seminarium" not in event.title]
    assert len(events) == 13
    assert len(halves) == 12
    assert all(event.group == "1" for event in events)
    assert all(
        "1.1.1 collapsed to dean 1" in event.description
        or "1.1.2 collapsed to dean 1" in event.description
        for event in halves
    )
    assert any("1.1.1 collapsed" in event.description for event in halves)
    assert any("1.1.2 collapsed" in event.description for event in halves)
    (seminar,) = [event for event in events if "seminarium" in event.title]
    assert seminar.group == "1"
    assert any("multiple times" in record.message for record in caplog.records)


@pytest.mark.parametrize("subgroup", ["1.9.9", "1.9"])
def test_unknown_subgroup_raises_listing_podgrupy(source, interna_bytes, subgroup):
    with pytest.raises(ValueError, match=re.escape(subgroup)) as exc_info:
        parse_interna(interna_bytes, source, subgroup=subgroup, cutoff=CUTOFF)
    assert "1.1.1" in str(exc_info.value)


def test_past_half_with_unknown_unit_skipped(source):
    widths = [60, 60, 60, 70, 70, 70, 70]
    head = [
        ["Gr. sem.", "Gr. ćwicz.", "Podgrupa", "I", "", "II", ""],
        ["", "", "", "02-07.10", "", "08-13.10", ""],
        ["", "", "", "1-2", "3-4", "1-2", "3-4"],
        ["1", "1.1", "1.1.1", "KChXX", "KChXX", "KChSN", "Gastro"],
    ]
    doc = table_page(head, widths, "SEMESTR ZIMOWY (7 semestr)")
    data = with_legend(doc).tobytes()
    cutoff = datetime(2026, 10, 8, 12, 0, tzinfo=WARSAW_TZ)
    events = parse_interna(data, source, cutoff=cutoff)
    assert events
    assert all(
        event.start >= datetime(2026, 10, 8, 8, 0, tzinfo=WARSAW_TZ) for event in events
    )
    assert {event.subject for event in events} == {"Choroby wewnętrzne"}


def test_past_only_interna_parses_to_empty(source, interna_bytes):
    cutoff = datetime(2026, 11, 1, 12, 0, tzinfo=WARSAW_TZ)
    assert parse_interna(interna_bytes, source, cutoff=cutoff) == []
