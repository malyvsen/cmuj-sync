"""Local-only Google Calendar sink: desktop auth plus idempotent upsert."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from calendar_types import WARSAW_TZ, Event

from .auth import get_service

logger = logging.getLogger(__name__)

TIME_ZONE = WARSAW_TZ.key
STABLE_ID_KEY = "cmujStableId"
SOURCE_HASH_KEY = "sourceHash"


@dataclass(frozen=True)
class PushSummary:
    """Counts for one push run."""

    inserted: int
    updated: int
    unchanged: int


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
    calendar_id: str,
    group: str,
    dry_run: bool,
    service: Any = None,
    config_dir: Path | None = None,
) -> PushSummary:
    """Filter events by group and insert-or-patch them idempotently."""
    selected = [event for event in events if matches_group(event.group, group)]
    if dry_run:
        for event in selected:
            logger.info("would upsert %s (%s)", event.title, event.start.isoformat())
        return PushSummary(inserted=0, updated=0, unchanged=0)
    if service is None:
        service = get_service(config_dir)
    inserted = updated = unchanged = 0
    for event in selected:
        action = _upsert(service, calendar_id, event)
        if action == "inserted":
            inserted += 1
        elif action == "updated":
            updated += 1
        else:
            unchanged += 1
    return PushSummary(inserted=inserted, updated=updated, unchanged=unchanged)


def _upsert(service: Any, calendar_id: str, event: Event) -> str:
    """Insert, patch, or backfill one event; identity migrates without orphans.

    The stable_id scheme is frozen (see Event.stable_id): lookups first match
    the current id exactly. When that misses, a content probe (same start
    window, confirmed by sourceHash) catches events pushed under an older
    identity — a re-uploaded file or shifted rows — and patches the new
    identity onto them instead of inserting duplicates.
    """
    body = _event_body(event)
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


def _event_body(event: Event) -> dict[str, Any]:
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
