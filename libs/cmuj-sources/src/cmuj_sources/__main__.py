"""`python -m cmuj_sources list-sources` prints the pinned registry."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .registry import list_sources


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect the pinned CMUJ registry.")
    parser.add_argument("command", choices=["list-sources"])
    parser.add_argument("--registry", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.command == "list-sources":
        for source in list_sources(args.registry):
            groups = ",".join(source.groups) if source.groups else "-"
            marker = " (current)" if source.current else ""
            print(
                f"{source.key} [{source.kind}]{marker} {source.url} (groups: {groups})"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
