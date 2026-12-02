"""Year IV Interna rotation: dean groups by 4-day teaching weeks, 2-day halves."""

from __future__ import annotations

import difflib
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import cast

import pymupdf
from calendar_types import (
    WARSAW_TZ,
    Event,
    SourceRef,
    TeachingCalendar,
    TeachingSystem,
    resolve_cutoff,
)
from cmuj_sources import Source
from teaching_calendar import load_default_calendar, week_dates

from .presentation import block_title, describe, seminar_title
from .shared import (
    DEFAULT_BLOCK_HOURS,
    check_file_groups,
    is_past_block,
    resolve_hours,
)

logger = logging.getLogger(__name__)

DEFAULT_SUBJECT = "Choroby wewnętrzne"
DEFAULT_SYSTEM: TeachingSystem = "four_day"

ROMAN_WEEKS = {
    "I": 1,
    "II": 2,
    "III": 3,
    "IV": 4,
    "V": 5,
    "VI": 6,
    "VII": 7,
    "VIII": 8,
    "IX": 9,
    "X": 10,
    "XI": 11,
    "XII": 12,
    "XIII": 13,
    "XIV": 14,
    "XV": 15,
    "XVI": 16,
    "XVII": 17,
    "XVIII": 18,
}

SEMESTER_OFFSETS = (("SEMESTR ZIMOWY", 0), ("SEMESTR LETNI", 18))

HALF_LABELS = ("dni 1-2", "dni 3-4")

PODGRUPA_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
SUBGROUP_PATTERN = re.compile(r"^\d+\.\d+(\.\d+)?$")
DEAN_PATTERN = re.compile(r"^\d+$")
SEMINAR_DAY_PATTERN = re.compile(r"^(\d+)\.$")
COUNT_TAIL_PATTERN = re.compile(r"\s*\d+\s+przydział.*$")
HOSPITAL_MARKERS = ("SU,", "KSS JP II,")
LEGEND_SECTION_STARTERS = (
    "SEMINARIA",
    "ĆWICZENIA",
    "KARD",
    "PULM",
    "GASTRO",
    "Grupy",
    "JEDNOSTKI",
)


@dataclass(frozen=True)
class _InternaConfig:
    """Effective per-source Interna configuration (registry fields over defaults)."""

    subjects: dict[str, str]
    system: TeachingSystem
    block_hours: tuple[int, int, int, int]


@dataclass(frozen=True)
class _TeachingHalf:
    """One 2-day half of a teaching week: its column, week, and day label."""

    column: int
    week: int
    label: str


@dataclass(frozen=True)
class _TableResult:
    """Events plus file-level groups observed in one week table."""

    events: list[Event]
    dean_groups: set[str]
    subgroups: set[str]


def parse_interna(
    data: bytes,
    source: Source,
    subgroup: str | None = None,
    *,
    cutoff: datetime | None = None,
) -> list[Event]:
    """Parse one Interna semester PDF into one dated event per unit cell.

    Cell colors (seminar blue, KARD/PULM/GASTRO categories) carry no schedule
    information beyond the unit code itself, so they are not parsed: every
    non-empty half-week cell emits its unit for the collapsed dean group.
    When `subgroup` names one Podgrupa (e.g. ``2.2.2``), only that row's
    half-week cells emit; when it names a ćwiczeniowa group (e.g. ``2.2``),
    the union of its Podgrupy emits with an overlap warning;
    whole-dean seminar cells always emit. When omitted,
    every Podgrupa's cells emit.
    """
    cutoff = resolve_cutoff(cutoff)
    config = _resolve_config(source)
    calendar = load_default_calendar(source.academic_year)
    doc = pymupdf.open(stream=data)
    try:
        offset = _semester_offset(doc, source)
        locations = _legend_locations(doc, source)
        events: list[Event] = []
        file_groups: set[str] = set()
        file_subgroups: set[str] = set()
        data_pages = range(len(doc) - 1)
        if not data_pages:
            raise ValueError(
                f"source {source.key!r} has no schedule pages before the legend"
            )
        for page_number in data_pages:
            page = doc[page_number]
            tables = list(page.find_tables())
            if not tables:
                raise ValueError(
                    f"source {source.key!r} page {page_number}: no Interna week table"
                )
            for table_number, table in enumerate(tables):
                result = _table_events(
                    table.extract(),
                    page_number,
                    table_number,
                    source,
                    config,
                    calendar,
                    offset,
                    locations,
                    subgroup,
                    cutoff=cutoff,
                )
                events.extend(result.events)
                file_groups |= result.dean_groups
                file_subgroups |= result.subgroups
        check_file_groups(source, file_groups, "file dean groups")
        if subgroup is not None:
            if not SUBGROUP_PATTERN.match(subgroup):
                raise ValueError(
                    f"source {source.key!r} has invalid subgroup {subgroup!r}: "
                    "expected N.N or N.N.N (e.g. '2.3' or '2.3.1')"
                )
            matched = {
                podgrupa
                for podgrupa in file_subgroups
                if _matches_subgroup(podgrupa, subgroup)
            }
            if not matched:
                raise ValueError(
                    f"source {source.key!r} has no Podgrupa {subgroup!r}: "
                    f"file podgrupy {sorted(file_subgroups)}"
                )
            if len(matched) > 1:
                _warn_group_union(source, subgroup, matched)
        return sorted(events)
    finally:
        doc.close()


def _warn_group_union(source: Source, subgroup: str, matched: set[str]) -> None:
    """One warning for a whole-group union: every Podgrupa emits, so dupes stay."""
    ordered = sorted(matched)
    logger.warning(
        "source %s: subgroup %r expands to %d podgrupy %s: "
        "same-time units from each Podgrupa all emit "
        "(USOS order unknown), so overlapping blocks will appear "
        "multiple times; narrow to one Podgrupa (e.g. %r) "
        "to remove dupes",
        source.key,
        subgroup,
        len(matched),
        ordered,
        ordered[0],
    )


def _matches_subgroup(row_subgroup: str, subgroup: str) -> bool:
    """Whether one file row belongs to the requested Podgrupa or group union."""
    return row_subgroup == subgroup or row_subgroup.startswith(subgroup + ".")


def _resolve_config(source: Source) -> _InternaConfig:
    """Merge registry overrides over the built-in Interna defaults."""
    return _InternaConfig(
        subjects=dict(source.subject_codes),
        system=cast(TeachingSystem, source.teaching_system or DEFAULT_SYSTEM),
        block_hours=resolve_hours(
            source.block_hours, "block_hours", source.key, DEFAULT_BLOCK_HOURS
        ),
    )


def _semester_offset(doc: pymupdf.Document, source: Source) -> int:
    """0 for the winter file, 18 for the summer file, loud on anything else."""
    title = doc[0].get_text()
    for marker, offset in SEMESTER_OFFSETS:
        if marker in title:
            return offset
    raise ValueError(f"source {source.key!r} names neither winter nor summer semester")


def _legend_locations(doc: pymupdf.Document, source: Source) -> dict[str, str]:
    """Clinic per unit code from the legend page; registry owns the names."""
    codes = set(source.subject_codes)
    entries: dict[str, list[str]] = {}
    current: str | None = None
    for raw_line in doc[-1].get_text().splitlines():
        line = raw_line.strip()
        if not line:
            continue
        hit = _legend_code(line, codes)
        if hit is not None:
            current, rest = hit
            entries.setdefault(current, [])
            if rest:
                entries[current].append(rest)
            continue
        if current is not None and line.startswith(LEGEND_SECTION_STARTERS):
            current = None
            continue
        if current is not None:
            entries[current].append(line)
    locations: dict[str, str] = {}
    for code in codes:
        details = entries.get(code, [])
        marker_line = next(
            (
                line
                for line in details
                if any(marker in line for marker in HOSPITAL_MARKERS)
            ),
            None,
        )
        if marker_line is None:
            raise ValueError(
                f"source {source.key!r} legend page {len(doc) - 1}: "
                f"no clinic for unit {code!r}"
            )
        position = min(
            marker_line.find(marker)
            for marker in HOSPITAL_MARKERS
            if marker in marker_line
        )
        location = marker_line[position:].strip()
        locations[code] = COUNT_TAIL_PATTERN.sub("", location).strip()
    return locations


def _legend_code(line: str, codes: set[str]) -> tuple[str, str] | None:
    """A legend entry start: exact code line or code-prefixed details line."""
    if line in codes:
        return line, ""
    for code in sorted(codes):
        if line.startswith(code + " "):
            return code, line[len(code) + 1 :].strip()
    return None


def _table_events(
    rows: list[list[str | None]],
    page: int,
    table: int,
    source: Source,
    config: _InternaConfig,
    calendar: TeachingCalendar,
    offset: int,
    locations: dict[str, str],
    subgroup: str | None = None,
    *,
    cutoff: datetime,
) -> _TableResult:
    """Events plus file-level groups observed in one week table."""
    header = _week_header_row(rows, page, table, source)
    halves = _teaching_halves(rows[header], header, page, table, source, offset)
    subject = source.subject or DEFAULT_SUBJECT
    events: list[Event] = []
    file_groups: set[str] = set()
    file_subgroups: set[str] = set()
    dean: str | None = None
    for row_number in range(header + 1, len(rows)):
        cells = rows[row_number]
        row_subgroup = cells[2].strip() if len(cells) > 2 and cells[2] else ""
        if not PODGRUPA_PATTERN.match(row_subgroup):
            if any(
                (cell or "").strip() in config.subjects
                for cell in cells[3 : 3 + len(halves)]
            ):
                logger.warning(
                    "page %s table %s row %s: units without a subgroup label",
                    page,
                    table,
                    row_number,
                )
            else:
                logger.debug(
                    "skipping non-subgroup row %s (page %s table %s)",
                    row_number,
                    page,
                    table,
                )
            continue
        file_subgroups.add(row_subgroup)
        raw_dean = cells[0].strip() if len(cells) > 0 and cells[0] else ""
        if raw_dean:
            if not DEAN_PATTERN.match(raw_dean):
                raise ValueError(
                    f"source {source.key!r} page {page} table {table} "
                    f"row {row_number}: invalid dean group {raw_dean!r}"
                )
            dean = raw_dean
        if dean is None:
            raise ValueError(
                f"source {source.key!r} page {page} table {table} "
                f"row {row_number}: class before any dean group"
            )
        file_groups.add(dean)
        half_cells = _half_cells(cells, halves)
        for half, cell in zip(halves, half_cells):
            code = (cell or "").strip()
            if not code:
                continue
            seminar = _parse_seminar(code, page, table, row_number, half.column, source)
            if seminar is not None:
                day_number, unit_code = seminar
                events.extend(
                    _seminar_events(
                        page,
                        table,
                        row_number,
                        source,
                        config,
                        calendar,
                        subject,
                        dean,
                        half,
                        day_number,
                        unit_code,
                        locations,
                        cutoff,
                    )
                )
                continue
            if subgroup is not None and not _matches_subgroup(row_subgroup, subgroup):
                continue
            events.extend(
                _half_events(
                    page,
                    table,
                    row_number,
                    source,
                    config,
                    calendar,
                    subject,
                    dean,
                    row_subgroup,
                    half,
                    code,
                    locations,
                    cutoff,
                )
            )
    return _TableResult(events, file_groups, file_subgroups)


def _week_header_row(
    rows: list[list[str | None]], page: int, table: int, source: Source
) -> int:
    """First row holding week numerals; every schedule table has exactly one."""
    for row_number, cells in enumerate(rows):
        if any(
            (cell or "").strip() in ROMAN_WEEKS for cell in cells if cell is not None
        ):
            return row_number
    raise ValueError(
        f"source {source.key!r} page {page} table {table}: no week header row"
    )


def _teaching_halves(
    header_cells: list[str | None],
    header: int,
    page: int,
    table: int,
    source: Source,
    offset: int,
) -> list[_TeachingHalf]:
    """Teaching halves: each numeral spans its days 1-2 and 3-4 columns."""
    numerals = [
        (column, (cell or "").strip())
        for column, cell in enumerate(header_cells)
        if (cell or "").strip() in ROMAN_WEEKS
    ]
    halves: list[_TeachingHalf] = []
    for index, (column, numeral) in enumerate(numerals):
        end = numerals[index + 1][0] if index + 1 < len(numerals) else len(header_cells)
        if end - column != 2:
            raise ValueError(
                f"source {source.key!r} page {page} table {table} "
                f"row {header} col {column}: week {numeral} spans "
                f"{end - column} columns, expected days 1-2 and 3-4"
            )
        week = ROMAN_WEEKS[numeral] + offset
        halves.append(_TeachingHalf(column, week, HALF_LABELS[0]))
        halves.append(_TeachingHalf(column + 1, week, HALF_LABELS[1]))
    return halves


def _half_cells(
    cells: list[str | None], halves: list[_TeachingHalf]
) -> list[str | None]:
    """Half-week cells for one row; short rows read as empty."""
    return [cells[half.column] if half.column < len(cells) else None for half in halves]


def _parse_seminar(
    code: str,
    page: int,
    table: int,
    row: int,
    column: int,
    source: Source,
) -> tuple[int, str | None] | None:
    """Seminar day and optional unit from a blue-block cell, if it names one.

    Whole-dean-group seminars sit in the first week days 1-2 column as a day
    number ("1.") with an optional unit ("1. KChSN", either line order).
    """
    lines = [line.strip() for line in code.splitlines() if line.strip()]
    markers = [line for line in lines if SEMINAR_DAY_PATTERN.match(line)]
    if not markers:
        return None
    if len(markers) > 1 or len(lines) > 2:
        raise ValueError(
            f"source {source.key!r} page {page} table {table} "
            f"row {row} col {column}: malformed seminar cell {code!r}"
        )
    day_number = int(markers[0][:-1])
    if day_number not in (1, 2):
        raise ValueError(
            f"source {source.key!r} page {page} table {table} "
            f"row {row} col {column}: seminar day {day_number} outside days 1-2"
        )
    rest = [line for line in lines if line not in markers]
    unit = rest[0] if rest else None
    return day_number, unit


def _seminar_events(
    page: int,
    table: int,
    row_number: int,
    source: Source,
    config: _InternaConfig,
    calendar: TeachingCalendar,
    subject: str,
    dean: str,
    half: _TeachingHalf,
    day_number: int,
    unit_code: str | None,
    locations: dict[str, str],
    cutoff: datetime,
) -> list[Event]:
    """Dated whole-group seminar event for one blue-block cell."""
    week_dates_list = week_dates(calendar, config.system, half.week)
    day = week_dates_list[day_number - 1]
    if is_past_block(day, config.block_hours, cutoff):
        return []
    if unit_code is None:
        unit_part = "unit not listed"
        location = ""
        title = block_title(f"{subject} seminarium", dean)
    else:
        unit = _resolve_unit(
            unit_code, page, table, row_number, half.column, source, config
        )
        unit_part = f"{unit_code} {unit}"
        location = locations[unit_code]
        title = seminar_title(subject, unit_code, dean)
    start_hour, start_minute, end_hour, end_minute = config.block_hours
    return [
        Event(
            title=title,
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
            location=location,
            description=describe(
                f"Tydzień dydaktyczny {half.week} (dzień {day_number})",
                unit_part,
                source.key,
            ),
        )
    ]


def _half_events(
    page: int,
    table: int,
    row_number: int,
    source: Source,
    config: _InternaConfig,
    calendar: TeachingCalendar,
    subject: str,
    dean: str,
    subgroup: str,
    half: _TeachingHalf,
    code: str,
    locations: dict[str, str],
    cutoff: datetime,
) -> list[Event]:
    """Dated events for one non-empty half-week cell."""
    half_dates = week_dates(calendar, config.system, half.week)
    candidates = half_dates[:2] if half.label == HALF_LABELS[0] else half_dates[2:]
    current = [
        day for day in candidates if not is_past_block(day, config.block_hours, cutoff)
    ]
    if not current:
        return []
    unit = _resolve_unit(code, page, table, row_number, half.column, source, config)
    start_hour, start_minute, end_hour, end_minute = config.block_hours
    return [
        Event(
            title=block_title(f"{subject} {code}", dean),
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
            location=locations[code],
            description=describe(
                f"Tydzień dydaktyczny {half.week} ({half.label})",
                f"{code} {unit}",
                f"{subgroup} collapsed to dean {dean} (USOS order unknown)",
                source.key,
            ),
        )
        for day in current
    ]


def _resolve_unit(
    code: str,
    page: int,
    table: int,
    row: int,
    column: int,
    source: Source,
    config: _InternaConfig,
) -> str:
    """Unit name for one cell code, loud with coordinates and close hints."""
    if code in config.subjects:
        return config.subjects[code]
    known = sorted(config.subjects)
    hints = difflib.get_close_matches(code, known, n=3, cutoff=0.6)
    hint = (
        f"; closest known: {', '.join(repr(hint) for hint in hints)}" if hints else ""
    )
    logger.error(
        "unrecognized unit code: %r (page %s table %s row %s col %s)",
        code,
        page,
        table,
        row,
        column,
    )
    raise ValueError(
        f"unrecognized unit code: {code!r} "
        f"(page {page} table {table} row {row} col {column}){hint}"
    )
