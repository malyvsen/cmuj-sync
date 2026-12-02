from datetime import datetime

import pymupdf
import pytest
from calendar_types import WARSAW_TZ
from cmuj_sources import Source
from teaching_calendar import WeekGrid

import schedule_parse.matrix as matrix_mod
from schedule_parse import PARSERS, ScheduleParser, parse_year_matrix

CUTOFF = datetime(2026, 9, 1, 12, 0, tzinfo=WARSAW_TZ)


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
    """One bordered table mirroring the real matrix geometry."""
    width = 240 + 90 * (max(len(row) for row in rows) - 1)
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=400)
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
            ["Uwagi", "Neu", "", "", ""],
        ]
    )


NEURO_GREEN = (0.8, 1.0, 0.8)
LAR_BROWN = (0.776, 0.349, 0.067)

COLOR_HEADER = ["Grupa \\ Tydzień", "1", "2", "16-17", "18", "20"]


def color_matrix_pdf(body, legend):
    """Matrix with cell fills and a swatch legend mirroring the real geometry."""
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=420)
    for j, cell in enumerate(COLOR_HEADER):
        box = _cell_box(j, 0)
        page.draw_rect(box, color=(0, 0, 0))
        page.insert_textbox(_inner(box), cell)
    for i, (group, cells) in enumerate(body, start=1):
        box = _cell_box(0, i)
        page.draw_rect(box, color=(0, 0, 0))
        page.insert_textbox(_inner(box), group)
        for j, (text, fill) in enumerate(cells, start=1):
            box = _cell_box(j, i)
            if fill is None:
                page.draw_rect(box, color=(0, 0, 0))
            else:
                page.draw_rect(box, color=(0, 0, 0), fill=fill)
            page.insert_textbox(_inner(box), text)
    base = 20 + 26 * (len(body) + 2)
    for k, (fill, label) in enumerate(legend):
        y = base + 26 * k
        if fill is not None:
            page.draw_rect(pymupdf.Rect(25, y + 6, 95, y + 20), fill=fill)
        page.insert_textbox(pymupdf.Rect(120, y + 2, 400, y + 24), label)
    return doc.tobytes()


def _cell_box(column, row):
    x0 = 20.0 if column == 0 else 110.0 + 40.0 * (column - 1)
    x1 = 110.0 if column == 0 else 110.0 + 40.0 * column
    return pymupdf.Rect(x0, 20 + 26 * row, x1, 20 + 26 * (row + 1))


def _inner(box):
    return pymupdf.Rect(box.x0 + 2, box.y0 + 2, box.x1 - 2, box.y1 - 2)


def afternoon_matrix_pdf(header, body, caption, caption_x=20.0):
    """Afternoon grid with its tydzień caption above, mirroring page 1."""
    doc = pymupdf.open()
    page = doc.new_page(width=700, height=300)
    page.insert_textbox(pymupdf.Rect(caption_x, 20, caption_x + 120, 40), caption)
    widths = [60, 80, 80, 80, 80]
    for i, line in enumerate([header] + body):
        x = 20.0
        for cell, width in zip(line, widths):
            rect = pymupdf.Rect(x, 60 + i * 26, x + width, 60 + (i + 1) * 26)
            page.draw_rect(rect)
            page.insert_textbox(
                pymupdf.Rect(rect.x0 + 2, rect.y0 + 2, rect.x1 - 2, rect.y1 - 2),
                cell,
            )
            x += width
    return doc.tobytes()


def test_parser_satisfies_the_shared_interface(source, matrix_bytes):
    parser: ScheduleParser = parse_year_matrix
    assert len(parser(matrix_bytes, source, cutoff=CUTOFF)) == 20
    assert set(PARSERS) == {
        "rotation-matrix",
        "neurology-rozpis",
        "interna",
        "chirurgia",
    }


def test_block_placeholders_cover_every_teaching_date(source, matrix_bytes):
    events = parse_year_matrix(matrix_bytes, source, cutoff=CUTOFF)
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
    assert event.title == "Neurologia, blok 8"
    assert event.subject == "Neurologia"
    assert event.year == "IV"
    assert event.source_ref.page == 0
    assert event.source_ref.table == 0
    assert event.description == "Tydzień dydaktyczny 1"
    assert "kod" not in event.description
    assert "test-matrix" not in event.description
    assert "per matrix footnote" not in event.description
    lar_8 = [
        event
        for event in events
        if event.group == "8" and event.subject == "Laryngologia"
    ]
    assert len(lar_8) == 5
    assert lar_8[0].start == datetime(2027, 2, 25, 8, 0, tzinfo=WARSAW_TZ)


def test_multiplier_code_resolves(source, matrix_bytes):
    events = parse_year_matrix(matrix_bytes, source, cutoff=CUTOFF)
    pm_10 = [event for event in events if event.group == "10"]
    assert len(pm_10) == 5
    assert {event.subject for event in pm_10} == {"Prawo i deontologia lekarska"}


def test_session_gap_and_legend_rows_emit_nothing(source, matrix_bytes):
    events = parse_year_matrix(matrix_bytes, source, cutoff=CUTOFF)
    assert all(event.group in {"8", "9", "10"} for event in events)
    assert len(events) == 20


def test_non_group_row_with_codes_warns(source, matrix_bytes, caplog):
    with caplog.at_level("WARNING"):
        parse_year_matrix(matrix_bytes, source, cutoff=CUTOFF)
    assert "Uwagi" in caplog.text


def test_elective_label_under_teaching_week_emits_nothing(source):
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1", "2"],
            ["8", "Fakultety / Zajęcia dowolne", "Neu"],
        ]
    )
    events = parse_year_matrix(data, source, cutoff=CUTOFF)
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
        parse_year_matrix(data, source, cutoff=CUTOFF)
    assert "XYZ" in caplog.text


def test_real_subject_under_non_teaching_week_raises(source):
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1", "18"],
            ["8", "", "Neu"],
        ]
    )
    with pytest.raises(ValueError, match="non-teaching week 18"):
        parse_year_matrix(data, source, cutoff=CUTOFF)


def test_winter_break_header_shards_info_skip_without_events(source, caplog):
    header = (
        ["Grupa \\ Tydzień"]
        + [str(week) for week in range(1, 16)]
        + ["16-17", "18", "19"]
        + [str(week) for week in range(20, 23)]
    )
    body = ["8"] + [""] * 15 + ["SESJA", "E", "OW"] + [""] * 3
    with caplog.at_level("INFO"):
        events = parse_year_matrix(matrix_pdf([header, body]), source, cutoff=CUTOFF)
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
    monkeypatch.setattr(matrix_mod, "matrix_afternoon_grids", lambda data: [])
    with pytest.raises(ValueError, match="non-teaching week 18"):
        parse_year_matrix(b"ignored", source, cutoff=CUTOFF)


def test_hand_built_grid_session_shards_info_skip(source, monkeypatch, caplog):
    grid = WeekGrid(
        page=0,
        table=0,
        columns=(None, 18, 19),
        rows=(("8", "E", "OW"),),
    )
    monkeypatch.setattr(matrix_mod, "matrix_week_grids", lambda data: [grid])
    monkeypatch.setattr(matrix_mod, "matrix_afternoon_grids", lambda data: [])
    monkeypatch.setattr(matrix_mod, "page_graphics", lambda data, page: ([], []))
    with caplog.at_level("INFO"):
        events = parse_year_matrix(b"ignored", source, cutoff=CUTOFF)
    assert events == []
    assert "18" in caplog.text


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
        parse_year_matrix(data, mismatched, cutoff=CUTOFF)


def test_color_cells_resolve_via_legend(source):
    data = color_matrix_pdf(
        [
            (
                "8",
                [
                    ("", NEURO_GREEN),
                    ("", LAR_BROWN),
                    ("", None),
                    ("ses", None),
                    ("", None),
                ],
            ),
            ("9", [("", LAR_BROWN), ("", None), ("", None), ("", None), ("", None)]),
        ],
        [
            (NEURO_GREEN, "Neurologia"),
            (LAR_BROWN, "Medycyna pracy"),
            (None, "EBM"),
        ],
    )
    events = parse_year_matrix(data, source, cutoff=CUTOFF)
    assert len(events) == 15
    neuro_8 = [
        event
        for event in events
        if event.group == "8" and event.subject == "Neurologia"
    ]
    assert len(neuro_8) == 5
    assert neuro_8[0].start == datetime(2026, 10, 2, 8, 0, tzinfo=WARSAW_TZ)
    assert neuro_8[0].end == datetime(2026, 10, 2, 13, 30, tzinfo=WARSAW_TZ)
    assert neuro_8[0].title == "Neurologia, blok 8"
    assert neuro_8[0].source_ref.page == 0
    assert neuro_8[0].source_ref.table == 0
    assert neuro_8[0].source_ref.row == 0
    assert neuro_8[0].description == "Tydzień dydaktyczny 1"
    praxis = [event for event in events if event.subject == "Medycyna pracy"]
    assert len(praxis) == 10
    assert {event.group for event in praxis} == {"8", "9"}
    assert all(event.start.year == 2026 for event in events)


def test_text_code_wins_over_fill(source):
    data = color_matrix_pdf(
        [(("8", [("Neu", LAR_BROWN), ("", None), ("", None), ("", None), ("", None)]))],
        [(NEURO_GREEN, "Neurologia"), (LAR_BROWN, "Medycyna pracy")],
    )
    events = parse_year_matrix(data, source, cutoff=CUTOFF)
    assert len(events) == 5
    assert {event.subject for event in events} == {"Neurologia"}
    assert all(event.description == "Tydzień dydaktyczny 1" for event in events)


def test_unknown_fill_color_raises(source):
    data = color_matrix_pdf(
        [
            (
                (
                    "8",
                    [
                        ("", (0.5, 0.5, 0.5)),
                        ("", None),
                        ("", None),
                        ("", None),
                        ("", None),
                    ],
                )
            )
        ],
        [(NEURO_GREEN, "Neurologia")],
    )
    with pytest.raises(ValueError, match="unknown morning color"):
        parse_year_matrix(data, source, cutoff=CUTOFF)


def test_duplicate_swatch_colors_raise_ambiguous(source):
    data = color_matrix_pdf(
        [(("8", [("", NEURO_GREEN), ("", None), ("", None), ("", None), ("", None)]))],
        [(NEURO_GREEN, "Neurologia"), (NEURO_GREEN, "Duplikat")],
    )
    with pytest.raises(ValueError, match="ambiguous morning color"):
        parse_year_matrix(data, source, cutoff=CUTOFF)


def test_shifted_label_column_names_the_constant(source):
    doc = pymupdf.open()
    page = doc.new_page(width=700, height=300)
    for i, line in enumerate([["Grupa \\ Tydzień", "1", "2"], ["8", "", ""]]):
        x = 200.0
        for j, cell in enumerate(line):
            width = 90.0 if j == 0 else 40.0
            box = pymupdf.Rect(x, 20 + 26 * i, x + width, 20 + 26 * (i + 1))
            page.draw_rect(box, color=(0, 0, 0))
            page.insert_textbox(_inner(box), cell)
            x += width
    page.draw_rect(pymupdf.Rect(25, 100, 95, 114), fill=NEURO_GREEN)
    page.insert_textbox(pymupdf.Rect(120, 96, 400, 118), "Neurologia")
    with pytest.raises(ValueError, match="LABEL_COLUMN_X"):
        parse_year_matrix(doc.tobytes(), source, cutoff=CUTOFF)


def test_empty_morning_grid_warns(source, caplog):
    # Blank elective weeks (weeks 15/34 on the real IV-rok matrix) emit nothing.
    data = matrix_pdf([["Grupa \\ Tydzień", "1"], ["8", ""]])
    with caplog.at_level("WARNING"):
        assert parse_year_matrix(data, source, cutoff=CUTOFF) == []
    assert "no morning assignments" in caplog.text


def test_afternoon_sessions_expand_by_weekday(source):
    data = afternoon_matrix_pdf(
        ["Gr.", "Wt", "Sr", "Czw", "Pt"],
        [["8", "EBM", "", "ZDR", ""]],
        "tydzien 1-2",
    )
    events = parse_year_matrix(data, source, cutoff=CUTOFF)
    assert len(events) == 4
    by_day = {(event.start.day, event.start.month): event for event in events}
    tue = by_day[(6, 10)]
    assert tue.start == datetime(2026, 10, 6, 14, 30, tzinfo=WARSAW_TZ)
    assert tue.end == datetime(2026, 10, 6, 16, 45, tzinfo=WARSAW_TZ)
    assert tue.subject == "Evidence-based medicine"
    assert tue.title == "Evidence-based medicine, blok 8"
    assert tue.description == "tydzień 1-2; Wt"
    assert tue.source_ref.page == 0
    assert tue.source_ref.table == 0
    assert tue.source_ref.row == 0
    assert by_day[(13, 10)].subject == "Evidence-based medicine"
    assert by_day[(8, 10)].subject == "Zdrowie publiczne"
    assert by_day[(15, 10)].subject == "Zdrowie publiczne"


def test_afternoon_holiday_weekday_debug_skips(source, caplog):
    data = afternoon_matrix_pdf(
        ["Gr.", "Wt", "Sr", "Czw", "Pt"],
        [["8", "", "EBM", "", ""]],
        "tydzien 5-6",
    )
    with caplog.at_level("DEBUG"):
        events = parse_year_matrix(data, source, cutoff=CUTOFF)
    assert [event.start for event in events] == [
        datetime(2026, 11, 4, 14, 30, tzinfo=WARSAW_TZ)
    ]
    assert "week 6" in caplog.text


def test_afternoon_unknown_week_raises(source):
    data = afternoon_matrix_pdf(
        ["Gr.", "Wt", "Sr", "Czw", "Pt"],
        [["8", "", "EBM", "", ""]],
        "tydzien 16-17",
    )
    with pytest.raises(KeyError, match="unknown teaching week"):
        parse_year_matrix(data, source, cutoff=CUTOFF)


def test_afternoon_unknown_code_raises(source, caplog):
    data = afternoon_matrix_pdf(
        ["Gr.", "Wt", "Sr", "Czw", "Pt"],
        [["8", "", "XYZ", "", ""]],
        "tydzien 1-2",
    )
    with (
        caplog.at_level("ERROR"),
        pytest.raises(ValueError, match="unrecognized subject abbreviation"),
    ):
        parse_year_matrix(data, source, cutoff=CUTOFF)
    assert "XYZ" in caplog.text


def test_afternoon_hours_rows_ignored(source):
    data = afternoon_matrix_pdf(
        ["Gr.", "Wt", "Sr", "Czw", "Pt"],
        [["8", "EBM", "", "", ""], ["Przedmiot", "30", "6", "", "36"]],
        "tydzien 1-2",
    )
    events = parse_year_matrix(data, source, cutoff=CUTOFF)
    assert len(events) == 2
    assert {event.group for event in events} == {"8"}


def test_monday_lectures_fan_out_to_all_groups(source):
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1", "2"],
            ["8", "Neu", ""],
            ["9", "", "MP"],
            ["Tydzień dydakt.", "1", "2"],
            ["Pn", "EBM", ""],
        ]
    )
    events = parse_year_matrix(data, source, cutoff=CUTOFF)
    morning = [event for event in events if event.start.hour == 8]
    lectures = [event for event in events if event.start.hour == 14]
    assert len(morning) == 10
    assert len(lectures) == 2
    assert {event.group for event in lectures} == {"8", "9"}
    first = next(event for event in lectures if event.group == "8")
    assert first.start == datetime(2026, 10, 5, 14, 30, tzinfo=WARSAW_TZ)
    assert first.end == datetime(2026, 10, 5, 16, 0, tzinfo=WARSAW_TZ)
    assert first.subject == "Evidence-based medicine"
    assert first.title == "Evidence-based medicine, blok 8"
    assert first.description == "Tydzień dydaktyczny 1"
    assert first.source_ref.page == 0
    assert first.source_ref.row == 2


def test_monday_less_week_debug_skips(source, caplog):
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "15", "1"],
            ["8", "", "Neu"],
            ["Tydzień dydakt.", "15", "1"],
            ["Pn", "EBM", "2xPM"],
        ]
    )
    with caplog.at_level("DEBUG"):
        events = parse_year_matrix(data, source, cutoff=CUTOFF)
    lectures = [event for event in events if event.start.hour == 14]
    assert len(lectures) == 1
    assert lectures[0].subject == "Prawo i deontologia lekarska"
    assert lectures[0].description == "Tydzień dydaktyczny 1"
    assert "week 15" in caplog.text


def test_lecture_unknown_code_raises(source):
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1"],
            ["8", "Neu"],
            ["Tydzień dydakt.", "1"],
            ["Pn", "XYZ"],
        ]
    )
    with pytest.raises(ValueError, match="unrecognized subject abbreviation"):
        parse_year_matrix(data, source, cutoff=CUTOFF)


def test_custom_subject_code_from_source():
    custom = Source(
        key="test-matrix",
        url="https://example.test/IV-rok.pdf",
        kind="rotation-matrix",
        academic_year="2026/2027",
        year="IV",
        subject_codes={"KAR": "Kardiologia"},
    )
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1"],
            ["8", "KAR"],
        ]
    )
    events = parse_year_matrix(data, custom, cutoff=CUTOFF)
    assert len(events) == 5
    assert {event.subject for event in events} == {"Kardiologia"}
    assert events[0].title == "Kardiologia, blok 8"
    assert events[0].description == "Tydzień dydaktyczny 1"


def test_custom_session_label_from_source_is_silent(caplog):
    custom = Source(
        key="test-matrix",
        url="https://example.test/IV-rok.pdf",
        kind="rotation-matrix",
        academic_year="2026/2027",
        year="IV",
        session_labels=("sesja letnia",),
    )
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1"],
            ["8", "Sesja letnia"],
        ]
    )
    with caplog.at_level("WARNING"):
        assert parse_year_matrix(data, custom, cutoff=CUTOFF) == []
    assert "no morning assignments" in caplog.text


def test_unconfigured_session_label_raises_with_coordinates_and_hints(source):
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1"],
            ["8", "Nue"],
        ]
    )
    with pytest.raises(ValueError) as excinfo:
        parse_year_matrix(data, source, cutoff=CUTOFF)
    message = str(excinfo.value)
    assert "page 0 table 0 row 0 col 1" in message
    assert "'Neu'" in message


def test_monday_afternoon_column_expands(source):
    data = afternoon_matrix_pdf(
        ["Gr.", "Pn", "Wt"],
        [["8", "EBM", ""]],
        "tydzien 1-2",
    )
    events = parse_year_matrix(data, source, cutoff=CUTOFF)
    assert [event.start for event in events] == [
        datetime(2026, 10, 5, 14, 30, tzinfo=WARSAW_TZ),
        datetime(2026, 10, 12, 14, 30, tzinfo=WARSAW_TZ),
    ]
    assert all(event.end.hour == 16 and event.end.minute == 45 for event in events)
    assert all(event.subject == "Evidence-based medicine" for event in events)


def test_medycyna_rodzinna_starts_at_730(source):
    rodzinna_fill = (0.9, 0.8, 0.6)
    data = color_matrix_pdf(
        [
            (
                "8",
                [
                    ("", rodzinna_fill),
                    ("", NEURO_GREEN),
                    ("", None),
                    ("", None),
                    ("", None),
                ],
            ),
        ],
        [
            (rodzinna_fill, "Medycyna rodzinna"),
            (NEURO_GREEN, "Neurologia"),
        ],
    )
    events = parse_year_matrix(data, source, cutoff=CUTOFF)
    rodzinna = [event for event in events if event.subject == "Medycyna rodzinna"]
    assert len(rodzinna) == 5
    assert all(event.start.hour == 7 and event.start.minute == 30 for event in rodzinna)
    assert all(event.end.hour == 13 and event.end.minute == 30 for event in rodzinna)
    assert all(event.description == "Tydzień dydaktyczny 1" for event in rodzinna)
    assert all("per matrix footnote" not in event.description for event in rodzinna)
    neuro = [event for event in events if event.subject == "Neurologia"]
    assert len(neuro) == 5
    assert all(event.start.hour == 8 and event.start.minute == 0 for event in neuro)


def test_past_week_with_unknown_code_skipped(source):
    data = matrix_pdf(
        [
            ["Grupa \\ Tydzień", "1", "2"],
            ["8", "XYZ", "Neu"],
        ]
    )
    cutoff = datetime(2026, 10, 9, 12, 0, tzinfo=WARSAW_TZ)
    events = parse_year_matrix(data, source, cutoff=cutoff)
    assert len(events) == 5
    assert all(event.subject == "Neurologia" for event in events)
    assert all(event.start.day >= 9 for event in events)


def test_past_only_matrix_parses_to_empty(source, matrix_bytes):
    cutoff = datetime(2027, 3, 10, 12, 0, tzinfo=WARSAW_TZ)
    assert parse_year_matrix(matrix_bytes, source, cutoff=cutoff) == []
