"""Department Rozpis xlsx: date-first-column schedules fanning out per subgroup."""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime

import openpyxl
from calendar_types import WARSAW_TZ, Event, SourceRef, resolve_cutoff
from cmuj_sources import Source
from openpyxl.cell.cell import Cell
from openpyxl.worksheet.worksheet import Worksheet

from .presentation import expand_location, neurology_title
from .shared import academic_start_year, check_file_groups, is_past_block

logger = logging.getLogger(__name__)

DEFAULT_SUBJECT = "Neurologia"

#: Canonical description for rows whose kind came from a join note.
JOIN_NOTE_DESCRIPTION = "Ćwiczenia z innymi grupami WL"

# The Polish academic year starts in October: dates from October on belong to
# the first calendar year of the "YYYY/YYYY" range, earlier months to the second.
ACADEMIC_YEAR_START_MONTH = 10

DATE_PATTERN = re.compile(
    r"^(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?(?:\s*\(([^)]*)\))?\s*$"
)
TIME_PATTERN = re.compile(r"^(\d{1,2})[.:](\d{2})\s*-\s*(\d{1,2})[.:](\d{2})$")
LEGEND_PATTERN = re.compile(r"^([A-Z0-9]+)\s*[-–]\s*(.+)$")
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


def parse_neurology_rozpis(
    data: bytes, source: Source, *, cutoff: datetime | None = None
) -> list[Event]:
    """Parse one department Rozpis workbook into one event per non-empty cell."""
    cutoff = resolve_cutoff(cutoff)
    start_year = academic_start_year(source)
    workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    try:
        sheet, headers = _find_headers(workbook, source, start_year)
        legend = _read_legend(sheet)
        return sorted(_read_events(sheet, source, headers, start_year, cutoff, legend))
    finally:
        workbook.close()


def _find_headers(
    workbook: openpyxl.Workbook, source: Source, start_year: int
) -> tuple[Worksheet, list[_Header]]:
    for sheet in workbook.worksheets:
        headers = _read_headers(sheet, source, start_year)
        if headers:
            return sheet, headers
    raise ValueError(f"source {source.key!r} has no Rozpis schedule sheet")


def _read_headers(sheet: Worksheet, source: Source, start_year: int) -> list[_Header]:
    """One header per Miejsce-anchored block; date/time shared from each row."""
    headers: list[_Header] = []
    for row in sheet.iter_rows(min_row=1):
        cells = list(row)
        places = _miejce_columns(sheet.title, row[0].row, cells, source)
        if not places:
            continue
        date_column, time_column = _resolve_day_columns(
            sheet.title, row[0].row, cells, places, source, start_year
        )
        temat_columns = _temat_columns(cells)
        for place_column in places:
            headers.append(
                _build_block_header(
                    sheet.title,
                    row[0].row,
                    cells,
                    place_column,
                    date_column,
                    time_column,
                    temat_columns,
                    source,
                )
            )
    if not headers:
        return []
    covered = set().union(*(set(header.subgroup_columns) for header in headers))
    check_file_groups(source, covered, f"sheet {sheet.title!r}: blocks cover")
    return headers


def _miejce_columns(
    sheet: str, row: int, cells: list[Cell], source: Source
) -> list[int]:
    """1-based columns literally headed 'Miejsce', loud on exotic columns."""
    places: list[int] = []
    for cell in cells:
        if _normalize_header(cell.value) != "miejsce":
            continue
        if not isinstance(cell.column, int):
            raise TypeError(
                f"source {source.key!r} sheet {sheet!r} row {row}: "
                "'Miejsce' has an invalid column"
            )
        places.append(cell.column)
    return places


def _temat_columns(cells: list[Cell]) -> list[int]:
    """1-based columns headed 'Temat ...', skipping exotic columns silently."""
    return [
        cell.column
        for cell in cells
        if _normalize_header(cell.value).startswith("temat")
        and isinstance(cell.column, int)
    ]


def _normalize_header(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        return ""
    return " ".join(value.split()).casefold()


def _resolve_day_columns(
    sheet: str,
    row: int,
    cells: list[Cell],
    places: list[int],
    source: Source,
    start_year: int,
) -> tuple[int, int]:
    """Date/time columns for one header row: the year cell plus its neighbour."""
    year_columns = [
        cell.column
        for cell in cells
        if isinstance(cell.value, int) and isinstance(cell.column, int)
    ]
    if year_columns:
        date_column = year_columns[0]
    else:
        date_column = min(places) - 3
    if date_column < 1:
        raise ValueError(
            f"source {source.key!r} sheet {sheet!r} row {row}: "
            "need date, time, and type columns before 'miejsce'"
        )
    end_year = start_year + 1
    year_cell = cells[date_column - 1].value
    if isinstance(year_cell, int) and year_cell not in (start_year, end_year):
        raise ValueError(
            f"source {source.key!r} sheet {sheet!r} year {year_cell} "
            f"does not match registry {start_year}/{end_year}"
        )
    return date_column, date_column + 1


def _build_block_header(
    sheet: str,
    row: int,
    cells: list[Cell],
    place_column: int,
    date_column: int,
    time_column: int,
    temat_columns: list[int],
    source: Source,
) -> _Header:
    if place_column < 2:
        raise ValueError(
            f"source {source.key!r} sheet {sheet!r} row {row}: "
            "need date, time, and type columns before 'miejsce'"
        )
    type_column = place_column - 1
    wanted = {_normalize_header(group): group for group in source.groups}
    subgroups: dict[str, int] = {}
    for cell in cells[place_column:]:
        normalized = _normalize_header(cell.value)
        if normalized not in wanted:
            break
        if not isinstance(cell.column, int):
            raise TypeError(
                f"source {source.key!r} sheet {sheet!r} row {row}: "
                "subgroup has an invalid column"
            )
        subgroups[wanted[normalized]] = cell.column
    if not subgroups:
        raise ValueError(
            f"source {source.key!r} sheet {sheet!r} row {row} "
            f"column {place_column}: 'Miejsce' block has no subgroup columns"
        )
    run = list(subgroups.values())
    topic_column = min(
        temat_columns,
        key=lambda column: min(abs(column - group) for group in run),
        default=None,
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


def _read_legend(sheet: Worksheet) -> dict[str, str]:
    """Code to description from `CODE - rest` rows; fail-open."""
    legend: dict[str, str] = {}
    for row in sheet.iter_rows():
        for cell in row:
            if not isinstance(cell.value, str) or not cell.value.strip():
                continue
            match = LEGEND_PATTERN.match(cell.value.strip())
            if match is None:
                continue
            code, rest = match.group(1), match.group(2).strip()
            if code not in legend and rest:
                legend[code] = rest
    return legend


def _read_events(
    sheet: Worksheet,
    source: Source,
    headers: list[_Header],
    start_year: int,
    cutoff: datetime,
    legend: dict[str, str],
) -> list[Event]:
    events: list[Event] = []
    first = headers[0]
    per_block = [
        (header, sorted(header.subgroup_columns.items())) for header in headers
    ]
    current_day: date | None = None
    for row in sheet.iter_rows(min_row=first.row + 1):
        if _is_empty_row(row):
            continue
        day = _parse_day(row[first.date_column - 1].value, start_year)
        if day is not None:
            current_day = day
            if day < cutoff.date():
                continue
        slot = _parse_slot(row[first.time_column - 1].value)
        if slot is None:
            if current_day is not None and current_day < cutoff.date():
                continue
            if any(
                _has_class_signals(row, header, items) for header, items in per_block
            ):
                raise ValueError(
                    f"sheet {first.sheet!r} row {row[0].row}: "
                    "class without a time range"
                )
            logger.debug("skipping unscheduled row %s", row[0].row)
            continue
        if current_day is None:
            raise ValueError(
                f"sheet {first.sheet!r} row {row[0].row}: class before any date"
            )
        if is_past_block(current_day, slot, cutoff):
            continue
        for header, items in per_block:
            events.extend(
                _row_events(row, source, header, items, current_day, slot, legend)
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
    legend: dict[str, str],
) -> list[Event]:
    raw_type = row[header.type_column - 1].value
    kind = raw_type.strip().lower() if isinstance(raw_type, str) else ""
    instructor_cells = [
        (group, row[column - 1].value) for group, column in subgroup_items
    ]
    kind_inferred = not kind
    if not kind:
        kind = _typeless_kind(row, header, instructor_cells)
        if kind is None:
            return []
    subject = source.subject or DEFAULT_SUBJECT
    topic = _parse_topic(row, header)
    title = neurology_title(subject, kind, topic)
    row_place = _parse_place(row[header.place_column - 1].value)
    start, end = _slot_datetimes(day, slot)
    events: list[Event] = []
    for group, cell in instructor_cells:
        if cell is None or not str(cell).strip():
            continue
        text = str(cell).strip()
        if text.casefold() == "brak":
            continue
        instructor, embedded_place = _parse_instructor(text)
        if kind_inferred:
            instructor = JOIN_NOTE_DESCRIPTION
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
                location=expand_location(row_place or embedded_place or "", legend),
                description=instructor,
            )
        )
    return events


def _typeless_kind(
    row: tuple[Cell, ...],
    header: _Header,
    instructor_cells: list[tuple[str, object]],
) -> str | None:
    """Kind for rows without a class type, loud on anything unexpected.

    A subgroup cell may name the kind itself instead of the type column: a
    join note ("ĆWICZEŃ / Z INNYMI GRUPAMI WL") reads as exercises, while
    BRAK marks an explicit absence. Anything else without a type is malformed.
    """
    texts = [
        str(cell).strip()
        for _, cell in instructor_cells
        if cell is not None and str(cell).strip()
    ]
    if not texts or all(text.casefold() == "brak" for text in texts):
        return None
    if all(
        text.casefold() == "brak" or _join_note_kind(text) is not None for text in texts
    ):
        return "ćwiczenia"
    raise ValueError(f"sheet {header.sheet!r} row {row[0].row}: classes without a type")


def _join_note_kind(text: str) -> str | None:
    """Class kind named inside a subgroup cell itself, if it names one."""
    normalized = " ".join(text.split()).casefold()
    if "ćwicz" in normalized or "z innymi grupami" in normalized:
        return "ćwiczenia"
    return None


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
