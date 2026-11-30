"""How files become events: one parsing interface, one module per format."""

from typing import Protocol

from calendar_types import Event
from cmuj_sources import Source

from .neurology import parse_neurology_rozpis


class ScheduleParser(Protocol):
    """One interface every format module implements."""

    def __call__(self, data: bytes, source: Source) -> list[Event]: ...


__all__ = ["ScheduleParser", "parse_neurology_rozpis"]
