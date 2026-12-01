"""Where events go: local-only Google Calendar upsert."""

from .auth import get_service
from .push import PushSummary, matches_group, push

__all__ = [
    "PushSummary",
    "get_service",
    "matches_group",
    "push",
]
