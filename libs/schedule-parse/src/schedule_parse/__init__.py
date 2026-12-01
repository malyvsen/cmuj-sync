"""How files become events: one parsing interface, one module per format."""

from typing import Protocol

from calendar_types import Event
from cmuj_sources import Source, SourceKind

from .chirurgia import parse_chirurgia
from .interna import parse_interna
from .matrix import parse_year_matrix
from .neurology import parse_neurology_rozpis


class ScheduleParser(Protocol):
    """One interface every format module implements."""

    def __call__(self, data: bytes, source: Source) -> list[Event]: ...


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
    "parse_year_matrix",
]
