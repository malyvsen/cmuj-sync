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
    """Who is syncing: study year, group, and optional Interna subgroup."""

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
    year = _required_field(data, resolved, "year")
    group = _required_field(data, resolved, "group")
    raw_subgroup = data.get("interna_subgroup")
    if raw_subgroup is None:
        return StudentConfig(year=year, group=group, interna_subgroup=None)
    # Unquoted `2.3` parses as float; type() (not isinstance) skips YAML bools.
    if type(raw_subgroup) in (int, float):
        raise ValueError(
            f"invalid {resolved}: 'interna_subgroup' is numeric "
            f"({raw_subgroup!r}); quote it "
            f'(e.g. interna_subgroup: "{raw_subgroup}")'
        )
    if not isinstance(raw_subgroup, str) or not raw_subgroup.strip():
        raise ValueError(
            f"invalid {resolved}: 'interna_subgroup' must be a non-blank string "
            f"or omitted: {raw_subgroup!r}"
        )
    return StudentConfig(year=year, group=group, interna_subgroup=raw_subgroup)


def _required_field(data: dict[Any, Any], path: Path, field: str) -> str:
    """One required non-blank string field, failing fast with the file path."""
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"invalid {path}: {field!r} must be a non-blank string: {value!r}"
        )
    return value


def _state_dir() -> Path:
    """Repo-local state dir (never committed)."""
    return _repo_root() / STATE_DIR_NAME


def _repo_root() -> Path:
    """Innermost checkout root above this file, failing fast outside one."""
    for parent in Path(__file__).resolve().parents:
        if (parent / ".git").exists():
            return parent
    raise FileNotFoundError("cannot resolve state dir outside a git checkout")
