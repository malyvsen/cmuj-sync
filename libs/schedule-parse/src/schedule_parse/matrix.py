"""Year rotation matrix: group rows by teaching-week columns to block events."""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime

from calendar_types import (
    WARSAW_TZ,
    Event,
    SourceRef,
    TeachingCalendar,
    TeachingSystem,
)
from cmuj_sources import Source
from teaching_calendar import (
    AfternoonGrid,
    Fill,
    UnknownWeekError,
    WeekGrid,
    Word,
    load_default_calendar,
    matrix_afternoon_grids,
    matrix_week_grids,
    page_graphics,
    week_dates,
)

from .matrix_colors import color_assignments

logger = logging.getLogger(__name__)

# The rotation matrices parsed here run on the 5-day teaching system.
MATRIX_SYSTEM: TeachingSystem = "five_day"

BLOCK_START_HOUR = 8
BLOCK_START_MINUTE = 0
BLOCK_END_HOUR = 13
BLOCK_END_MINUTE = 30

AFTERNOON_START_HOUR = 14
AFTERNOON_START_MINUTE = 30
AFTERNOON_END_HOUR = 16
AFTERNOON_END_MINUTE = 45

LECTURE_START_HOUR = 14
LECTURE_START_MINUTE = 30
LECTURE_END_HOUR = 16
LECTURE_END_MINUTE = 0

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

SUBJECT_CODES = {
    "Neu": "Neurologia",
    "LAR": "Laryngologia",
    "MP": "Medycyna pracy",
    "PM": "Prawo i deontologia lekarska",
    "EBM": "Evidence-based medicine",
    "ZDR": "Zdrowie publiczne",
    "LAB": "Laboratoryjne nauczanie umiejętności klinicznych",
    "STOM": "Stomatologia",
}

GROUP_PATTERN = re.compile(r"^\d+$")
MULTIPLIER_PATTERN = re.compile(r"^(\d+)x(.+)$")

NON_SUBJECT_LABELS = {
    "fakultety / zajęcia dowolne",
    "sesja zimowa",
    "ferie zimowe",
    "sesja poprawkowa",
}


@dataclass(frozen=True)
class _TeachingColumn:
    """One matrix column resolved to its teaching week and dates."""

    week: int
    dates: list[date]


def parse_year_matrix(data: bytes, source: Source) -> list[Event]:
    """Parse an IV-rok style rotation matrix into per-date block placeholders."""
    calendar = load_default_calendar()
    grids = matrix_week_grids(data)
    afternoon = matrix_afternoon_grids(data)
    _validate_groups(grids, afternoon, source)
    graphics: dict[int, tuple[list[Word], list[Fill]]] = {}
    events: list[Event] = []
    for grid in grids:
        teaching = _teaching_columns(grid, source, calendar)
        morning = _grid_text_events(grid, source, teaching) + _color_morning_events(
            grid, source, teaching, graphics, data
        )
        if not morning and _has_group_rows(grid):
            logger.warning(
                "page %s table %s: group rows present but no morning assignments",
                grid.page,
                grid.table,
            )
        events.extend(morning)
    for grid in afternoon:
        events.extend(_afternoon_events(grid, source, calendar))
    return sorted(events)


def _validate_groups(
    grids: list[WeekGrid], afternoon: list[AfternoonGrid], source: Source
) -> None:
    if not source.groups:
        return
    file_groups = {
        str(row[0]).strip()
        for grid in grids
        for row in grid.rows
        if row and _is_group_label(row[0])
    } | {
        str(row[0]).strip()
        for grid in afternoon
        for row in grid.rows
        if row and _is_group_label(row[0])
    }
    if file_groups != set(source.groups):
        raise ValueError(
            f"source {source.key!r} groups {sorted(source.groups)} "
            f"do not match matrix groups {sorted(file_groups)}"
        )


def _is_group_label(value: str | None) -> bool:
    return value is not None and GROUP_PATTERN.match(value.strip()) is not None


def _teaching_columns(
    grid: WeekGrid, source: Source, calendar: TeachingCalendar
) -> dict[int, _TeachingColumn]:
    """Map column index to its teaching week and dates, skipping gaps loudly."""
    teaching: dict[int, _TeachingColumn] = {}
    for column, week in enumerate(grid.columns):
        if week is None:
            continue
        try:
            teaching[column] = _TeachingColumn(
                week, week_dates(calendar, MATRIX_SYSTEM, week)
            )
        except UnknownWeekError:
            _reject_real_subjects(grid, column, week)
    return teaching


def _reject_real_subjects(grid: WeekGrid, column: int, week: int) -> None:
    cells = [
        str(row[column]).strip()
        for row in grid.rows
        if column < len(row) and row[column] and str(row[column]).strip()
    ]
    for cell in cells:
        for token in cell.split():
            if _resolve_code(token) is not None:
                raise ValueError(
                    f"page {grid.page} table {grid.table}: "
                    f"real subject {token!r} under non-teaching week {week}"
                )
    if cells:
        logger.warning(
            "skipping non-teaching week %s with session labels %r", week, cells
        )


def _has_group_rows(grid: WeekGrid) -> bool:
    return any(row and _is_group_label(row[0]) for row in grid.rows)


def _color_morning_events(
    grid: WeekGrid,
    source: Source,
    teaching: dict[int, _TeachingColumn],
    graphics: dict[int, tuple[list[Word], list[Fill]]],
    data: bytes,
) -> list[Event]:
    """Morning block events resolved from cell fills via the legend."""
    words, fills = _graphics_for(data, graphics, grid.page)
    column_weeks = {column: resolved.week for column, resolved in teaching.items()}
    events: list[Event] = []
    for assignment in color_assignments(words, fills, grid, column_weeks):
        resolved = teaching[assignment.column]
        events.extend(
            _block_events(
                grid,
                source,
                assignment.row,
                assignment.group,
                assignment.subject,
                None,
                assignment.week,
                resolved.dates,
            )
        )
    return events


def _graphics_for(
    data: bytes,
    cache: dict[int, tuple[list[Word], list[Fill]]],
    page: int,
) -> tuple[list[Word], list[Fill]]:
    """One page's words and fills, read once and reused across its grids."""
    if page not in cache:
        cache[page] = page_graphics(data, page)
    return cache[page]


def _afternoon_events(
    grid: AfternoonGrid, source: Source, calendar: TeachingCalendar
) -> list[Event]:
    """Afternoon sessions expanded from a caption week range to single dates."""
    iso_days = [_weekday_iso(label, grid) for label in grid.weekdays]
    events: list[Event] = []
    for row_number, row in enumerate(grid.rows):
        raw_label = row[0] if row else None
        if not _is_group_label(raw_label):
            logger.debug(
                "skipping non-group afternoon row %r",
                str(raw_label).strip() if raw_label else "",
            )
            continue
        group = str(raw_label).strip()
        for day_index, cell in enumerate(row[1:5]):
            if cell is None or not str(cell).strip():
                continue
            weekday = grid.weekdays[day_index]
            for token in str(cell).strip().split():
                subject = _resolve_or_raise(
                    token, grid.page, grid.table, row_number, day_index + 1
                )
                events.extend(
                    _session_events(
                        grid,
                        source,
                        calendar,
                        row_number,
                        group,
                        subject,
                        weekday,
                        iso_days[day_index],
                    )
                )
    return events


def _session_events(
    grid: AfternoonGrid,
    source: Source,
    calendar: TeachingCalendar,
    row_number: int,
    group: str,
    subject: str,
    weekday: str,
    iso_day: int,
) -> list[Event]:
    """One 14:30–16:45 event per matching date across the caption week range."""
    events: list[Event] = []
    for week in range(grid.start_week, grid.end_week + 1):
        matching = _dates_for_weekday(
            week_dates(calendar, MATRIX_SYSTEM, week), iso_day
        )
        if not matching:
            logger.warning(
                "skipping %s with no date in teaching week %s (page %s table %s)",
                weekday,
                week,
                grid.page,
                grid.table,
            )
            continue
        for day in matching:
            events.append(
                _event_on_day(
                    source,
                    grid.page,
                    grid.table,
                    row_number,
                    group,
                    subject,
                    day,
                    AFTERNOON_START_HOUR,
                    AFTERNOON_START_MINUTE,
                    AFTERNOON_END_HOUR,
                    AFTERNOON_END_MINUTE,
                    f"tydzień {grid.start_week}-{grid.end_week}; "
                    f"{weekday}; {source.key}",
                )
            )
    return events


def _dates_for_weekday(dates: list[date], iso_day: int) -> list[date]:
    """Teaching dates falling on one ISO weekday; holidays leave none."""
    return [day for day in dates if day.isoweekday() == iso_day]


def _weekday_iso(label: str, grid: AfternoonGrid | WeekGrid) -> int:
    """ISO weekday for a Polish column label, loud on unknown labels."""
    iso_day = _weekday_iso_or_none(label)
    if iso_day is None:
        raise ValueError(
            f"page {grid.page} table {grid.table}: unrecognized weekday label {label!r}"
        )
    return iso_day


def _weekday_iso_or_none(label: str) -> int | None:
    """ISO weekday for a Polish row label; None when it names no weekday."""
    return WEEKDAY_ISO.get(_fold_weekday(label))


def _fold_weekday(label: str) -> str:
    """Lowercase ASCII folding for Polish weekday labels."""
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", label.strip().casefold())
        if not unicodedata.combining(char)
    )


def _grid_text_events(
    grid: WeekGrid,
    source: Source,
    teaching: dict[int, _TeachingColumn],
) -> list[Event]:
    """Text-cell events in one matrix grid: morning blocks plus e-learning rows."""
    events: list[Event] = []
    groups = sorted(
        {str(row[0]).strip() for row in grid.rows if row and _is_group_label(row[0])}
    )
    for row_number, row in enumerate(grid.rows):
        raw_label = row[0] if row else None
        if _is_group_label(raw_label):
            group = str(raw_label).strip()
            events.extend(
                _morning_row_events(grid, source, row, row_number, group, teaching)
            )
            continue
        label = str(raw_label).strip() if raw_label else ""
        iso_day = _weekday_iso_or_none(label)
        if iso_day is not None:
            events.extend(
                _lecture_events(
                    grid, source, row, row_number, label, iso_day, teaching, groups
                )
            )
            continue
        if _row_has_teaching_codes(row, teaching):
            logger.warning("skipping non-group row %r with teaching-week codes", label)
        else:
            logger.debug("skipping non-group row %r", label)
    return events


def _lecture_events(
    grid: WeekGrid,
    source: Source,
    row: tuple[str | None, ...],
    row_number: int,
    weekday: str,
    iso_day: int,
    teaching: dict[int, _TeachingColumn],
    groups: list[str],
) -> list[Event]:
    """Year-wide e-learning lectures fanned out to one event per file group."""
    events: list[Event] = []
    for column, resolved in teaching.items():
        if column >= len(row):
            continue
        cell = row[column]
        if cell is None or not str(cell).strip():
            continue
        for token in str(cell).strip().split():
            subject = _resolve_or_raise(
                token, grid.page, grid.table, row_number, column
            )
            matching = _dates_for_weekday(resolved.dates, iso_day)
            if not matching:
                logger.warning(
                    "skipping %s lecture with no date in teaching week %s "
                    "(page %s table %s)",
                    weekday,
                    resolved.week,
                    grid.page,
                    grid.table,
                )
                continue
            for group in groups:
                for day in matching:
                    events.append(
                        _event_on_day(
                            source,
                            grid.page,
                            grid.table,
                            row_number,
                            group,
                            subject,
                            day,
                            LECTURE_START_HOUR,
                            LECTURE_START_MINUTE,
                            LECTURE_END_HOUR,
                            LECTURE_END_MINUTE,
                            f"Tydzień dydaktyczny {resolved.week}; "
                            f"kod {token}; {source.key}",
                        )
                    )
    return events


def _row_has_teaching_codes(
    row: tuple[str | None, ...], teaching: dict[int, _TeachingColumn]
) -> bool:
    return any(
        column < len(row) and row[column] and str(row[column]).strip()
        for column in teaching
    )


def _morning_row_events(
    grid: WeekGrid,
    source: Source,
    row: tuple[str | None, ...],
    row_number: int,
    group: str,
    teaching: dict[int, _TeachingColumn],
) -> list[Event]:
    """Morning blocks from one group row's text cells; electives stay silent."""
    events: list[Event] = []
    for column, resolved in teaching.items():
        if column >= len(row):
            continue
        cell = row[column]
        if cell is None or not str(cell).strip():
            continue
        cell_text = str(cell).strip()
        if cell_text.casefold() in NON_SUBJECT_LABELS:
            logger.debug("skipping elective/session label %r", cell_text)
            continue
        for token in cell_text.split():
            subject = _resolve_or_raise(
                token, grid.page, grid.table, row_number, column
            )
            events.extend(
                _block_events(
                    grid,
                    source,
                    row_number,
                    group,
                    subject,
                    token,
                    resolved.week,
                    resolved.dates,
                )
            )
    return events


def _resolve_or_raise(token: str, page: int, table: int, row: int, column: int) -> str:
    """Subject name for one cell token, loud with its cell coordinates."""
    subject = _resolve_code(token)
    if subject is None:
        logger.error(
            "unrecognized subject abbreviation: %r (page %s table %s row %s col %s)",
            token,
            page,
            table,
            row,
            column,
        )
        raise ValueError(f"unrecognized subject abbreviation: {token!r}")
    return subject


def _resolve_code(token: str) -> str | None:
    if token in SUBJECT_CODES:
        return SUBJECT_CODES[token]
    multiplier = MULTIPLIER_PATTERN.match(token)
    if multiplier and multiplier.group(2) in SUBJECT_CODES:
        return SUBJECT_CODES[multiplier.group(2)]
    return None


def _block_events(
    grid: WeekGrid,
    source: Source,
    row_number: int,
    group: str,
    subject: str,
    code: str | None,
    week: int,
    dates: list[date],
) -> list[Event]:
    """One 8:00–13:30 event per teaching date; `code` refines the description."""
    detail = f"kod {code}; " if code else ""
    return [
        _event_on_day(
            source,
            grid.page,
            grid.table,
            row_number,
            group,
            subject,
            day,
            BLOCK_START_HOUR,
            BLOCK_START_MINUTE,
            BLOCK_END_HOUR,
            BLOCK_END_MINUTE,
            f"Tydzień dydaktyczny {week}; {detail}{source.key}",
        )
        for day in dates
    ]


def _event_on_day(
    source: Source,
    page: int,
    table: int,
    row: int,
    group: str,
    subject: str,
    day: date,
    start_hour: int,
    start_minute: int,
    end_hour: int,
    end_minute: int,
    description: str,
) -> Event:
    """One dated block event; all matrix paths share title and source shape."""
    return Event(
        title=f"{subject} (blok {group})",
        start=datetime(
            day.year, day.month, day.day, start_hour, start_minute, tzinfo=WARSAW_TZ
        ),
        end=datetime(
            day.year, day.month, day.day, end_hour, end_minute, tzinfo=WARSAW_TZ
        ),
        source_ref=SourceRef(url=source.url, page=page, table=table, row=row),
        group=group,
        year=source.year,
        subject=subject,
        description=description,
        location="",
    )
