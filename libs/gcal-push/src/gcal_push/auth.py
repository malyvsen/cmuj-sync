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

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
CONFIG_DIR_NAME = "cmuj-sync"
CLIENT_SECRETS_FILENAME = "credentials.json"
TOKEN_FILENAME = "token.json"


def default_config_dir() -> Path:
    """Config home for secrets: ~/.config/cmuj-sync (never committed)."""
    return Path.home() / ".config" / CONFIG_DIR_NAME


def get_service(config_dir: Path | None = None) -> Any:
    """Authenticate with the desktop flow and build the Calendar client."""
    directory = Path(config_dir) if config_dir is not None else default_config_dir()
    token_path = directory / TOKEN_FILENAME
    credentials: Credentials | None = None
    if token_path.exists():
        credentials = Credentials.from_authorized_user_file(
            str(token_path), [CALENDAR_SCOPE]
        )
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
