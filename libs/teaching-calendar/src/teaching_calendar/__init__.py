"""What academic time means: teaching-week to calendar-date resolution."""

from .calendar import UnknownWeekError, load_default_calendar, week_dates
from .extract import (
    Fill,
    WeekGrid,
    Word,
    extract_matrix_weeks,
    matrix_week_grids,
    page_graphics,
)

__all__ = [
    "Fill",
    "UnknownWeekError",
    "WeekGrid",
    "Word",
    "extract_matrix_weeks",
    "load_default_calendar",
    "matrix_week_grids",
    "page_graphics",
    "week_dates",
]
