"""What academic time means: teaching-week to calendar-date resolution."""

from .calendar import UnknownWeekError, load_default_calendar, week_dates
from .extract import WeekGrid, extract_matrix_weeks, matrix_week_grids

__all__ = [
    "UnknownWeekError",
    "WeekGrid",
    "extract_matrix_weeks",
    "load_default_calendar",
    "matrix_week_grids",
    "week_dates",
]
