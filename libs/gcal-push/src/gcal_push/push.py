"""Local-only Google Calendar sink: desktop auth plus idempotent upsert."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from calendar_types import WARSAW_TZ, Event, resolve_cutoff

from .auth import get_service

logger = logging.getLogger(__name__)

TIME_ZONE = WARSAW_TZ.key
STABLE_ID_KEY = "cmujStableId"
SOURCE_HASH_KEY = "sourceHash"
GROUP_KEY = "cmujGroup"
YEAR_KEY = "cmujYear"
DEFAULT_CALENDAR_NAME = "CMUJ"


@dataclass(frozen=True)
class PushSummary:
    """Counts for one push run."""

    inserted: int
    updated: int
    unchanged: int
    deleted: int = 0


def matches_group(event_group: str, wanted_group: str) -> bool:
    """Whether an event tagged `event_group` belongs to a `wanted_group` query.

    A bare dean number covers its own lettered subgroups (stored ``8`` serves
    a request for ``8A``); anything else matches only itself. The request
    direction matters: requesting ``8`` never matches a stored ``8A`` event.
    The letter-boundary check keeps dean ``1`` from matching ``11A`` and
    ``8`` from matching ``81``.
    """
    if event_group == wanted_group:
        return True
    if event_group.isdigit() and wanted_group.startswith(event_group):
        return wanted_group[len(event_group) :].isalpha()
    return False


def push(
    events: list[Event],
    calendar_id: str | None,
    group: str,
    year: str,
    dry_run: bool,
    service: Any = None,
    *,
    cutoff: datetime | None = None,
) -> PushSummary:
    """Filter events by group, insert-or-patch them.

    Pushed events are tagged with the requested group and year (rather than
    each event's own dean-collapsed group) so a later prune for the same
    request can list and delete exactly its own orphans. A ``None`` calendar
    id resolves to the auto-managed ``CMUJ`` calendar; an explicit id is
    used verbatim with no lookup.

    Only events ending after ``cutoff`` are touched; the run passes Warsaw
    midnight so today's full day syncs (including already-ended morning
    blocks) while days before today never insert. Orphan pruning is a separate
    `prune` call so partial runs never delete another source's live events.
    """
    current = resolve_cutoff(cutoff)
    selected = _select_current(events, group, current)
    if dry_run:
        for event in selected:
            logger.info("would upsert %s (%s)", event.title, event.start.isoformat())
        return PushSummary(inserted=0, updated=0, unchanged=0)
    service, resolved = _resolve_calendar(service, calendar_id)
    inserted = updated = unchanged = 0
    for event in selected:
        action = _upsert(service, resolved, event, group, year)
        if action == "inserted":
            inserted += 1
        elif action == "updated":
            updated += 1
        else:
            unchanged += 1
    return PushSummary(inserted=inserted, updated=updated, unchanged=unchanged)


def prune(
    events: list[Event],
    calendar_id: str | None,
    group: str,
    year: str,
    service: Any = None,
    *,
    cutoff: datetime | None = None,
) -> int:
    """Delete previously pushed request events missing from the wanted set.

    Only events carrying our stable-id marker are touched; see `_delete_stale`.
    The caller decides when pruning is safe: `run()` only prunes after every
    covering source parsed, so a transient source failure never deletes live
    events. Returns the deleted count.
    """
    current = resolve_cutoff(cutoff)
    selected = _select_current(events, group, current)
    service, resolved = _resolve_calendar(service, calendar_id)
    return _delete_stale(service, resolved, group, year, selected, current)


def _select_current(events: list[Event], group: str, cutoff: datetime) -> list[Event]:
    """Wanted-group events that have not ended yet."""
    return [
        event
        for event in events
        if matches_group(event.group, group) and event.is_current(cutoff)
    ]


def _resolve_calendar(service: Any | None, calendar_id: str | None) -> tuple[Any, str]:
    """Live service plus resolved calendar id, acquiring both lazily."""
    if service is None:
        service = get_service()
    resolved = calendar_id if calendar_id is not None else ensure_calendar(service)
    return service, resolved


def ensure_calendar(service: Any, name: str = DEFAULT_CALENDAR_NAME) -> str:
    """Find-or-create a calendar by exact name, returning its id."""
    page_token: str | None = None
    while True:
        kwargs: dict[str, Any] = {
            "maxResults": 250,
            "fields": "items(id,summary),nextPageToken",
        }
        if page_token is not None:
            kwargs["pageToken"] = page_token
        page = service.calendarList().list(**kwargs).execute()
        for item in page.get("items", []):
            if item.get("summary") == name:
                return item["id"]
        page_token = page.get("nextPageToken")
        if not page_token:
            break
    created = (
        service.calendars()
        .insert(body={"summary": name, "timeZone": TIME_ZONE})
        .execute()
    )
    return created["id"]


def _upsert(
    service: Any,
    calendar_id: str,
    event: Event,
    request_group: str,
    request_year: str,
) -> str:
    """Insert, patch, or backfill one event; identity migrates without orphans.

    The stable_id scheme is frozen (see Event.stable_id): lookups first match
    the current id exactly. When that misses, a content probe (same start
    window, confirmed by sourceHash) catches events pushed under an older
    identity — a re-uploaded file or shifted rows — and patches the new
    identity onto them instead of inserting duplicates.
    """
    body = _event_body(event, request_group, request_year)
    current = _find_by_stable_id(service, calendar_id, event) or _find_by_content(
        service, calendar_id, event, body
    )
    if current is None:
        created = service.events().insert(calendarId=calendar_id, body=body).execute()
        logger.info("inserted %s as %s", event.title, created.get("id"))
        return "inserted"
    private = (current.get("extendedProperties") or {}).get("private", {})
    if (
        private.get(STABLE_ID_KEY)
        == body["extendedProperties"]["private"][STABLE_ID_KEY]
        and private.get(SOURCE_HASH_KEY)
        == body["extendedProperties"]["private"][SOURCE_HASH_KEY]
    ):
        return "unchanged"
    service.events().patch(
        calendarId=calendar_id, eventId=current["id"], body=body
    ).execute()
    logger.info("updated %s (%s)", event.title, current["id"])
    return "updated"


def _find_by_stable_id(service: Any, calendar_id: str, event: Event) -> dict | None:
    """Event carrying the current stable id, if it was pushed before."""
    items = (
        service.events()
        .list(
            calendarId=calendar_id,
            privateExtendedProperty=f"{STABLE_ID_KEY}={event.stable_id}",
            fields="items(id,extendedProperties)",
            maxResults=1,
        )
        .execute()
        .get("items", [])
    )
    return items[0] if items else None


def _find_by_content(
    service: Any, calendar_id: str, event: Event, body: dict[str, Any]
) -> dict | None:
    """Same-start event with identical content: a re-upload identity change."""
    items = (
        service.events()
        .list(
            calendarId=calendar_id,
            timeMin=event.start.isoformat(),
            timeMax=event.end.isoformat(),
            fields="items(id,extendedProperties)",
        )
        .execute()
        .get("items", [])
    )
    want = body["extendedProperties"]["private"][SOURCE_HASH_KEY]
    for item in items:
        private = (item.get("extendedProperties") or {}).get("private", {})
        if private.get(SOURCE_HASH_KEY) == want:
            return item
    return None


def _delete_stale(
    service: Any,
    calendar_id: str,
    request_group: str,
    request_year: str,
    selected: list[Event],
    cutoff: datetime,
) -> int:
    """Delete previously pushed request events missing from the wanted set.

    Only events carrying our stable-id marker are touched, so user events
    stay alone; the group query scopes the listing to this request and the
    year check keeps other years. Untagged events predate group/year tagging
    and are collected too, so one re-push migrates them. Runs after the
    upsert loop so re-upload identity changes patch in place instead of
    delete-plus-insert. Events that already ended are never deleted, and the
    ``timeMin`` bound keeps them off the listing in the first place.
    """
    wanted = {event.stable_id for event in selected}
    deleted = 0
    page_token: str | None = None
    while True:
        kwargs: dict[str, Any] = {
            "calendarId": calendar_id,
            "privateExtendedProperty": f"{GROUP_KEY}={request_group}",
            "timeMin": cutoff.isoformat(),
            "fields": "items(id,extendedProperties,start,end),nextPageToken",
            "maxResults": 250,
        }
        if page_token is not None:
            kwargs["pageToken"] = page_token
        page = service.events().list(**kwargs).execute()
        for item in page.get("items", []):
            if _already_ended(item, cutoff):
                continue
            private = (item.get("extendedProperties") or {}).get("private", {})
            stable_id = private.get(STABLE_ID_KEY)
            if not stable_id:
                continue
            if private.get(YEAR_KEY) not in (None, request_year):
                continue
            if stable_id in wanted:
                continue
            service.events().delete(
                calendarId=calendar_id, eventId=item["id"]
            ).execute()
            logger.info("deleted stale %s", item["id"])
            deleted += 1
        page_token = page.get("nextPageToken")
        if not page_token:
            return deleted


def _already_ended(item: dict[str, Any], cutoff: datetime) -> bool:
    """Whether a listed calendar entry ended, guarding servers ignoring timeMin."""
    end = item.get("end") or {}
    date_time = end.get("dateTime")
    if date_time is not None:
        ended = datetime.fromisoformat(date_time)
        if ended.tzinfo is None or ended.utcoffset() is None:
            ended = ended.replace(tzinfo=WARSAW_TZ)
        return ended <= cutoff
    day = end.get("date")
    if day is not None:
        return (
            datetime.combine(date.fromisoformat(day), time.min, tzinfo=WARSAW_TZ)
            <= cutoff
        )
    return False


def _event_body(event: Event, request_group: str, request_year: str) -> dict[str, Any]:
    body: dict[str, Any] = {
        "summary": event.title,
        "start": {
            "dateTime": event.start.isoformat(),
            "timeZone": TIME_ZONE,
        },
        "end": {
            "dateTime": event.end.isoformat(),
            "timeZone": TIME_ZONE,
        },
        "extendedProperties": {
            "private": {
                STABLE_ID_KEY: event.stable_id,
                SOURCE_HASH_KEY: _source_hash(event),
                GROUP_KEY: request_group,
                YEAR_KEY: request_year,
            }
        },
    }
    if event.location:
        body["location"] = event.location
    if event.description:
        body["description"] = event.description
    return body


def _source_hash(event: Event) -> str:
    fingerprint = f"{event.title}\n{event.start.isoformat()}\n{event.end.isoformat()}\n{event.location}\n{event.description}\n{event.group}\n{event.year}\n{event.subject}"
    return hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()
