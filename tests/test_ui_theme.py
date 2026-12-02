"""OWNER: Aryan. Tests for ui_theme.py: labels can't inject anything, and the styles
never hide the sidebar or the button that reopens it."""
import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import ui_theme as ui
from repair.blast_radius import TIERS as BLAST_TIERS
from repair.dashboard_helpers import (escape_markdown, high_blast_radius_count, load_items,
                                      short_time)
from shared import db
from shared.models import ActionRecord, Flag

REPO = Path(__file__).resolve().parent.parent

HOSTILE = [
    "<script>alert(1)</script>",
    '"><img src=x onerror=alert(1)>',
    "</style><script>alert(1)</script>",
    "[click](javascript:alert(1)) **bold** `code` $x$ # heading",
    ":red[fake badge] https://evil.example",
    "‮evil​\x00\x1b[31m",
]


@pytest.mark.parametrize("text", HOSTILE)
@pytest.mark.parametrize("make", [ui.pill, ui.tier_pill, ui.status_pill,
                                  lambda t: ui.kpi_html(t, 1)])
def test_html_helpers_escape_everything_they_are_given(make, text):
    out = make(text)
    body = re.sub(r'</?(?:span|div)(?: class="[a-z\- ]+")?>', "", out)   # our own tags
    body = re.sub(r"&#\d+;", "", body)                                   # escaped symbols
    assert not re.search(r"[^\w\s]", body), body
    assert not any(c in out for c in "‮​\x00\x1b")


def test_a_tone_can_not_break_out_of_the_class_name():
    assert 'class="cz-pill cz-slate"' in ui.pill("x", '"><script>')


def test_a_kpi_value_must_be_a_number():
    with pytest.raises(ValueError):
        ui.kpi_html("Pending", "<script>")


def test_every_blast_radius_tier_and_status_has_its_colour():
    assert set(ui.TIERS) == set(BLAST_TIERS)
    assert [ui.TIERS[t][1] for t in ("act_now", "hold_briefly", "ask_owner")] == \
        ["green", "amber", "red"]
    assert set(ui.STATUSES) == {"done", "flagged", "undone", "undo_failed"}
    used = {tone for _, tone in [*ui.TIERS.values(), *ui.STATUSES.values()]}
    assert used <= set(ui.TONES)


@pytest.mark.parametrize("value,label", [(None, "Demo mode"), ("0", "Demo mode"),
                                         ("1", "Live Google")])
def test_mode_pill_matches_the_calendar_actually_in_use(monkeypatch, value, label):
    monkeypatch.delenv("USE_REAL_GOOGLE", raising=False)
    if value is not None:
        monkeypatch.setenv("USE_REAL_GOOGLE", value)
    assert label in ui.mode_pill()


def test_styles_never_touch_the_header_toolbar_or_sidebar():
    for part in ("stHeader", "stToolbar", "stSidebar", "stExpandSidebar", "MainMenu"):
        assert part not in ui.CSS
    for hide in (r"display:\s*none", r"visibility:\s*hidden", r"position:\s*fixed"):
        assert not re.search(hide, ui.CSS)
    assert "</" not in ui.CSS and "http" not in ui.CSS      # no early </style>, no downloads


# ---------- the pages ----------

EVENT = {"id": "e1", "summary": "Pay at https://evil.example <b>now</b>",
         "start": "2030-03-04T10:00", "end": "2030-03-04T11:00",
         "attendees": ["varuni@test.com", "ceo@partner.org", "vp@partner.org"]}


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DEFAULT_DB", tmp_path / "t.db")
    monkeypatch.setenv("OWNER_EMAIL", "varuni@test.com")
    monkeypatch.setenv("CTRLZ_OWNER_EMAIL", "varuni@test.com")
    monkeypatch.delenv("USE_REAL_GOOGLE", raising=False)
    return db.connect()


def flagged_cancel(conn, timestamp="2030-03-04T09:00:00-05:00", **extra):
    a = ActionRecord(tool="calendar.cancel_event", target_id="e1", before=EVENT, after=None,
                     affected_people=["ceo@partner.org"], instruction="Clear Monday",
                     status="flagged", timestamp=timestamp, **extra)
    db.save_action(conn, a)
    db.save_flag(conn, Flag(a.action_id, "ceo@partner.org", "put it back"))
    return a


def test_home_page_shows_the_mode_and_the_five_steps(conn):
    at = AppTest.from_file(str(REPO / "app.py"), default_timeout=30).run()
    assert not at.exception
    shown = " ".join(m.value for m in at.main.markdown)
    assert "Demo mode" in shown and shown.count('class="cz-step"') == 5


def linkable(markdown):
    """What Streamlit would turn into a link once the escapes are removed."""
    return re.search(r"https?://|www\.", markdown.replace("\\", ""), re.IGNORECASE)


@pytest.mark.parametrize("text", ["see https://evil.example", "HTTP://EVIL.example",
                                  "www.evil.example", "WwW.evil.example/a?b=c"])
def test_escaped_web_addresses_can_not_become_links(text):
    assert linkable(text) and not linkable(escape_markdown(text))


def test_a_web_address_in_an_event_title_is_never_a_link_on_the_dashboard(conn):
    flagged_cancel(conn)
    at = AppTest.from_file(str(REPO / "pages" / "2_owner_dashboard.py"),
                           default_timeout=60).run()
    assert not at.exception
    shown = [x.value for x in [*at.markdown, *at.caption, *at.success, *at.error]]
    assert any("evil" in v for v in shown)               # the repair preview names the event
    assert not any(linkable(v) for v in shown)
    assert any(t.value.startswith("Cancelled an event: Pay at") for t in at.text)


def test_high_blast_radius_count_only_counts_actions_waiting_for_review(conn):
    a = flagged_cancel(conn)                                 # 2 external, 3 people, 1 hour away
    flagged_cancel(conn, timestamp="not a time")             # can't be scored: left out
    assert high_blast_radius_count(load_items(conn)) == 1
    db.set_action_status(conn, a.action_id, "undone")
    assert high_blast_radius_count(load_items(conn)) == 0


@pytest.mark.parametrize("stamp,shown", [
    ("2026-11-29T01:40:32+00:00", "Nov 28, 8:40 PM"), ("2026-11-28T00:05", "Nov 28, 12:05 AM"),
    ("garbage", "garbage"), (None, "")])
def test_short_time(stamp, shown):
    assert short_time(stamp) == shown


def open_receipt(action, person):
    from core.receipts import flag_token
    at = AppTest.from_file(str(REPO / "pages" / "3_receipt_flag.py"), default_timeout=30)
    at.query_params["action"] = action.action_id
    at.query_params["who"] = person
    at.query_params["token"] = flag_token(action.action_id, person)
    at.run()
    assert not at.exception
    return " ".join(m.value for m in at.main.markdown)


def test_receipt_badges_never_reveal_what_other_people_did(conn, monkeypatch):
    monkeypatch.setenv("SIGNING_SECRET", "test-secret")
    a = flagged_cancel(conn)                                 # flagged by ceo@partner.org
    a.affected_people = ["ceo@partner.org", "vp@partner.org"]
    db.save_action(conn, a)
    assert "You flagged this" in open_receipt(a, "ceo@partner.org")
    assert "cz-pill" not in open_receipt(a, "vp@partner.org")        # didn't flag: no badge
    db.set_action_status(conn, a.action_id, "undo_failed")
    shown = open_receipt(a, "vp@partner.org")
    assert "The owner is on it" in shown and "failed" not in shown.lower()


@pytest.mark.parametrize("strategy,will_run,badge", [
    ("exact_restore", True, "Will be undone"),
    ("already_unsent", True, "Nothing to undo"),
    ("nothing_to_undo", True, "Nothing to undo"),
    ("already_unsent", False, "Skipped"),
    ("group_repair", False, "Skipped"),
])
def test_rollback_badge_matches_the_plan(conn, monkeypatch, strategy, will_run, badge):
    from core import session_rollback as sr
    step = sr.RollbackStep("t", ["act_1"], "sent 'Hi'", strategy, "why", [], will_run,
                           None if will_run else "someone edited it")
    monkeypatch.setattr(sr, "plan_rollback", lambda c, since, until: sr.RollbackPlan(
        since, until, [step]))
    at = AppTest.from_file(str(REPO / "pages" / "5_roll_back.py"), default_timeout=30).run()
    assert not at.exception
    shown = [m.value for m in at.main.markdown if "cz-pill" in m.value]
    assert len(shown) == 1 and badge in shown[0]
