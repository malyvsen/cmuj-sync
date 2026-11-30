import pymupdf
import pytest

from teaching_calendar import (
    Fill,
    extract_matrix_weeks,
    matrix_afternoon_grids,
    matrix_week_grids,
    page_graphics,
)


def test_week_grids_carry_columns_and_data_rows():
    pdf = matrix_pdf(
        [
            (["Tydzien dydaktyczny", "1", "2"], ["1", "Neu", "LAR"]),
            (["20", "21"], ["Neu", "MP"]),
        ]
    )
    grids = matrix_week_grids(pdf)
    assert [week for grid in grids for week in grid.columns if week is not None] == [
        1,
        2,
        20,
        21,
    ]
    assert grids[0].rows[0][0] == "1"


def matrix_pdf(blocks):
    """Build an IV-rok style matrix PDF: one bordered table per week block."""
    doc = pymupdf.open()
    page = doc.new_page(width=1200, height=400)
    x0 = 20.0
    for header, row in blocks:
        widths = [200] + [90] * (len(header) - 1)
        for i, line in enumerate((header, row)):
            x = x0
            for cell, width in zip(line, widths):
                rect = pymupdf.Rect(x, 20 + i * 26, x + width, 20 + (i + 1) * 26)
                page.draw_rect(rect)
                page.insert_textbox(
                    pymupdf.Rect(rect.x0 + 2, rect.y0 + 2, rect.x1 - 2, rect.y1 - 2),
                    cell,
                )
                x += width
        x0 += sum(widths) + 60
    return doc.tobytes()


def test_extracts_week_blocks_in_order():
    pdf = matrix_pdf(
        [
            (
                ["Tydzien dydaktyczny", "1", "2", "3", "16-17"],
                ["1", "Neu", "LAR", "MP", "Sesja"],
            ),
            (["20", "21"], ["Neu", "MP"]),
        ]
    )
    assert extract_matrix_weeks(pdf) == [1, 2, 3, 20, 21]


def test_gap_marker_is_skipped_not_a_week():
    pdf = matrix_pdf(
        [(["Tydzien dydaktyczny", "15", "16-17", "20"], ["LAR", "Sesja", "Neu"])]
    )
    assert extract_matrix_weeks(pdf) == [15, 20]


def test_repeated_header_for_parallel_grid_is_ignored():
    pdf = matrix_pdf(
        [
            (["Tydzien dydaktyczny", "1", "2"], ["Neu", "LAR"]),
            (["Tydzien popołudnia", "1", "2"], ["EBM", "ZDR"]),
        ]
    )
    assert extract_matrix_weeks(pdf) == [1, 2]


def test_requires_a_week_header():
    pdf = matrix_pdf([(["Przedmiot", "godziny"], ["Neu", "30"])])
    with pytest.raises(ValueError, match="no teaching-week header"):
        extract_matrix_weeks(pdf)


def test_rejects_non_integer_week_labels():
    pdf = matrix_pdf([(["Tydzien dydaktyczny", "1", "sesja"], ["1", "Neu", "LAR"])])
    with pytest.raises(ValueError, match="unrecognized week label"):
        extract_matrix_weeks(pdf)


def test_page_graphics_keeps_simple_fills_with_paint_order():
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=200)
    page.insert_textbox(pymupdf.Rect(20, 20, 200, 40), "Neurologia")
    page.draw_rect(pymupdf.Rect(20, 60, 100, 80), fill=(0.8, 1.0, 0.8))
    page.draw_rect(pymupdf.Rect(20, 60, 100, 80), fill=(0.8, 1.0, 0.8))
    words, fills = page_graphics(doc.tobytes(), 0)
    assert [word.text for word in words] == ["Neurologia"]
    assert fills == [
        Fill(20.0, 60.0, 100.0, 80.0, (0.8, 1.0, 0.8), 0),
        Fill(20.0, 60.0, 100.0, 80.0, (0.8, 1.0, 0.8), 1),
    ]


def test_real_header_winter_break_spans_stay_candidate_ints():
    header = (
        ["Tydzien dydaktyczny"]
        + [str(week) for week in range(1, 16)]
        + ["16-17", "18", "19"]
        + [str(week) for week in range(20, 23)]
    )
    row = ["1"] + ["Neu"] * (len(header) - 1)
    pdf = wide_matrix_pdf(header, row)
    assert extract_matrix_weeks(pdf) == (
        list(range(1, 16)) + [18, 19] + list(range(20, 23))
    )
    (grid,) = matrix_week_grids(pdf)
    assert grid.columns[16] is None


def wide_matrix_pdf(header, row):
    """Build a single wide week-block table mirroring the real IV-rok header."""
    doc = pymupdf.open()
    page = doc.new_page(width=200 + 90 * (len(header) - 1) + 40, height=400)
    widths = [200] + [90] * (len(header) - 1)
    for i, line in enumerate((header, row)):
        x = 20.0
        for cell, width in zip(line, widths):
            rect = pymupdf.Rect(x, 20 + i * 26, x + width, 20 + (i + 1) * 26)
            page.draw_rect(rect)
            page.insert_textbox(
                pymupdf.Rect(rect.x0 + 2, rect.y0 + 2, rect.x1 - 2, rect.y1 - 2),
                cell,
            )
            x += width
    return doc.tobytes()


def test_afternoon_grids_carry_week_ranges():
    pdf = afternoon_pdf(
        [
            (
                ["Gr.", "Wt", "Sr", "Czw", "Pt"],
                [["1", "", "EBM", "", ""], ["2", "ZDR", "", "", "PM"]],
            ),
            (["Gr.", "Wt", "Sr", "Czw", "Pt"], [["1", "", "", "EBM", ""]]),
        ],
        [("tydzien 1-7", 20.0), ("tydzien 8-15", 500.0)],
    )
    grids = matrix_afternoon_grids(pdf)
    assert [(grid.start_week, grid.end_week) for grid in grids] == [(1, 7), (8, 15)]
    assert grids[0].weekdays == ("Wt", "Sr", "Czw", "Pt")
    assert grids[0].rows == (("1", "", "EBM", "", ""), ("2", "ZDR", "", "", "PM"))


def test_afternoon_grid_found_in_merged_table_slice():
    pdf = merged_afternoon_pdf()
    (grid,) = matrix_afternoon_grids(pdf)
    assert (grid.start_week, grid.end_week) == (20, 26)
    assert grid.rows == (("1", "", "EBM", "", ""), ("2", "ZDR", "", "", ""))


def test_afternoon_grid_without_caption_raises():
    pdf = afternoon_pdf(
        [(["Gr.", "Wt", "Sr", "Czw", "Pt"], [["1", "", "EBM", "", ""]])],
        [],
    )
    with pytest.raises(ValueError, match="no tydzień caption"):
        matrix_afternoon_grids(pdf)


def afternoon_pdf(tables, captions):
    """Afternoon grids with tydzien captions above, mirroring real page 1."""
    doc = pymupdf.open()
    page = doc.new_page(width=1200, height=400)
    x0 = 20.0
    for header, rows in tables:
        widths = [60] + [80] * (len(header) - 1)
        for i, line in enumerate([header] + rows):
            x = x0
            for cell, width in zip(line, widths):
                rect = pymupdf.Rect(x, 60 + i * 26, x + width, 60 + (i + 1) * 26)
                page.draw_rect(rect)
                page.insert_textbox(
                    pymupdf.Rect(rect.x0 + 2, rect.y0 + 2, rect.x1 - 2, rect.y1 - 2),
                    cell,
                )
                x += width
        x0 += sum(widths) + 60
    for text, cx in captions:
        page.insert_textbox(pymupdf.Rect(cx, 20, cx + 120, 40), text)
    return doc.tobytes()


def merged_afternoon_pdf():
    """One wide table with the afternoon grid sliced at an offset, like grid 4."""
    doc = pymupdf.open()
    page = doc.new_page(width=900, height=400)
    widths = [60] + [80] * 7
    lines = [
        ["H0", "H1", "H2", "Gr.", "Wt", "Sr", "Czw", "Pt"],
        ["a", "b", "c", "1", "", "EBM", "", ""],
        ["d", "e", "f", "2", "ZDR", "", "", ""],
        ["Anestezjologia", "15", "13", "", "", "", "", ""],
        ["Chirurgia", "8", "20", "", "", "", "", ""],
    ]
    for i, line in enumerate(lines):
        x = 20.0
        for cell, width in zip(line, widths):
            rect = pymupdf.Rect(x, 60 + i * 26, x + width, 60 + (i + 1) * 26)
            page.draw_rect(rect)
            page.insert_textbox(
                pymupdf.Rect(rect.x0 + 2, rect.y0 + 2, rect.x1 - 2, rect.y1 - 2),
                cell,
            )
            x += width
    page.insert_textbox(pymupdf.Rect(30, 20, 150, 40), "tydzien 1-7")
    page.insert_textbox(pymupdf.Rect(300, 20, 420, 40), "tydzien 20-26")
    return doc.tobytes()
