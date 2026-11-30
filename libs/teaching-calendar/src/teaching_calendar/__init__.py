"""What academic time means: teaching-week to calendar-date resolution."""

from .calendar import UnknownWeekError, load_default_calendar, week_dates
from .extract import (
    WEEKDAY_ISO,
    AfternoonGrid,
    Fill,
    WeekGrid,
    Word,
    ascii_fold,
    extract_matrix_weeks,
    matrix_afternoon_grids,
    matrix_week_grids,
    page_graphics,
)

__all__ = [
    "WEEKDAY_ISO",
    "AfternoonGrid",
    "Fill",
    "UnknownWeekError",
    "WeekGrid",
    "Word",
    "ascii_fold",
    "extract_matrix_weeks",
    "load_default_calendar",
    "matrix_afternoon_grids",
    "matrix_week_grids",
    "page_graphics",
    "week_dates",
]
