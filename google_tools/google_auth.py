#Importing packages

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

ROOT = Path(__file__).resolve().parent.parent
CREDENTIALS_FILE = ROOT / "credentials.json"
TOKEN_FILE = ROOT / "token.json"

REQUIRED_SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",  # read, create, change, delete events
    "https://www.googleapis.com/auth/gmail.compose",    # drafts (the email hold) + sending
]
# Optional: read a sent email's headers (never its text). Gmail replaces the Message-ID we
# set, so a correction can only join the recipients' thread if we read back the real one.
# Without it everything still works; corrections then thread only in the owner's Gmail.
METADATA_SCOPE = "https://www.googleapis.com/auth/gmail.metadata"
SCOPES = REQUIRED_SCOPES + [METADATA_SCOPE]   # what we ask for when you log in


def granted_scopes() -> list[str]:
    """The scopes the saved login actually has ([] if not logged in)."""
    try:
        return list(json.loads(TOKEN_FILE.read_text()).get("scopes", []))
    except (OSError, ValueError):
        return []


def _saved_credentials() -> Credentials | None:
    """token.json from an earlier login, if it has every scope we can't do without."""
    if not TOKEN_FILE.exists():
        return None
    saved = json.loads(TOKEN_FILE.read_text())
    granted = [s for s in SCOPES if s in saved.get("scopes", [])]
    if not set(REQUIRED_SCOPES) <= set(granted):
        return None  # scopes changed since that login: log in again
    # Only the granted ones: a refresh asks Google for exactly these scopes again.
    return Credentials.from_authorized_user_info(saved, granted)


def save_credentials(creds: Credentials) -> None:
    """Write token.json listing the scopes Google actually granted. People can untick an
    optional scope on the consent screen; asking for it again at refresh would fail."""
    data = json.loads(creds.to_json())
    granted = getattr(creds, "granted_scopes", None)
    if granted:
        data["scopes"] = granted.split() if isinstance(granted, str) else list(granted)
    TOKEN_FILE.write_text(json.dumps(data))


def get_credentials() -> Credentials:
    creds = _saved_credentials()
    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            creds = None  # Testing-mode logins expire after 7 days: log in again

    if not creds or not creds.valid:
        if not CREDENTIALS_FILE.exists():
            raise FileNotFoundError(
                f"Missing {CREDENTIALS_FILE}\n"
                "Download the Desktop app client JSON from Google Auth platform > Clients "
                "and save it in the repo root as credentials.json.")
        flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
        creds = flow.run_local_server(port=0)  # opens your browser to log in

    save_credentials(creds)
    return creds


@lru_cache(maxsize=1)
def calendar_service():
    return build("calendar", "v3", credentials=get_credentials(), cache_discovery=False)


@lru_cache(maxsize=1)
def gmail_service():
    return build("gmail", "v1", credentials=get_credentials(), cache_discovery=False)