"""Year rotation matrix: group rows by teaching-week columns to block events."""

from __future__ import annotations

import logging
import re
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
    Fill,
    UnknownWeekError,
    WeekGrid,
    Word,
    load_default_calendar,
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
    _validate_groups(grids, source)
    graphics: dict[int, tuple[list[Word], list[Fill]]] = {}
    events: list[Event] = []
    for grid in grids:
        teaching = _teaching_columns(grid, source, calendar)
        morning = _grid_events(grid, source, teaching)
        morning.extend(_color_events(grid, source, teaching, graphics, data))
        if not morning and _has_group_rows(grid):
            logger.warning(
                "page %s table %s: group rows present but no morning assignments",
                grid.page,
                grid.table,
            )
        events.extend(morning)
    return sorted(events)


def _validate_groups(grids: list[WeekGrid], source: Source) -> None:
    if not source.groups:
        return
    file_groups = {
        str(row[0]).strip()
        for grid in grids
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


def _color_events(
    grid: WeekGrid,
    source: Source,
    teaching: dict[int, _TeachingColumn],
    graphics: dict[int, tuple[list[Word], list[Fill]]],
    data: bytes,
) -> list[Event]:
    """Morning block events resolved from cell fills via the legend."""
    if grid.page not in graphics:
        graphics[grid.page] = page_graphics(data, grid.page)
    words, fills = graphics[grid.page]
    valid = {column: resolved.week for column, resolved in teaching.items()}
    events: list[Event] = []
    for assignment in color_assignments(words, fills, grid, valid):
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


def _grid_events(
    grid: WeekGrid,
    source: Source,
    teaching: dict[int, _TeachingColumn],
) -> list[Event]:
    events: list[Event] = []
    for row_number, row in enumerate(grid.rows):
        raw_label = row[0] if row else None
        if not _is_group_label(raw_label):
            label = str(raw_label).strip() if raw_label else ""
            if _row_has_teaching_codes(row, teaching):
                logger.warning(
                    "skipping non-group row %r with teaching-week codes", label
                )
            else:
                logger.debug("skipping non-group row %r", label)
            continue
        group = str(raw_label).strip()
        events.extend(_events_for_row(grid, source, row, row_number, group, teaching))
    return events


def _row_has_teaching_codes(
    row: tuple[str | None, ...], teaching: dict[int, _TeachingColumn]
) -> bool:
    return any(
        column < len(row) and row[column] and str(row[column]).strip()
        for column in teaching
    )


def _events_for_row(
    grid: WeekGrid,
    source: Source,
    row: tuple[str | None, ...],
    row_number: int,
    group: str,
    teaching: dict[int, _TeachingColumn],
) -> list[Event]:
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
            subject = _resolve_code(token)
            if subject is None:
                logger.error(
                    "unrecognized subject abbreviation: %r "
                    "(page %s table %s row %s col %s)",
                    token,
                    grid.page,
                    grid.table,
                    row_number,
                    column,
                )
                raise ValueError(f"unrecognized subject abbreviation: {token!r}")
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
    detail = f"kod {code}; " if code else ""
    return [
        Event(
            title=f"{subject} (blok {group})",
            start=datetime(
                day.year,
                day.month,
                day.day,
                BLOCK_START_HOUR,
                BLOCK_START_MINUTE,
                tzinfo=WARSAW_TZ,
            ),
            end=datetime(
                day.year,
                day.month,
                day.day,
                BLOCK_END_HOUR,
                BLOCK_END_MINUTE,
                tzinfo=WARSAW_TZ,
            ),
            source_ref=SourceRef(
                url=source.url,
                page=grid.page,
                table=grid.table,
                row=row_number,
            ),
            group=group,
            year=source.year,
            subject=subject,
            description=f"Tydzień dydaktyczny {week}; {detail}{source.key}",
            location="",
        )
        for day in dates
    ]
