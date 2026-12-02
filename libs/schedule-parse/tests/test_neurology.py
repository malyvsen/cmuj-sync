from datetime import datetime
from io import BytesIO

import openpyxl
import pytest
from calendar_types import WARSAW_TZ
from cmuj_sources import Source

from schedule_parse import ScheduleParser, parse_neurology_rozpis

CUTOFF = datetime(2026, 9, 1, 12, 0, tzinfo=WARSAW_TZ)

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
    assert len(parser(rozpis_bytes, source, cutoff=CUTOFF)) == 11


def test_seminar_fans_out_to_every_subgroup(source, rozpis_bytes):
    events = parse_neurology_rozpis(rozpis_bytes, source, cutoff=CUTOFF)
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
    events = parse_neurology_rozpis(rozpis_bytes, source, cutoff=CUTOFF)
    day = sorted(
        event for event in events if event.start.day == 5 and event.start.month == 10
    )
    assert {(event.group, event.location) for event in day[:2]} == {
        ("8A", "B3 – sala fikcyjna"),
        ("8C", "NSSU"),
    }
    by_group = {event.group: event for event in day[:2]}
    assert by_group["8A"].title == "Neurologia ćwiczenia"
    assert by_group["8A"].description == "J. Kowalski"
    assert by_group["8C"].description == "A. Wiśniewska"


def test_shared_place_column_applies_to_plain_names(source, rozpis_bytes):
    events = parse_neurology_rozpis(rozpis_bytes, source, cutoff=CUTOFF)
    late = [
        event for event in events if event.start.hour == 10 and event.start.day == 5
    ]
    assert {event.location for event in late} == {"B3 – sala fikcyjna"}


def test_unknown_location_code_passes_through(source, rozpis_bytes):
    events = parse_neurology_rozpis(rozpis_bytes, source, cutoff=CUTOFF)
    assert any(event.location == "NSSU" for event in events)
    assert any(event.location == "NSSU1" for event in events)


def test_legend_expands_embedded_place():
    small = Source(
        key="test-neuro-small",
        url="https://example.test/rozpis.xlsx",
        kind="neurology-rozpis",
        academic_year="2026/2027",
        groups=("2A",),
        year="IV",
    )
    header = [2026, None, None, "Miejsce", "2A", "Temat seminarium"]
    data = workbook_bytes(
        [
            header,
            [
                "02.10 (pt)",
                "8.30-10.00",
                "Ćwiczenia",
                None,
                "J. Kowalski (B3)",
                None,
            ],
            [None, None, None, "B3 - sala wykładowa X", None, None],
        ]
    )
    events = parse_neurology_rozpis(data, small, cutoff=CUTOFF)
    assert len(events) == 1
    assert events[0].location == "B3 – sala wykładowa X"


def test_january_dates_roll_into_next_year(source, rozpis_bytes):
    events = parse_neurology_rozpis(rozpis_bytes, source, cutoff=CUTOFF)
    january = [event for event in events if event.start.month == 1]
    assert len(january) == 1
    assert january[0].group == "8A"
    assert january[0].start == datetime(2027, 1, 5, 8, 30, tzinfo=WARSAW_TZ)
    assert january[0].title == "Neurologia zaliczenie"


def test_results_are_stable_across_reparses(source, rozpis_bytes):
    first = parse_neurology_rozpis(rozpis_bytes, source, cutoff=CUTOFF)
    second = parse_neurology_rozpis(rozpis_bytes, source, cutoff=CUTOFF)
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
        parse_neurology_rozpis(data, source, cutoff=CUTOFF)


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
    events = parse_neurology_rozpis(data, other, cutoff=CUTOFF)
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
        parse_neurology_rozpis(data, source, cutoff=CUTOFF)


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
        parse_neurology_rozpis(data, source, cutoff=CUTOFF)


DUAL_GROUPS = ("1A", "1B", "1C", "2A", "2B", "2C")


@pytest.fixture()
def dual_source():
    return Source(
        key="test-neuro-dual",
        url="https://example.test/rozpis-wl-1-2.xlsx",
        kind="neurology-rozpis",
        academic_year="2026/2027",
        groups=DUAL_GROUPS,
        year="IV",
    )


@pytest.fixture()
def dual_bytes():
    header = [
        2026,
        None,
        None,
        "Miejsce",
        "2A",
        "2B",
        "2C",
        "Temat seminarium",
        None,
        None,
        "Miejsce",
        "1A",
        "1B",
        "1C",
        "Temat seminarium",
    ]
    return workbook_bytes(
        [
            header,
            [
                "17.11 (wt)",
                "8.30-10.00",
                "Seminarium",
                "NSSU1",
                "A. Nowak",
                "A. Nowak",
                "A. Nowak",
                "Układ ruchowy",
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
                "Ćwiczenia",
                None,
                "J. Kowalski (B3)",
                None,
                "A. Wiśniewska (B3)",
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
                "01.12 (wt)",
                "8.30-10.00",
                "Ćwiczenia",
                None,
                None,
                "A. Nowak (B3)",
                "J. Kowalski (B3)",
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
                "Ćwiczenia",
                None,
                "J. Kowalski (NSSU)",
                None,
                None,
                None,
                None,
                "Seminarium",
                "NSSU1",
                "A. Nowak",
                "A. Nowak",
                "A. Nowak",
                "Układ ruchowy",
            ],
        ]
    )


def test_dual_blocks_emit_per_block_events(dual_source, dual_bytes):
    events = parse_neurology_rozpis(dual_bytes, dual_source, cutoff=CUTOFF)
    assert len(events) == 11
    wl2 = [event for event in events if event.group in ("2A", "2B", "2C")]
    assert len(wl2) == 8
    first = next(event for event in wl2 if event.group == "2A")
    assert first.start == datetime(2026, 11, 17, 8, 30, tzinfo=WARSAW_TZ)
    assert first.title == "Neurologia seminarium: Układ ruchowy"
    assert first.location == "NSSU1"
    wl1 = [event for event in events if event.group in ("1A", "1B", "1C")]
    assert len(wl1) == 3
    assert {event.start.day for event in wl1} == {1}
    assert {event.start.month for event in wl1} == {12}
    seminar = next(event for event in wl1 if event.group == "1A")
    assert seminar.title == "Neurologia seminarium: Układ ruchowy"
    assert seminar.location == "NSSU1"
    assert seminar.description == "A. Nowak"
    assert {event.group for event in events} == set(DUAL_GROUPS)


def test_dual_block_union_mismatch_fails_fast(dual_bytes):
    partial = Source(
        key="test-neuro-partial",
        url="https://example.test/rozpis-wl-1-2.xlsx",
        kind="neurology-rozpis",
        academic_year="2026/2027",
        groups=(*DUAL_GROUPS, "3A"),
        year="IV",
    )
    with pytest.raises(ValueError, match="do not match"):
        parse_neurology_rozpis(dual_bytes, partial, cutoff=CUTOFF)


def test_miejsce_without_subgroups_fails_fast(dual_source):
    header = [2026, None, None, "Miejsce", "Temat seminarium"]
    data = workbook_bytes([header])
    with pytest.raises(ValueError, match="no subgroup columns"):
        parse_neurology_rozpis(data, dual_source, cutoff=CUTOFF)


def test_brak_marks_absence_without_a_type():
    small = Source(
        key="test-neuro-small",
        url="https://example.test/rozpis.xlsx",
        kind="neurology-rozpis",
        academic_year="2026/2027",
        groups=("2A", "2B", "2C"),
        year="IV",
    )
    header = [
        2026,
        None,
        None,
        "Miejsce",
        "2A",
        "2B",
        "2C",
        "Temat seminarium",
    ]
    data = workbook_bytes(
        [
            header,
            [
                "17.11 (wt)",
                "12.00-13.30",
                "Ćwiczenia",
                None,
                "J. Kowalski (B3)",
                None,
                "BRAK",
                None,
            ],
            [
                None,
                "13.30-14.15",
                None,
                None,
                None,
                None,
                "BRAK",
                None,
            ],
        ]
    )
    events = parse_neurology_rozpis(data, small, cutoff=CUTOFF)
    assert [(event.group, event.title) for event in events] == [
        ("2A", "Neurologia ćwiczenia")
    ]


def test_join_note_names_exercises_without_a_type():
    small = Source(
        key="test-neuro-small",
        url="https://example.test/rozpis.xlsx",
        kind="neurology-rozpis",
        academic_year="2026/2027",
        groups=("2A", "2B", "2C"),
        year="IV",
    )
    header = [
        2026,
        None,
        None,
        "Miejsce",
        "2A",
        "2B",
        "2C",
        "Temat seminarium",
    ]
    data = workbook_bytes(
        [
            header,
            ["21.12 (pon)", "8.30-10.00", None, None, None, None, "ĆWICZEŃ", None],
            [
                None,
                "10.15-11.45",
                None,
                None,
                None,
                None,
                "Z INNYMI GRUPAMI WL",
                None,
            ],
        ]
    )
    events = parse_neurology_rozpis(data, small, cutoff=CUTOFF)
    assert [(event.group, event.title) for event in events] == [
        ("2C", "Neurologia ćwiczenia"),
        ("2C", "Neurologia ćwiczenia"),
    ]
    assert events[0].description == "Ćwiczenia z innymi grupami WL"
    assert events[1].description == "Ćwiczenia z innymi grupami WL"


def test_past_row_with_missing_type_skipped(source):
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
            [
                "05.10 (pon)",
                "8.30-10.00",
                "Ćwiczenia",
                None,
                "J. Kowalski (B3)",
                None,
                None,
                None,
                None,
                None,
                None,
            ],
        ]
    )
    cutoff = datetime(2026, 10, 3, 12, 0, tzinfo=WARSAW_TZ)
    events = parse_neurology_rozpis(data, source, cutoff=cutoff)
    assert len(events) == 1
    assert events[0].group == "8A"
    assert events[0].start == datetime(2026, 10, 5, 8, 30, tzinfo=WARSAW_TZ)


def test_past_only_neurology_parses_to_empty(source, rozpis_bytes):
    cutoff = datetime(2027, 2, 1, 12, 0, tzinfo=WARSAW_TZ)
    assert parse_neurology_rozpis(rozpis_bytes, source, cutoff=cutoff) == []
