from datetime import datetime
from io import BytesIO

import openpyxl
import pytest
from calendar_types import WARSAW_TZ
from cmuj_sources import Source

from schedule_parse import ScheduleParser, parse_neurology_rozpis

GROUPS = ("8A", "8B", "8C", "11A", "11B", "11C")


@pytest.fixture()
def source():
    return Source(
        key="test-neuro",
        url="https://example.test/rozpis.xlsx",
        kind="neurology-rozpis",
        academic_year="2026/2027",
        groups=GROUPS,
        year="IV",
    )


def workbook_bytes(rows):
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Gr 1 i 2 WL"
    for values in rows:
        sheet.append(list(values))
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


@pytest.fixture()
def rozpis_bytes():
    header = [2026, None, None, "Miejsce", *GROUPS, "Temat seminarium"]
    return workbook_bytes(
        [
            [None] * 11,
            ["GRUPA 8", None, None, None, None, None, None, None, None, None, None],
            header,
            [
                "02.10 (pt)",
                "8.30-10.00",
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
            ],
            [
                None,
                "10.15-11.45",
                "Seminarium",
                "NSSU1",
                "A. Nowak",
                "A. Nowak",
                "A. Nowak",
                "A. Nowak",
                "A. Nowak",
                "A. Nowak",
                "Przykładowy temat pierwszy",
            ],
            [None, "12.00-13.30", None, None, None, None, None, None, None, None, None],
            [
                "05.10 (pon)",
                "8.30-10.00",
                "Ćwiczenia",
                None,
                "J. Kowalski (B3)",
                None,
                "A. Wiśniewska (NSSU",
                None,
                None,
                None,
                None,
            ],
            [
                None,
                "10.15-11.45",
                "Ćwiczenia",
                "B3",
                "J. Kowalski",
                "J. Kowalski",
                None,
                None,
                None,
                None,
                None,
            ],
            [
                None,
                None,
                None,
                "B3 - sala fikcyjna",
                None,
                None,
                None,
                None,
                None,
                None,
                None,
            ],
            [
                "05.01 (wt)",
                "8.30-10.00",
                "Zaliczenie",
                "NSSU1",
                "A. Nowak",
                None,
                None,
                None,
                None,
                None,
                None,
            ],
        ]
    )


def test_parser_satisfies_the_shared_interface(source, rozpis_bytes):
    parser: ScheduleParser = parse_neurology_rozpis
    assert len(parser(rozpis_bytes, source)) == 11


def test_seminar_fans_out_to_every_subgroup(source, rozpis_bytes):
    events = parse_neurology_rozpis(rozpis_bytes, source)
    seminars = [event for event in events if event.start.day == 2]
    assert len(seminars) == 6
    assert {event.group for event in seminars} == set(GROUPS)
    first = next(event for event in seminars if event.group == "8A")
    assert first.title == "Neurologia seminarium: Przykładowy temat pierwszy"
    assert first.start == datetime(2026, 10, 2, 10, 15, tzinfo=WARSAW_TZ)
    assert first.end == datetime(2026, 10, 2, 11, 45, tzinfo=WARSAW_TZ)
    assert first.location == "NSSU1"
    assert first.description == "A. Nowak"
    assert first.subject == "Neurologia"
    assert first.year == "IV"
    assert first.source_ref.sheet == "Gr 1 i 2 WL"
    assert first.source_ref.row == 5


def test_cwiczenia_use_embedded_places_and_skip_empty_cells(source, rozpis_bytes):
    events = parse_neurology_rozpis(rozpis_bytes, source)
    day = sorted(
        event for event in events if event.start.day == 5 and event.start.month == 10
    )
    assert {(event.group, event.location) for event in day[:2]} == {
        ("8A", "B3"),
        ("8C", "NSSU"),
    }
    by_group = {event.group: event for event in day[:2]}
    assert by_group["8A"].title == "Neurologia ćwiczenia"
    assert by_group["8A"].description == "J. Kowalski"
    assert by_group["8C"].description == "A. Wiśniewska"


def test_shared_place_column_applies_to_plain_names(source, rozpis_bytes):
    events = parse_neurology_rozpis(rozpis_bytes, source)
    late = [
        event for event in events if event.start.hour == 10 and event.start.day == 5
    ]
    assert {event.location for event in late} == {"B3"}


def test_january_dates_roll_into_next_year(source, rozpis_bytes):
    events = parse_neurology_rozpis(rozpis_bytes, source)
    january = [event for event in events if event.start.month == 1]
    assert len(january) == 1
    assert january[0].group == "8A"
    assert january[0].start == datetime(2027, 1, 5, 8, 30, tzinfo=WARSAW_TZ)
    assert january[0].title == "Neurologia zaliczenie"


def test_results_are_stable_across_reparses(source, rozpis_bytes):
    first = parse_neurology_rozpis(rozpis_bytes, source)
    second = parse_neurology_rozpis(rozpis_bytes, source)
    assert [event.stable_id for event in first] == [event.stable_id for event in second]


def test_group_mismatch_fails_fast(source):
    header = [2026, None, None, "Miejsce", "8A", "8B", "Temat seminarium"]
    data = workbook_bytes(
        [
            header,
            [
                "02.10 (pt)",
                "8.30-10.00",
                "Seminarium",
                "B3",
                "A. Nowak",
                "A. Nowak",
                "T",
            ],
        ]
    )
    with pytest.raises(ValueError, match="do not match"):
        parse_neurology_rozpis(data, source)


def test_shifted_header_and_custom_subject(source):
    other = Source(
        key="test-other",
        url="https://example.test/inny-rozpis.xlsx",
        kind="neurology-rozpis",
        academic_year="2026/2027",
        groups=GROUPS,
        year="IV",
        subject="Kardiologia",
    )
    header = [
        2026,
        None,
        None,
        "  MIEJSCE ",
        *[group.lower() for group in GROUPS],
        "Temat",
    ]
    data = workbook_bytes(
        [[None] * 11] * 12
        + [
            header,
            [
                "02.10 (pt)",
                "8.30-10.00",
                "Seminarium",
                "B3",
                *["A. Nowak"] * 6,
                "Temat",
            ],
        ]
    )
    events = parse_neurology_rozpis(data, other)
    assert len(events) == 6
    assert {event.group for event in events} == set(GROUPS)
    assert {event.subject for event in events} == {"Kardiologia"}
    first = next(event for event in events if event.group == "8A")
    assert first.title == "Kardiologia seminarium: Temat"
    assert first.location == "B3"
    assert first.source_ref.row == 14


def test_typeless_row_with_classes_fails_fast(source):
    header = [2026, None, None, "Miejsce", *GROUPS, "Temat seminarium"]
    data = workbook_bytes(
        [
            header,
            [
                "02.10 (pt)",
                "8.30-10.00",
                None,
                None,
                "A. Nowak",
                None,
                None,
                None,
                None,
                None,
                None,
            ],
        ]
    )
    with pytest.raises(ValueError, match="without a type"):
        parse_neurology_rozpis(data, source)


def test_weekday_mismatch_fails_fast(source):
    header = [2026, None, None, "Miejsce", *GROUPS, "Temat seminarium"]
    data = workbook_bytes(
        [
            header,
            [
                "02.10 (pon)",
                "8.30-10.00",
                "Seminarium",
                "B3",
                "A. Nowak",
                None,
                None,
                None,
                None,
                None,
                "T",
            ],
        ]
    )
    with pytest.raises(ValueError, match="weekday"):
        parse_neurology_rozpis(data, source)
