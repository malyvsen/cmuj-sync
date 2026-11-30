"""PDF-table extractor for the year-matrix teaching-week header row."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import pymupdf

_GAP_RANGE = re.compile(r"^\d+\s*[–—-]\s*\d+$")


@dataclass(frozen=True)
class WeekGrid:
    """One week-block table: column week numbers plus the non-header rows."""

    page: int
    table: int
    columns: tuple[int | None, ...]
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
        if drawing["fill"] is None or len(drawing["items"]) > 2:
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
            if rect.width < 2 or rect.height < 2:
                continue
            fills.append(Fill(rect.x0, rect.y0, rect.x1, rect.y1, color, order))
    return words, fills


def matrix_week_grids(pdf_bytes: bytes) -> list[WeekGrid]:
    """Split an IV-rok style matrix into week grids with column alignment.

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
    """Read ordered candidate week numbers from an IV-rok style matrix header.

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


def _table_grid(
    rows: list[list[str | None]], page: int, table: int, seen: set[int]
) -> WeekGrid | None:
    """First header group plus following data rows; None when headerless."""
    columns: tuple[int | None, ...] | None = None
    data: list[tuple[str | None, ...]] = []
    for row in rows:
        if _is_labeled_header(row):
            if columns is not None:
                if _has_new_weeks(_header_columns(row), seen):
                    raise ValueError(
                        f"second week header with new weeks in one table: {row!r}"
                    )
                continue
            columns = _header_columns(row)
            if not _claim_new_weeks(columns, seen):
                return None
        elif columns is None and seen and _is_continuation_header(row):
            columns = _header_columns(row)
            # Unlike a labeled header, a bare continuation row still anchors
            # the columns even when it brings no new weeks; only the `seen`
            # claim is skipped.
            _claim_continuation_weeks(columns, seen)
        elif columns is not None:
            if _is_continuation_header(row):
                raise ValueError(
                    f"split week header inside one table is not supported: {row!r}"
                )
            data.append(tuple(row))
    if columns is None:
        return None
    return WeekGrid(page=page, table=table, columns=columns, rows=tuple(data))


def _has_new_weeks(columns: tuple[int | None, ...], seen: set[int]) -> bool:
    """Whether a repeated header introduces any week not seen before."""
    return any(week is not None and week not in seen for week in columns)


def _claim_new_weeks(columns: tuple[int | None, ...], seen: set[int]) -> bool:
    """Record a labeled header's weeks; False when it brings nothing new."""
    candidate = [week for week in columns if week is not None]
    if not candidate or all(week in seen for week in candidate):
        return False
    seen.update(candidate)
    return True


def _claim_continuation_weeks(columns: tuple[int | None, ...], seen: set[int]) -> None:
    """Record a bare header row's weeks unless any of them was seen before."""
    candidate = [week for week in columns if week is not None]
    if candidate and all(week not in seen for week in candidate):
        seen.update(candidate)


def _header_columns(row: list[str | None]) -> tuple[int | None, ...]:
    """Map one header row's cells to weeks, gaps and blanks as None."""
    labeled = _is_labeled_header(row)
    cells = row[1:] if labeled else row
    columns: list[int | None] = [None] if labeled else []
    for cell in cells:
        text = (cell or "").strip()
        if not text or _GAP_RANGE.match(text):
            columns.append(None)
        else:
            columns.append(_parse_week(text, row))
    return tuple(columns)


def _is_labeled_header(row: list[str | None]) -> bool:
    # Match the 'tydzień' stem: files with broken font encodings surface the
    # ń as a placeholder like 'Tydzie?' instead of 'Tydzień'.
    return bool(row) and "tydzie" in _ascii_fold(row[0] or "")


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


def _ascii_fold(text: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(char)
    )
