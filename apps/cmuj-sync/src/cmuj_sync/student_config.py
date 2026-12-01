"""Student identity from repo-local YAML."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

STATE_DIR_NAME = ".state"
STUDENT_FILENAME = "student.yaml"


@dataclass(frozen=True)
class StudentConfig:
    """Who is syncing: study year, group, and optional Interna Podgrupa."""

    year: str
    group: str
    interna_subgroup: str | None = None


def default_student_config_path() -> Path:
    """Default `.state/student.yaml` path under the checkout root."""
    return _state_dir() / STUDENT_FILENAME


def load_student_config(path: Path | None = None) -> StudentConfig:
    """Load student identity, failing fast with the file path in the message."""
    resolved = path if path is not None else default_student_config_path()
    if not resolved.exists():
        raise FileNotFoundError(
            f"missing {resolved}: create it with "
            "'year', 'group', and optional 'interna_subgroup' "
            "(e.g. year: IV, group: 8A)"
        )
    try:
        data: Any = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ValueError(f"invalid {resolved}: not valid YAML: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(  # noqa: TRY004
            f"invalid {resolved}: expected a mapping "
            f"with 'year', 'group', and optional 'interna_subgroup': {data!r}"
        )
    unknown = set(data) - {"year", "group", "interna_subgroup"}
    if unknown:
        raise ValueError(f"invalid {resolved}: unknown keys: {sorted(unknown)}")
    year = data.get("year")
    if not isinstance(year, str) or not year.strip():
        raise ValueError(
            f"invalid {resolved}: 'year' must be a non-blank string: {year!r}"
        )
    group = data.get("group")
    if not isinstance(group, str) or not group.strip():
        raise ValueError(
            f"invalid {resolved}: 'group' must be a non-blank string: {group!r}"
        )
    raw_subgroup = data.get("interna_subgroup")
    if raw_subgroup is None:
        return StudentConfig(year=year, group=group, interna_subgroup=None)
    if not isinstance(raw_subgroup, str) or not raw_subgroup.strip():
        raise ValueError(
            f"invalid {resolved}: 'interna_subgroup' must be a non-blank string "
            f"or omitted: {raw_subgroup!r}"
        )
    return StudentConfig(year=year, group=group, interna_subgroup=raw_subgroup)


def _state_dir() -> Path:
    """Repo-local state dir (never committed)."""
    return _repo_root() / STATE_DIR_NAME


def _repo_root() -> Path:
    """Innermost checkout root above this file, failing fast outside one."""
    for parent in Path(__file__).resolve().parents:
        if (parent / ".git").exists():
            return parent
    raise FileNotFoundError("cannot resolve state dir outside a git checkout")
