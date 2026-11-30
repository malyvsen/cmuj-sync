"""Morning rotation blocks from cell fill colors matched against the legend."""

from __future__ import annotations

import logging
import re
import statistics
from dataclasses import dataclass

from teaching_calendar import Fill, WeekGrid, Word

logger = logging.getLogger(__name__)

_GROUP_PATTERN = re.compile(r"^\d+$")

GROUP_X_MAX = 115.0
LABEL_X_MIN = 115.0
LABEL_X_MAX = 400.0
MIN_HEADER_WEEKS = 2
UNKNOWN_COLOR_DISTANCE = 0.05
AMBIGUOUS_COLOR_GAP = 0.02


@dataclass(frozen=True)
class Swatch:
    """One legend entry: a fill color naming its subject verbatim."""

    color: tuple[float, float, float]
    subject: str


@dataclass(frozen=True)
class ColorAssignment:
    """One empty-text teaching cell resolved to its legend subject."""

    row: int
    group: str
    column: int
    week: int
    subject: str


def color_assignments(
    words: list[Word],
    fills: list[Fill],
    grid: WeekGrid,
    valid_columns: dict[int, int],
) -> list[ColorAssignment]:
    """Map empty-text teaching cells to legend subjects via cell fills.

    Text in a cell wins, so only empty cells are resolved here; blank cells
    (elective weeks with neither text nor fill, like weeks 15/34 on the real
    IV-rok matrix) emit nothing, while non-teaching columns stay silent.
    """
    if not valid_columns or not fills:
        return []
    bands = _teaching_band_centers(words)
    if not bands:
        return []
    rows = _group_row_centers(words)
    if not rows:
        return []
    swatches = _legend_swatches(words, fills, _matrix_bottom(rows))
    if not swatches:
        return []
    label_y = dict(rows)
    found: list[ColorAssignment] = []
    for row_number, row in enumerate(grid.rows):
        label = str(row[0]).strip() if row and row[0] else ""
        if not _GROUP_PATTERN.match(label):
            continue
        if label not in label_y:
            raise ValueError(
                f"page {grid.page} table {grid.table}: "
                f"group {label!r} has no label geometry"
            )
        found.extend(
            _row_assignments(
                grid,
                swatches,
                fills,
                bands,
                label_y[label],
                row,
                row_number,
                label,
                valid_columns,
            )
        )
    return found


def _row_assignments(
    grid: WeekGrid,
    swatches: list[Swatch],
    fills: list[Fill],
    bands: dict[int, float],
    center_y: float,
    row: tuple[str | None, ...],
    row_number: int,
    group: str,
    valid_columns: dict[int, int],
) -> list[ColorAssignment]:
    found: list[ColorAssignment] = []
    for column, week in valid_columns.items():
        if column >= len(row):
            continue
        cell = row[column]
        if cell is not None and str(cell).strip():
            continue
        if week not in bands:
            raise ValueError(
                f"page {grid.page} table {grid.table}: "
                f"teaching week {week} has no header geometry"
            )
        color = _fill_at(fills, bands[week], center_y)
        if color is None:
            logger.debug("skipping blank teaching cell (group %s week %s)", group, week)
            continue
        found.append(
            ColorAssignment(
                row_number,
                group,
                column,
                week,
                _match_color(color, swatches, grid, group, week),
            )
        )
    return found


def _teaching_band_centers(words: list[Word]) -> dict[int, float]:
    """Probe x per teaching week from the header row's integer words.

    The header is the row with the most integer words (ties go to the
    highest); each band is centered on its integer word, so the winter-break
    gap has no band and stays silent by construction.
    """
    anchors: dict[float, list[tuple[float, int]]] = {}
    for word in words:
        if word.text.isdigit():
            anchors.setdefault(round(word.y0, 1), []).append(
                ((word.x0 + word.x1) / 2, int(word.text))
            )
    header = _topmost(anchors)
    if header is None:
        return {}
    centers = sorted(header, key=lambda anchor: anchor[0])
    weeks = [week for _, week in centers]
    if len(set(weeks)) != len(weeks):
        raise ValueError(f"duplicate weeks in header row: {weeks!r}")
    return {week: center for center, week in centers}


def _topmost(
    anchors: dict[float, list[tuple[float, int]]],
) -> list[tuple[float, int]] | None:
    """The header row: most week integers wins, ties go to the highest row."""
    rows = [(y, row) for y, row in anchors.items() if len(row) >= MIN_HEADER_WEEKS]
    if not rows:
        return None
    return min(rows, key=lambda pair: (-len(pair[1]), pair[0]))[1]


def _group_row_centers(words: list[Word]) -> list[tuple[str, float]]:
    """Group labels with their y-centers from the label column."""
    rows = [
        (word.text.strip(), (word.y0 + word.y1) / 2)
        for word in words
        if word.x1 < GROUP_X_MAX and word.text.strip().isdigit()
    ]
    return sorted(rows, key=lambda row: row[1])


def _matrix_bottom(rows: list[tuple[str, float]]) -> float:
    """Y below the last group row separating the matrix from its legend."""
    centers = [center for _, center in rows]
    gaps = [later - earlier for earlier, later in zip(centers[1:], centers)]
    pitch = statistics.median(gaps) if gaps else 14.0
    return centers[-1] + pitch / 2


def _legend_swatches(
    words: list[Word], fills: list[Fill], bottom: float
) -> list[Swatch]:
    """Pair small label-column fills below the matrix with same-line labels."""
    swatches: list[Swatch] = []
    for fill in fills:
        width, height = fill.x1 - fill.x0, fill.y1 - fill.y0
        if not (fill.x0 < GROUP_X_MAX and fill.y0 > bottom):
            continue
        if not (10 <= width <= 300 and 8 <= height <= 30):
            continue
        center = (fill.y0 + fill.y1) / 2
        line = sorted(
            (
                word
                for word in words
                if LABEL_X_MIN <= word.x0 < LABEL_X_MAX and word.y0 <= center <= word.y1
            ),
            key=lambda word: word.x0,
        )
        if not line:
            continue
        swatches.append(Swatch(fill.color, " ".join(word.text for word in line)))
    return swatches


def _fill_at(
    fills: list[Fill], x: float, y: float
) -> tuple[float, float, float] | None:
    """Topmost fill color containing a probe point; None when unpainted."""
    hits = [fill for fill in fills if fill.x0 < x < fill.x1 and fill.y0 < y < fill.y1]
    if not hits:
        return None
    return max(hits, key=lambda fill: fill.order).color


def _match_color(
    color: tuple[float, float, float],
    swatches: list[Swatch],
    grid: WeekGrid,
    group: str,
    week: int,
) -> str:
    """Nearest legend subject for a cell fill, loud on unknown or tied colors."""
    ranked = sorted(
        (sum((a - b) ** 2 for a, b in zip(color, swatch.color)), index)
        for index, swatch in enumerate(swatches)
    )
    best_distance, best_index = ranked[0]
    if best_distance > UNKNOWN_COLOR_DISTANCE**2:
        raise ValueError(
            f"page {grid.page} table {grid.table}: "
            f"unknown morning color {color!r} at group {group} week {week}"
        )
    if len(ranked) > 1 and ranked[1][0] - best_distance < AMBIGUOUS_COLOR_GAP**2:
        raise ValueError(
            f"page {grid.page} table {grid.table}: "
            f"ambiguous morning color {color!r} at group {group} week {week}"
        )
    return swatches[best_index].subject
