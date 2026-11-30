"""Pinned source registry: where each CMUJ file comes from and who it covers."""

from __future__ import annotations

from dataclasses import dataclass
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
    for entry in data["sources"]:
        source = _parse_entry(entry)
        if source.key in seen:
            raise ValueError(f"duplicate source key: {source.key}")
        seen.add(source.key)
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
    return Source(
        key=key,
        url=url,
        kind=cast(SourceKind, kind),
        academic_year=academic_year,
        groups=groups,
        note=note,
        year=year,
        subject=subject,
    )


def _required_str(entry: dict[Any, Any], field: str) -> str:
    value = entry.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"registry entry missing {field}: {entry!r}")
    return value
