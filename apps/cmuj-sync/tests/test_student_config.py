import re
from pathlib import Path

import pytest
import yaml

from cmuj_sync.student_config import StudentConfig, load_student_config


def write_config(path: Path, data) -> Path:
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_missing_file_names_expected_path(tmp_path):
    missing = tmp_path / "student.yaml"
    with pytest.raises(FileNotFoundError, match=re.escape(str(missing))):
        load_student_config(missing)


def test_invalid_yaml(tmp_path):
    path = tmp_path / "student.yaml"
    path.write_text("year: [unclosed\n", encoding="utf-8")
    with pytest.raises(ValueError, match=re.escape(str(path))):
        load_student_config(path)


def test_non_mapping_root(tmp_path):
    path = write_config(tmp_path / "student.yaml", ["IV"])
    with pytest.raises(ValueError, match=re.escape(str(path))):
        load_student_config(path)


@pytest.mark.parametrize("field", ["year", "group"])
@pytest.mark.parametrize(
    "case",
    ["missing", "blank", "wrong-type"],
)
def test_bad_year_group(tmp_path, field, case):
    path = tmp_path / "student.yaml"
    valid = {"year": "IV", "group": "8A"}
    if case == "missing":
        del valid[field]
    elif case == "blank":
        valid[field] = "  "
    else:
        valid[field] = 8
    write_config(path, valid)
    with pytest.raises(ValueError, match=rf"{re.escape(str(path))}.*{field}"):
        load_student_config(path)


def test_unknown_keys_rejected(tmp_path):
    path = write_config(
        tmp_path / "student.yaml", {"year": "IV", "group": "8A", "nope": 1}
    )
    with pytest.raises(ValueError, match=re.escape(str(path))):
        load_student_config(path)


@pytest.mark.parametrize("omit_style", ["absent", "null"])
def test_missing_subgroup_is_none(tmp_path, omit_style):
    path = tmp_path / "student.yaml"
    data = {"year": "IV", "group": "8A"}
    if omit_style == "null":
        data["interna_subgroup"] = None
    write_config(path, data)
    assert load_student_config(path) == StudentConfig(
        year="IV", group="8A", interna_subgroup=None
    )


def test_valid_full_mapping(tmp_path):
    path = write_config(
        tmp_path / "student.yaml",
        {"year": "IV", "group": "8A", "interna_subgroup": "8.1.1"},
    )
    assert load_student_config(path) == StudentConfig(
        year="IV", group="8A", interna_subgroup="8.1.1"
    )


@pytest.mark.parametrize("numeric", [2.3, 8])
def test_numeric_subgroup_rejected_with_quote_hint(tmp_path, numeric):
    path = write_config(
        tmp_path / "student.yaml",
        {"year": "IV", "group": "8A", "interna_subgroup": numeric},
    )
    with pytest.raises(ValueError, match=re.escape(str(path))) as exc_info:
        load_student_config(path)
    message = str(exc_info.value)
    assert "quote" in message
    assert repr(numeric) in message
