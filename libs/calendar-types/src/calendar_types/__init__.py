"""Canonical schedule event model shared by all parsers and the GCal sink."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from functools import total_ordering
from typing import Literal
from zoneinfo import ZoneInfo

WARSAW_TZ = ZoneInfo("Europe/Warsaw")


def warsaw_now() -> datetime:
    """Current Warsaw time, the reference clock for sync decisions."""
    return datetime.now(WARSAW_TZ)


def resolve_cutoff(cutoff: datetime | None = None) -> datetime:
    """One sampled run instant; tests pin it with a tz-aware value."""
    if cutoff is None:
        return warsaw_now()
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("cutoff must be timezone-aware")
    return cutoff


def start_of_warsaw_day(moment: datetime | None = None) -> datetime:
    """Midnight Europe/Warsaw for the day containing `moment`.

    The run cutoff floors to this so today's full day syncs (including
    already-ended morning blocks) while days before today never insert.
    `None` means the real Warsaw clock; aware input in any zone is read
    as its Warsaw calendar day.
    """
    current = resolve_cutoff(moment)
    warsaw = current.astimezone(WARSAW_TZ)
    return datetime(warsaw.year, warsaw.month, warsaw.day, tzinfo=WARSAW_TZ)


TeachingSystem = Literal["five_day", "four_day"]
TeachingCalendar = Mapping[tuple[TeachingSystem, int], Sequence[date]]


@dataclass(frozen=True)
class SourceRef:
    """Where an event came from: file URL plus sheet/page/table/row locator."""

    url: str
    sheet: str | None = None
    page: int | None = None
    table: int | None = None
    row: int | None = None


@total_ordering
@dataclass(frozen=True)
class Event:
    """One group-scoped schedule slot; ordering is by start, then end, then id."""

    title: str
    start: datetime
    end: datetime
    source_ref: SourceRef
    group: str
    year: str
    subject: str
    location: str = ""
    description: str = ""

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("Event.title must be non-empty")
        for label, moment in (("start", self.start), ("end", self.end)):
            if not isinstance(moment, datetime):
                raise TypeError(f"Event.{label} must be a datetime")
            if moment.tzinfo is None or moment.utcoffset() is None:
                raise ValueError(f"Event.{label} must be timezone-aware")
        if self.end <= self.start:
            raise ValueError("Event.end must be after Event.start")
        if not isinstance(self.source_ref, SourceRef):
            raise TypeError("Event.source_ref must be a SourceRef")
        for label in ("group", "year", "subject"):
            if not getattr(self, label).strip():
                raise ValueError(f"Event.{label} must be non-empty")

    @property
    def stable_id(self) -> str:
        """Deterministic id from source + group + start, for idempotent upserts.

        Frozen: pushed calendars already store this value, so the scheme must
        not change without a migration. Re-uploads (new URL, shifted rows)
        change this id for identical content; the push sink heals that with a
        content-based fallback instead of duplicating (see gcal_push).
        """
        key = "\n".join(
            (
                self.source_ref.url,
                str(self.source_ref.sheet),
                str(self.source_ref.page),
                str(self.source_ref.table),
                str(self.source_ref.row),
                self.group,
                self.start.isoformat(),
            )
        )
        return hashlib.sha256(key.encode("utf-8")).hexdigest()

    def is_current(self, cutoff: datetime) -> bool:
        """Whether the event has not ended yet; ongoing events count as current."""
        return self.end > cutoff

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Event):
            return NotImplemented
        return (self.start, self.end, self.stable_id) < (
            other.start,
            other.end,
            other.stable_id,
        )
