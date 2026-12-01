"""Pinned source registry: where each CMUJ file comes from and who it covers."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path, PurePosixPath
from typing import Any, Literal, cast, get_args
from urllib.parse import urlsplit

import yaml

SourceKind = Literal[
    "master-index",
    "rotation-matrix",
    "neurology-rozpis",
    "kalendarz",
    "interna",
    "chirurgia",
]

REGISTRY_FILENAME = "sources.yaml"
KINDS: tuple[str, ...] = get_args(SourceKind)


@dataclass(frozen=True)
class Source:
    """One pinned download: identity, coverage, and per-format parse overrides.

    Identity is key/url/kind/academic_year; coverage is the group set plus the
    study year the file belongs to. The remaining fields are parse overrides
    that default to the parsers' built-in values, so sources without them
    parse exactly as before.
    """

    key: str
    url: str
    kind: SourceKind
    academic_year: str
    groups: tuple[str, ...] = ()
    note: str = ""
    year: str = ""
    subject: str = ""
    # Several sources of one kind may be current at once when they cover
    # different groups; at most one is current per (kind, year, groups) scope.
    current: bool = False
    # Per-format overrides; empty means the parser's built-in defaults.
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
    current_by_scope: dict[tuple[str, str, tuple[str, ...]], str] = {}
    for entry in data["sources"]:
        source = _parse_entry(entry)
        if source.key in seen:
            raise ValueError(f"duplicate source key: {source.key}")
        seen.add(source.key)
        if source.current:
            scope = (source.kind, source.year, tuple(sorted(source.groups)))
            if scope in current_by_scope:
                raise ValueError(
                    f"duplicate current source for kind {source.kind!r}, "
                    f"year {source.year!r}, groups {sorted(source.groups)}: "
                    f"{current_by_scope[scope]!r} and {source.key!r}"
                )
            current_by_scope[scope] = source.key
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
    _check_url(key, url)
    groups = _str_list(entry, key, "groups")
    if kind in ("neurology-rozpis", "interna", "chirurgia") and not groups:
        raise ValueError(f"source {key!r} must record its authoritative group set")
    note = _optional_str(entry, key, "note")
    year = _optional_str(entry, key, "year")
    if kind in ("neurology-rozpis", "rotation-matrix", "interna", "chirurgia") and (
        not year
    ):
        raise ValueError(f"source {key!r} must record its study year")
    subject = _optional_str(entry, key, "subject")
    current = _optional_bool(entry, key, "current", False)
    raw_codes = entry.get("subject_codes", {})
    if not isinstance(raw_codes, dict) or any(
        not isinstance(code, str)
        or not code.strip()
        or not isinstance(name, str)
        or not name.strip()
        for code, name in raw_codes.items()
    ):
        raise ValueError(f"source {key!r} has invalid subject_codes: {raw_codes!r}")
    session_labels = _str_list(entry, key, "session_labels")
    teaching_system = _optional_str(entry, key, "teaching_system")
    if teaching_system and teaching_system not in ("five_day", "four_day"):
        raise ValueError(
            f"source {key!r} has unknown teaching system: {teaching_system!r}"
        )
    fanout = _optional_bool(entry, key, "lecture_fanout_all_groups", True)
    hours = {
        field: _optional_str(entry, key, field)
        for field in ("block_hours", "afternoon_hours", "lecture_hours")
    }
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
        session_labels=session_labels,
        teaching_system=teaching_system,
        lecture_fanout_all_groups=fanout,
        block_hours=hours["block_hours"],
        afternoon_hours=hours["afternoon_hours"],
        lecture_hours=hours["lecture_hours"],
    )


def _check_url(key: str, url: str) -> None:
    """Accept downloads plus data/-relative local files; nothing else."""
    if url.startswith(("http://", "https://")):
        return
    if url.startswith("file:"):
        relative = url[len("file:") :]
        parts = PurePosixPath(relative).parts
        if (
            not relative
            or relative.startswith(("/", "\\"))
            or urlsplit(url).netloc
            or ".." in parts
            or parts[0] != "data"
        ):
            raise ValueError(
                f"source {key!r} has non-portable file: url "
                f"(must be relative under data/): {url!r}"
            )
        return
    raise ValueError(f"source {key!r} has non-HTTP(S)/file: url: {url!r}")


def _optional_str(entry: dict[Any, Any], key: str, field: str) -> str:
    """A string registry field defaulting to empty; loud on any other type."""
    value = entry.get(field, "")
    if not isinstance(value, str):
        raise TypeError(f"source {key!r} has invalid {field}: {value!r}")
    return value


def _optional_bool(entry: dict[Any, Any], key: str, field: str, default: bool) -> bool:
    """A boolean registry field defaulting as given; loud on any other type."""
    value = entry.get(field, default)
    if not isinstance(value, bool):
        raise TypeError(f"source {key!r} has invalid {field}: {value!r}")
    return value


def _str_list(entry: dict[Any, Any], key: str, field: str) -> tuple[str, ...]:
    """A list-of-non-empty-strings registry field, defaulting to empty."""
    raw = entry.get(field, [])
    if not isinstance(raw, list) or any(
        not isinstance(item, str) or not item.strip() for item in raw
    ):
        raise ValueError(f"source {key!r} has invalid {field}: {raw!r}")
    return tuple(raw)


def _required_str(entry: dict[Any, Any], field: str) -> str:
    value = entry.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"registry entry missing {field}: {entry!r}")
    return value
