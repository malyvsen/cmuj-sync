import dataclasses
import re
from datetime import datetime

import pytest
from calendar_types import WARSAW_TZ, Event, SourceRef

import gcal_push.auth as auth_module
from gcal_push import PushSummary, matches_group, prune, push
from gcal_push.push import _already_ended, ensure_calendar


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

    def list(
        self,
        calendarId,
        privateExtendedProperty=None,
        timeMin=None,
        timeMax=None,
        **kwargs,
    ):
        self.calls.append("list")
        self._service.used_calendar_ids.append(calendarId)
        items = list(self._service.store.values())
        if privateExtendedProperty is not None:
            key, _, value = (privateExtendedProperty or "").partition("=")
            items = [event for event in items if self._private(event).get(key) == value]
            if timeMin is not None:
                cutoff = datetime.fromisoformat(timeMin)
                items = [event for event in items if not _already_ended(event, cutoff)]
            return FakeRequest({"items": items})
        assert timeMin is not None and timeMax is not None
        start = datetime.fromisoformat(timeMin)
        end = datetime.fromisoformat(timeMax)
        return FakeRequest(
            {
                "items": [
                    event
                    for event in items
                    if start <= datetime.fromisoformat(event["start"]["dateTime"]) < end
                ]
            }
        )

    def insert(self, calendarId, body):
        self.calls.append("insert")
        self._service.used_calendar_ids.append(calendarId)
        event_id = f"id-{self._service.next_id}"
        self._service.next_id += 1
        self._service.store[event_id] = {"id": event_id, **body}
        return FakeRequest(self._service.store[event_id])

    def patch(self, calendarId, eventId, body):
        self.calls.append("patch")
        self._service.used_calendar_ids.append(calendarId)
        stored = self._service.store[eventId]
        stored.update(body)
        return FakeRequest(stored)

    def delete(self, calendarId, eventId):
        self.calls.append("delete")
        self._service.used_calendar_ids.append(calendarId)
        del self._service.store[eventId]
        return FakeRequest({})


class FakeCalendarList:
    def __init__(self, service):
        self._service = service

    def list(self, maxResults=250, fields=None, pageToken=None):
        self._service.calls.append("calendarList.list")
        self._service.calendar_list_kwargs.append(
            {"maxResults": maxResults, "fields": fields, "pageToken": pageToken}
        )
        index = int(pageToken) if pageToken else 0
        pages = self._service.calendar_pages
        items = pages[index] if index < len(pages) else []
        result: dict = {"items": items}
        if index + 1 < len(pages):
            result["nextPageToken"] = str(index + 1)
        return FakeRequest(result)


class FakeCalendars:
    def __init__(self, service):
        self._service = service

    def insert(self, body):
        self._service.calls.append("calendars.insert")
        self._service.calendar_inserts.append(body)
        new_id = f"cal-{len(self._service.calendar_inserts)}"
        return FakeRequest({"id": new_id, **body})


class FakeService:
    def __init__(self, calendar_pages: list[list[dict]] | None = None):
        self.store: dict = {}
        self.calls: list[str] = []
        self.next_id = 1
        self.calendar_pages: list[list[dict]] = (
            calendar_pages if calendar_pages is not None else []
        )
        self.calendar_list_kwargs: list[dict] = []
        self.calendar_inserts: list[dict] = []
        self.used_calendar_ids: list[str] = []

    def events(self):
        return FakeEvents(self)

    def calendarList(self):
        return FakeCalendarList(self)

    def calendars(self):
        return FakeCalendars(self)


NOW = datetime(2026, 9, 1, 12, 0, tzinfo=WARSAW_TZ)
AFTER_END = datetime(2026, 10, 3, 12, 0, tzinfo=WARSAW_TZ)
MID_EVENT = datetime(2026, 10, 2, 11, 0, tzinfo=WARSAW_TZ)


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
    first = push(
        events, "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    assert first == PushSummary(inserted=1, updated=0, unchanged=0)
    second = push(
        events, "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    assert second == PushSummary(inserted=0, updated=0, unchanged=1)
    assert len(service.store) == 1


def test_push_patches_changed_content():
    service = FakeService()
    push(
        [make_event()],
        "explicit-id",
        "8A",
        "IV",
        dry_run=False,
        service=service,
        cutoff=NOW,
    )
    summary = push(
        [make_event(location="B3")],
        "explicit-id",
        "8A",
        "IV",
        dry_run=False,
        service=service,
        cutoff=NOW,
    )
    assert summary == PushSummary(inserted=0, updated=1, unchanged=0)
    stored = next(iter(service.store.values()))
    assert stored["location"] == "B3"


def test_naive_cutoff_fails_fast():
    service = FakeService()
    with pytest.raises(ValueError, match="timezone-aware"):
        push(
            [make_event()],
            "explicit-id",
            "8A",
            "IV",
            dry_run=False,
            service=service,
            cutoff=datetime(2026, 9, 1, 12, 0),
        )


def test_naive_prune_cutoff_fails_fast():
    service = FakeService()
    with pytest.raises(ValueError, match="timezone-aware"):
        prune(
            [make_event()],
            "explicit-id",
            "8A",
            "IV",
            service=service,
            cutoff=datetime(2026, 9, 1, 12, 0),
        )


def test_reupload_with_new_url_and_shifted_rows_updates_in_place():
    service = FakeService()
    old = make_event()
    push([old], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW)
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
    summary = push(
        [new], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    assert summary == PushSummary(inserted=0, updated=1, unchanged=0)
    assert len(service.store) == 1
    stored = next(iter(service.store.values()))
    assert stored["extendedProperties"]["private"]["cmujStableId"] == new.stable_id


def test_genuinely_new_event_needs_prune_to_delete_orphan():
    service = FakeService()
    push(
        [make_event()],
        "explicit-id",
        "8A",
        "IV",
        dry_run=False,
        service=service,
        cutoff=NOW,
    )
    later = Event(
        title="Neurologia seminarium: Nowy",
        start=datetime(2026, 10, 3, 10, 15, tzinfo=WARSAW_TZ),
        end=datetime(2026, 10, 3, 11, 45, tzinfo=WARSAW_TZ),
        source_ref=SourceRef(url="https://example.test/rozpis-v2.xlsx", row=99),
        group="8A",
        year="IV",
        subject="Neurologia",
    )
    summary = push(
        [later], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    assert summary == PushSummary(inserted=1, updated=0, unchanged=0, deleted=0)
    assert len(service.store) == 2
    deleted = prune([later], "explicit-id", "8A", "IV", service=service, cutoff=NOW)
    assert deleted == 1
    assert len(service.store) == 1
    stored = next(iter(service.store.values()))
    assert stored["extendedProperties"]["private"]["cmujStableId"] == later.stable_id


def test_push_upsert_phase_never_deletes():
    service = FakeService()
    wanted = make_event()
    push(
        [wanted], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    orphan = dataclasses.replace(
        wanted,
        title="Neurologia seminarium: Stare",
        start=datetime(2026, 10, 4, 10, 15, tzinfo=WARSAW_TZ),
        end=datetime(2026, 10, 4, 11, 45, tzinfo=WARSAW_TZ),
    )
    push(
        [orphan], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    assert len(service.store) == 2
    service.calls.clear()
    summary = push(
        [wanted], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    assert summary == PushSummary(inserted=0, updated=0, unchanged=1, deleted=0)
    assert "delete" not in service.calls
    assert len(service.store) == 2


def test_push_filters_by_group():
    service = FakeService()
    push(
        [make_event(group="8A"), make_event(group="8B")],
        "explicit-id",
        "8A",
        "IV",
        dry_run=False,
        service=service,
        cutoff=NOW,
    )
    assert len(service.store) == 1


def test_past_event_skipped_without_insert_or_patch():
    service = FakeService()
    summary = push(
        [make_event()],
        "explicit-id",
        "8A",
        "IV",
        dry_run=False,
        service=service,
        cutoff=AFTER_END,
    )
    assert summary == PushSummary(inserted=0, updated=0, unchanged=0, deleted=0)
    assert service.store == {}
    assert "insert" not in service.calls
    assert "patch" not in service.calls


def test_ongoing_event_still_upserts():
    service = FakeService()
    summary = push(
        [make_event()],
        "explicit-id",
        "8A",
        "IV",
        dry_run=False,
        service=service,
        cutoff=MID_EVENT,
    )
    assert summary == PushSummary(inserted=1, updated=0, unchanged=0, deleted=0)
    assert len(service.store) == 1


def test_dry_run_makes_no_service_calls(caplog):
    service = FakeService()
    with caplog.at_level("INFO"):
        summary = push(
            [make_event()],
            "explicit-id",
            "8A",
            "IV",
            dry_run=True,
            service=service,
            cutoff=NOW,
        )
    assert summary == PushSummary(inserted=0, updated=0, unchanged=0)
    assert service.calls == []
    assert service.store == {}
    assert "would upsert" in caplog.text


def test_dry_run_counts_only_future(caplog):
    service = FakeService()
    past = make_event(title="Neurologia seminarium: Przeszlosc")
    future = dataclasses.replace(
        past,
        title="Neurologia seminarium: Przyszlosc",
        start=datetime(2026, 10, 4, 10, 15, tzinfo=WARSAW_TZ),
        end=datetime(2026, 10, 4, 11, 45, tzinfo=WARSAW_TZ),
    )
    with caplog.at_level("INFO"):
        summary = push(
            [past, future],
            "explicit-id",
            "8A",
            "IV",
            dry_run=True,
            service=service,
            cutoff=AFTER_END,
        )
    assert summary == PushSummary(inserted=0, updated=0, unchanged=0)
    assert service.calls == []
    assert "Przyszlosc" in caplog.text
    assert "Przeszlosc" not in caplog.text


def test_missing_secrets_raises_helpfully(monkeypatch, tmp_path):
    monkeypatch.setattr(auth_module, "_repo_root", lambda: tmp_path)
    expected = tmp_path / ".state" / "credentials.json"
    with pytest.raises(FileNotFoundError, match=re.escape(str(expected))):
        auth_module.get_service()


def test_stale_orphan_pruned_same_id_kept():
    service = FakeService()
    wanted = make_event()
    push(
        [wanted], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    orphan = dataclasses.replace(
        wanted,
        title="Neurologia seminarium: Stare",
        start=datetime(2026, 10, 4, 10, 15, tzinfo=WARSAW_TZ),
        end=datetime(2026, 10, 4, 11, 45, tzinfo=WARSAW_TZ),
    )
    push(
        [orphan], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    assert len(service.store) == 2
    summary = push(
        [wanted], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    assert summary == PushSummary(inserted=0, updated=0, unchanged=1, deleted=0)
    deleted = prune([wanted], "explicit-id", "8A", "IV", service=service, cutoff=NOW)
    assert deleted == 1
    assert len(service.store) == 1
    stored = next(iter(service.store.values()))
    assert stored["extendedProperties"]["private"]["cmujStableId"] == wanted.stable_id


def test_past_orphan_never_pruned():
    service = FakeService()
    orphan = make_event()
    push(
        [orphan], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    future = dataclasses.replace(
        orphan,
        title="Neurologia seminarium: Przyszlosc",
        start=datetime(2026, 10, 4, 10, 15, tzinfo=WARSAW_TZ),
        end=datetime(2026, 10, 4, 11, 45, tzinfo=WARSAW_TZ),
    )
    summary = push(
        [future],
        "explicit-id",
        "8A",
        "IV",
        dry_run=False,
        service=service,
        cutoff=AFTER_END,
    )
    assert summary == PushSummary(inserted=1, updated=0, unchanged=0, deleted=0)
    deleted = prune(
        [future],
        "explicit-id",
        "8A",
        "IV",
        service=service,
        cutoff=AFTER_END,
    )
    assert deleted == 0
    assert len(service.store) == 2


def test_future_orphan_pruned():
    service = FakeService()
    push(
        [make_event()],
        "explicit-id",
        "8A",
        "IV",
        dry_run=False,
        service=service,
        cutoff=NOW,
    )
    assert len(service.store) == 1
    summary = push(
        [], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    assert summary == PushSummary(inserted=0, updated=0, unchanged=0, deleted=0)
    deleted = prune([], "explicit-id", "8A", "IV", service=service, cutoff=NOW)
    assert deleted == 1
    assert service.store == {}


def test_prune_skips_other_group_and_user_events():
    service = FakeService()
    wanted = make_event(group="8A")
    push(
        [wanted], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    other_group = make_event(group="8B")
    push(
        [other_group],
        "explicit-id",
        "8B",
        "IV",
        dry_run=False,
        service=service,
        cutoff=NOW,
    )
    service.store["user-1"] = {
        "id": "user-1",
        "summary": "Dentist",
        "start": {"dateTime": wanted.start.isoformat()},
    }
    deleted = prune([wanted], "explicit-id", "8A", "IV", service=service, cutoff=NOW)
    assert deleted == 0
    assert "user-1" in service.store
    assert any(
        event.get("extendedProperties", {}).get("private", {}).get("cmujGroup") == "8B"
        for event in service.store.values()
    )


def test_reupload_patches_instead_of_delete_and_insert():
    service = FakeService()
    old = make_event()
    push([old], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW)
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
    summary = push(
        [new], "explicit-id", "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    assert summary == PushSummary(inserted=0, updated=1, unchanged=0, deleted=0)
    assert "delete" not in service.calls
    assert len(service.store) == 1


def test_ensure_calendar_finds_existing():
    service = FakeService(calendar_pages=[[{"id": "cmuj-id", "summary": "CMUJ"}]])
    assert ensure_calendar(service) == "cmuj-id"
    assert service.calls == ["calendarList.list"]
    assert service.calendar_inserts == []
    kwargs = service.calendar_list_kwargs[0]
    assert kwargs["maxResults"] == 250
    assert kwargs["fields"] == "items(id,summary),nextPageToken"


def test_ensure_calendar_creates_on_miss():
    service = FakeService(calendar_pages=[[{"id": "other", "summary": "Other"}]])
    assert ensure_calendar(service) == "cal-1"
    assert service.calls == ["calendarList.list", "calendars.insert"]
    assert service.calendar_inserts == [
        {"summary": "CMUJ", "timeZone": "Europe/Warsaw"}
    ]


def test_ensure_calendar_paginates():
    service = FakeService(
        calendar_pages=[
            [{"id": "other", "summary": "Other"}],
            [{"id": "cmuj-id", "summary": "CMUJ"}],
        ]
    )
    assert ensure_calendar(service) == "cmuj-id"
    assert service.calls == ["calendarList.list", "calendarList.list"]
    assert service.calendar_inserts == []
    assert service.calendar_list_kwargs[0]["pageToken"] is None
    assert service.calendar_list_kwargs[1]["pageToken"] == "1"


def test_push_with_none_resolves_once():
    service = FakeService(calendar_pages=[[{"id": "cmuj-id", "summary": "CMUJ"}]])
    summary = push(
        [make_event()], None, "8A", "IV", dry_run=False, service=service, cutoff=NOW
    )
    assert summary == PushSummary(inserted=1, updated=0, unchanged=0)
    assert service.calls.count("calendarList.list") == 1
    assert "calendars.insert" not in service.calls
    assert service.used_calendar_ids
    assert set(service.used_calendar_ids) == {"cmuj-id"}


def test_prune_with_none_resolves_once():
    service = FakeService(calendar_pages=[[{"id": "cmuj-id", "summary": "CMUJ"}]])
    deleted = prune([make_event()], None, "8A", "IV", service=service, cutoff=NOW)
    assert deleted == 0
    assert service.calls.count("calendarList.list") == 1
    assert set(service.used_calendar_ids) == {"cmuj-id"}


def test_push_explicit_id_bypasses_lookup():
    service = FakeService()
    summary = push(
        [make_event()],
        "explicit-id",
        "8A",
        "IV",
        dry_run=False,
        service=service,
        cutoff=NOW,
    )
    assert summary == PushSummary(inserted=1, updated=0, unchanged=0)
    assert "calendarList.list" not in service.calls
    assert "calendars.insert" not in service.calls
    assert set(service.used_calendar_ids) == {"explicit-id"}


def test_dry_run_with_none_makes_no_service_calls(caplog):
    service = FakeService()
    with caplog.at_level("INFO"):
        summary = push(
            [make_event()], None, "8A", "IV", dry_run=True, service=service, cutoff=NOW
        )
    assert summary == PushSummary(inserted=0, updated=0, unchanged=0)
    assert service.calls == []
    assert service.used_calendar_ids == []


def test_narrow_scope_token_forces_reauth(monkeypatch, tmp_path):
    from google.oauth2.credentials import Credentials

    monkeypatch.setattr(auth_module, "_repo_root", lambda: tmp_path)
    state = tmp_path / ".state"
    state.mkdir()
    (state / "credentials.json").write_text(
        '{"installed": {"client_id": "x", "client_secret": "y", '
        '"redirect_uris": ["http://localhost"]}}',
        encoding="utf-8",
    )
    narrow = Credentials(
        token="valid-token",
        refresh_token="refresh",
        token_uri="https://oauth2.googleapis.com/token",
        client_id="x",
        client_secret="y",
        scopes=["https://www.googleapis.com/auth/calendar.events"],
    )
    assert narrow.valid
    (state / "token.json").write_text(narrow.to_json(), encoding="utf-8")

    flow_calls: list[list[str]] = []

    class FakeFlow:
        def run_local_server(self, port=0):
            return Credentials(
                token="new-token",
                refresh_token="refresh",
                token_uri="https://oauth2.googleapis.com/token",
                client_id="x",
                client_secret="y",
                scopes=[auth_module.CALENDAR_SCOPE],
            )

    def fake_from_file(path, scopes):
        flow_calls.append(scopes)
        return FakeFlow()

    monkeypatch.setattr(
        auth_module.InstalledAppFlow, "from_client_secrets_file", fake_from_file
    )
    monkeypatch.setattr(auth_module, "build", lambda *args, **kwargs: "service")
    assert auth_module.get_service() == "service"
    assert flow_calls == [["https://www.googleapis.com/auth/calendar"]]
