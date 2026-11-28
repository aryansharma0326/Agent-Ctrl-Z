"""OWNER: Varuni. Smoke tests for pages/3_receipt_flag.py using Streamlit's test runner."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core.receipts import flag_token
from shared import db
from shared.models import ActionRecord

PAGE = str(Path(__file__).resolve().parent.parent / "pages" / "3_receipt_flag.py")
DEMO = {"id": "evt_demo", "summary": "CS 598 demo prep", "start": "2026-11-20T15:00:00-05:00",
        "end": "2026-11-20T16:00:00-05:00"}


@pytest.fixture
def action(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DEFAULT_DB", tmp_path / "t.db")
    a = ActionRecord(tool="calendar.cancel_event", target_id="evt_demo", before=DEMO, after=None,
                     affected_people=["aryan@test.com"], instruction="Clear my Friday")
    db.save_action(db.connect(), a)
    return a


def open_page(**params):
    at = AppTest.from_file(PAGE, default_timeout=30)
    for k, v in params.items():
        at.query_params[k] = v
    return at.run()


def test_opened_from_the_sidebar_explains_instead_of_showing_an_error(action):
    at = open_page()
    assert not at.exception and not at.error
    assert "opens from the **Flag** link" in at.info[0].value


def test_a_changed_link_is_refused(action):
    at = open_page(action=action.action_id, who="aryan@test.com", token="forged")
    assert "isn't valid" in at.error[0].value


def test_the_real_link_shows_the_receipt_and_flag_form(action):
    at = open_page(action=action.action_id, who="aryan@test.com",
                   token=flag_token(action.action_id, "aryan@test.com"))
    assert not at.exception and not at.error
    assert any("cancelled 'CS 598 demo prep'" in m.value for m in at.markdown)
    assert at.button[0].label == "Flag it"
