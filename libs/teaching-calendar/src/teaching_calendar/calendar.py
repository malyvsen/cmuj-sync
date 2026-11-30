"""Academic time: teaching-week definitions and date resolution."""

from __future__ import annotations

import re
from datetime import date
from importlib.resources import files
from pathlib import Path
from typing import Any, cast

import yaml
from calendar_types import TeachingCalendar, TeachingSystem

WEEKS_FILENAME = "weeks.yaml"
ACADEMIC_YEAR_PATTERN = re.compile(r"^(\d{4})/(\d{4})$")


class UnknownWeekError(KeyError):
    """A (system, week) pair has no pinned dates; never guess, fail instead."""

    def __init__(self, system: str, week: int) -> None:
        super().__init__(f"unknown teaching week: {system} {week}")
        self.system = system
        self.week = week


def load_default_calendar(
    academic_year: str, path: Path | None = None
) -> TeachingCalendar:
    """Load the checked-in week table, refusing years it does not cover."""
    requested = _check_academic_year(academic_year)
    data: Any = yaml.safe_load(_read_text(path))
    pinned, calendar = _parse(data)
    if pinned != requested:
        dash = requested.replace("/", "-")
        raise ValueError(
            f"no teaching weeks pinned for academic year {requested!r} "
            f"(pinned: {pinned!r}); transcribe the Kalendarz_{dash}*.pdf "
            f"files into {WEEKS_FILENAME}"
        )
    return calendar


def _check_academic_year(value: object) -> str:
    """One 'YYYY/YYYY' range; never guess, fail on anything else."""
    if (
        not isinstance(value, str)
        or ACADEMIC_YEAR_PATTERN.fullmatch(value) is None
        or int(value[5:]) != int(value[:4]) + 1
    ):
        raise ValueError(f"invalid academic year: {value!r}")
    return value


def _read_text(path: Path | None) -> str:
    if path is None:
        return (
            files("teaching_calendar")
            .joinpath(WEEKS_FILENAME)
            .read_text(encoding="utf-8")
        )
    return path.read_text(encoding="utf-8")


def week_dates(
    calendar: TeachingCalendar, system: TeachingSystem, week: int
) -> list[date]:
    """Return the teaching dates for one (system, week); raise when unknown."""
    try:
        return list(calendar[(system, week)])
    except KeyError:
        raise UnknownWeekError(str(system), week) from None


def _parse(data: Any) -> tuple[str, dict[tuple[TeachingSystem, int], list[date]]]:
    if not isinstance(data, dict) or not isinstance(data.get("weeks"), list):
        raise TypeError("weeks file must be a mapping with a 'weeks' list")
    academic_year = _check_academic_year(data.get("academic_year"))
    calendar: dict[tuple[TeachingSystem, int], list[date]] = {}
    for entry in data["weeks"]:
        system, week, dates = _parse_entry(entry)
        if (system, week) in calendar:
            raise ValueError(f"duplicate teaching week: {system} {week}")
        calendar[(system, week)] = dates
    return academic_year, calendar


def _parse_entry(entry: Any) -> tuple[TeachingSystem, int, list[date]]:
    if not isinstance(entry, dict):
        raise TypeError(f"week entry must be a mapping: {entry!r}")
    system = entry.get("system")
    if system not in ("five_day", "four_day"):
        raise ValueError(f"week entry has unknown system: {system!r}")
    week = entry.get("week")
    if not isinstance(week, int) or isinstance(week, bool) or week < 1:
        raise ValueError(f"week entry has invalid week number: {week!r}")
    raw_dates = entry.get("dates")
    if not isinstance(raw_dates, list) or not raw_dates:
        raise ValueError(f"week entry has no dates: {entry!r}")
    dates = [_parse_date(item) for item in raw_dates]
    if dates != sorted(dates):
        raise ValueError(f"week entry dates are not in order: {entry!r}")
    return cast(TeachingSystem, system), week, dates


def _parse_date(item: Any) -> date:
    if type(item) is date:
        return item
    if isinstance(item, str):
        try:
            return date.fromisoformat(item)
        except ValueError:
            pass
    raise ValueError(f"week entry has invalid date: {item!r}")
