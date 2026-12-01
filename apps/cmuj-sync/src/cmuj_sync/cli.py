"""Console wiring: sync study-year sources into GCal."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from calendar_types import Event
from cmuj_sources import FetchError, Source, fetch_url, list_sources
from gcal_push import matches_group, push
from schedule_parse import PARSERS

logger = logging.getLogger(__name__)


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
    run_parser = commands.add_parser(
        "run", help="sync every parsable source for a study year"
    )
    run_parser.add_argument("--year", required=True)
    run_parser.add_argument("--group", required=True)
    run_parser.add_argument("--calendar-id", default="primary")
    run_parser.add_argument("--config-dir", type=Path, default=None)
    run_parser.add_argument("--dry-run", action="store_true")
    run_parser.set_defaults(func=run)
    return parser


def run(args: argparse.Namespace) -> int:
    sources = _resolve_sources(args.year)
    covering: list[Source] = []
    for source in sources:
        if _covers_group(source, args.group):
            covering.append(source)
        else:
            logger.info(
                "skipping source %s: group %s not covered",
                source.key,
                args.group,
            )
    if not covering:
        known = sorted({group for source in sources for group in source.groups})
        known_display = ", ".join(known) if known else "none"
        raise ValueError(
            f"unknown group {args.group!r} for year {args.year!r}: "
            f"expected one of {known_display}"
        )
    events: list[Event] = []
    for source in covering:
        data = fetch_url(source.url)
        events.extend(PARSERS[source.kind](data, source))
    selected = [event for event in events if matches_group(event.group, args.group)]
    summary = push(
        selected,
        calendar_id=args.calendar_id,
        group=args.group,
        dry_run=args.dry_run,
        config_dir=args.config_dir,
    )
    if args.dry_run:
        print(f"would upsert {len(selected)} events for group {args.group}")
    else:
        print(
            f"inserted={summary.inserted} "
            f"updated={summary.updated} unchanged={summary.unchanged}"
        )
    return 0


def _resolve_sources(year: str) -> list[Source]:
    """Current parsable sources for one study year, failing fast on unknown years."""
    all_sources = list_sources()
    year_matches = [
        source for source in all_sources if source.current and source.year == year
    ]
    if not year_matches:
        known = sorted({source.year for source in all_sources if source.year})
        known_display = ", ".join(known) if known else "none"
        raise ValueError(f"unknown year {year!r}: expected one of {known_display}")
    return [source for source in year_matches if source.kind in PARSERS]


def _covers_group(source: Source, group: str) -> bool:
    """Whether one source covers a requested group.

    Sources with an empty group set cover everyone, so any group passes.
    Otherwise accept the group itself or its dean parent/child, so the
    registry may pin either level (``8`` vs ``8A``).
    """
    if not source.groups:
        return True
    return any(
        group == known or matches_group(known, group) or matches_group(group, known)
        for known in source.groups
    )


if __name__ == "__main__":
    sys.exit(main())
