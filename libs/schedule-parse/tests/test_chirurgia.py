from datetime import datetime

import pymupdf
import pytest
from calendar_types import WARSAW_TZ
from cmuj_sources import Source

from schedule_parse import ScheduleParser, parse_chirurgia

CUTOFF = datetime(2026, 9, 1, 12, 0, tzinfo=WARSAW_TZ)


@pytest.fixture()
def source():
    return Source(
        key="test-chirurgia",
        url="https://example.test/chirurgia.pdf",
        kind="chirurgia",
        academic_year="2026/2027",
        year="IV",
        subject="Chirurgia",
        groups=("5", "6"),
    )


def table_bytes(rows):
    """One ruled-grid page mirroring the real block table geometry.

    ASCII-only labels: the real file uses diacritics (Miesiac, Sr, ...),
    which the parser reads ascii-folded, so both spellings take one path.
    """
    widths = [220, 60, 60, 60, 60]
    doc = pymupdf.open()
    page = doc.new_page(width=sum(widths) + 40, height=420)
    for i, line in enumerate(rows):
        x = 20.0
        for cell, width in zip(line, widths):
            rect = pymupdf.Rect(x, 20 + i * 26, x + width, 20 + (i + 1) * 26)
            page.draw_rect(rect)
            page.insert_textbox(
                pymupdf.Rect(rect.x0 + 2, rect.y0 + 2, rect.x1 - 2, rect.y1 - 2), cell
            )
            x += width
    return doc.tobytes()


@pytest.fixture()
def chirurgia_bytes():
    return table_bytes(
        [
            ["Blok jesienny I", "", "", "", ""],
            ["Tygodnie dydaktyczne", "1", "", "", ""],
            ["Miesiac", "X", "X", "X", "X"],
            ["Dzien tygodnia", "Pt", "Pn", "Wt", "Sr"],
            ["Data", "2", "5", "6", "7"],
            ["IV rok", "", "", "", ""],
            ["Chirurgia (II Katedra Chirurgii)", "6", "", "6", ""],
            ["Kardiochirurgia i chirurgia naczyn", "", "5", "", "5"],
        ]
    )


def test_parser_satisfies_the_shared_interface(source, chirurgia_bytes):
    parser: ScheduleParser = parse_chirurgia
    assert len(parser(chirurgia_bytes, source, cutoff=CUTOFF)) == 4


def test_explicit_dates_emit_per_matching_group(source, chirurgia_bytes):
    events = parse_chirurgia(chirurgia_bytes, source, cutoff=CUTOFF)
    assert [(event.group, event.start.day) for event in events] == [
        ("6", 2),
        ("5", 5),
        ("6", 6),
        ("5", 7),
    ]
    first = events[0]
    assert first.start == datetime(2026, 10, 2, 8, 0, tzinfo=WARSAW_TZ)
    assert first.end == datetime(2026, 10, 2, 13, 30, tzinfo=WARSAW_TZ)
    assert first.title == "Chirurgia (II Katedra Chirurgii), blok 6"
    assert first.subject == "Chirurgia (II Katedra Chirurgii)"
    assert first.year == "IV"
    assert first.location == ""
    assert first.description == "Tydzień dydaktyczny 1; Blok jesienny I"
    assert "test-chirurgia" not in first.description
    assert "kod " not in first.description
    assert first.source_ref.page == 0
    assert first.source_ref.table == 0


def test_unknown_month_fails_fast(source):
    data = table_bytes(
        [
            ["Blok jesienny I", "", ""],
            ["Tygodnie dydaktyczne", "1", ""],
            ["Miesiac", "X", "Foo"],
            ["Dzien tygodnia", "Pt", "Pn"],
            ["Data", "2", "5"],
            ["IV rok", "", ""],
            ["Chirurgia", "6", "6"],
        ]
    )
    with pytest.raises(ValueError, match="unknown month"):
        parse_chirurgia(data, source, cutoff=CUTOFF)


def test_weekday_mismatch_fails_fast(source):
    data = table_bytes(
        [
            ["Blok jesienny I", "", ""],
            ["Tygodnie dydaktyczne", "1", ""],
            ["Miesiac", "X", "X"],
            ["Dzien tygodnia", "Pn", "Pn"],
            ["Data", "2", "5"],
            ["IV rok", "", ""],
            ["Chirurgia", "6", "6"],
        ]
    )
    with pytest.raises(ValueError, match="weekday does not match"):
        parse_chirurgia(data, source, cutoff=CUTOFF)


def test_group_mismatch_fails_fast(source, chirurgia_bytes):
    other = Source(
        key="test-chirurgia-other",
        url="https://example.test/chirurgia.pdf",
        kind="chirurgia",
        academic_year="2026/2027",
        year="IV",
        subject="Chirurgia",
        groups=("5", "7"),
    )
    with pytest.raises(ValueError, match="do not match"):
        parse_chirurgia(chirurgia_bytes, other, cutoff=CUTOFF)


def test_past_column_with_invalid_dean_skipped(source):
    data = table_bytes(
        [
            ["Blok jesienny I", "", "", "", ""],
            ["Tygodnie dydaktyczne", "1", "", "", ""],
            ["Miesiac", "X", "X", "X", "X"],
            ["Dzien tygodnia", "Pt", "Pn", "Wt", "Sr"],
            ["Data", "2", "5", "6", "7"],
            ["IV rok", "", "", "", ""],
            ["Chirurgia (II Katedra Chirurgii)", "X", "5", "6", "5"],
        ]
    )
    cutoff = datetime(2026, 10, 3, 12, 0, tzinfo=WARSAW_TZ)
    events = parse_chirurgia(data, source, cutoff=cutoff)
    assert [(event.group, event.start.day) for event in events] == [
        ("5", 5),
        ("6", 6),
        ("5", 7),
    ]


def test_past_only_chirurgia_parses_to_empty(source, chirurgia_bytes):
    cutoff = datetime(2026, 11, 1, 12, 0, tzinfo=WARSAW_TZ)
    assert parse_chirurgia(chirurgia_bytes, source, cutoff=cutoff) == []
