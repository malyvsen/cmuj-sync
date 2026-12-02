"""How files become events: one parsing interface, one module per format."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from calendar_types import Event, resolve_cutoff
from cmuj_sources import Source, SourceKind

from .chirurgia import parse_chirurgia
from .interna import parse_interna
from .matrix import parse_year_matrix
from .neurology import parse_neurology_rozpis


class ScheduleParser(Protocol):
    """One interface every format module implements."""

    def __call__(
        self, data: bytes, source: Source, *, cutoff: datetime | None = None
    ) -> list[Event]: ...


PARSERS: dict[SourceKind, ScheduleParser] = {
    "rotation-matrix": parse_year_matrix,
    "neurology-rozpis": parse_neurology_rozpis,
    "interna": parse_interna,
    "chirurgia": parse_chirurgia,
}

__all__ = [
    "PARSERS",
    "ScheduleParser",
    "parse_chirurgia",
    "parse_interna",
    "parse_neurology_rozpis",
    "parse_source",
    "parse_year_matrix",
]


def parse_source(
    source: Source,
    data: bytes,
    *,
    subgroup: str | None = None,
    cutoff: datetime | None = None,
) -> list[Event]:
    """Parse one source file, returning only events ending after `cutoff`.

    The single choke point for every format: kind dispatch over `PARSERS`,
    Interna subgroup forwarding, and a current-only post-filter so the day
    guarantee holds even if one parser misses a past path. Callers pass
    Warsaw midnight so today's full day syncs (including already-ended
    morning blocks) while days before today never insert. `None` means the
    real Warsaw clock.
    """
    cutoff = resolve_cutoff(cutoff)
    if source.kind == "interna":
        events = parse_interna(data, source, subgroup=subgroup, cutoff=cutoff)
    else:
        events = PARSERS[source.kind](data, source, cutoff=cutoff)
    return [event for event in events if event.is_current(cutoff)]
