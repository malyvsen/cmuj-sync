"""Where events go: local-only Google Calendar upsert."""

from .auth import default_config_dir, get_service
from .push import PushSummary, matches_group, push

__all__ = [
    "PushSummary",
    "default_config_dir",
    "get_service",
    "matches_group",
    "push",
]
