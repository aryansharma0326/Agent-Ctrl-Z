"""The saved Google login (token.json): which scopes it has, and that a refresh only asks
for the ones Google actually granted. Nothing here talks to Google."""
from __future__ import annotations

import json

import pytest

from google_tools import google_auth

CALENDAR, COMPOSE = google_auth.REQUIRED_SCOPES
METADATA = google_auth.METADATA_SCOPE


@pytest.fixture
def token(tmp_path, monkeypatch):
    path = tmp_path / "token.json"
    monkeypatch.setattr(google_auth, "TOKEN_FILE", path)

    def write(scopes):
        path.write_text(json.dumps({"token": "t", "refresh_token": "r", "client_id": "c",
                                    "client_secret": "s", "scopes": scopes}))
    return write


def test_we_ask_for_the_header_permission_but_can_do_without_it():
    assert METADATA in google_auth.SCOPES and METADATA not in google_auth.REQUIRED_SCOPES


def test_an_older_login_without_the_header_permission_still_works(token):
    token([CALENDAR, COMPOSE])
    creds = google_auth._saved_credentials()
    assert creds is not None and set(creds.scopes) == {CALENDAR, COMPOSE}   # refresh asks only these
    assert METADATA not in google_auth.granted_scopes()


def test_a_login_with_every_scope_uses_them_all(token):
    token([CALENDAR, COMPOSE, METADATA])
    assert set(google_auth._saved_credentials().scopes) == {CALENDAR, COMPOSE, METADATA}
    assert METADATA in google_auth.granted_scopes()


def test_a_login_missing_a_required_scope_means_log_in_again(token):
    token([CALENDAR, METADATA])
    assert google_auth._saved_credentials() is None


def test_no_login_yet(token):
    assert google_auth._saved_credentials() is None and google_auth.granted_scopes() == []


class _Creds:
    def __init__(self, granted):
        self.granted_scopes = granted

    def to_json(self):
        return json.dumps({"refresh_token": "r", "client_id": "c", "client_secret": "s",
                           "scopes": [CALENDAR, COMPOSE, METADATA]})   # what was asked for


def test_saving_records_what_google_granted_not_what_we_asked(token):
    google_auth.save_credentials(_Creds([CALENDAR, COMPOSE]))     # metadata box unticked
    assert google_auth.granted_scopes() == [CALENDAR, COMPOSE]
    google_auth.save_credentials(_Creds(f"{CALENDAR} {COMPOSE} {METADATA}"))   # as a string
    assert google_auth.granted_scopes() == [CALENDAR, COMPOSE, METADATA]
    google_auth.save_credentials(_Creds(None))                    # library didn't say: keep asked
    assert google_auth.granted_scopes() == [CALENDAR, COMPOSE, METADATA]