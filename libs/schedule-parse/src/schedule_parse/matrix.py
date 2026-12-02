"""Year rotation matrix: group rows by teaching-week columns to block events."""

from __future__ import annotations

import difflib
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import cast

from calendar_types import (
    WARSAW_TZ,
    Event,
    SourceRef,
    TeachingCalendar,
    TeachingSystem,
    resolve_cutoff,
)
from cmuj_sources import Source
from teaching_calendar import (
    WEEKDAY_ISO,
    AfternoonGrid,
    Fill,
    UnknownWeekError,
    WeekGrid,
    Word,
    ascii_fold,
    load_default_calendar,
    matrix_afternoon_grids,
    matrix_week_grids,
    page_graphics,
    week_dates,
)

from .matrix_colors import GROUP_PATTERN, color_assignments
from .presentation import block_title, describe
from .shared import DEFAULT_BLOCK_HOURS, check_file_groups, is_past_block, resolve_hours

logger = logging.getLogger(__name__)

# Fallback defaults used when the registry sets no override; they match the
# current matrix file. Per-source registry fields (subject_codes,
# session_labels, teaching_system, *_hours, lecture_fanout_all_groups) extend
# or override these, so sources without them parse exactly as before.
DEFAULT_SYSTEM: TeachingSystem = "five_day"

DEFAULT_AFTERNOON_HOURS = (14, 30, 16, 45)
DEFAULT_LECTURE_HOURS = (14, 30, 16, 0)

# Morning-block starts differing from the shared block start, per the page-0
# matrix footnote ("za wyjątkiem zajęć z Medycyny rodzinnej od godz. 7.30...").
# Ends stay at the shared block end: the matrix gives no per-unit end times.
SUBJECT_START_OVERRIDES: dict[str, tuple[int, int]] = {"Medycyna rodzinna": (7, 30)}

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

MULTIPLIER_PATTERN = re.compile(r"^(\d+)x(.+)$")

NON_SUBJECT_LABELS = {
    "fakultety / zajęcia dowolne",
    "sesja zimowa",
    "ferie zimowe",
    "sesja poprawkowa",
}


@dataclass(frozen=True)
class _MatrixConfig:
    """Effective per-source matrix configuration (registry fields over defaults)."""

    subjects: dict[str, str]
    session_labels: frozenset[str]
    system: TeachingSystem
    block_hours: tuple[int, int, int, int]
    afternoon_hours: tuple[int, int, int, int]
    lecture_hours: tuple[int, int, int, int]
    lecture_fanout_all_groups: bool


def _resolve_config(source: Source) -> _MatrixConfig:
    """Merge registry overrides over the built-in matrix defaults."""
    return _MatrixConfig(
        subjects={**SUBJECT_CODES, **source.subject_codes},
        session_labels=frozenset(
            {label.casefold() for label in NON_SUBJECT_LABELS}
            | {label.casefold() for label in source.session_labels}
        ),
        system=cast(TeachingSystem, source.teaching_system or DEFAULT_SYSTEM),
        block_hours=resolve_hours(
            source.block_hours, "block_hours", source.key, DEFAULT_BLOCK_HOURS
        ),
        afternoon_hours=resolve_hours(
            source.afternoon_hours,
            "afternoon_hours",
            source.key,
            DEFAULT_AFTERNOON_HOURS,
        ),
        lecture_hours=resolve_hours(
            source.lecture_hours, "lecture_hours", source.key, DEFAULT_LECTURE_HOURS
        ),
        lecture_fanout_all_groups=source.lecture_fanout_all_groups,
    )


@dataclass(frozen=True)
class _TeachingColumn:
    """One matrix column resolved to its teaching week and dates."""

    week: int
    dates: list[date]


# (source key, page, table, weekday, week) combos already logged at debug.
type _HolidaySkips = set[tuple[str, int, int, str, int]]


def parse_year_matrix(
    data: bytes, source: Source, *, cutoff: datetime | None = None
) -> list[Event]:
    """Parse one rotation matrix into per-date block placeholders."""
    cutoff = resolve_cutoff(cutoff)
    config = _resolve_config(source)
    calendar = load_default_calendar(source.academic_year)
    grids = matrix_week_grids(data)
    afternoon = matrix_afternoon_grids(data)
    _validate_groups(grids, afternoon, source)
    graphics: dict[int, tuple[list[Word], list[Fill]]] = {}
    events: list[Event] = []
    holiday_skips: _HolidaySkips = set()
    for grid in grids:
        teaching = _teaching_columns(grid, calendar, config, source)
        morning = _grid_text_events(
            grid, source, teaching, config, cutoff, holiday_skips
        )
        morning += _color_morning_events(
            grid, source, teaching, graphics, data, config, cutoff
        )
        if not morning and _has_group_rows(grid):
            logger.warning(
                "page %s table %s: group rows present but no morning assignments",
                grid.page,
                grid.table,
            )
        events.extend(morning)
    for grid in afternoon:
        events.extend(
            _afternoon_events(grid, source, calendar, config, cutoff, holiday_skips)
        )
    return sorted(events)


def _current_dates(
    dates: list[date],
    hours: tuple[int, int, int, int],
    cutoff: datetime,
) -> list[date]:
    """Teaching dates whose block has not ended yet."""
    return [day for day in dates if not is_past_block(day, hours, cutoff)]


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
    check_file_groups(source, file_groups, "matrix groups")


def _is_group_label(value: str | None) -> bool:
    return value is not None and GROUP_PATTERN.match(value.strip()) is not None


def _teaching_columns(
    grid: WeekGrid,
    calendar: TeachingCalendar,
    config: _MatrixConfig,
    source: Source,
) -> dict[int, _TeachingColumn]:
    """Map column index to its teaching week and dates, session gaps at info."""
    teaching: dict[int, _TeachingColumn] = {}
    for column, week in enumerate(grid.columns):
        if week is None:
            continue
        try:
            teaching[column] = _TeachingColumn(
                week, week_dates(calendar, config.system, week)
            )
        except UnknownWeekError:
            _reject_real_subjects(grid, column, week, config, source)
    return teaching


def _reject_real_subjects(
    grid: WeekGrid, column: int, week: int, config: _MatrixConfig, source: Source
) -> None:
    cells = [
        str(row[column]).strip()
        for row in grid.rows
        if column < len(row) and row[column] and str(row[column]).strip()
    ]
    for cell in cells:
        for token in cell.split():
            if _resolve_code(token, config.subjects) is not None:
                raise ValueError(
                    f"page {grid.page} table {grid.table}: "
                    f"real subject {token!r} under non-teaching week {week}"
                )
    if cells:
        logger.info(
            "skipping non-teaching week %s with session labels %r "
            "(source %s page %s table %s)",
            week,
            cells,
            source.key,
            grid.page,
            grid.table,
        )


def _has_group_rows(grid: WeekGrid) -> bool:
    return any(row and _is_group_label(row[0]) for row in grid.rows)


def _color_morning_events(
    grid: WeekGrid,
    source: Source,
    teaching: dict[int, _TeachingColumn],
    graphics: dict[int, tuple[list[Word], list[Fill]]],
    data: bytes,
    config: _MatrixConfig,
    cutoff: datetime,
) -> list[Event]:
    """Morning block events resolved from cell fills via the legend."""
    current_teaching = {
        column: resolved
        for column, resolved in teaching.items()
        if _current_dates(resolved.dates, config.block_hours, cutoff)
    }
    if not current_teaching:
        return []
    words, fills = _graphics_for(data, graphics, grid.page)
    column_weeks = {
        column: resolved.week for column, resolved in current_teaching.items()
    }
    events: list[Event] = []
    for assignment in color_assignments(words, fills, grid, column_weeks):
        resolved = current_teaching[assignment.column]
        events.extend(
            _block_events(
                grid,
                source,
                assignment.row,
                assignment.group,
                assignment.subject,
                None,
                assignment.week,
                _current_dates(resolved.dates, config.block_hours, cutoff),
                config.block_hours,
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
    grid: AfternoonGrid,
    source: Source,
    calendar: TeachingCalendar,
    config: _MatrixConfig,
    cutoff: datetime,
    holiday_skips: _HolidaySkips,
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
        for day_index, cell in enumerate(row[1 : 1 + len(grid.weekdays)]):
            if cell is None or not str(cell).strip():
                continue
            weekday = grid.weekdays[day_index]
            if not _has_current_session(
                grid, calendar, config, iso_days[day_index], cutoff
            ):
                continue
            for token in str(cell).strip().split():
                subject = _resolve_or_raise(
                    token, grid.page, grid.table, row_number, day_index + 1, config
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
                        config,
                        cutoff,
                        holiday_skips,
                    )
                )
    return events


def _has_current_session(
    grid: AfternoonGrid,
    calendar: TeachingCalendar,
    config: _MatrixConfig,
    iso_day: int,
    cutoff: datetime,
) -> bool:
    """Whether any session date for one weekday survives the cutoff."""
    for week in range(grid.start_week, grid.end_week + 1):
        matching = _dates_for_weekday(
            week_dates(calendar, config.system, week), iso_day
        )
        if any(
            not is_past_block(day, config.afternoon_hours, cutoff) for day in matching
        ):
            return True
    return False


def _session_events(
    grid: AfternoonGrid,
    source: Source,
    calendar: TeachingCalendar,
    row_number: int,
    group: str,
    subject: str,
    weekday: str,
    iso_day: int,
    config: _MatrixConfig,
    cutoff: datetime,
    holiday_skips: _HolidaySkips,
) -> list[Event]:
    """One afternoon event per matching date across the caption week range."""
    events: list[Event] = []
    start_hour, start_minute, end_hour, end_minute = config.afternoon_hours
    for week in range(grid.start_week, grid.end_week + 1):
        matching = _dates_for_weekday(
            week_dates(calendar, config.system, week), iso_day
        )
        if not matching:
            _debug_missing_weekday_once(holiday_skips, source, grid, weekday, week)
            continue
        for day in matching:
            if is_past_block(day, config.afternoon_hours, cutoff):
                continue
            events.append(
                _event_on_day(
                    source,
                    grid.page,
                    grid.table,
                    row_number,
                    group,
                    subject,
                    day,
                    start_hour,
                    start_minute,
                    end_hour,
                    end_minute,
                    describe(
                        f"tydzień {grid.start_week}-{grid.end_week}",
                        weekday,
                        source.key,
                    ),
                )
            )
    return events


def _dates_for_weekday(dates: list[date], iso_day: int) -> list[date]:
    """Teaching dates falling on one ISO weekday; holidays leave none."""
    return [day for day in dates if day.isoweekday() == iso_day]


def _debug_missing_weekday_once(
    holiday_skips: _HolidaySkips,
    source: Source,
    grid: AfternoonGrid | WeekGrid,
    weekday: str,
    week: int,
    *,
    lecture: bool = False,
) -> None:
    """One debug line per missing weekday-week; short holiday weeks are routine."""
    key = (source.key, grid.page, grid.table, weekday, week)
    if key in holiday_skips:
        return
    holiday_skips.add(key)
    logger.debug(
        "skipping %s with no date in teaching week %s (source %s page %s table %s)",
        f"{weekday} lecture" if lecture else weekday,
        week,
        source.key,
        grid.page,
        grid.table,
    )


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
    return WEEKDAY_ISO.get(ascii_fold(label))


def _grid_text_events(
    grid: WeekGrid,
    source: Source,
    teaching: dict[int, _TeachingColumn],
    config: _MatrixConfig,
    cutoff: datetime,
    holiday_skips: _HolidaySkips,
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
                _morning_row_events(
                    grid, source, row, row_number, group, teaching, config, cutoff
                )
            )
            continue
        label = str(raw_label).strip() if raw_label else ""
        iso_day = _weekday_iso_or_none(label)
        if iso_day is not None:
            events.extend(
                _lecture_events(
                    grid,
                    source,
                    row,
                    row_number,
                    label,
                    iso_day,
                    teaching,
                    groups,
                    config,
                    cutoff,
                    holiday_skips,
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
    config: _MatrixConfig,
    cutoff: datetime,
    holiday_skips: _HolidaySkips,
) -> list[Event]:
    """Year-wide e-learning lectures fanned out to one event per file group.

    Fan-out is explicit, not incidental: lecture rows carry no per-group target
    in today's file shape, so every lecture applies to every group. A source
    that disables lecture_fanout_all_groups fails fast here instead, until a
    future file shape provides real per-row targets.
    """
    events: list[Event] = []
    start_hour, start_minute, end_hour, end_minute = config.lecture_hours
    for column, resolved in teaching.items():
        if column >= len(row):
            continue
        cell = row[column]
        if cell is None or not str(cell).strip():
            continue
        original_matching = _dates_for_weekday(resolved.dates, iso_day)
        if not original_matching:
            _debug_missing_weekday_once(
                holiday_skips, source, grid, weekday, resolved.week, lecture=True
            )
            continue
        current = [
            day
            for day in original_matching
            if not is_past_block(day, config.lecture_hours, cutoff)
        ]
        if not current:
            continue
        if not config.lecture_fanout_all_groups:
            raise ValueError(
                f"source {source.key!r} page {grid.page} table {grid.table} "
                f"row {row_number}: lecture rows carry no per-group target"
            )
        for token in str(cell).strip().split():
            subject = _resolve_or_raise(
                token, grid.page, grid.table, row_number, column, config
            )
            for group in groups:
                for day in current:
                    events.append(
                        _event_on_day(
                            source,
                            grid.page,
                            grid.table,
                            row_number,
                            group,
                            subject,
                            day,
                            start_hour,
                            start_minute,
                            end_hour,
                            end_minute,
                            describe(
                                f"Tydzień dydaktyczny {resolved.week}",
                                f"kod {token}",
                                source.key,
                            ),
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
    config: _MatrixConfig,
    cutoff: datetime,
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
        if cell_text.casefold() in config.session_labels:
            logger.debug("skipping elective/session label %r", cell_text)
            continue
        current = _current_dates(resolved.dates, config.block_hours, cutoff)
        if not current:
            continue
        for token in cell_text.split():
            subject = _resolve_or_raise(
                token, grid.page, grid.table, row_number, column, config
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
                    current,
                    config.block_hours,
                )
            )
    return events


def _resolve_or_raise(
    token: str,
    page: int,
    table: int,
    row: int,
    column: int,
    config: _MatrixConfig,
) -> str:
    """Subject name for one cell token, loud with its cell coordinates."""
    subject = _resolve_code(token, config.subjects)
    if subject is not None:
        return subject
    known = [*config.subjects, *sorted(config.session_labels)]
    hints = difflib.get_close_matches(token, known, n=3, cutoff=0.6)
    hint = (
        f"; closest known: {', '.join(repr(hint) for hint in hints)}" if hints else ""
    )
    logger.error(
        "unrecognized subject abbreviation: %r (page %s table %s row %s col %s)",
        token,
        page,
        table,
        row,
        column,
    )
    raise ValueError(
        f"unrecognized subject abbreviation: {token!r} "
        f"(page {page} table {table} row {row} col {column}){hint}"
    )


def _resolve_code(token: str, subjects: dict[str, str]) -> str | None:
    if token in subjects:
        return subjects[token]
    multiplier = MULTIPLIER_PATTERN.match(token)
    if multiplier and multiplier.group(2) in subjects:
        return subjects[multiplier.group(2)]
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
    hours: tuple[int, int, int, int],
) -> list[Event]:
    """One block event per teaching date; `code` refines the description."""
    start_hour, start_minute = SUBJECT_START_OVERRIDES.get(
        subject, (hours[0], hours[1])
    )
    end_hour, end_minute = hours[2], hours[3]
    footnote = (
        f"start {start_hour}:{start_minute:02d} per matrix footnote"
        if subject in SUBJECT_START_OVERRIDES
        else ""
    )
    description = describe(
        f"Tydzień dydaktyczny {week}",
        f"kod {code}" if code else "",
        f"{source.key}; {footnote}" if footnote else source.key,
    )
    return [
        _event_on_day(
            source,
            grid.page,
            grid.table,
            row_number,
            group,
            subject,
            day,
            start_hour,
            start_minute,
            end_hour,
            end_minute,
            description,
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
        title=block_title(subject, group),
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
