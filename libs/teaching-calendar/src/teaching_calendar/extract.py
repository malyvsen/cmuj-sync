"""PDF-table extractor for the year-matrix teaching-week header row."""

from __future__ import annotations

import re
import unicodedata

import pymupdf

GAP_MARKER = re.compile(r"^\d+\s*[–—-]\s*\d+$")


def extract_matrix_weeks(pdf_bytes: bytes) -> list[int]:
    """Read ordered teaching-week numbers from an IV-rok style matrix header.

    Page 0 holds one table per week block; the first block's header row starts
    with a 'Tydzień ...' cell, continuation blocks are bare week-number rows.
    Merged session-gap labels like '16-17' are not weeks and are skipped.
    A repeated header with only already-seen weeks describes a parallel
    row-grid sharing the same columns and is ignored; a bare all-integer row
    counts as a continuation block only when all its weeks are new.
    """
    blocks: list[list[int]] = []
    seen: set[int] = set()
    for page in pymupdf.open(stream=pdf_bytes, filetype="pdf"):
        tables = list(page.find_tables())
        tables.sort(key=lambda table: table.bbox[0])
        for table in tables:
            for row in table.extract():
                if _is_labeled_header(row):
                    candidate = _row_weeks(row[1:], row)
                    if not all(week in seen for week in candidate):
                        blocks.append(candidate)
                        seen.update(candidate)
                elif seen and _is_continuation_header(row):
                    candidate = _row_weeks(row, row)
                    if candidate and all(week not in seen for week in candidate):
                        blocks.append(candidate)
                        seen.update(candidate)
    if not blocks:
        raise ValueError("no teaching-week header row found in matrix PDF")
    return [week for block in blocks for week in block]


def _is_labeled_header(row: list[str | None]) -> bool:
    return bool(row) and "tydzien" in _ascii_fold(row[0] or "")


def _is_continuation_header(row: list[str | None]) -> bool:
    cells = [(cell or "").strip() for cell in row]
    non_empty = [cell for cell in cells if cell]
    return len(non_empty) >= 2 and all(cell.isdigit() for cell in non_empty)


def _row_weeks(cells: list[str | None], row: list[str | None]) -> list[int]:
    weeks: list[int] = []
    for cell in cells:
        text = (cell or "").strip()
        if not text or GAP_MARKER.match(text):
            continue
        weeks.append(_parse_week(text, row))
    return weeks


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
