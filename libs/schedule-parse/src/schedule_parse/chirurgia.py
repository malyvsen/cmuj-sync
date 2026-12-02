"""Year IV Chirurgia date table: subject rows by explicit calendar dates."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime

import pymupdf
from calendar_types import WARSAW_TZ, Event, SourceRef, warsaw_now
from cmuj_sources import Source
from teaching_calendar import ascii_fold

from .shared import (
    DEFAULT_BLOCK_HOURS,
    academic_start_year,
    check_file_groups,
    is_past_block,
    resolve_hours,
)

logger = logging.getLogger(__name__)

MONTHS = {
    "X": 10,
    "XI": 11,
    "XII": 12,
    "I": 1,
    "II": 2,
    "III": 3,
    "IV": 4,
    "V": 5,
    "VI": 6,
}

# Folded Polish weekday labels as printed in the table (Pn, Wt, Śr, Cz, ...).
WEEKDAYS = {
    "pn": 0,
    "wt": 1,
    "sr": 2,
    "cz": 3,
    "czw": 3,
    "pt": 4,
    "sob": 5,
    "nd": 6,
}

DEAN_PATTERN = re.compile(r"^\d+$")


@dataclass(frozen=True)
class _ChirurgiaConfig:
    """Effective per-source Chirurgia configuration (registry fields over defaults)."""

    block_hours: tuple[int, int, int, int]


@dataclass(frozen=True)
class _TableLabels:
    """Label-driven table geometry: month/weekday/date rows plus data start."""

    months: list[str]
    weekdays: list[str]
    dates: list[str]
    data_start: int


def parse_chirurgia(
    data: bytes, source: Source, *, cutoff: datetime | None = None
) -> list[Event]:
    """Parse one Chirurgia block table into one event per matching date.

    The table names explicit month/weekday/day triples, so no teaching
    calendar is consulted; dates resolve straight from the academic year.
    """
    if cutoff is None:
        cutoff = warsaw_now()
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("cutoff must be timezone-aware")
    config = _ChirurgiaConfig(
        block_hours=resolve_hours(
            source.block_hours, "block_hours", source.key, DEFAULT_BLOCK_HOURS
        )
    )
    start_year = academic_start_year(source)
    doc = pymupdf.open(stream=data)
    try:
        if not len(doc):
            raise ValueError(f"source {source.key!r} has no pages")
        events: list[Event] = []
        file_groups: set[str] = set()
        for page_number in range(len(doc)):
            tables = list(doc[page_number].find_tables())
            if not tables:
                raise ValueError(
                    f"source {source.key!r} page {page_number}: no Chirurgia table"
                )
            for table_number, table in enumerate(tables):
                table_events, table_groups = _table_events(
                    table.extract(),
                    page_number,
                    table_number,
                    source,
                    config,
                    start_year,
                    cutoff,
                )
                events.extend(table_events)
                file_groups |= table_groups
        check_file_groups(source, file_groups, "file dean groups")
        return sorted(events)
    finally:
        doc.close()


def _table_events(
    rows: list[list[str | None]],
    page: int,
    table: int,
    source: Source,
    config: _ChirurgiaConfig,
    start_year: int,
    cutoff: datetime,
) -> tuple[list[Event], set[str]]:
    """Events plus dean groups from one block table."""
    labeled = _labeled_rows(rows, page, table, source)
    months, weekdays, dates = labeled.months, labeled.weekdays, labeled.dates
    width = max(len(months), len(weekdays), len(dates))
    block = (rows[0][0] or "").strip() if rows and rows[0] else ""
    weeks = _week_row(rows, width)
    events: list[Event] = []
    file_groups: set[str] = set()
    for row_number in range(labeled.data_start, len(rows)):
        cells = rows[row_number]
        subject = _cell(cells, 0)
        if not subject:
            if any((cell or "").strip() for cell in cells[1:]):
                raise ValueError(
                    f"source {source.key!r} page {page} table {table} "
                    f"row {row_number}: classes without a subject"
                )
            logger.debug(
                "skipping subject-less row %s (page %s table %s)",
                row_number,
                page,
                table,
            )
            continue
        for column in range(1, width):
            day = _column_date(
                months, weekdays, dates, column, page, table, source, start_year
            )
            if day is None:
                continue
            if is_past_block(day, config.block_hours, cutoff):
                past_code = _cell(cells, column)
                if past_code and DEAN_PATTERN.match(past_code):
                    file_groups.add(past_code)
                continue
            code = _cell(cells, column)
            if not code:
                continue
            if not DEAN_PATTERN.match(code):
                raise ValueError(
                    f"source {source.key!r} page {page} table {table} "
                    f"row {row_number} col {column}: invalid dean group {code!r}"
                )
            file_groups.add(code)
            week = weeks[column - 1] if column - 1 < len(weeks) else ""
            events.extend(
                _dated_event(
                    page,
                    table,
                    row_number,
                    source,
                    config,
                    subject,
                    code,
                    day,
                    week,
                    block,
                )
            )
    return events, file_groups


def _labeled_rows(
    rows: list[list[str | None]], page: int, table: int, source: Source
) -> _TableLabels:
    """Month/weekday/date rows by first-cell label; data starts after dates.

    Labels match ascii-folded, so font subset quirks in diacritics cannot
    misroute the geometry.
    """
    found: dict[str, list[str]] = {}
    data_start = -1
    for row_number, cells in enumerate(rows):
        first = ascii_fold(cells[0]).strip() if cells and cells[0] else ""
        if first in ("miesiac", "dzien tygodnia", "data"):
            found[first] = [(cell or "").strip() for cell in cells]
            if first == "data":
                data_start = row_number + 1
    for label in ("miesiac", "dzien tygodnia", "data"):
        if label not in found:
            raise ValueError(
                f"source {source.key!r} page {page} table {table}: no {label!r} row"
            )
    return _TableLabels(
        months=found["miesiac"],
        weekdays=found["dzien tygodnia"],
        dates=found["data"],
        data_start=data_start,
    )


def _cell(cells: list[str | None], column: int) -> str:
    """Stripped cell text; short rows and empty cells read as empty."""
    if column >= len(cells):
        return ""
    value = cells[column]
    if not isinstance(value, str):
        return ""
    return value.strip()


def _week_row(rows: list[list[str | None]], width: int) -> list[str]:
    """Forward-filled teaching weeks, decorative only; blanks stay blank."""
    for cells in rows:
        first = ascii_fold(cells[0]).strip() if cells and cells[0] else ""
        if first.startswith("tygodnie"):
            weeks: list[str] = []
            current = ""
            for column in range(1, width):
                cell = _cell(cells, column)
                if cell:
                    current = cell
                weeks.append(current)
            return weeks
    return [""] * (width - 1)


def _column_date(
    months: list[str],
    weekdays: list[str],
    dates: list[str],
    column: int,
    page: int,
    table: int,
    source: Source,
    start_year: int,
) -> date | None:
    """Calendar date for one column; empty date cells mean no class that day."""
    for row, label in (
        (months, "miesiąc"),
        (weekdays, "dzień tygodnia"),
        (dates, "data"),
    ):
        if column >= len(row):
            raise ValueError(
                f"source {source.key!r} page {page} table {table} "
                f"col {column}: short {label} row"
            )
    month_text, weekday_text, day_text = months[column], weekdays[column], dates[column]
    if not day_text:
        return None
    if month_text not in MONTHS:
        raise ValueError(
            f"source {source.key!r} page {page} table {table} "
            f"col {column}: unknown month {month_text!r}"
        )
    try:
        day_number = int(day_text)
    except ValueError:
        raise ValueError(
            f"source {source.key!r} page {page} table {table} "
            f"col {column}: invalid day {day_text!r}"
        ) from None
    month = MONTHS[month_text]
    year = start_year if month >= 10 else start_year + 1
    try:
        day = date(year, month, day_number)
    except ValueError:
        raise ValueError(
            f"source {source.key!r} page {page} table {table} "
            f"col {column}: invalid calendar date {day_text!r} {month_text!r}"
        ) from None
    expected = WEEKDAYS.get(ascii_fold(weekday_text).strip().rstrip("."))
    if expected is None:
        raise ValueError(
            f"source {source.key!r} page {page} table {table} "
            f"col {column}: unrecognized weekday {weekday_text!r}"
        )
    if day.weekday() != expected:
        raise ValueError(
            f"source {source.key!r} page {page} table {table} "
            f"col {column}: weekday does not match date: "
            f"{day_text!r} {month_text!r}"
        )
    return day


def _dated_event(
    page: int,
    table: int,
    row_number: int,
    source: Source,
    config: _ChirurgiaConfig,
    subject: str,
    dean: str,
    day: date,
    week: str,
    block: str,
) -> list[Event]:
    """One event for one dean-group cell on its explicit date."""
    start_hour, start_minute, end_hour, end_minute = config.block_hours
    parts = [
        f"Tydzień dydaktyczny {week}" if week else "",
        block,
        source.key,
    ]
    return [
        Event(
            title=f"{subject} (blok {dean})",
            start=datetime(
                day.year,
                day.month,
                day.day,
                start_hour,
                start_minute,
                tzinfo=WARSAW_TZ,
            ),
            end=datetime(
                day.year, day.month, day.day, end_hour, end_minute, tzinfo=WARSAW_TZ
            ),
            source_ref=SourceRef(
                url=source.url, page=page, table=table, row=row_number
            ),
            group=dean,
            year=source.year,
            subject=subject,
            location="",
            description="; ".join(part for part in parts if part),
        )
    ]
