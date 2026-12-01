"""How files become events: one parsing interface, one module per format."""

from typing import Protocol

from calendar_types import Event
from cmuj_sources import Source
from cmuj_sources.registry import SourceKind

from .matrix import parse_year_matrix
from .neurology import parse_neurology_rozpis


class ScheduleParser(Protocol):
    """One interface every format module implements."""

    def __call__(self, data: bytes, source: Source) -> list[Event]: ...


PARSERS: dict[str, ScheduleParser] = {
    "neurology": parse_neurology_rozpis,
    "harmonogram": parse_year_matrix,
}

PARSERS_BY_KIND: dict[SourceKind, ScheduleParser] = {
    "rotation-matrix": parse_year_matrix,
    "neurology-rozpis": parse_neurology_rozpis,
}

__all__ = [
    "PARSERS",
    "PARSERS_BY_KIND",
    "ScheduleParser",
    "parse_neurology_rozpis",
    "parse_year_matrix",
]
