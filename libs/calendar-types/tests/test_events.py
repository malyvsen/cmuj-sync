from datetime import UTC, datetime

import pytest

from calendar_types import (
    WARSAW_TZ,
    Event,
    SourceRef,
    start_of_warsaw_day,
    warsaw_now,
)


def make_event(
    title: str = "Neurologia seminarium: Układ ruchowy",
    start: datetime = datetime(2026, 10, 2, 8, 30, tzinfo=WARSAW_TZ),
    end: datetime = datetime(2026, 10, 2, 10, 0, tzinfo=WARSAW_TZ),
    source_ref: SourceRef | None = None,
    group: str = "8A",
    year: str = "IV",
    subject: str = "Neurologia",
) -> Event:
    return Event(
        title=title,
        start=start,
        end=end,
        source_ref=source_ref
        if source_ref is not None
        else SourceRef(url="https://example.test/rozpis.xlsx", sheet="Gr 1", row=4),
        group=group,
        year=year,
        subject=subject,
    )


def test_stable_id_is_deterministic_across_rebuilds():
    assert make_event().stable_id == make_event().stable_id


def test_stable_id_changes_with_source_group_or_start():
    base = make_event()
    assert make_event(group="8B").stable_id != base.stable_id
    assert (
        make_event(
            start=datetime(2026, 10, 2, 10, 15, tzinfo=WARSAW_TZ),
            end=datetime(2026, 10, 2, 11, 45, tzinfo=WARSAW_TZ),
        ).stable_id
        != base.stable_id
    )
    assert (
        make_event(
            source_ref=SourceRef(
                url="https://example.test/rozpis.xlsx", sheet="Gr 1", row=5
            )
        ).stable_id
        != base.stable_id
    )
    assert (
        make_event(
            source_ref=SourceRef(
                url="https://example.test/rozpis.xlsx",
                sheet="Gr 1",
                row=4,
                table=1,
            )
        ).stable_id
        != base.stable_id
    )


def test_stable_id_ignores_cosmetic_changes():
    base = make_event()
    assert (
        make_event(title="Neurologia seminarium: Inny temat").stable_id
        == base.stable_id
    )


def test_events_order_by_start_then_end():
    early = make_event()
    late = make_event(
        start=datetime(2026, 10, 2, 10, 15, tzinfo=WARSAW_TZ),
        end=datetime(2026, 10, 2, 11, 45, tzinfo=WARSAW_TZ),
    )
    assert sorted([late, early]) == [early, late]
    assert early < late
    assert not late < early


def test_events_with_same_start_order_deterministically():
    first = make_event(end=datetime(2026, 10, 2, 10, 0, tzinfo=WARSAW_TZ))
    second = make_event(end=datetime(2026, 10, 2, 11, 0, tzinfo=WARSAW_TZ))
    assert sorted([second, first]) == [first, second]


def test_is_current_keeps_ongoing_but_not_ended():
    event = make_event()
    assert event.is_current(event.start)
    assert event.is_current(datetime(2026, 10, 2, 9, 0, tzinfo=WARSAW_TZ))
    assert not event.is_current(event.end)
    assert not event.is_current(datetime(2026, 10, 3, 12, 0, tzinfo=WARSAW_TZ))


def test_warsaw_now_returns_warsaw_time():
    assert warsaw_now().tzinfo is WARSAW_TZ


def test_start_of_warsaw_day_floors_midday_to_midnight():
    midday = datetime(2026, 9, 1, 12, 0, tzinfo=WARSAW_TZ)
    start = start_of_warsaw_day(midday)
    assert start == datetime(2026, 9, 1, 0, 0, tzinfo=WARSAW_TZ)
    assert start.tzinfo is WARSAW_TZ
    late_utc = datetime(2026, 9, 1, 23, 30, tzinfo=UTC)
    assert start_of_warsaw_day(late_utc) == datetime(2026, 9, 2, 0, 0, tzinfo=WARSAW_TZ)
    with pytest.raises(ValueError, match="timezone-aware"):
        start_of_warsaw_day(datetime(2026, 9, 1, 12, 0))  # type: ignore[arg-type]


def test_naive_datetimes_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        make_event(
            start=datetime(2026, 10, 2, 8, 30),
            end=datetime(2026, 10, 2, 10, 0),
        )


def test_end_before_start_rejected():
    with pytest.raises(ValueError, match="after"):
        make_event(
            start=datetime(2026, 10, 2, 10, 0, tzinfo=WARSAW_TZ),
            end=datetime(2026, 10, 2, 8, 30, tzinfo=WARSAW_TZ),
        )


def test_empty_title_group_year_subject_rejected():
    with pytest.raises(ValueError):
        make_event(title="  ")
    with pytest.raises(ValueError):
        make_event(group="")
    with pytest.raises(ValueError):
        make_event(year="")
    with pytest.raises(ValueError):
        make_event(subject="")
