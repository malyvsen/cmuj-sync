"""Department Rozpis xlsx: date-first-column schedules fanning out per subgroup."""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime

import openpyxl
from calendar_types import WARSAW_TZ, Event, SourceRef
from cmuj_sources import Source
from openpyxl.cell.cell import Cell
from openpyxl.worksheet.worksheet import Worksheet

logger = logging.getLogger(__name__)

DEFAULT_SUBJECT = "Neurologia"

# The Polish academic year starts in October: dates from October on belong to
# the first calendar year of the "YYYY/YYYY" range, earlier months to the second.
ACADEMIC_YEAR_START_MONTH = 10

DATE_PATTERN = re.compile(
    r"^(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?(?:\s*\(([^)]*)\))?\s*$"
)
TIME_PATTERN = re.compile(r"^(\d{1,2})[.:](\d{2})\s*-\s*(\d{1,2})[.:](\d{2})$")
WEEKDAYS = {"pon": 0, "wt": 1, "śr": 2, "cz": 3, "czw": 3, "pt": 4, "sob": 5, "nd": 6}


@dataclass(frozen=True)
class _Header:
    row: int
    sheet: str
    date_column: int
    time_column: int
    type_column: int
    place_column: int
    topic_column: int | None
    subgroup_columns: dict[str, int]


def parse_neurology_rozpis(data: bytes, source: Source) -> list[Event]:
    """Parse one department Rozpis workbook into one event per non-empty cell."""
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
    for row in sheet.iter_rows(min_row=1):
        cells = list(row)
        place_column = next(
            (
                cell.column
                for cell in cells
                if _normalize_header(cell.value) == "miejsce"
            ),
            None,
        )
        if place_column is None:
            continue
        return _build_header(
            sheet.title, row[0].row, cells, place_column, source, start_year
        )
    return None


def _normalize_header(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        return ""
    return " ".join(value.split()).casefold()


def _build_header(
    sheet: str,
    row: int,
    cells: list[Cell],
    place_column: int,
    source: Source,
    start_year: int,
) -> _Header:
    if not isinstance(place_column, int) or place_column < 4:
        raise ValueError(
            f"source {source.key!r} sheet {sheet!r} row {row}: "
            "need date, time, and type columns before 'miejsce'"
        )
    date_column, time_column, type_column = (
        place_column - 3,
        place_column - 2,
        place_column - 1,
    )
    wanted = {_normalize_header(group): group for group in source.groups}
    subgroups: dict[str, int] = {}
    for cell in cells:
        normalized = _normalize_header(cell.value)
        if normalized in wanted:
            if not isinstance(cell.column, int):
                raise ValueError(
                    f"source {source.key!r} sheet {sheet!r} has an invalid column"
                )
            subgroups[wanted[normalized]] = cell.column
    if set(subgroups) != set(source.groups):
        found = sorted(
            {
                cell.value.strip()
                for cell in cells
                if isinstance(cell.value, str) and cell.value.strip()
            }
        )
        raise ValueError(
            f"source {source.key!r} groups {sorted(source.groups)} "
            f"do not match sheet {sheet!r} row {row}: {found}"
        )
    topic_column = next(
        (
            cell.column
            for cell in cells
            if _normalize_header(cell.value).startswith("temat")
        ),
        None,
    )
    end_year = start_year + 1
    year_cell = cells[date_column - 1].value
    if isinstance(year_cell, int) and year_cell not in (start_year, end_year):
        raise ValueError(
            f"source {source.key!r} sheet {sheet!r} year {year_cell} "
            f"does not match registry {start_year}/{end_year}"
        )
    return _Header(
        row=row,
        sheet=sheet,
        date_column=date_column,
        time_column=time_column,
        type_column=type_column,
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
    current_day: date | None = None
    subgroup_items = sorted(header.subgroup_columns.items())
    for row in sheet.iter_rows(min_row=header.row + 1):
        if _is_empty_row(row):
            continue
        day = _parse_day(row[header.date_column - 1].value, start_year)
        if day is not None:
            current_day = day
        slot = _parse_slot(row[header.time_column - 1].value)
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
            _row_events(row, source, header, subgroup_items, current_day, slot)
        )
    return events


def _is_empty_row(row: tuple[Cell, ...]) -> bool:
    return all(cell.value is None for cell in row)


def _parse_day(value: object, start_year: int) -> date | None:
    end_year = start_year + 1
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    match = DATE_PATTERN.match(value.strip())
    if match is None:
        raise ValueError(f"unrecognized date cell: {value!r}")
    day, month, year_text, weekday = (
        int(match.group(1)),
        int(match.group(2)),
        match.group(3),
        match.group(4),
    )
    if year_text is None:
        year = start_year if month >= ACADEMIC_YEAR_START_MONTH else end_year
    else:
        year = int(year_text) + (2000 if len(year_text) == 2 else 0)
        if year not in (start_year, end_year):
            raise ValueError(f"date {value!r} is outside {start_year}/{end_year}")
    try:
        resolved = date(year, month, day)
    except ValueError:
        raise ValueError(f"invalid calendar date: {value!r}") from None
    if weekday is not None and weekday.strip():
        expected = WEEKDAYS.get(weekday.strip().lower())
        if expected is None:
            raise ValueError(f"unrecognized weekday in date cell: {value!r}")
        if resolved.weekday() != expected:
            raise ValueError(f"weekday does not match date: {value!r}")
    return resolved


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
    type_value = row[header.type_column - 1].value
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
    day: date,
    slot: tuple[int, int, int, int],
) -> list[Event]:
    raw_type = row[header.type_column - 1].value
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
    subject = source.subject or DEFAULT_SUBJECT
    topic = _parse_topic(row, header)
    title = f"{subject} {kind}: {topic}" if topic else f"{subject} {kind}"
    row_place = _parse_place(row[header.place_column - 1].value)
    start, end = _slot_datetimes(day, slot)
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
                subject=subject,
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
    day: date, slot: tuple[int, int, int, int]
) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day, slot[0], slot[1], tzinfo=WARSAW_TZ)
    end = datetime(day.year, day.month, day.day, slot[2], slot[3], tzinfo=WARSAW_TZ)
    if end <= start:
        raise ValueError(f"time range ends before it starts: {slot!r}")
    return start, end
