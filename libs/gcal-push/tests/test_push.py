import dataclasses
import re
from datetime import datetime

import pytest
from calendar_types import WARSAW_TZ, Event, SourceRef

import gcal_push.auth as auth_module
from gcal_push import PushSummary, matches_group, push


def make_event(
    title: str = "Neurologia seminarium: Temat",
    group: str = "8A",
    location: str = "NSSU1",
) -> Event:
    return Event(
        title=title,
        start=datetime(2026, 10, 2, 10, 15, tzinfo=WARSAW_TZ),
        end=datetime(2026, 10, 2, 11, 45, tzinfo=WARSAW_TZ),
        source_ref=SourceRef(url="https://example.test/rozpis.xlsx"),
        group=group,
        year="IV",
        subject="Neurologia",
        location=location,
        description="A. Nowak",
    )


class FakeRequest:
    def __init__(self, result):
        self._result = result

    def execute(self):
        return self._result


class FakeEvents:
    def __init__(self, service):
        self._service = service
        self.calls: list[str] = service.calls

    def _private(self, event):
        return (event.get("extendedProperties") or {}).get("private", {})

    def _find(self, stable_id):
        return [
            event
            for event in self._service.store.values()
            if self._private(event).get("cmujStableId") == stable_id
        ]

    def list(
        self,
        calendarId,
        privateExtendedProperty=None,
        timeMin=None,
        timeMax=None,
        **kwargs,
    ):
        self.calls.append("list")
        if privateExtendedProperty is not None:
            key, _, value = (privateExtendedProperty or "").partition("=")
            if key == "cmujStableId":
                return FakeRequest({"items": self._find(value)})
            if key == "cmujGroup":
                return FakeRequest(
                    {
                        "items": [
                            event
                            for event in self._service.store.values()
                            if self._private(event).get("cmujGroup") == value
                        ]
                    }
                )
            return FakeRequest({"items": []})
        assert timeMin is not None and timeMax is not None
        start = datetime.fromisoformat(timeMin)
        end = datetime.fromisoformat(timeMax)
        return FakeRequest(
            {
                "items": [
                    event
                    for event in self._service.store.values()
                    if start <= datetime.fromisoformat(event["start"]["dateTime"]) < end
                ]
            }
        )

    def insert(self, calendarId, body):
        self.calls.append("insert")
        event_id = f"id-{self._service.next_id}"
        self._service.next_id += 1
        self._service.store[event_id] = {"id": event_id, **body}
        return FakeRequest(self._service.store[event_id])

    def patch(self, calendarId, eventId, body):
        self.calls.append("patch")
        stored = self._service.store[eventId]
        stored.update(body)
        return FakeRequest(stored)

    def delete(self, calendarId, eventId):
        self.calls.append("delete")
        del self._service.store[eventId]
        return FakeRequest({})


class FakeService:
    def __init__(self):
        self.store: dict = {}
        self.calls: list[str] = []
        self.next_id = 1

    def events(self):
        return FakeEvents(self)


def test_matches_group_covers_parent_and_subgroups():
    assert matches_group("8A", "8A")
    assert matches_group("8", "8A")
    assert not matches_group("8B", "8A")
    assert not matches_group("8A", "8")


def test_matches_group_respects_subgroup_boundary():
    assert matches_group("8", "8")
    assert matches_group("11", "11C")
    assert not matches_group("1", "11A")
    assert not matches_group("8", "81")
    assert not matches_group("8", "11A")
    assert not matches_group("11", "8A")


def test_push_inserts_then_skips_unchanged():
    service = FakeService()
    events = [make_event()]
    first = push(events, "primary", "8A", dry_run=False, service=service)
    assert first == PushSummary(inserted=1, updated=0, unchanged=0)
    second = push(events, "primary", "8A", dry_run=False, service=service)
    assert second == PushSummary(inserted=0, updated=0, unchanged=1)
    assert len(service.store) == 1


def test_push_patches_changed_content():
    service = FakeService()
    push([make_event()], "primary", "8A", dry_run=False, service=service)
    summary = push(
        [make_event(location="B3")], "primary", "8A", dry_run=False, service=service
    )
    assert summary == PushSummary(inserted=0, updated=1, unchanged=0)
    stored = next(iter(service.store.values()))
    assert stored["location"] == "B3"


def test_reupload_with_new_url_and_shifted_rows_updates_in_place():
    service = FakeService()
    old = make_event()
    push([old], "primary", "8A", dry_run=False, service=service)
    assert len(service.store) == 1
    new = Event(
        title=old.title,
        start=old.start,
        end=old.end,
        source_ref=SourceRef(
            url="https://example.test/rozpis-v2.xlsx",
            sheet=old.source_ref.sheet,
            row=99,
        ),
        group=old.group,
        year=old.year,
        subject=old.subject,
        location=old.location,
        description=old.description,
    )
    assert new.stable_id != old.stable_id
    summary = push([new], "primary", "8A", dry_run=False, service=service)
    assert summary == PushSummary(inserted=0, updated=1, unchanged=0)
    assert len(service.store) == 1
    stored = next(iter(service.store.values()))
    assert stored["extendedProperties"]["private"]["cmujStableId"] == new.stable_id


def test_genuinely_new_event_still_inserts():
    service = FakeService()
    push([make_event()], "primary", "8A", dry_run=False, service=service)
    later = Event(
        title="Neurologia seminarium: Nowy",
        start=datetime(2026, 10, 3, 10, 15, tzinfo=WARSAW_TZ),
        end=datetime(2026, 10, 3, 11, 45, tzinfo=WARSAW_TZ),
        source_ref=SourceRef(url="https://example.test/rozpis-v2.xlsx", row=99),
        group="8A",
        year="IV",
        subject="Neurologia",
    )
    summary = push([later], "primary", "8A", dry_run=False, service=service)
    assert summary == PushSummary(inserted=1, updated=0, unchanged=0, deleted=1)
    assert len(service.store) == 1
    stored = next(iter(service.store.values()))
    assert stored["extendedProperties"]["private"]["cmujStableId"] == later.stable_id


def test_push_filters_by_group():
    service = FakeService()
    push(
        [make_event(group="8A"), make_event(group="8B")],
        "primary",
        "8A",
        dry_run=False,
        service=service,
    )
    assert len(service.store) == 1


def test_dry_run_makes_no_service_calls(caplog):
    service = FakeService()
    with caplog.at_level("INFO"):
        summary = push([make_event()], "primary", "8A", dry_run=True, service=service)
    assert summary == PushSummary(inserted=0, updated=0, unchanged=0)
    assert service.calls == []
    assert service.store == {}
    assert "would upsert" in caplog.text


def test_missing_secrets_raises_helpfully(monkeypatch, tmp_path):
    monkeypatch.setattr(auth_module, "_repo_root", lambda: tmp_path)
    expected = tmp_path / ".state" / "credentials.json"
    with pytest.raises(FileNotFoundError, match=re.escape(str(expected))):
        auth_module.get_service()


def test_stale_orphan_deleted_same_id_kept():
    service = FakeService()
    wanted = make_event()
    push([wanted], "primary", "8A", dry_run=False, service=service)
    orphan = dataclasses.replace(
        wanted,
        title="Neurologia seminarium: Stare",
        start=datetime(2026, 10, 4, 10, 15, tzinfo=WARSAW_TZ),
        end=datetime(2026, 10, 4, 11, 45, tzinfo=WARSAW_TZ),
    )
    push([orphan], "primary", "8A", dry_run=False, service=service)
    assert len(service.store) == 1
    summary = push([wanted], "primary", "8A", dry_run=False, service=service)
    assert summary == PushSummary(inserted=1, updated=0, unchanged=0, deleted=1)
    assert len(service.store) == 1
    stored = next(iter(service.store.values()))
    assert stored["extendedProperties"]["private"]["cmujStableId"] == wanted.stable_id


def test_stale_delete_skips_other_group_and_user_events():
    service = FakeService()
    wanted = make_event(group="8A")
    push([wanted], "primary", "8A", dry_run=False, service=service)
    other_group = make_event(group="8B")
    push([other_group], "primary", "8B", dry_run=False, service=service)
    service.store["user-1"] = {
        "id": "user-1",
        "summary": "Dentist",
        "start": {"dateTime": wanted.start.isoformat()},
    }
    summary = push([wanted], "primary", "8A", dry_run=False, service=service)
    assert summary.deleted == 0
    assert "user-1" in service.store
    assert any(
        event.get("extendedProperties", {}).get("private", {}).get("cmujGroup") == "8B"
        for event in service.store.values()
    )


def test_reupload_patches_instead_of_delete_and_insert():
    service = FakeService()
    old = make_event()
    push([old], "primary", "8A", dry_run=False, service=service)
    new = Event(
        title=old.title,
        start=old.start,
        end=old.end,
        source_ref=SourceRef(
            url="https://example.test/rozpis-v2.xlsx",
            sheet=old.source_ref.sheet,
            row=99,
        ),
        group=old.group,
        year=old.year,
        subject=old.subject,
        location=old.location,
        description=old.description,
    )
    service.calls.clear()
    summary = push([new], "primary", "8A", dry_run=False, service=service)
    assert summary == PushSummary(inserted=0, updated=1, unchanged=0, deleted=0)
    assert "delete" not in service.calls
    assert len(service.store) == 1
