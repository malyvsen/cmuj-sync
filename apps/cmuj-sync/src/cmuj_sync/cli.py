"""Console wiring: sync study-year sources into GCal."""

from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter
from datetime import datetime

from calendar_types import Event, start_of_warsaw_day, warsaw_now
from cmuj_sources import FetchError, Source, fetch_url, list_sources
from gcal_push import PushSummary, matches_group, prune, push
from schedule_parse import PARSERS, parse_source
from schedule_parse.interna import SUBGROUP_PATTERN

from .student_config import load_student_config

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
    run_parser.add_argument(
        "--calendar-id",
        default=None,
        help="override the auto-managed CMUJ calendar",
    )
    run_parser.add_argument("--dry-run", action="store_true")
    run_parser.set_defaults(func=run)
    return parser


def run(args: argparse.Namespace) -> int:
    # Day-floored so today's full day syncs (including already-ended morning
    # blocks) while days before today never insert.
    cutoff = start_of_warsaw_day(warsaw_now())
    config = load_student_config()
    sources = _resolve_sources(config.year)
    covering: list[Source] = []
    for source in sources:
        if _covers_group(source, config.group):
            covering.append(source)
        else:
            logger.info(
                "skipping source %s: group %s not covered",
                source.key,
                config.group,
            )
    if not covering:
        known = sorted({group for source in sources for group in source.groups})
        known_display = ", ".join(known) if known else "none"
        raise ValueError(
            f"unknown group {config.group!r} for year {config.year!r}: "
            f"expected one of {known_display}"
        )
    interna_subgroup = _require_interna_subgroup(
        covering, config.group, config.interna_subgroup
    )
    group_events: list[Event] = []
    parsed_sources = 0
    for source in covering:
        loaded = _load_source(source, interna_subgroup, cutoff, config.group)
        if loaded is None:
            continue
        parsed_sources += 1
        group_events.extend(loaded)
    if parsed_sources == 0:
        raise ValueError(
            f"no covering sources parsed for year {config.year!r} "
            f"group {config.group!r}"
        )
    matrix_urls = {
        source.url for source in covering if source.kind == "rotation-matrix"
    }
    selected = _drop_overlapped_matrix_placeholders(
        group_events, matrix_urls, config.group
    )
    if args.dry_run:
        current = sum(1 for event in selected if event.is_current(cutoff))
        print(f"would upsert {current} events for group {config.group}")
        return 0
    upserted = push(
        selected,
        calendar_id=args.calendar_id,
        group=config.group,
        dry_run=False,
        year=config.year,
        cutoff=cutoff,
    )
    if parsed_sources == len(covering):
        deleted = prune(
            selected,
            calendar_id=args.calendar_id,
            group=config.group,
            year=config.year,
            cutoff=cutoff,
        )
    else:
        logger.warning(
            "skipping prune: only %s of %s covering sources parsed",
            parsed_sources,
            len(covering),
        )
        deleted = 0
    summary = PushSummary(
        inserted=upserted.inserted,
        updated=upserted.updated,
        unchanged=upserted.unchanged,
        deleted=deleted,
    )
    print(
        f"inserted={summary.inserted} "
        f"updated={summary.updated} unchanged={summary.unchanged} "
        f"deleted={summary.deleted}"
    )
    return 0


def _load_source(
    source: Source,
    interna_subgroup: str | None,
    cutoff: datetime,
    group: str,
) -> list[Event] | None:
    """Fetch, parse, and group-filter one source; None when it fails.

    Fetch (`FetchError`, `FileNotFoundError`) and parse (`ValueError`)
    failures warn with the source key and URL and skip the source so one
    dead file never aborts the run. A parsed source with no current events
    for the group logs at info level.
    """
    try:
        data = fetch_url(source.url)
    except (FetchError, FileNotFoundError) as error:
        logger.warning("skipping source %s (%s): %s", source.key, source.url, error)
        return None
    try:
        parsed = parse_source(source, data, subgroup=interna_subgroup, cutoff=cutoff)
    except ValueError as error:
        logger.warning("skipping source %s (%s): %s", source.key, source.url, error)
        return None
    current = [
        event
        for event in parsed
        if matches_group(event.group, group) and event.is_current(cutoff)
    ]
    if not current:
        logger.info(
            "source %s yielded no current events for group %s", source.key, group
        )
    return current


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


def _require_interna_subgroup(
    covering: list[Source], group: str, interna_subgroup: str | None
) -> str | None:
    """One tracked subgroup for covering Interna sources, failing fast without it.

    Interna files schedule whole dean groups per half-week cell while the
    student only attends one Podgrupa, so a covering interna source needs
    ``interna_subgroup: "N.N"`` (whole ćwiczeniowa group union, e.g. "2.2")
    or ``"N.N.N"`` (one Podgrupa, e.g. "2.2.2") in `.state/student.yaml`.
    Quote the value so YAML keeps it a string. The dean prefix must
    cover the requested group (``2.2`` serves ``2C`` and ``2``), and validation
    happens before any fetch.
    """
    interna = [source for source in covering if source.kind == "interna"]
    if not interna:
        return None
    if interna_subgroup is None:
        keys = ", ".join(source.key for source in interna)
        raise ValueError(
            f"interna source {keys} covers group {group!r}: "
            "set 'interna_subgroup: \"N.N\"' (whole ćwiczeniowa group union) "
            "or '\"N.N.N\"' (one Podgrupa) in .state/student.yaml "
            '(e.g. "2.2" or "2.2.2"; quote the value)'
        )
    if not SUBGROUP_PATTERN.match(interna_subgroup):
        raise ValueError(
            f"invalid 'interna_subgroup' {interna_subgroup!r} in .state/student.yaml: "
            'expected "N.N" (whole ćwiczeniowa group union, e.g. "2.2") '
            'or "N.N.N" (one Podgrupa, e.g. "2.2.2"); quote the value'
        )
    dean = interna_subgroup.split(".")[0]
    if not matches_group(dean, group):
        raise ValueError(
            f"'interna_subgroup' {interna_subgroup!r} in .state/student.yaml "
            f"does not cover group {group!r}: "
            f"dean {dean!r} matches no requested group"
        )
    return interna_subgroup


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


def _drop_overlapped_matrix_placeholders(
    events: list[Event], matrix_urls: set[str], group: str
) -> list[Event]:
    """Drop matrix placeholders overlapped in time by a detail override.

    Override sources (neurology/interna/chirurgia) carry the authoritative
    per-day detail; their ``[start, end)`` overlap alone suppresses a matrix
    block, so partial (Neurologia 8:30 inside matrix 8:00-13:30) and exact
    (Interna/Chirurgia 8:00-13:30) overlaps both go. Non-overlapping matrix
    blocks (afternoon sessions, Monday e-learning) never overlap and survive.
    Each drop logs at debug; one info summary names the group and counts.
    """
    overrides = [
        (event.start, event.end)
        for event in events
        if event.source_ref.url not in matrix_urls
    ]
    if not overrides:
        return events
    kept: list[Event] = []
    dropped: list[Event] = []
    for event in events:
        if event.source_ref.url not in matrix_urls:
            kept.append(event)
            continue
        if any(
            event.start < override_end and override_start < event.end
            for override_start, override_end in overrides
        ):
            logger.debug(
                "dropping overlapped matrix placeholder %s (%s)",
                event.title,
                event.start.isoformat(),
            )
            dropped.append(event)
            continue
        kept.append(event)
    if dropped:
        logger.info(
            "dropped %d overlapped matrix placeholders for group %s (%s)",
            len(dropped),
            group,
            _dropped_subject_breakdown(dropped),
        )
    return kept


def _dropped_subject_breakdown(dropped: list[Event]) -> str:
    """Per-subject drop counts, most dropped first: ``Subject xN, …``."""
    counts = Counter(event.subject for event in dropped)
    return ", ".join(
        f"{subject} x{count}"
        for subject, count in sorted(
            counts.items(), key=lambda item: (-item[1], item[0])
        )
    )


if __name__ == "__main__":
    sys.exit(main())
