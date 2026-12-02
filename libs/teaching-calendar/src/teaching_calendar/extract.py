"""PDF-table extractor for year-matrix headers and afternoon session grids."""

from __future__ import annotations

import itertools
import re
import unicodedata
from dataclasses import dataclass

import pymupdf

# Bordered tables extract correctly without the optional layout package, so
# silence its one-time recommendation at import: every find_tables() path
# (matrix via this module, interna/chirurgia via schedule_parse which imports
# it) runs after this.
pymupdf.no_recommend_layout()

_RANGE = re.compile(r"^(\d+)\s*[–—-]\s*(\d+)$")

# Geometry tunables in PDF points unless noted. They mirror the current matrix
# PDF's layout; a restyled file trips the loud errors below instead of silently
# misreading tables. Do not auto-tune them: re-measure against the new file
# (see the fixture builders in tests/test_extract.py).
# A Gr. cell starts an afternoon header; matrix.py re-checks each weekday label
# against WEEKDAY_ISO and fails loudly when unknown.
_GR_LABEL = "gr."

# Polish weekday labels (ASCII-folded) to ISO weekday numbers. Single source of
# truth for both header detection here and weekday-to-date mapping in the
# matrix parser; the two must agree or columns silently misalign.
WEEKDAY_ISO = {
    "pn": 1,
    "wt": 2,
    "sr": 3,
    "czw": 4,
    "pt": 5,
    "sob": 6,
    "nd": 7,
    "niedz": 7,
}

# Afternoon grids are Gr. plus one to five weekday columns; wider headers read
# only their first five weekdays, so a future Saturday column would go silent.
_MAX_AFTERNOON_WEEKDAYS = 5
# Vertical slack for pairing words into captions and captions to grids: smaller
# misses real pairs through font noise, larger pairs unrelated lines above.
_Y_TOLERANCE = 2.0
# A subject fill is at most two rectangle subpaths (one cell, sometimes two for
# merged rows); more means table gridlines, which carry no subject.
_MAX_FILL_SUBPATHS = 2
# Fills smaller than this are rules and glyph fragments, not cells.
_MIN_FILL_SIZE = 2.0


@dataclass(frozen=True)
class WeekGrid:
    """One week-block table: column week numbers plus the non-header rows."""

    page: int
    table: int
    columns: tuple[int | None, ...]
    rows: tuple[tuple[str | None, ...], ...]


@dataclass(frozen=True)
class AfternoonGrid:
    """One popołudnie grid: caption week range plus group rows by weekday."""

    page: int
    table: int
    start_week: int
    end_week: int
    weekdays: tuple[str, ...]
    rows: tuple[tuple[str | None, ...], ...]


@dataclass(frozen=True)
class Word:
    """One text word with its page coordinates."""

    x0: float
    y0: float
    x1: float
    y1: float
    text: str


@dataclass(frozen=True)
class Fill:
    """One filled rectangle subpath with its paint order for overlap lookup."""

    x0: float
    y0: float
    x1: float
    y1: float
    color: tuple[float, float, float]
    order: int


def matrix_week_grids(pdf_bytes: bytes) -> list[WeekGrid]:
    """Split a rotation matrix into week grids with column alignment.

    Each grid maps its table's columns to teaching weeks (None for the label
    and gap columns like '16-17'); rows holds every non-header row for the
    caller to classify. A bare all-integer row starts a continuation grid
    only when all its weeks are new; a repeated labeled header with only
    already-seen weeks is skipped but its rows are still collected, since
    parallel row-grids share the same columns.
    """
    grids: list[WeekGrid] = []
    seen: set[int] = set()
    document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    for page_number in range(len(document)):
        page = document[page_number]
        tables = list(page.find_tables())
        # Detection order is not layout order; read side-by-side week blocks
        # left to right so `seen` grows in column order.
        tables.sort(key=lambda table: table.bbox[0])
        for table_number, table in enumerate(tables):
            grid = _table_grid(table.extract(), page_number, table_number, seen)
            if grid is not None:
                grids.append(grid)
    return grids


def extract_matrix_weeks(pdf_bytes: bytes) -> list[int]:
    """Read ordered candidate week numbers from a rotation-matrix header.

    Header ints are candidates, not confirmed teaching weeks: blanks and
    '16-17'-style ranges become None, while bare '18'/'19' stay ints for the
    parser's UnknownWeekError gate to reject against the calendar.
    """
    weeks = [
        week
        for grid in matrix_week_grids(pdf_bytes)
        for week in grid.columns
        if week is not None
    ]
    if not weeks:
        raise ValueError("no teaching-week header row found in matrix PDF")
    return weeks


def matrix_afternoon_grids(pdf_bytes: bytes) -> list[AfternoonGrid]:
    """Afternoon session grids with their tydzień X–Y caption ranges.

    Recognizes Gr. + weekday header rows of one to five weekday columns and pairs each
    grid with the caption overlapping it most from above; this also finds grid
    4 embedded in the merged table 0, while its hours table is left out by
    the empty-row stop.
    """
    document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    grids: list[AfternoonGrid] = []
    for page_number in range(len(document)):
        page = document[page_number]
        captions = _week_captions(page.get_text("words"))
        # Detection order is not layout order; read side-by-side grids left to
        # right so captions pair with the grid below them, not a neighbor.
        tables = sorted(page.find_tables(), key=lambda table: table.bbox[0])
        for table_number, table in enumerate(tables):
            text = table.extract()
            rows = table.rows
            for row_index, row in enumerate(text):
                for offset in range(len(row)):
                    weekdays = _afternoon_header(row, offset)
                    if weekdays is None or row_index >= len(rows):
                        continue
                    width = 1 + len(weekdays)
                    boxes = rows[row_index].cells
                    if len(boxes) < offset + width or any(
                        box is None for box in boxes[offset : offset + width]
                    ):
                        continue
                    top = rows[row_index].bbox[1]
                    span = (boxes[offset][0], boxes[offset + width - 1][2], top)
                    start, end = _caption_range(
                        captions, span, page_number, table_number
                    )
                    grids.append(
                        AfternoonGrid(
                            page=page_number,
                            table=table_number,
                            start_week=start,
                            end_week=end,
                            weekdays=weekdays,
                            rows=_sliced_data_rows(
                                text[row_index + 1 :], offset, width
                            ),
                        )
                    )
    return grids


def page_graphics(pdf_bytes: bytes, page_number: int) -> tuple[list[Word], list[Fill]]:
    """Read one page's words and simple filled rects for color resolution.

    Only drawings of at most two rectangle subpaths are kept, so compound
    table gridlines are skipped while merged multi-row cell fills survive.
    """
    document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    page = document[page_number]
    words = [
        Word(x0, y0, x1, y1, text)
        for x0, y0, x1, y1, text, *_ in page.get_text("words")
    ]
    fills: list[Fill] = []
    for order, drawing in enumerate(page.get_drawings()):
        if drawing["fill"] is None or len(drawing["items"]) > _MAX_FILL_SUBPATHS:
            continue
        raw = drawing["fill"]
        color: tuple[float, float, float] = (
            round(float(raw[0]), 3),
            round(float(raw[1]), 3),
            round(float(raw[2]), 3),
        )
        for item in drawing["items"]:
            if item[0] != "re":
                continue
            rect = item[1]
            if rect.width < _MIN_FILL_SIZE or rect.height < _MIN_FILL_SIZE:
                continue
            fills.append(Fill(rect.x0, rect.y0, rect.x1, rect.y1, color, order))
    return words, fills


def _table_grid(
    rows: list[list[str | None]], page: int, table: int, seen: set[int]
) -> WeekGrid | None:
    """First header group plus following data rows; None when headerless."""
    columns: tuple[int | None, ...] | None = None
    data: list[tuple[str | None, ...]] = []
    for row in rows:
        if _is_labeled_header(row):
            if columns is not None:
                if _unseen_weeks(_header_columns(row), seen):
                    raise ValueError(
                        f"second week header with new weeks in one table: {row!r}"
                    )
                continue
            columns = _header_columns(row)
            unseen = _unseen_weeks(columns, seen)
            if not unseen:
                return None
            seen.update(unseen)
        elif columns is None and seen and _is_continuation_header(row):
            columns = _header_columns(row)
            # Unlike a labeled header, a bare continuation row still anchors
            # the columns even when it brings no new weeks; only an all-new
            # row extends the claim, since a partial overlap means a parallel
            # grid sharing the same columns.
            candidate = [week for week in columns if week is not None]
            if candidate and all(week not in seen for week in candidate):
                seen.update(candidate)
        elif columns is not None:
            if _is_continuation_header(row):
                raise ValueError(
                    f"split week header inside one table is not supported: {row!r}"
                )
            data.append(tuple(row))
    if columns is None:
        return None
    return WeekGrid(page=page, table=table, columns=columns, rows=tuple(data))


def _unseen_weeks(columns: tuple[int | None, ...], seen: set[int]) -> list[int]:
    """Header weeks not claimed by an earlier table, in column order."""
    return [week for week in columns if week is not None and week not in seen]


def _header_columns(row: list[str | None]) -> tuple[int | None, ...]:
    """Map one header row's cells to weeks, gaps and blanks as None."""
    labeled = _is_labeled_header(row)
    cells = row[1:] if labeled else row
    columns: list[int | None] = [None] if labeled else []
    for cell in cells:
        text = (cell or "").strip()
        if not text or _RANGE.match(text):
            columns.append(None)
        else:
            columns.append(_parse_week(text, row))
    return tuple(columns)


def _is_labeled_header(row: list[str | None]) -> bool:
    # Match the 'tydzień' stem: files with broken font encodings surface the
    # ń as a placeholder like 'Tydzie?' instead of 'Tydzień'.
    return bool(row) and "tydzie" in ascii_fold(row[0] or "")


def _is_continuation_header(row: list[str | None]) -> bool:
    cells = [(cell or "").strip() for cell in row]
    non_empty = [cell for cell in cells if cell]
    return len(non_empty) >= 2 and all(cell.isdigit() for cell in non_empty)


def _parse_week(text: str, row: list[str | None]) -> int:
    try:
        return int(text)
    except ValueError:
        raise ValueError(
            f"unrecognized week label {text!r} in header row {row!r}"
        ) from None


def _afternoon_header(row: list[str | None], offset: int) -> tuple[str, ...] | None:
    """Weekday labels after a Gr. cell; None when this offset starts no grid."""
    if ascii_fold((row[offset] or "").strip()) != _GR_LABEL:
        return None
    weekdays: list[str] = []
    for cell in row[offset + 1 : offset + 1 + _MAX_AFTERNOON_WEEKDAYS]:
        if ascii_fold((cell or "").strip()) not in WEEKDAY_ISO:
            break
        weekdays.append((cell or "").strip())
    if not weekdays:
        return None
    return tuple(weekdays)


def _sliced_data_rows(
    text_rows: list[list[str | None]], offset: int, width: int
) -> tuple[tuple[str | None, ...], ...]:
    """Group rows below a header, stopping at the first empty row."""
    data: list[tuple[str | None, ...]] = []
    for row in text_rows:
        if len(row) < offset + width:
            break
        cells = tuple(row[offset : offset + width])
        if all(cell is None or not str(cell).strip() for cell in cells):
            break
        data.append(cells)
    return tuple(data)


def _week_captions(words: list[tuple]) -> list[tuple[float, float, float, int, int]]:
    """Tydzień X–Y captions as (x0, x1, bottom-y, start week, end week)."""
    captions: list[tuple[float, float, float, int, int]] = []
    for (x0, y0, _, _, first, *_), (
        nx0,
        ny0,
        nx1,
        ny1,
        second,
        *_,
    ) in itertools.pairwise(words):
        if ascii_fold(first) != "tydzien" or abs(ny0 - y0) > _Y_TOLERANCE:
            continue
        match = _RANGE.match(second.strip())
        if match is None:
            continue
        captions.append((x0, nx1, ny1, int(match.group(1)), int(match.group(2))))
    return captions


def _caption_range(
    captions: list[tuple[float, float, float, int, int]],
    span: tuple[float, float, float],
    page: int,
    table: int,
) -> tuple[int, int]:
    """The caption overlapping a grid most from above; grids need captions.

    Overlaps are measured in PDF points; pairing the wrong caption fans
    sessions out across the wrong teaching weeks.
    """
    grid_x0, grid_x1, grid_top = span
    best: tuple[tuple[float, float], tuple[int, int]] | None = None
    for caption_x0, caption_x1, caption_bottom, start, end in captions:
        if caption_bottom > grid_top + _Y_TOLERANCE:
            continue
        overlap = min(caption_x1, grid_x1) - max(caption_x0, grid_x0)
        if overlap <= 0:
            continue
        key = (overlap, -(grid_top - caption_bottom))
        if best is None or key > best[0]:
            best = (key, (start, end))
    if best is None:
        raise ValueError(
            f"page {page} table {table}: afternoon grid has no tydzień caption "
            f"(no caption overlaps from above within _Y_TOLERANCE={_Y_TOLERANCE}pt)"
        )
    return best[1]


def ascii_fold(text: str) -> str:
    """Lowercase ASCII folding for Polish labels (diacritics stripped)."""
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(char)
    )
