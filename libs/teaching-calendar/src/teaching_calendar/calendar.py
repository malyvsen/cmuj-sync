"""Academic time: teaching-week definitions and date resolution."""

from __future__ import annotations

from datetime import date
from importlib.resources import files
from pathlib import Path
from typing import Any, cast

import yaml
from calendar_types import TeachingCalendar, TeachingSystem

EXCERPT_FILENAME = "weeks.yaml"


class UnknownWeekError(KeyError):
    """A (system, week) pair has no pinned dates; never guess, fail instead."""

    def __init__(self, system: str, week: int) -> None:
        super().__init__(f"unknown teaching week: {system} {week}")
        self.system = system
        self.week = week


def load_default_calendar(excerpt: Path | None = None) -> TeachingCalendar:
    """Load the checked-in week excerpt into the shared TeachingCalendar shape."""
    if excerpt is None:
        text = (
            files("teaching_calendar")
            .joinpath(EXCERPT_FILENAME)
            .read_text(encoding="utf-8")
        )
    else:
        text = excerpt.read_text(encoding="utf-8")
    data: Any = yaml.safe_load(text)
    return _parse(data)


def week_dates(
    calendar: TeachingCalendar, system: TeachingSystem, week: int
) -> list[date]:
    """Return the teaching dates for one (system, week); raise when unknown."""
    try:
        return list(calendar[(system, week)])
    except KeyError:
        raise UnknownWeekError(str(system), week) from None


def _parse(data: Any) -> dict[tuple[TeachingSystem, int], list[date]]:
    if not isinstance(data, dict) or not isinstance(data.get("weeks"), list):
        raise TypeError("excerpt must be a mapping with a 'weeks' list")
    calendar: dict[tuple[TeachingSystem, int], list[date]] = {}
    for entry in data["weeks"]:
        system, week, dates = _parse_entry(entry)
        if (system, week) in calendar:
            raise ValueError(f"duplicate teaching week: {system} {week}")
        calendar[(system, week)] = dates
    return calendar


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
