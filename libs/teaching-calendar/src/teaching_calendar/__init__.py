"""What academic time means: teaching-week to calendar-date resolution."""

from .calendar import UnknownWeekError, load_default_calendar, week_dates
from .extract import extract_matrix_weeks

__all__ = [
    "UnknownWeekError",
    "extract_matrix_weeks",
    "load_default_calendar",
    "week_dates",
]
