"""Neurology Rozpis xlsx: date-first-column schedules fanning out per subgroup."""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass
from datetime import datetime

import openpyxl
from calendar_types import WARSAW_TZ, Event, SourceRef
from cmuj_sources import Source
from openpyxl.cell.cell import Cell
from openpyxl.worksheet.worksheet import Worksheet

logger = logging.getLogger(__name__)

SUBJECT = "Neurologia"

DATE_PATTERN = re.compile(r"^(\d{1,2})\.(\d{1,2})(?:\s*\(([^)]*)\))?\s*$")
TIME_PATTERN = re.compile(r"^(\d{1,2})[.:](\d{2})\s*-\s*(\d{1,2})[.:](\d{2})$")
WEEKDAYS = {"pon": 0, "wt": 1, "śr": 2, "cz": 3, "czw": 3, "pt": 4, "sob": 5, "nd": 6}

DATE_COLUMN = 1
TIME_COLUMN = 2
TYPE_COLUMN = 3


@dataclass(frozen=True)
class _Header:
    row: int
    sheet: str
    place_column: int
    topic_column: int | None
    subgroup_columns: dict[str, int]


def parse_neurology_rozpis(data: bytes, source: Source) -> list[Event]:
    """Parse one neurology Rozpis workbook into one event per non-empty cell."""
    start_year = _academic_start_year(source)
    workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    try:
        sheet, header = _find_header(workbook, source, start_year)
        return sorted(_read_events(sheet, source, header, start_year))
    finally:
        workbook.close()


def _academic_start_year(source: Source) -> int:
    match = re.fullmatch(r"(\d{4})/(\d{4})", source.academic_year)
    if match is None or int(match.group(2)) != int(match.group(1)) + 1:
        raise ValueError(f"source {source.key!r} has invalid academic year")
    return int(match.group(1))


def _find_header(
    workbook: openpyxl.Workbook, source: Source, start_year: int
) -> tuple[Worksheet, _Header]:
    for sheet in workbook.worksheets:
        header = _read_header(sheet, source, start_year)
        if header is not None:
            return sheet, header
    raise ValueError(f"source {source.key!r} has no Rozpis schedule sheet")


def _read_header(sheet: Worksheet, source: Source, start_year: int) -> _Header | None:
    for row in sheet.iter_rows(min_row=1, max_row=10):
        cells = list(row)
        place_column = next(
            (
                cell.column
                for cell in cells
                if isinstance(cell.value, str)
                and cell.value.strip().lower() == "miejsce"
            ),
            None,
        )
        if place_column is None:
            continue
        return _build_header(
            sheet.title, row[0].row, cells, place_column, source, start_year
        )
    return None


def _build_header(
    sheet: str,
    row: int,
    cells: list[Cell],
    place_column: int,
    source: Source,
    start_year: int,
) -> _Header:
    subgroups: dict[str, int] = {}
    for cell in cells:
        if isinstance(cell.value, str) and str(cell.value).strip() in source.groups:
            if not isinstance(cell.column, int):
                raise ValueError(
                    f"source {source.key!r} sheet {sheet!r} has an invalid column"
                )
            subgroups[str(cell.value).strip()] = cell.column
    if set(subgroups) != set(source.groups):
        raise ValueError(
            f"source {source.key!r} groups {sorted(source.groups)} "
            f"do not match sheet {sheet!r} row {row}: {sorted(subgroups)}"
        )
    topic_column = next(
        (
            cell.column
            for cell in cells
            if isinstance(cell.value, str)
            and str(cell.value).strip().lower().startswith("temat")
        ),
        None,
    )
    year_cell = cells[DATE_COLUMN - 1].value
    if isinstance(year_cell, int) and year_cell != start_year:
        raise ValueError(
            f"source {source.key!r} sheet {sheet!r} year {year_cell} "
            f"does not match registry {start_year}"
        )
    return _Header(
        row=row,
        sheet=sheet,
        place_column=place_column,
        topic_column=topic_column,
        subgroup_columns=subgroups,
    )


def _read_events(
    sheet: Worksheet,
    source: Source,
    header: _Header,
    start_year: int,
) -> list[Event]:
    events: list[Event] = []
    current_day: tuple[int, int] | None = None
    subgroup_items = sorted(header.subgroup_columns.items())
    for row in sheet.iter_rows(min_row=header.row + 1):
        if _is_empty_row(row):
            continue
        day = _parse_day(row[DATE_COLUMN - 1].value, start_year)
        if day is not None:
            current_day = day
        slot = _parse_slot(row[TIME_COLUMN - 1].value)
        if slot is None:
            if _has_class_signals(row, header, subgroup_items):
                raise ValueError(
                    f"sheet {header.sheet!r} row {row[0].row}: "
                    "class without a time range"
                )
            logger.debug("skipping unscheduled row %s", row[0].row)
            continue
        if current_day is None:
            raise ValueError(
                f"sheet {header.sheet!r} row {row[0].row}: class before any date"
            )
        events.extend(
            _row_events(
                row, source, header, subgroup_items, current_day, slot, start_year
            )
        )
    return events


def _is_empty_row(row: tuple[Cell, ...]) -> bool:
    return all(cell.value is None for cell in row)


def _parse_day(value: object, start_year: int) -> tuple[int, int] | None:
    if not isinstance(value, str) or not value.strip():
        return None
    match = DATE_PATTERN.match(value.strip())
    if match is None:
        raise ValueError(f"unrecognized date cell: {value!r}")
    day, month, weekday = int(match.group(1)), int(match.group(2)), match.group(3)
    year = start_year if month >= 10 else start_year + 1
    try:
        resolved = datetime(year, month, day)
    except ValueError:
        raise ValueError(f"invalid calendar date: {value!r}") from None
    if weekday is not None and weekday.strip():
        expected = WEEKDAYS.get(weekday.strip().lower())
        if expected is None:
            raise ValueError(f"unrecognized weekday in date cell: {value!r}")
        if resolved.weekday() != expected:
            raise ValueError(f"weekday does not match date: {value!r}")
    return day, month


def _parse_slot(value: object) -> tuple[int, int, int, int] | None:
    if not isinstance(value, str) or not value.strip():
        return None
    match = TIME_PATTERN.match(value.strip())
    if match is None:
        raise ValueError(f"unrecognized time range: {value!r}")
    return (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        int(match.group(4)),
    )


def _has_class_signals(
    row: tuple[Cell, ...],
    header: _Header,
    subgroup_items: list[tuple[str, int]],
) -> bool:
    type_value = row[TYPE_COLUMN - 1].value
    if isinstance(type_value, str) and type_value.strip():
        return True
    return any(
        row[column - 1].value is not None and str(row[column - 1].value).strip()
        for _, column in subgroup_items
    )


def _row_events(
    row: tuple[Cell, ...],
    source: Source,
    header: _Header,
    subgroup_items: list[tuple[str, int]],
    day: tuple[int, int],
    slot: tuple[int, int, int, int],
    start_year: int,
) -> list[Event]:
    raw_type = row[TYPE_COLUMN - 1].value
    kind = raw_type.strip().lower() if isinstance(raw_type, str) else ""
    instructor_cells = [
        (group, row[column - 1].value) for group, column in subgroup_items
    ]
    if not kind:
        if any(cell is not None and str(cell).strip() for _, cell in instructor_cells):
            raise ValueError(
                f"sheet {header.sheet!r} row {row[0].row}: classes without a type"
            )
        return []
    topic = _parse_topic(row, header)
    title = f"{SUBJECT} {kind}: {topic}" if topic else f"{SUBJECT} {kind}"
    row_place = _parse_place(row[header.place_column - 1].value)
    start, end = _slot_datetimes(day, slot, start_year)
    events: list[Event] = []
    for group, cell in instructor_cells:
        if cell is None or not str(cell).strip():
            continue
        instructor, embedded_place = _parse_instructor(str(cell))
        events.append(
            Event(
                title=title,
                start=start,
                end=end,
                source_ref=SourceRef(
                    url=source.url, sheet=header.sheet, row=row[0].row
                ),
                group=group,
                year=source.year,
                subject=SUBJECT,
                location=row_place or embedded_place or "",
                description=instructor,
            )
        )
    return events


def _parse_topic(row: tuple[Cell, ...], header: _Header) -> str | None:
    if header.topic_column is None:
        return None
    value = row[header.topic_column - 1].value
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _parse_place(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _parse_instructor(cell: str) -> tuple[str, str | None]:
    name, separator, place = cell.partition("(")
    if not separator:
        return cell.strip(), None
    return name.strip(), place.rstrip(")").strip() or None


def _slot_datetimes(
    day: tuple[int, int], slot: tuple[int, int, int, int], start_year: int
) -> tuple[datetime, datetime]:
    month = day[1]
    year = start_year if month >= 10 else start_year + 1
    start = datetime(year, month, day[0], slot[0], slot[1], tzinfo=WARSAW_TZ)
    end = datetime(year, month, day[0], slot[2], slot[3], tzinfo=WARSAW_TZ)
    if end <= start:
        raise ValueError(f"time range ends before it starts: {slot!r}")
    return start, end
