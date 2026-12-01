"""Desktop OAuth for the local-only Calendar sink."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

logger = logging.getLogger(__name__)

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar"
STATE_DIR_NAME = ".state"
CLIENT_SECRETS_FILENAME = "credentials.json"
TOKEN_FILENAME = "token.json"


def get_service() -> Any:
    """Authenticate with the desktop flow and build the Calendar client."""
    directory = _state_dir()
    token_path = directory / TOKEN_FILENAME
    credentials: Credentials | None = None
    if token_path.exists():
        # Load with the file's own scopes so a token minted for the old
        # narrow scope fails the check below and triggers re-auth.
        loaded = Credentials.from_authorized_user_file(str(token_path))
        if loaded.has_scopes([CALENDAR_SCOPE]):
            credentials = loaded
    if credentials is not None and credentials.valid:
        return build("calendar", "v3", credentials=credentials)
    if credentials is not None and credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
    else:
        secrets_path = directory / CLIENT_SECRETS_FILENAME
        if not secrets_path.exists():
            raise FileNotFoundError(
                f"missing {secrets_path}: download a Desktop-app OAuth client "
                "from Google Cloud Console (see README) and save it there"
            )
        flow = InstalledAppFlow.from_client_secrets_file(
            str(secrets_path), [CALENDAR_SCOPE]
        )
        credentials = flow.run_local_server(port=0)
    directory.mkdir(parents=True, exist_ok=True)
    token_path.write_text(credentials.to_json(), encoding="utf-8")
    logger.info("saved credentials to %s", token_path)
    return build("calendar", "v3", credentials=credentials)


def _state_dir() -> Path:
    """Repo-local state dir (never committed)."""
    return _repo_root() / STATE_DIR_NAME


def _repo_root() -> Path:
    """Innermost checkout root above this file, failing fast outside one."""
    for parent in Path(__file__).resolve().parents:
        if (parent / ".git").exists():
            return parent
    raise FileNotFoundError("cannot resolve state dir outside a git checkout")
