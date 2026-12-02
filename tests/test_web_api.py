"""OWNER: Varuni. Tests for the web app's API (web/server.py) on the demo stories."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from core import receipts
from fake_data import fake_google as g
from fake_data.sample_data import SCENARIOS
from fake_data.seed import seed, upcoming
from shared import db
from web import server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DEFAULT_DB", tmp_path / "undo.db")
    monkeypatch.setattr(g, "STATE_PATH", tmp_path / "fake.json")
    monkeypatch.setenv("CTRLZ_OUTBOX", str(tmp_path / "outbox.db"))
    for key in ("GROQ_API_KEY", "USE_REAL_GOOGLE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(receipts, "_send_now", lambda to, s, b: None)
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    seed(db.connect(), upcoming(SCENARIOS, today=date(2026, 1, 1)))
    c = TestClient(server.app)
    assert c.post("/api/login", json={"password": "demo"}).status_code == 200
    return c


def find(items, title):
    return next(i for i in items if i["title"] == title)


def test_name_of_turns_addresses_into_names():
    assert server.name_of("aryan.sharma.26303@gmail.com") == "Aryan Sharma"
    assert server.name_of("student3@test.com") == "Student 3"
    assert server.name_of("varuni@test.com") == "Varuni"


def test_overview_counts_and_plain_sentences(client):
    data = client.get("/api/overview").json()
    assert data["demo"] is True and data["ai_reads_flags"] is False
    assert data["counts"]["attention"] == 5 and data["owner"]["name"] == "Varuni"
    sentences = [a["sentence"] for a in data["recent"]]
    assert "Your assistant sent an email: 'Meeting cancelled'" in sentences   # owner wording


def test_attention_gives_recommendation_people_and_plan(client):
    items = client.get("/api/attention").json()
    demo = find(items, "CS 598 demo prep")
    assert demo["recommendation"] == "undo" and demo["plan"]["can_undo"]
    assert demo["flags"][0]["name"] == "Aryan" and demo["flags"][0]["chip"] == "Still needed"
    assert demo["flags"][0]["text"] == "We still need demo prep, please keep it!"
    study = find(items, "Study group")
    assert study["flags"][0]["label"] == "suspicious" and study["recommendation"] == "look"


def test_undo_then_detail_shows_the_result(client):
    demo = find(client.get("/api/attention").json(), "CS 598 demo prep")
    out = client.post(f"/api/actions/{demo['id']}/undo").json()
    assert out["success"] and out["fix"] == "Put back exactly as it was"
    detail = client.get(f"/api/actions/{demo['id']}").json()
    assert detail["status"] == "undone" and detail["results"][0]["success"]
    assert detail["before"]["title"] == "CS 598 demo prep"
    assert all(i["id"] != demo["id"] for i in client.get("/api/attention").json())


def test_keep_clears_it_and_only_works_when_waiting(client):
    sync = find(client.get("/api/attention").json(), "Team sync")
    assert client.post(f"/api/actions/{sync['id']}/keep").json()["success"]
    assert client.post(f"/api/actions/{sync['id']}/keep").status_code == 409
    assert client.post("/api/actions/act_nope/undo").status_code == 404


def test_rollback_preview_then_run_and_stale_plans_are_refused(client):
    plan = client.get("/api/rollback?minutes=60").json()
    assert plan["can_run"] and len(plan["steps"]) == 6
    stale = client.post("/api/rollback", json={**{k: plan[k] for k in ("since", "until")},
                                               "fingerprint": "old"})
    assert stale.status_code == 409
    done = client.post("/api/rollback", json={k: plan[k] for k in ("since", "until", "fingerprint")})
    assert done.json()["summary"].startswith("Done: 6 changes undone")


def test_receipt_and_flag_with_a_real_link_only(client):
    gym = find(client.get("/api/activity").json(), "Gym")
    links = client.get(f"/api/actions/{find(client.get('/api/activity').json(), 'CS 598 code review')['id']}/receipt-links").json()
    q = dict(p.split("=", 1) for p in links[0]["link"].split("?", 1)[1].split("&"))
    from urllib.parse import unquote
    q = {k: unquote(v) for k, v in q.items()}
    r = client.get("/api/receipt", params=q).json()
    assert r["owner"]["name"] == "Varuni" and r["sentence"].startswith("cancelled 'CS 598 code review'")
    assert client.get("/api/receipt", params={**q, "token": "forged"}).status_code == 403
    assert client.post("/api/flag", json={"action": q["action"], "who": q["who"], "token": q["token"],
                                          "reason": "I still need this"}).json()["success"]
    assert client.get("/api/receipt", params=q).json()["state"] == "flagged"
    assert gym["people"] == []


def test_demo_only_endpoints_are_off_on_the_real_account(client, monkeypatch):
    monkeypatch.setenv("USE_REAL_GOOGLE", "1")
    monkeypatch.setattr(server, "signed_in", lambda request: True)
    assert client.post("/api/demo/reset").status_code == 403
    assert client.get("/api/actions/x/receipt-links").status_code == 403


def test_every_other_address_serves_the_page_and_unknown_api_is_404(client):
    assert client.get("/receipt_flag?action=x").status_code == 200
    assert client.get("/api/nothing").status_code == 404


# ---------- sign in ----------

def test_owner_pages_need_sign_in_but_receipts_do_not(client):
    anon = TestClient(server.app)
    assert anon.get("/api/overview").status_code == 401
    assert anon.post("/api/actions/x/undo").status_code == 401
    assert anon.get("/api/receipt", params={"action": "x", "who": "y", "token": "z"}).status_code == 403
    assert anon.get("/").status_code == 200
    assert anon.get("/api/session").json() == {"signed_in": False, "demo": True,
                                               "can_sign_in": True, "demo_password": "demo"}


def test_wrong_password_and_sign_out(client, monkeypatch):
    monkeypatch.setattr(server.time, "sleep", lambda s: None)
    anon = TestClient(server.app)
    assert anon.post("/api/login", json={"password": "nope"}).status_code == 401
    assert client.get("/api/session").json()["signed_in"] is True
    client.post("/api/logout")
    assert client.get("/api/overview").status_code == 401


def test_a_forged_cookie_is_refused(client):
    anon = TestClient(server.app, cookies={"ctrlz_session": "9999999999.forged"})
    assert anon.get("/api/overview").status_code == 401


def test_real_account_needs_its_own_password(client, monkeypatch):
    monkeypatch.setenv("USE_REAL_GOOGLE", "1")
    anon = TestClient(server.app)
    assert anon.post("/api/login", json={"password": "demo"}).status_code == 503
    monkeypatch.setenv("APP_PASSWORD", "s3cret-team")
    assert anon.post("/api/login", json={"password": "s3cret-team"}).status_code == 200


def test_held_and_stopped_emails_are_not_shown_as_sent(client, monkeypatch):
    """Live: an email waiting for approval, and one the owner stopped, both showed as
    'sent an email … Done' in Activity."""
    states = {}
    monkeypatch.setattr(server.email_tools, "email_status", lambda i: states.get(i), raising=False)
    item = next(a for a in client.get("/api/activity").json() if a["icon"] == "email")
    target = db.get_action(db.connect(), item["id"]).target_id
    states[target] = "awaiting_approval"
    item = next(a for a in client.get("/api/activity").json() if a["id"] == item["id"])
    assert item["status_label"] == "Waiting for your OK" and "sent" not in item["sentence"]
    states[target] = "stopped"
    item = next(a for a in client.get("/api/activity").json() if a["id"] == item["id"])
    assert item["status_label"] == "Not sent" and "never sent" in item["sentence"]


def test_undo_preview_says_what_it_could_and_couldnt_check():
    text = server.plain_plan("exact_restore", None, "", people=1)
    assert "free on your calendar" in text and "can't see other people's calendars" in text
    assert "calendars" not in server.plain_plan("exact_restore", None, "", people=0)


def test_undone_items_show_when_and_how_in_activity(client):
    item = find(client.get("/api/attention").json(), "CS 598 demo prep")
    assert client.post(f"/api/actions/{item['id']}/undo").json()["success"]
    row = next(a for a in client.get("/api/activity").json() if a["id"] == item["id"])
    assert row["status_label"] == "Undone" and row["undo"]["time"] and row["undo"]["fix"]
