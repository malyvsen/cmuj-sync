"""Console wiring: fetch pinned files, parse them, push group events to GCal."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from calendar_types import Event
from cmuj_sources import (
    FetchError,
    Source,
    fetch_source,
    fetch_url,
    find_cached,
    get_source,
    list_sources,
)
from gcal_push import matches_group, push
from schedule_parse import PARSERS, PARSERS_BY_KIND

logger = logging.getLogger(__name__)

FORMATS = tuple(PARSERS)
FORMAT_KINDS = {
    "neurology": "neurology-rozpis",
    "harmonogram": "rotation-matrix",
}


def main(argv: list[str] | None = None) -> int:
    """Entry point for the cmuj-sync console script."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, FetchError) as error:
        print(f"cmuj-sync: error: {error}", file=sys.stderr)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)

    fetch = commands.add_parser("fetch", help="download pinned sources into data/raw/")
    fetch.add_argument("--source", action="append", default=[], metavar="KEY")
    fetch.add_argument("--cache-dir", type=Path, default=None)
    fetch.set_defaults(func=run_fetch)

    parse = commands.add_parser("parse", help="parse a cached file into events")
    parse.add_argument("--source", choices=FORMATS, required=True)
    parse.add_argument("--group", required=True)
    parse.add_argument("--key", default=None)
    parse.add_argument("--file", type=Path, default=None)
    parse.add_argument("--cache-dir", type=Path, default=None)
    parse.set_defaults(func=run_parse)

    push_command = commands.add_parser("push", help="upsert group events to Calendar")
    push_command.add_argument("--source", choices=FORMATS, required=True)
    push_command.add_argument("--group", required=True)
    push_command.add_argument("--key", default=None)
    push_command.add_argument("--file", type=Path, default=None)
    push_command.add_argument("--cache-dir", type=Path, default=None)
    push_command.add_argument("--calendar-id", default="primary")
    push_command.add_argument("--config-dir", type=Path, default=None)
    push_command.add_argument("--dry-run", action="store_true")
    push_command.set_defaults(func=run_push)

    run = commands.add_parser("run", help="sync every parsable source for a study year")
    run.add_argument("--year", required=True)
    run.add_argument("--group", required=True)
    run.add_argument("--calendar-id", default="primary")
    run.add_argument("--config-dir", type=Path, default=None)
    run.add_argument("--dry-run", action="store_true")
    run.set_defaults(func=run_run)
    return parser


def run_fetch(args: argparse.Namespace) -> int:
    keys = args.source or [source.key for source in list_sources()]
    for key in keys:
        data = fetch_source(key, cache_dir=args.cache_dir)
        cached = find_cached(get_source(key).url, cache_dir=args.cache_dir)
        print(f"{key}: {len(data)} bytes -> {cached}")
    return 0


def run_parse(args: argparse.Namespace) -> int:
    events = load_events(args)
    selected = [event for event in events if matches_group(event.group, args.group)]
    for event in selected:
        print(f"{event.start.isoformat()} [{event.group}] {event.title}")
    print(f"{len(selected)} events for group {args.group}")
    return 0


def run_push(args: argparse.Namespace) -> int:
    events = load_events(args)
    summary = push(
        events,
        calendar_id=args.calendar_id,
        group=args.group,
        dry_run=args.dry_run,
        config_dir=args.config_dir,
    )
    if args.dry_run:
        selected = [e for e in events if matches_group(e.group, args.group)]
        print(f"would upsert {len(selected)} events for group {args.group}")
    else:
        print(
            f"inserted={summary.inserted} "
            f"updated={summary.updated} unchanged={summary.unchanged}"
        )
    return 0


def run_run(args: argparse.Namespace) -> int:
    sources = _resolve_run_sources(args.year)
    for source in sources:
        _ensure_known_group(source, args.group)
    events: list[Event] = []
    for source in sources:
        data = fetch_url(source.url)
        events.extend(PARSERS_BY_KIND[source.kind](data, source))
    summary = push(
        events,
        calendar_id=args.calendar_id,
        group=args.group,
        dry_run=args.dry_run,
        config_dir=args.config_dir,
    )
    if args.dry_run:
        selected = [event for event in events if matches_group(event.group, args.group)]
        print(f"would upsert {len(selected)} events for group {args.group}")
    else:
        print(
            f"inserted={summary.inserted} "
            f"updated={summary.updated} unchanged={summary.unchanged}"
        )
    return 0


def _resolve_run_sources(year: str) -> list[Source]:
    """Current parsable sources for one study year, failing fast on unknown years."""
    all_sources = list_sources()
    year_matches = [
        source for source in all_sources if source.current and source.year == year
    ]
    if not year_matches:
        known = sorted({source.year for source in all_sources if source.year})
        known_display = ", ".join(known) if known else "none"
        raise ValueError(f"unknown year {year!r}: expected one of {known_display}")
    return [source for source in year_matches if source.kind in PARSERS_BY_KIND]


def load_events(args: argparse.Namespace) -> list[Event]:
    """Parse events from --file or the offline cache (never the network)."""
    key = args.key or default_key(args.source)
    source = get_source(key)
    _ensure_known_group(source, args.group)
    if args.file is not None:
        data = args.file.read_bytes()
    else:
        cached = find_cached(source.url, cache_dir=args.cache_dir)
        if cached is None:
            raise FileNotFoundError(
                f"no cached download for {key}: run `cmuj-sync fetch` first "
                "or pass --file"
            )
        data = cached.read_bytes()
    return PARSERS[args.source](data, source)


def default_key(source_format: str) -> str:
    """Current registry key for one CLI format, following the `current` marker."""
    kind = FORMAT_KINDS[source_format]
    current = [
        source.key
        for source in list_sources()
        if source.kind == kind and source.current
    ]
    if len(current) != 1:
        raise ValueError(
            f"registry must mark exactly one current {kind} source "
            f"(--key/--file to override): found {current}"
        )
    return current[0]


def _ensure_known_group(source: Source, group: str) -> None:
    """Fail fast when the requested group is outside the registry set.

    Sources with an empty group set cover everyone, so any group passes.
    Otherwise accept the group itself or its dean parent/child, so the
    registry may pin either level (``8`` vs ``8A``).
    """
    if not source.groups:
        return
    if any(
        group == known or matches_group(known, group) or matches_group(group, known)
        for known in source.groups
    ):
        return
    raise ValueError(
        f"unknown group {group!r} for source {source.key!r}: "
        f"expected one of {', '.join(source.groups)}"
    )


if __name__ == "__main__":
    sys.exit(main())
