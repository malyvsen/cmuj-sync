"""Pinned source registry: where each CMUJ file comes from and who it covers."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal, cast, get_args

import yaml

SourceKind = Literal["master-index", "rotation-matrix", "neurology-rozpis", "kalendarz"]

REGISTRY_FILENAME = "sources.yaml"
KINDS: tuple[str, ...] = get_args(SourceKind)


@dataclass(frozen=True)
class Source:
    """One pinned download: logical key, URL, and authoritative group set."""

    key: str
    url: str
    kind: SourceKind
    academic_year: str
    groups: tuple[str, ...] = ()
    note: str = ""
    year: str = ""
    subject: str = ""
    # Exactly one source per kind may be current; CLI defaults follow the marker.
    current: bool = False
    # Rotation-matrix overrides; empty means the parser's built-in defaults.
    subject_codes: dict[str, str] = field(default_factory=dict)
    session_labels: tuple[str, ...] = ()
    teaching_system: str = ""
    lecture_fanout_all_groups: bool = True
    # "HH:MM-HH:MM" ranges; empty means the parser's built-in defaults.
    block_hours: str = ""
    afternoon_hours: str = ""
    lecture_hours: str = ""


def list_sources(registry_path: Path | None = None) -> list[Source]:
    """Load every pinned source; empty groups means the file covers everyone."""
    text = _read_text(registry_path)
    data: Any = yaml.safe_load(text)
    return _parse(data)


def get_source(key: str, registry_path: Path | None = None) -> Source:
    """Fetch one pinned source by key, failing fast on unknown keys."""
    for source in list_sources(registry_path):
        if source.key == key:
            return source
    raise KeyError(f"unknown source key: {key}")


def _read_text(registry_path: Path | None) -> str:
    if registry_path is None:
        return (
            files("cmuj_sources")
            .joinpath(REGISTRY_FILENAME)
            .read_text(encoding="utf-8")
        )
    return registry_path.read_text(encoding="utf-8")


def _parse(data: Any) -> list[Source]:
    if not isinstance(data, dict) or not isinstance(data.get("sources"), list):
        raise TypeError("registry must be a mapping with a 'sources' list")
    sources: list[Source] = []
    seen: set[str] = set()
    current_by_kind: dict[str, str] = {}
    for entry in data["sources"]:
        source = _parse_entry(entry)
        if source.key in seen:
            raise ValueError(f"duplicate source key: {source.key}")
        seen.add(source.key)
        if source.current:
            if source.kind in current_by_kind:
                raise ValueError(
                    f"duplicate current source for kind {source.kind!r}: "
                    f"{current_by_kind[source.kind]!r} and {source.key!r}"
                )
            current_by_kind[source.kind] = source.key
        sources.append(source)
    return sources


def _parse_entry(entry: Any) -> Source:
    if not isinstance(entry, dict):
        raise TypeError(f"registry entry must be a mapping: {entry!r}")
    key = _required_str(entry, "key")
    url = _required_str(entry, "url")
    kind = _required_str(entry, "kind")
    academic_year = _required_str(entry, "academic_year")
    if kind not in KINDS:
        raise ValueError(f"source {key!r} has unknown kind: {kind!r}")
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"source {key!r} has non-HTTP(S) url: {url!r}")
    raw_groups = entry.get("groups", [])
    if not isinstance(raw_groups, list) or any(
        not isinstance(item, str) or not item.strip() for item in raw_groups
    ):
        raise ValueError(f"source {key!r} has invalid groups: {raw_groups!r}")
    groups = tuple(raw_groups)
    if kind == "neurology-rozpis" and not groups:
        raise ValueError(f"source {key!r} must record its authoritative group set")
    note = entry.get("note", "")
    if not isinstance(note, str):
        raise TypeError(f"source {key!r} has invalid note: {note!r}")
    year = entry.get("year", "")
    if not isinstance(year, str):
        raise TypeError(f"source {key!r} has invalid year: {year!r}")
    if kind in ("neurology-rozpis", "rotation-matrix") and not year:
        raise ValueError(f"source {key!r} must record its study year")
    subject = entry.get("subject", "")
    if not isinstance(subject, str):
        raise TypeError(f"source {key!r} has invalid subject: {subject!r}")
    current = entry.get("current", False)
    if not isinstance(current, bool):
        raise TypeError(f"source {key!r} has invalid current: {current!r}")
    raw_codes = entry.get("subject_codes", {})
    if not isinstance(raw_codes, dict) or any(
        not isinstance(code, str)
        or not code.strip()
        or not isinstance(name, str)
        or not name.strip()
        for code, name in raw_codes.items()
    ):
        raise ValueError(f"source {key!r} has invalid subject_codes: {raw_codes!r}")
    raw_labels = entry.get("session_labels", [])
    if not isinstance(raw_labels, list) or any(
        not isinstance(item, str) or not item.strip() for item in raw_labels
    ):
        raise ValueError(f"source {key!r} has invalid session_labels: {raw_labels!r}")
    teaching_system = entry.get("teaching_system", "")
    if not isinstance(teaching_system, str):
        raise TypeError(
            f"source {key!r} has invalid teaching_system: {teaching_system!r}"
        )
    if teaching_system and teaching_system not in ("five_day", "four_day"):
        raise ValueError(
            f"source {key!r} has unknown teaching system: {teaching_system!r}"
        )
    fanout = entry.get("lecture_fanout_all_groups", True)
    if not isinstance(fanout, bool):
        raise TypeError(
            f"source {key!r} has invalid lecture_fanout_all_groups: {fanout!r}"
        )
    for hours_field in ("block_hours", "afternoon_hours", "lecture_hours"):
        hours = entry.get(hours_field, "")
        if not isinstance(hours, str):
            raise TypeError(f"source {key!r} has invalid {hours_field}: {hours!r}")
    return Source(
        key=key,
        url=url,
        kind=cast(SourceKind, kind),
        academic_year=academic_year,
        groups=groups,
        note=note,
        year=year,
        subject=subject,
        current=current,
        subject_codes=dict(raw_codes),
        session_labels=tuple(raw_labels),
        teaching_system=teaching_system,
        lecture_fanout_all_groups=fanout,
        block_hours=entry.get("block_hours", ""),
        afternoon_hours=entry.get("afternoon_hours", ""),
        lecture_hours=entry.get("lecture_hours", ""),
    )


def _required_str(entry: dict[Any, Any], field: str) -> str:
    value = entry.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"registry entry missing {field}: {entry!r}")
    return value
