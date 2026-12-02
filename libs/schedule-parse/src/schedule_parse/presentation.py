"""One home for user-visible title and description shaping."""

from __future__ import annotations


def describe(*parts: str) -> str:
    """Join non-empty description parts, matching today's separators."""
    return "; ".join(part for part in parts if part)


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


#: Human schedule note for rows whose kind came from a join note.
JOIN_NOTE_DESCRIPTION = "Ćwiczenia z innymi grupami WL"
