"""OWNER: Visista. Offensive language in what the AI assistant writes (Dec 2): detection,
the hold before sending, the apology on undo, and "Keep" being blocked on every owner
screen. Fake calendar, temp folders, no network."""
from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from core import flag_triage, receipts
from fake_data import fake_google
from fake_data.sample_data import ARYAN, OWNER, SCENARIOS, VISISTA
from fake_data.seed import seed, upcoming
from google_tools import blast_radius, calendar_tools, content_check, email_tools
from google_tools.undo_fixes import restore_calendar, undo_email
from repair.dashboard_helpers import MustUndo, dismiss_flags, keep_blocked
from shared import db
from shared.models import ActionRecord, Flag, UndoResult
from web import server

RUDE_BODY = "This plan is complete bullshit, you idiot."


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    for name in ("USE_REAL_GOOGLE", "CTRLZ_OWNER_EMAIL", "CTRLZ_BLAST_HIGH_MIN",
                 "CTRLZ_OFFENSIVE_WORDS", "GROQ_API_KEY", "APP_PASSWORD", "APP_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CTRLZ_KNOWN_CONTACTS", f"{ARYAN},{VISISTA}")
    monkeypatch.setattr(fake_google, "STATE_PATH", tmp_path / "fake_google.json")
    monkeypatch.setattr(db, "DEFAULT_DB", tmp_path / "undo.db")
    monkeypatch.setattr(receipts, "_send_now", lambda to, s, b: None)
    fake_google.reset([])


def _sent():
    fake_google._load()
    return [m for m in fake_google.SENT_EMAILS if not m["subject"].startswith("Agent-Ctrl-Z")]


def _email_action(after, conn=None):
    action = ActionRecord(tool="email.send", target_id=after["id"], before=None, after=after,
                          affected_people=list(after["to"]), instruction="tell Aryan the plan")
    if conn is not None:
        db.save_action(conn, action)
    return action


def _flag(conn, action, who=ARYAN, reason="Looks fine to me, thanks"):
    db.save_flag(conn, Flag(action_id=action.action_id, flagged_by=who, reason_text=reason))
    db.set_action_status(conn, action.action_id, "flagged")


# ---------- detection ----------
@pytest.mark.parametrize("text", [
    "What the fuck is this", "f*ck this", "F**K", "this is sh1t", "fuuuuck", "you're an idiot",
    "shut up already", "bullshit plan", "Fucking late again", "go to hell", "you dumbass",
    "moronic idea", "absolute crap", "shitty notes", "assholes"])
def test_offensive_language_is_found(text):
    assert content_check.offensive_words(text)


@pytest.mark.parametrize("text", [
    "Please assist with the class assessment", "Scunthorpe office", "hello team", "bass guitar",
    "Dickens reading", "The analysis is ready", "shiitake lunch", "classic Jurassic Park",
    "assets and assumptions", "prickly pear", "retardant coating", "Massachusetts", ""])
def test_ordinary_words_are_not_flagged(text):
    assert content_check.offensive_words(text) == []


def test_profanity_is_masked_insults_are_not():
    assert content_check.offensive_words(RUDE_BODY) == ["b******t", "idiot"]
    assert content_check.mask_text("Fucking late, you idiot") == "F*****g late, you idiot"
    assert content_check.mask_text("No problems here") == "No problems here"


def test_extra_words_can_be_added(monkeypatch):
    assert content_check.offensive_words("what a nincompoop") == []
    monkeypatch.setenv("CTRLZ_OFFENSIVE_WORDS", "nincompoop")
    assert content_check.offensive_words("what a nincompoop") == ["n********p"]


def test_only_what_the_assistant_wrote_counts():
    rude_email = ActionRecord(tool="email.send", target_id="e", before=None,
                              after={"subject": "Plan", "body": RUDE_BODY}, affected_people=[ARYAN],
                              instruction="t")
    created = ActionRecord(tool="calendar.create_event", target_id="x", before=None,
                           after={"summary": "Sync with that moron"}, affected_people=[ARYAN],
                           instruction="t")
    renamed = ActionRecord(tool="calendar.update_event", target_id="x",
                           before={"summary": "Crap review"},
                           after={"summary": "Crap review", "description": "go to hell"},
                           affected_people=[ARYAN], instruction="t")
    cancelled = ActionRecord(tool="calendar.cancel_event", target_id="x",
                             before={"summary": "Crap review"}, after=None, affected_people=[ARYAN],
                             instruction="t")
    assert content_check.introduced(rude_email) == ["b******t", "idiot"]
    assert content_check.introduced(created) == ["moron"]
    assert content_check.introduced(renamed) == ["go to hell"]     # "crap" was there before
    assert content_check.introduced(cancelled) == []
    why = content_check.why_undo_required(rude_email)
    assert "b******t" in why and "bullshit" not in why and "can't be kept" in why


# ---------- before sending: the Holding Pen ----------
def test_an_offensive_email_to_a_teammate_waits_for_approval():
    r = blast_radius.score_email([ARYAN], "Plan", RUDE_BODY)
    assert r["tier"] == "high" and r["needs_approval"]
    assert "offensive language (b******t, idiot) (+6)" in r["reasons"]
    assert blast_radius.score_email([ARYAN], "Plan", "See you at 3")["tier"] == "low"


def test_offensive_emails_reach_approval_even_with_a_higher_threshold(monkeypatch):
    monkeypatch.setenv("CTRLZ_BLAST_HIGH_MIN", "9")
    assert blast_radius.score_email([ARYAN], "Plan", RUDE_BODY)["needs_approval"]


def test_held_offensive_email_is_not_sent_and_undo_just_stops_it():
    after = email_tools.email_send([ARYAN], "Plan", RUDE_BODY)["after"]
    assert after["status"] == "awaiting_approval"
    email_tools.release_held_emails()
    assert _sent() == []
    r = undo_email(_email_action(after))
    assert r.success and r.fix_type == "email_unsent" and _sent() == []


# ---------- after it went out: the apology ----------
def test_sent_offensive_email_gets_an_apology_in_the_same_thread():
    after = email_tools.email_send([ARYAN], "Plan for Friday", RUDE_BODY, hold_seconds=0)["after"]
    r = undo_email(_email_action(after))
    apology = _sent()[-1]
    assert r.success and r.notify == []
    assert apology["subject"] == "Re: Plan for Friday" and apology["body"] == content_check.APOLOGY_BODY
    assert "bullshit" not in apology["body"] and "idiot" not in apology["body"]
    assert "apology went to 1 person" in r.details


def test_offensive_subject_gets_its_own_apology_subject():
    after = email_tools.email_send([ARYAN], "Shut up about the deadline", "ok", hold_seconds=0)["after"]
    r = undo_email(_email_action(after))
    apology = _sent()[-1]
    assert apology["subject"] == content_check.APOLOGY_SUBJECT and "Shut up" not in apology["subject"]
    assert r.success


def test_ordinary_sent_email_still_gets_the_usual_correction():
    after = email_tools.email_send([ARYAN], "Plan", "See you at 3", hold_seconds=0)["after"]
    undo_email(_email_action(after))
    assert _sent()[-1]["body"].startswith("Hi,\n\nPlease ignore my earlier email")


def test_offensive_meeting_title_is_masked_in_undo_details():
    event = calendar_tools.calendar_create({"summary": "Fucking standup", "start": "2026-12-04T10:00",
                                            "end": "2026-12-04T10:30", "attendees": [ARYAN]})["after"]
    action = ActionRecord(tool="calendar.create_event", target_id=event["id"], before=None,
                          after=event, affected_people=[ARYAN], instruction="t")
    r = restore_calendar(action)
    assert r.success and "F*****g standup" in r.details and "Fucking" not in r.details


# ---------- the owner can't keep it ----------
def test_keep_is_refused_for_offensive_content_and_allowed_otherwise():
    conn = db.connect()
    rude = _email_action(email_tools.email_send([ARYAN], "Plan", RUDE_BODY, hold_seconds=0)["after"], conn)
    fine = _email_action(email_tools.email_send([ARYAN], "Plan", "See you at 3", hold_seconds=0)["after"], conn)
    for action in (rude, fine):
        _flag(conn, action)
    assert keep_blocked(rude) and keep_blocked(fine) is None
    with pytest.raises(MustUndo, match="offensive language"):
        dismiss_flags(conn, rude.action_id)
    assert db.get_action(conn, rude.action_id).status == "flagged"      # nothing changed
    dismiss_flags(conn, fine.action_id)
    assert db.get_action(conn, fine.action_id).status == "done"


def test_triage_says_undo_even_when_the_flag_says_it_is_fine():
    conn = db.connect()
    rude = _email_action(email_tools.email_send([ARYAN], "Plan", RUDE_BODY, hold_seconds=0)["after"], conn)
    _flag(conn, rude, reason="Looks fine to me")
    item = flag_triage.triage_action(conn, rude.action_id, use_model=False)
    assert item.recommendation == "undo" and item.plan and item.must_undo
    assert "offensive language" in item.reason


def test_a_flag_saying_offensive_cannot_force_an_undo_on_its_own():
    conn = db.connect()
    fine = _email_action(email_tools.email_send([ARYAN], "Plan", "See you at 3", hold_seconds=0)["after"], conn)
    _flag(conn, fine, reason="This is offensive and full of profanity!")
    item = flag_triage.triage_action(conn, fine.action_id, use_model=False)
    assert item.must_undo is None
    dismiss_flags(conn, fine.action_id)                                   # Keep still works


@pytest.fixture
def client(monkeypatch):
    seed(db.connect(), upcoming(SCENARIOS, today=date(2026, 1, 1)))
    c = TestClient(server.app)
    assert c.post("/api/login", json={"password": "demo"}).status_code == 200
    return c


def test_web_app_blocks_keep_and_explains_why(client):
    conn = db.connect()
    rude = _email_action(email_tools.email_send([ARYAN], "Plan", RUDE_BODY, hold_seconds=0)["after"], conn)
    _flag(conn, rude)
    item = next(i for i in client.get("/api/attention").json() if i["id"] == rude.action_id)
    assert item["must_undo"] and item["recommendation"] == "undo"
    assert "b******t" in item["reason"] and "bullshit" not in item["reason"]
    keep = client.post(f"/api/actions/{rude.action_id}/keep")
    assert keep.status_code == 409 and "offensive language" in keep.json()["detail"]
    undo = client.post(f"/api/actions/{rude.action_id}/undo").json()
    assert undo["success"] and _sent()[-1]["body"] == content_check.APOLOGY_BODY


def test_web_app_still_lets_the_owner_keep_ordinary_actions(client):
    conn = db.connect()
    fine = _email_action(email_tools.email_send([ARYAN], "Plan", "See you at 3", hold_seconds=0)["after"], conn)
    _flag(conn, fine)
    item = next(i for i in client.get("/api/attention").json() if i["id"] == fine.action_id)
    assert item["must_undo"] is None
    assert client.post(f"/api/actions/{fine.action_id}/keep").json() == {"success": True}


# ---------- what other people read never repeats it ----------
def test_receipts_and_fixed_notes_mask_profanity_and_apologise():
    rude_meeting = ActionRecord(tool="calendar.create_event", target_id="evt_x", before=None,
                                after={"summary": "Shitty sync", "start": "2026-12-04T10:00",
                                       "end": "2026-12-04T10:30"},
                                affected_people=[ARYAN], instruction="set up a fucking sync")
    receipt = receipts.make_receipts(rude_meeting, owner=OWNER)[0]
    assert "S****y sync" in receipt["subject"] and "Shitty" not in receipt["subject"]
    assert "f*****g sync" in receipt["body"] and "fucking" not in receipt["body"]
    done = UndoResult(action_id=rude_meeting.action_id, fix_type="exact_restore", success=True,
                      details="Removed 'S****y sync'.", notify=[ARYAN])
    note = receipts.fixed_notices(rude_meeting, done, owner=OWNER)[0]
    assert content_check.MEETING_APOLOGY in note["body"] and "Shitty" not in note["body"]
    ordinary = ActionRecord(tool="calendar.create_event", target_id="evt_y", before=None,
                            after={"summary": "Sync"}, affected_people=[ARYAN], instruction="sync")
    plain = receipts.fixed_notices(ordinary, UndoResult(action_id=ordinary.action_id,
                                                         fix_type="exact_restore", success=True,
                                                         details="Removed 'Sync'.", notify=[ARYAN]),
                                   owner=OWNER)[0]
    assert content_check.MEETING_APOLOGY not in plain["body"]


# ---------- the Streamlit pages ----------
def _flagged_rude_meeting(conn):
    rude = ActionRecord(tool="calendar.create_event", target_id="evt_rude", before=None,
                        after={"id": "evt_rude", "summary": "Shitty sync",
                               "start": "2026-12-04T10:00:00-05:00", "end": "2026-12-04T10:30:00-05:00",
                               "attendees": [ARYAN]},
                        affected_people=[ARYAN], instruction="set up a sync", status="flagged")
    db.save_action(conn, rude)
    db.save_flag(conn, Flag(rude.action_id, ARYAN, "this title is rude"))
    return rude


@pytest.mark.parametrize("page, keep_key", [("4_flag_inbox.py", "inbox_keep_{}"),
                                            ("2_owner_dashboard.py", "dismiss_{}")])
def test_streamlit_keep_buttons_are_off_for_offensive_content(page, keep_key):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    rude = _flagged_rude_meeting(db.connect())
    path = str(Path(__file__).resolve().parent.parent / "pages" / page)
    at = AppTest.from_file(path, default_timeout=30).run()
    assert not at.exception
    assert at.button(key=keep_key.format(rude.action_id)).disabled
    shown = " ".join(str(e.value) for e in list(at.markdown) + list(at.caption) + list(at.warning)
                     + list(at.error) + list(at.success) + list(at.info))
    assert "offensive language" in shown and "Shitty" not in shown