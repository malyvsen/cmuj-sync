"""PDF-table extractor for the year-matrix teaching-week header row."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import pymupdf

GAP_MARKER = re.compile(r"^\d+\s*[–—-]\s*\d+$")


@dataclass(frozen=True)
class WeekGrid:
    """One week-block table: column week numbers plus the non-header rows."""

    page: int
    table: int
    columns: tuple[int | None, ...]
    rows: tuple[tuple[str | None, ...], ...]


def matrix_week_grids(pdf_bytes: bytes) -> list[WeekGrid]:
    """Split an IV-rok style matrix into week grids with column alignment.

    Each grid maps its table's columns to teaching weeks (None for the label
    and gap columns); rows holds every non-header row for the caller to
    classify. Merged session-gap labels like '16-17' are not weeks. A bare
    all-integer row starts a continuation grid only when all its weeks are
    new; a repeated header with only already-seen weeks is skipped but its
    rows are still collected, as parallel row-grids share the same columns.
    """
    grids: list[WeekGrid] = []
    seen: set[int] = set()
    document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    for page_number in range(len(document)):
        page = document[page_number]
        tables = list(page.find_tables())
        tables.sort(key=lambda table: table.bbox[0])
        for table_number, table in enumerate(tables):
            grid = _table_grid(table.extract(), seen)
            if grid is not None:
                grids.append(
                    WeekGrid(
                        page=page_number,
                        table=table_number,
                        columns=grid[0],
                        rows=grid[1],
                    )
                )
    return grids


def extract_matrix_weeks(pdf_bytes: bytes) -> list[int]:
    """Read ordered teaching-week numbers from an IV-rok style matrix header."""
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
    rows: list[list[str | None]], seen: set[int]
) -> tuple[tuple[int | None, ...], tuple[tuple[str | None, ...], ...]] | None:
    """First header group plus following data rows; None when headerless."""
    columns: tuple[int | None, ...] | None = None
    data: list[tuple[str | None, ...]] = []
    for row in rows:
        if _is_labeled_header(row):
            if columns is not None:
                still_unseen = [
                    week
                    for week in _header_columns(row)
                    if week is not None and week not in seen
                ]
                if still_unseen:
                    raise ValueError(
                        f"second week header with new weeks in one table: {row!r}"
                    )
                continue
            columns = _header_columns(row)
            candidate = [week for week in columns if week is not None]
            if not candidate or all(week in seen for week in candidate):
                return None
            seen.update(candidate)
        elif columns is None and seen and _is_continuation_header(row):
            columns = _header_columns(row)
            candidate = [week for week in columns if week is not None]
            if not candidate or any(week in seen for week in candidate):
                continue
            seen.update(candidate)
        elif columns is not None:
            if _is_continuation_header(row):
                raise ValueError(
                    f"split week header inside one table is not supported: {row!r}"
                )
            data.append(tuple(row))
    if columns is None:
        return None
    return columns, tuple(data)


def _header_columns(row: list[str | None]) -> tuple[int | None, ...]:
    """Map one header row's cells to weeks, gaps and blanks as None."""
    labeled = _is_labeled_header(row)
    cells = row[1:] if labeled else row
    columns: list[int | None] = [None] if labeled else []
    for cell in cells:
        text = (cell or "").strip()
        if not text or GAP_MARKER.match(text):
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
