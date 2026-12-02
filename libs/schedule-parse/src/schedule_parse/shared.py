"""Small helpers shared by every format parser: hours, years, group pins."""

from __future__ import annotations

import re
from datetime import date, datetime

from calendar_types import WARSAW_TZ
from cmuj_sources import Source

# Fallback block hours matching the current matrix file; per-source registry
# fields (`*_hours`) extend or override these.
DEFAULT_BLOCK_HOURS = (8, 0, 13, 30)

HOURS_PATTERN = re.compile(r"^(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})$")
ACADEMIC_YEAR_PATTERN = re.compile(r"^(\d{4})/(\d{4})$")


def resolve_hours(
    raw: str, field: str, key: str, default: tuple[int, int, int, int]
) -> tuple[int, int, int, int]:
    """Parse an optional "HH:MM-HH:MM" registry range, failing fast when malformed."""
    if not raw:
        return default
    match = HOURS_PATTERN.match(raw.strip())
    if match is None:
        raise ValueError(
            f"source {key!r} has invalid {field}: {raw!r} (expected 'HH:MM-HH:MM')"
        )
    start_hour, start_minute, end_hour, end_minute = (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        int(match.group(4)),
    )
    if (
        start_hour > 23
        or end_hour > 23
        or start_minute > 59
        or end_minute > 59
        or (end_hour, end_minute) <= (start_hour, start_minute)
    ):
        raise ValueError(
            f"source {key!r} has invalid {field}: {raw!r} (expected 'HH:MM-HH:MM')"
        )
    return (start_hour, start_minute, end_hour, end_minute)


def academic_start_year(source: Source) -> int:
    """First calendar year of the source's academic year; loud when malformed."""
    match = ACADEMIC_YEAR_PATTERN.fullmatch(source.academic_year)
    if match is None or int(match.group(2)) != int(match.group(1)) + 1:
        raise ValueError(f"source {source.key!r} has invalid academic year")
    return int(match.group(1))


def check_file_groups(source: Source, file_groups: set[str], found: str) -> None:
    """Fail when the file's group set differs from the registry pin.

    `found` names the file side in the error (e.g. "matrix groups" or
    "sheet 'Gr 9 i 10 WL': blocks cover").
    """
    if file_groups != set(source.groups):
        raise ValueError(
            f"source {source.key!r} groups {sorted(source.groups)} "
            f"do not match {found} {sorted(file_groups)}"
        )


def is_past_block(
    day: date, block_hours: tuple[int, int, int, int], cutoff: datetime
) -> bool:
    """Whether a teaching date's block already ended (`end <= cutoff`)."""
    end = datetime(
        day.year,
        day.month,
        day.day,
        block_hours[2],
        block_hours[3],
        tzinfo=WARSAW_TZ,
    )
    return end <= cutoff
