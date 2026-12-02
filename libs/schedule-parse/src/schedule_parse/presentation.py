"""One home for user-visible title and description shaping."""

from __future__ import annotations


def describe(*parts: str) -> str:
    """Join non-empty description parts, matching today's separators."""
    return "; ".join(part for part in parts if part)


def teaching_week_description(week: int) -> str:
    """Morning block or lecture week; no codes or provenance."""
    return f"Tydzień dydaktyczny {week}"


def afternoon_description(start_week: int, end_week: int, weekday: str) -> str:
    """Afternoon session range and weekday; no source key."""
    return describe(f"tydzień {start_week}-{end_week}", weekday)


def chirurgia_description(week: str, block: str) -> str:
    """Explicit-date block context: teaching week plus block label."""
    return describe(f"Tydzień dydaktyczny {week}" if week else "", block)


def interna_seminar_description(week: int, day_number: int, unit: str) -> str:
    """Whole-group seminar context: week day plus unit name."""
    return describe(f"Tydzień dydaktyczny {week} (dzień {day_number})", unit)


def interna_half_description(
    week: int, label: str, unit: str, subgroup: str, dean: str
) -> str:
    """Half-week context: week days, unit name, and collapse note."""
    return describe(
        f"Tydzień dydaktyczny {week} ({label})",
        unit,
        f"{subgroup} collapsed to dean {dean} (USOS order unknown)",
    )


def block_title(subject: str, dean: str) -> str:
    """Block placeholder title for one dean group."""
    return f"{subject}, blok {dean}"


def seminar_title(subject: str, unit_code: str, dean: str) -> str:
    """Whole-group seminar title naming its unit."""
    return f"{subject} seminarium {unit_code}, blok {dean}"


def neurology_title(subject: str, kind: str, topic: str | None) -> str:
    """Department schedule title, with an optional seminar topic.

    A topic repeating the kind is not repeated, keeping the topic's casing.
    """
    if topic:
        if topic.casefold() == kind.casefold():
            return f"{subject}: {topic}"
        return f"{subject} {kind}: {topic}"
    return f"{subject} {kind}"


def expand_location(place: str, legend: dict[str, str]) -> str:
    """Bare code to its legend expansion; unknown codes pass through."""
    rest = legend.get(place)
    if rest:
        return f"{place} – {rest}"
    return place


#: Human schedule note for rows whose kind came from a join note.
JOIN_NOTE_DESCRIPTION = "Ćwiczenia z innymi grupami WL"
