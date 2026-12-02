"""One home for user-visible title and description shaping."""

from __future__ import annotations


def block_title(subject: str, group: str) -> str:
    """Block placeholder title for one group."""
    return f"{subject}, blok {group}"


def seminar_title(subject: str, unit_code: str, group: str) -> str:
    """Whole-group seminar title naming its unit."""
    return f"{subject} seminarium {unit_code}, blok {group}"


def neurology_title(subject: str, kind: str, topic: str | None) -> str:
    """Department schedule title, with an optional seminar topic.

    A topic repeating the kind is not repeated, keeping the topic's casing.
    """
    if topic:
        if topic.casefold() == kind.casefold():
            return f"{subject}: {topic}"
        return f"{subject} {kind}: {topic}"
    return f"{subject} {kind}"


def teaching_week_description(week: int) -> str:
    """Week label for morning blocks and lectures."""
    return f"Tydzień dydaktyczny {week}"


def afternoon_description(start_week: int, end_week: int, weekday: str) -> str:
    """Week range and weekday for afternoon sessions."""
    return describe(f"tydzień {start_week}-{end_week}", weekday)


def chirurgia_description(week: str, block: str) -> str:
    """Explicit-date block context: teaching week plus block label."""
    return describe(f"Tydzień dydaktyczny {week}" if week else "", block)


def interna_seminar_description(week: int, day_number: int, unit: str) -> str:
    """Whole-group seminar context: week day plus unit name."""
    return describe(f"Tydzień dydaktyczny {week} (dzień {day_number})", unit)


def interna_half_description(
    week: int, label: str, unit: str, subgroup: str, group: str
) -> str:
    """Half-week context: week days, unit name, and collapse note."""
    return describe(
        f"Tydzień dydaktyczny {week} ({label})",
        unit,
        f"{subgroup} collapsed to dean {group} (USOS order unknown)",
    )


def expand_location(place: str, legend: dict[str, str]) -> str:
    """Bare code to its legend expansion; unknown codes pass through."""
    rest = legend.get(place)
    if rest:
        return f"{place} – {rest}"
    return place


def describe(*parts: str) -> str:
    """Join non-empty description parts with "; "."""
    return "; ".join(part for part in parts if part)
