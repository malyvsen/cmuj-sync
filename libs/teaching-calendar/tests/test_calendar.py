from datetime import date
from typing import Any

import pytest

from teaching_calendar import UnknownWeekError, load_default_calendar, week_dates


@pytest.fixture()
def calendar():
    return load_default_calendar("2026/2027")


def test_week_1_starts_first_friday_of_october(calendar):
    assert week_dates(calendar, "five_day", 1) == [
        date(2026, 10, 2),
        date(2026, 10, 5),
        date(2026, 10, 6),
        date(2026, 10, 7),
        date(2026, 10, 8),
    ]


def test_winter_session_gap_has_no_weeks_16_to_19(calendar):
    assert week_dates(calendar, "five_day", 15) == [
        date(2027, 1, 27),
        date(2027, 1, 28),
        date(2027, 1, 29),
    ]
    for missing in (16, 17, 18, 19):
        with pytest.raises(UnknownWeekError):
            week_dates(calendar, "five_day", missing)
    assert week_dates(calendar, "five_day", 20) == [
        date(2027, 2, 25),
        date(2027, 2, 26),
        date(2027, 3, 1),
        date(2027, 3, 2),
        date(2027, 3, 3),
    ]


def test_four_day_sample_week(calendar):
    assert week_dates(calendar, "four_day", 1) == [
        date(2026, 10, 2),
        date(2026, 10, 5),
        date(2026, 10, 6),
        date(2026, 10, 7),
    ]
    assert week_dates(calendar, "four_day", 2) == [
        date(2026, 10, 8),
        date(2026, 10, 9),
        date(2026, 10, 12),
        date(2026, 10, 13),
    ]
    assert week_dates(calendar, "four_day", 11) == [
        date(2026, 12, 1),
        date(2026, 12, 2),
        date(2026, 12, 3),
        date(2026, 12, 4),
    ]
    assert week_dates(calendar, "four_day", 36) == [
        date(2027, 6, 11),
        date(2027, 6, 14),
        date(2027, 6, 15),
        date(2027, 6, 16),
    ]
    with pytest.raises(UnknownWeekError):
        week_dates(calendar, "four_day", 37)


def test_unknown_system_raises(calendar):
    system: Any = "six_day"
    with pytest.raises(UnknownWeekError) as exc_info:
        week_dates(calendar, system, 1)
    assert exc_info.value.system == "six_day"
    assert exc_info.value.week == 1


def test_loader_rejects_bad_weeks(tmp_path):
    base = (
        "academic_year: '2026/2027'\n"
        "weeks:\n"
        "  - system: five_day\n"
        "    week: 1\n"
        "    dates: [2026-10-02]\n"
    )
    good = tmp_path / "good.yaml"
    good.write_text(base, encoding="utf-8")
    assert week_dates(load_default_calendar("2026/2027", good), "five_day", 1) == [
        date(2026, 10, 2)
    ]

    duplicated = tmp_path / "duplicated.yaml"
    duplicated.write_text(
        "academic_year: '2026/2027'\n"
        "weeks:\n"
        "  - system: five_day\n"
        "    week: 1\n"
        "    dates: [2026-10-02]\n"
        "  - system: five_day\n"
        "    week: 1\n"
        "    dates: [2026-10-02]\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate"):
        load_default_calendar("2026/2027", duplicated)

    bad_system = tmp_path / "bad_system.yaml"
    bad_system.write_text(base.replace("five_day", "six_day"), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown system"):
        load_default_calendar("2026/2027", bad_system)

    no_dates = tmp_path / "no_dates.yaml"
    no_dates.write_text(
        "academic_year: '2026/2027'\n"
        "weeks:\n"
        "  - system: five_day\n"
        "    week: 1\n"
        "    dates: []\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="no dates"):
        load_default_calendar("2026/2027", no_dates)


def test_loader_rejects_non_mapping(tmp_path):
    not_mapping = tmp_path / "not_mapping.yaml"
    not_mapping.write_text("- just\n- a\n- list\n", encoding="utf-8")
    with pytest.raises(TypeError, match="mapping"):
        load_default_calendar("2026/2027", not_mapping)


def test_loader_rejects_unpinned_academic_year():
    with pytest.raises(ValueError) as excinfo:
        load_default_calendar("2027/2028")
    message = str(excinfo.value)
    assert "2027/2028" in message
    assert "2026/2027" in message
    assert "Kalendarz_2027-2028" in message


def test_loader_rejects_malformed_academic_year():
    with pytest.raises(ValueError, match="invalid academic year"):
        load_default_calendar("2026-2027")
