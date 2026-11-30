from datetime import datetime

import pymupdf
import pytest
from calendar_types import WARSAW_TZ
from cmuj_sources import Source
from teaching_calendar import WeekGrid

import schedule_parse.matrix as matrix_mod
from schedule_parse import PARSERS, ScheduleParser, parse_year_matrix


@pytest.fixture()
def source():
    return Source(
        key="test-matrix",
        url="https://example.test/IV-rok.pdf",
        kind="rotation-matrix",
        academic_year="2026/2027",
        year="IV",
    )


def matrix_pdf(rows):
    doc = pymupdf.open()
    page = doc.new_page(width=1200, height=400)
    for i, row in enumerate(rows):
        x = 20.0
        for j, cell in enumerate(row):
            width = 200 if j == 0 else 90
            rect = pymupdf.Rect(x, 20 + i * 26, x + width, 20 + (i + 1) * 26)
            page.draw_rect(rect)
            page.insert_textbox(
                pymupdf.Rect(rect.x0 + 2, rect.y0 + 2, rect.x1 - 2, rect.y1 - 2),
                cell,
            )
            x += width
    return doc.tobytes()


@pytest.fixture()
def matrix_bytes():
    return matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1", "2", "16-17", "20"],
            ["8", "Neu", "", "Sesja", "LAR"],
            ["9", "", "MP", "", ""],
            ["10", "2xPM", "", "", ""],
            ["Legenda", "", "", "", ""],
            ["Pn", "Neu", "", "", ""],
        ]
    )


def test_parser_satisfies_the_shared_interface(source, matrix_bytes):
    parser: ScheduleParser = parse_year_matrix
    assert len(parser(matrix_bytes, source)) == 20
    assert set(PARSERS) == {"neurology", "harmonogram"}


def test_block_placeholders_cover_every_teaching_date(source, matrix_bytes):
    events = parse_year_matrix(matrix_bytes, source)
    neu_8 = [
        event
        for event in events
        if event.group == "8" and event.subject == "Neurologia"
    ]
    assert len(neu_8) == 5
    week_1 = sorted(event.start for event in neu_8 if event.start.month == 10)
    assert week_1 == [
        datetime(2026, 10, 2, 8, 0, tzinfo=WARSAW_TZ),
        datetime(2026, 10, 5, 8, 0, tzinfo=WARSAW_TZ),
        datetime(2026, 10, 6, 8, 0, tzinfo=WARSAW_TZ),
        datetime(2026, 10, 7, 8, 0, tzinfo=WARSAW_TZ),
        datetime(2026, 10, 8, 8, 0, tzinfo=WARSAW_TZ),
    ]
    first = week_1[0]
    event = next(event for event in neu_8 if event.start == first)
    assert event.end == datetime(2026, 10, 2, 13, 30, tzinfo=WARSAW_TZ)
    assert event.title == "Neurologia (blok 8)"
    assert event.subject == "Neurologia"
    assert event.year == "IV"
    assert event.source_ref.page == 0
    assert event.source_ref.table == 0
    assert "1" in event.description and "Neu" in event.description
    lar_8 = [
        event
        for event in events
        if event.group == "8" and event.subject == "Laryngologia"
    ]
    assert len(lar_8) == 5
    assert lar_8[0].start == datetime(2027, 2, 25, 8, 0, tzinfo=WARSAW_TZ)


def test_multiplier_code_resolves(source, matrix_bytes):
    events = parse_year_matrix(matrix_bytes, source)
    pm_10 = [event for event in events if event.group == "10"]
    assert len(pm_10) == 5
    assert {event.subject for event in pm_10} == {"Prawo i deontologia lekarska"}


def test_session_gap_and_legend_rows_emit_nothing(source, matrix_bytes):
    events = parse_year_matrix(matrix_bytes, source)
    assert all(event.group in {"8", "9", "10"} for event in events)
    assert len(events) == 20


def test_non_group_row_with_codes_warns(source, matrix_bytes, caplog):
    with caplog.at_level("WARNING"):
        parse_year_matrix(matrix_bytes, source)
    assert "Pn" in caplog.text


def test_elective_label_under_teaching_week_emits_nothing(source):
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1", "2"],
            ["8", "Fakultety / Zajęcia dowolne", "Neu"],
        ]
    )
    events = parse_year_matrix(data, source)
    assert len(events) == 5
    assert all(event.subject == "Neurologia" for event in events)


def test_unknown_abbreviation_raises_with_cell_logged(source, caplog):
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1"],
            ["8", "XYZ"],
        ]
    )
    with (
        caplog.at_level("ERROR"),
        pytest.raises(ValueError, match="unrecognized subject abbreviation"),
    ):
        parse_year_matrix(data, source)
    assert "XYZ" in caplog.text


def test_real_subject_under_non_teaching_week_raises(source):
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1", "18"],
            ["8", "", "Neu"],
        ]
    )
    with pytest.raises(ValueError, match="non-teaching week 18"):
        parse_year_matrix(data, source)


def test_winter_break_header_shards_warn_skip_without_events(source, caplog):
    header = (
        ["Grupa \\ Tydzień"]
        + [str(week) for week in range(1, 16)]
        + ["16-17", "18", "19"]
        + [str(week) for week in range(20, 23)]
    )
    body = ["8"] + [""] * 15 + ["SESJA", "E", "OW"] + [""] * 3
    with caplog.at_level("WARNING"):
        events = parse_year_matrix(wide_matrix_pdf(header, body), source)
    assert events == []
    assert "18" in caplog.text
    assert "19" in caplog.text


def test_hand_built_grid_real_subject_under_gap_week_raises(source, monkeypatch):
    grid = WeekGrid(
        page=0,
        table=0,
        columns=(None, 1, 18),
        rows=(("8", "Neu", "Neu"),),
    )
    monkeypatch.setattr(matrix_mod, "matrix_week_grids", lambda data: [grid])
    with pytest.raises(ValueError, match="non-teaching week 18"):
        parse_year_matrix(b"ignored", source)


def test_hand_built_grid_session_shards_warn_skip(source, monkeypatch, caplog):
    grid = WeekGrid(
        page=0,
        table=0,
        columns=(None, 18, 19),
        rows=(("8", "E", "OW"),),
    )
    monkeypatch.setattr(matrix_mod, "matrix_week_grids", lambda data: [grid])
    with caplog.at_level("WARNING"):
        events = parse_year_matrix(b"ignored", source)
    assert events == []
    assert "18" in caplog.text


def wide_matrix_pdf(header, body):
    doc = pymupdf.open()
    page = doc.new_page(width=200 + 90 * (len(header) - 1) + 40, height=400)
    widths = [200] + [90] * (len(header) - 1)
    for i, row in enumerate((header, body)):
        x = 20.0
        for cell, width in zip(row, widths):
            rect = pymupdf.Rect(x, 20 + i * 26, x + width, 20 + (i + 1) * 26)
            page.draw_rect(rect)
            page.insert_textbox(
                pymupdf.Rect(rect.x0 + 2, rect.y0 + 2, rect.x1 - 2, rect.y1 - 2),
                cell,
            )
            x += width
    return doc.tobytes()


def test_group_mismatch_fails_fast(source):
    mismatched = Source(
        key="test-matrix",
        url="https://example.test/IV-rok.pdf",
        kind="rotation-matrix",
        academic_year="2026/2027",
        groups=("7", "8"),
        year="IV",
    )
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1"],
            ["8", "Neu"],
            ["9", "LAR"],
        ]
    )
    with pytest.raises(ValueError, match="do not match"):
        parse_year_matrix(data, mismatched)
