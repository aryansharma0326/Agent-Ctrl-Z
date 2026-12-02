"""OWNER: Varuni
Ctrl-Z web app: the owner's screens and the receipt page, as a real web app.

The Streamlit pages (app.py, pages/) still work and stay as they are. This is a
second front end over the SAME Python code: it shows everything in plain English
for people who aren't technical, and talks to the browser through a small JSON API.

Run (from the repo root):   python -m web            then open http://localhost:8000
Settings come from the environment or .env (never overridden): GROQ_API_KEY lets an
AI read flags, USE_REAL_GOOGLE=1 uses the real account, WEB_PORT changes the port.
For live demos set APP_URL to this app's address so receipt links open it.

Safety: flag text and event titles come from other people. The API returns them as
data and the page only ever inserts them as text, never as HTML.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import hmac
import time

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """KEY=value lines from .env, without overriding real environment variables."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


if not os.environ.get("CTRLZ_NO_DOTENV"):     # tests set this so a real .env can't leak in
    load_dotenv()

from core import llm                                                       # noqa: E402
from core.action_log import owner_email                                    # noqa: E402
from core.flag_triage import LABELS, triage_action, triage_all             # noqa: E402
from core.receipts import (_when, attendee_changes, clean_flag_text,       # noqa: E402
                           describe, flag_link, submit_flag, valid_token)
from core.session_rollback import plan_rollback, run_rollback              # noqa: E402
from core.undo_router import plan_undo, route_undo                         # noqa: E402
from google_tools import email_tools                                       # noqa: E402
from google_tools.backend import using_real_google                         # noqa: E402
from repair.dashboard_helpers import MustUndo, dismiss_flags              # noqa: E402
from core.signing import matches, sign                                      # noqa: E402
from shared import db                                                      # noqa: E402

app = FastAPI(title="Ctrl-Z", docs_url=None, redoc_url=None)


# ---------- sign in (owner pages only) ----------
# The owner's pages can undo things, so they need a password once the app is reachable
# by others (e.g. through a tunnel for a live demo). The receipt page does NOT: its
# signed link already proves who the person is and only lets them flag that one change.

COOKIE = "ctrlz_session"
SESSION_HOURS = 12
DEMO_PASSWORD = "demo"
PUBLIC_API = ("/api/receipt", "/api/flag", "/api/session", "/api/login", "/api/logout")


def owner_password() -> str | None:
    """APP_PASSWORD, or "demo" on the fake calendar. On the real account there is no
    default: without APP_PASSWORD nobody can sign in."""
    pw = os.environ.get("APP_PASSWORD", "").strip()
    return pw or (None if using_real_google() else DEMO_PASSWORD)


def _session_token(expires: int) -> str:
    return f"{expires}.{sign(f'session|{expires}')}"


def signed_in(request: Request) -> bool:
    try:
        expires_text, signature = request.cookies.get(COOKIE, "").split(".", 1)
        expires = int(expires_text)
    except ValueError:
        return False
    return time.time() < expires and matches(f"session|{expires}", signature)


@app.middleware("http")
async def require_sign_in(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and not path.startswith(PUBLIC_API) and not signed_in(request):
        return JSONResponse({"detail": "Please sign in first."}, status_code=401)
    return await call_next(request)


@app.get("/api/session")
def session(request: Request) -> dict:
    demo = not using_real_google()
    return {"signed_in": signed_in(request), "demo": demo,
            "can_sign_in": owner_password() is not None,
            "demo_password": DEMO_PASSWORD if demo and not os.environ.get("APP_PASSWORD") else None}


class LoginRequest(BaseModel):
    password: str


@app.post("/api/login")
def login(req: LoginRequest, response: Response) -> dict:
    expected = owner_password()
    if expected is None:
        raise HTTPException(503, "Sign-in isn't set up. Add APP_PASSWORD to the .env file.")
    if not hmac.compare_digest(req.password.encode(), expected.encode()):
        time.sleep(0.5)                         # slows down guessing
        raise HTTPException(401, "That password isn't right.")
    expires = int(time.time()) + SESSION_HOURS * 3600
    response.set_cookie(COOKIE, _session_token(expires), max_age=SESSION_HOURS * 3600,
                        httponly=True, samesite="lax",
                        secure=os.environ.get("APP_URL", "").startswith("https://"))
    return {"signed_in": True}


@app.post("/api/logout")
def logout(response: Response) -> dict:
    response.delete_cookie(COOKIE)
    return {"signed_in": False}


# ---------- plain-English helpers ----------

KINDS = {
    "calendar.cancel_event": ("Cancelled a meeting", "cancel"),
    "calendar.update_event": ("Moved a meeting", "move"),
    "calendar.create_event": ("Created a meeting", "create"),
    "email.send": ("Sent an email", "email"),
}
STATUS = {
    "done": ("Done", "neutral"),
    "flagged": ("Needs your attention", "warning"),
    "undone": ("Undone", "success"),
    "undo_failed": ("Undo didn't work", "danger"),
    "no_change": ("Nothing needed", "neutral"),
}
EMAIL_STATES = {               # a held email's real state, which beats the log's "done"
    "held": ("Waiting to send", "warning", "wrote an email (it goes out in a moment):"),
    "awaiting_approval": ("Waiting for your OK", "warning", "wrote an email (waiting for your OK):"),
    "stopped": ("Not sent", "neutral", "wrote an email that was never sent:"),
    "expired": ("Not sent", "neutral", "wrote an email that was never sent:"),
}
FIXES = {
    "exact_restore": "Put back exactly as it was",
    "group_repair": "Moved to a time that works for everyone",
    "email_correction": "Stop the email, or send a correction if it already went out",
    "email_unsent": "Stopped before it went out",
    "already_unsent": "Nothing to undo: the email never went out",
    "remove_created_event": "Remove the meeting it created",
    "nothing_to_undo": "Nothing to undo",
    "none": "Can't be undone automatically",
}
LABEL_CHIPS = {
    "conflict": ("Clashes with their plans", "warning"),
    "wrong_time": ("Bad time for them", "warning"),
    "wrong_people": ("Wrong people", "danger"),
    "wrong_details": ("Wrong details", "warning"),
    "bring_back": ("Still needed", "danger"),
    "fine": ("Says it's fine", "success"),
    "unclear": ("Not clear", "neutral"),
    "suspicious": ("Suspicious message", "accent"),
}


def name_of(email: str) -> str:
    """'aryan.sharma.26303@gmail.com' -> 'Aryan Sharma', 'student3@test.com' -> 'Student 3'."""
    local = (email or "").split("@")[0]
    words = []
    for part in re.split(r"[._\-+]", local):
        letters, digits = re.match(r"([a-zA-Z]*)(\d*)", part).groups()
        if letters:
            words.append(letters.capitalize() + (f" {digits}" if digits and len(digits) < 3 else ""))
    return " ".join(words) or local or email


EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def _names_in(text: str) -> str:
    """Replace email addresses in a sentence with people's names."""
    return EMAIL_RE.sub(lambda m: name_of(m.group(0)), text or "")


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


CALENDAR_CAVEAT = (" That time is free on your calendar. We can't see other people's calendars, "
                   "so they'll get a note and can tell you if it no longer works for them.")


def plain_plan(strategy: str, conflict: str | None, explanation: str, people: int = 0) -> str:
    """What an undo will do, in everyday words. Says honestly what was checked: the owner's
    calendar, never the guests' own calendars."""
    if strategy == "exact_restore":
        return ("It goes back exactly as it was: same time, same people."
                + (CALENDAR_CAVEAT if people else ""))
    if strategy == "group_repair":
        why = _names_in(conflict or "").replace(" in that slot", " at that time")
        return (f"It can't simply go back, because {why}. Instead it's moved to the next time "
                f"that works for everyone." if why else "It's moved to the next time that works for everyone.")
    if strategy == "email_correction":
        return ("If it hasn't gone out yet, it's stopped. If it has, everyone who got it receives "
                "a short note saying to ignore it." if people else
                "It's stopped before it goes out. Nobody has received it.")
    if strategy == "already_unsent":
        return "The email never went out, so there's nothing to undo."
    if strategy == "remove_created_event":
        return "The meeting it created is removed from everyone's calendar."
    return _names_in(explanation)


def plain_reason(item) -> str:
    if getattr(item, "must_undo", None):          # offensive content: Keep is off
        return item.must_undo
    names = [name_of(p) for p in item.reporters]
    if item.recommendation == "undo":
        text = f"{_join(names)} {'says' if len(names) == 1 else 'say'} this causes a problem."
    elif item.recommendation == "keep":
        text = "Everyone who replied says it's fine."
    else:
        text = "What people wrote doesn't say clearly what's wrong."
    if item.suspicious:
        text += " One message looked like someone trying to give the AI orders, so no AI read it."
    return text


def person(email: str) -> dict:
    return {"name": name_of(email), "email": email}


def _event(action, which: str) -> dict | None:
    event = getattr(action, which)
    if not event or action.tool == "email.send":
        return None
    return {"title": event.get("summary") or "(no title)", "when": _when(event),
            "location": event.get("location") or "",
            "people": [person(a.get("email", "") if isinstance(a, dict) else a)
                       for a in event.get("attendees") or []]}


def _email_state(action) -> tuple[str, str, str] | None:
    """(label, tone, verb) for an email that is still held or never went out, else None."""
    if action.tool != "email.send" or action.status not in ("done", "flagged"):
        return None
    check = getattr(email_tools, "email_status", None)
    try:
        return EMAIL_STATES.get(check(action.target_id)) if callable(check) else None
    except Exception:
        return None


def _undo_note(conn, action) -> dict | None:
    """When and how the owner undid it, for the activity list."""
    if conn is None or action.status not in ("undone", "no_change"):
        return None
    results = [r for r in db.list_undo_results(conn, action.action_id) if r.success]
    if not results:
        return None
    last = results[-1]
    return {"time": last.timestamp, "fix": FIXES.get(last.fix_type, last.fix_type),
            "nothing": action.status == "no_change"}


def brief(action, flags: int = 0, conn=None) -> dict:
    kind, icon = KINDS.get(action.tool, (action.tool, "other"))
    status, tone = STATUS.get(action.status, (action.status, "neutral"))
    subject = (action.after or {}).get("subject") if action.tool == "email.send" else None
    event = action.before or action.after or {}
    sentence = "Your assistant " + describe(action, for_owner=True)
    email_state = _email_state(action)
    if email_state:
        status, tone, verb = email_state
        sentence = f"Your assistant {verb} '{subject or '(no subject)'}'"
    return {
        "id": action.action_id, "kind": kind, "icon": icon,
        "title": subject or event.get("summary") or "(no title)",
        "sentence": sentence, "undo": _undo_note(conn, action),
        "when": _when(action.before or action.after or {}) if action.tool != "email.send" else "",
        "asked": action.instruction, "time": action.timestamp,
        "status": action.status, "status_label": status, "status_tone": tone,
        "people": [person(p) for p in action.affected_people], "flags": flags,
    }


def _flag_counts(conn) -> dict[str, int]:
    counts: dict[str, int] = {}
    for f in db.list_flags(conn):
        counts[f.action_id] = counts.get(f.action_id, 0) + 1
    return counts


def _texts(conn, action_id: str) -> dict[str, str]:
    """Each person's newest flag text, cleaned (shown to the owner as plain text only)."""
    out = {}
    for f in db.list_flags(conn):
        if f.action_id == action_id:
            out[f.flagged_by] = clean_flag_text(f.reason_text)
    return out


def attention_item(conn, item) -> dict:
    action = db.get_action(conn, item.action_id)
    texts = _texts(conn, item.action_id)
    plan = item.plan or plan_undo(conn, item.action_id).to_dict()
    return {
        **brief(action, len(item.flags)),
        "recommendation": item.recommendation,      # undo | look | keep
        "reason": plain_reason(item),
        "must_undo": getattr(item, "must_undo", None),   # set = Keep isn't allowed
        "flags": [{**person(f.flagged_by), "label": f.label,
                   "chip": LABEL_CHIPS.get(f.label, (f.label, "neutral"))[0],
                   "tone": LABEL_CHIPS.get(f.label, (f.label, "neutral"))[1],
                   "summary": f.summary, "read_by": f.source, "text": texts.get(f.flagged_by, "")}
                  for f in item.flags],
        "plan": {"can_undo": bool(plan.get("can_undo")),
                 "fix": FIXES.get(plan.get("strategy"), plan.get("strategy")),
                 "explanation": plain_plan(plan.get("strategy"), plan.get("conflict"),
                                           plan.get("explanation", ""), len(plan.get("will_notify") or [])),
                 "will_tell": [person(p) for p in plan.get("will_notify") or []]},
    }


def waiting_emails() -> list[dict]:
    pending = getattr(email_tools, "pending_approvals", None)
    if not callable(pending):
        return []
    try:
        emails = pending()
    except Exception:
        return []
    return [{"id": e["id"], "subject": e["subject"], "body": e["body"],
             "to": [person(t) for t in e["to"]], "expires_at": e["expires_at"],
             "why": ", ".join((e.get("blast_radius") or {}).get("reasons", []))} for e in emails]


# ---------- owner API ----------

@app.get("/api/overview")
def overview() -> dict:
    conn = db.connect()
    actions = db.list_actions(conn)
    counts = _flag_counts(conn)
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    owner = owner_email()
    return {
        "owner": person(owner), "demo": not using_real_google(), "ai_reads_flags": llm.available(),
        "counts": {"attention": sum(a.status == "flagged" for a in actions),
                   "this_week": sum(a.timestamp >= week_ago for a in actions),
                   "undone": sum(a.status == "undone" for a in actions),
                   "emails_waiting": len(waiting_emails())},
        "recent": [brief(a, counts.get(a.action_id, 0), conn) for a in reversed(actions)][:6],
    }


@app.get("/api/attention")
def attention() -> list[dict]:
    conn = db.connect()
    return [attention_item(conn, item) for item in triage_all(conn)]


@app.get("/api/activity")
def activity() -> list[dict]:
    conn = db.connect()
    counts = _flag_counts(conn)
    return [brief(a, counts.get(a.action_id, 0), conn) for a in reversed(db.list_actions(conn))]


@app.get("/api/actions/{action_id}")
def action_detail(action_id: str) -> dict:
    conn = db.connect()
    action = db.get_action(conn, action_id)
    if action is None:
        raise HTTPException(404, "That action doesn't exist.")
    item = triage_action(conn, action_id)
    detail = attention_item(conn, item) if item and item.flags else {
        **brief(action, 0, conn), "flags": [], "recommendation": None, "reason": "",
        "plan": (lambda p: {"can_undo": p.can_undo, "fix": FIXES.get(p.strategy, p.strategy),
                            "explanation": plain_plan(p.strategy, p.conflict, p.explanation,
                                                      len(p.will_notify)),
                            "will_tell": [person(x) for x in p.will_notify]})(plan_undo(conn, action_id))}
    added, removed = attendee_changes(action)
    results = db.list_undo_results(conn, action_id)
    return {**detail, "before": _event(action, "before"), "after": _event(action, "after"),
            "email": ({"subject": (action.after or {}).get("subject", ""),
                       "body": (action.after or {}).get("body", "")}
                      if action.tool == "email.send" else None),
            "added": [person(p) for p in added], "removed": [person(p) for p in removed],
            "results": [{"success": r.success, "fix": FIXES.get(r.fix_type, r.fix_type),
                         "details": r.details, "time": r.timestamp,
                         "told": [person(p) for p in r.notify]} for r in results],
            "technical": {"action_id": action.action_id, "tool": action.tool,
                          "target_id": action.target_id, "status": action.status}}


@app.post("/api/actions/{action_id}/undo")
def undo(action_id: str) -> dict:
    conn = db.connect()
    if db.get_action(conn, action_id) is None:
        raise HTTPException(404, "That action doesn't exist.")
    result = route_undo(conn, action_id)
    return {"success": result.success, "fix": FIXES.get(result.fix_type, result.fix_type),
            "details": _names_in(result.details),
            "told": [person(p) for p in result.notify] if result.success else []}


@app.post("/api/actions/{action_id}/keep")
def keep(action_id: str) -> dict:
    conn = db.connect()
    action = db.get_action(conn, action_id)
    if action is None:
        raise HTTPException(404, "That action doesn't exist.")
    if action.status != "flagged":
        raise HTTPException(409, "Nothing to keep: this one isn't waiting for you.")
    try:
        dismiss_flags(conn, action_id)
    except MustUndo as exc:
        raise HTTPException(409, str(exc)) from None
    return {"success": True}


def plain_summary(plan) -> str:
    n, people, skipped = len(plan.changes), len(plan.people), len(plan.skipped)
    nothing = len(plan.needs_nothing)
    if not n and not skipped:
        return ("Nothing here needs undoing." if nothing else "There's nothing to undo here.")
    text = f"{n} {'change' if n == 1 else 'changes'} will be undone"
    if nothing:
        text += f", {nothing} {'needs' if nothing == 1 else 'need'} nothing"
    if skipped:
        text += f", {skipped} left alone"
    return text + (f". {people} {'person' if people == 1 else 'people'} will be told it's fixed."
                   if people else ". Nobody needs to be told.")


def _plan_json(plan) -> dict:
    return {"since": plan.since, "until": plan.until, "fingerprint": plan.fingerprint(),
            "summary": plain_summary(plan), "can_run": bool(plan.to_run),
            "changes": len(plan.changes),
            "steps": [{"sentence": "Your assistant " + s.what_happened,
                       "fix": FIXES.get(s.strategy, s.strategy), "runs": s.will_run,
                       "explanation": plain_plan(s.strategy, s.plan.conflict if s.plan else None,
                                                 s.explanation, len(s.will_notify)),
                       "skip_reason": _names_in(s.skip_reason or ""),
                       "will_tell": [person(p) for p in s.will_notify]} for s in plan.steps]}


@app.get("/api/rollback")
def rollback_preview(minutes: int = 60) -> dict:
    minutes = max(1, min(minutes, 7 * 24 * 60))
    now = datetime.now(timezone.utc)
    plan = plan_rollback(db.connect(), (now - timedelta(minutes=minutes)).isoformat(timespec="seconds"),
                         now.isoformat(timespec="seconds"))
    return _plan_json(plan)


class RollbackRequest(BaseModel):
    since: str
    until: str
    fingerprint: str


@app.post("/api/rollback")
def rollback_run(req: RollbackRequest) -> dict:
    conn = db.connect()
    try:
        plan = plan_rollback(conn, req.since, req.until)
    except ValueError:
        raise HTTPException(400, "Those times aren't valid.")
    if plan.fingerprint() != req.fingerprint:
        raise HTTPException(409, "Something changed while you were looking. Check the new plan.")
    report = run_rollback(conn, plan)
    n, nothing = len(report.undone), len(report.nothing_needed)
    told = len(report.told_its_fixed)
    summary = (f"Done: {n} {'change' if n == 1 else 'changes'} undone"
               + (f", {nothing} needed nothing" if nothing else "")
               + (f", {len(report.failed)} didn't work" if report.failed else "")
               + (f". {told} {'person was' if told == 1 else 'people were'} told it's fixed." if told else "."))
    return {"summary": summary, "failed": [f["details"] for f in report.failed],
            "told": [person(p) for p in report.told_its_fixed]}


@app.get("/api/emails")
def emails() -> list[dict]:
    return waiting_emails()


@app.post("/api/emails/{email_id}/{decision}")
def decide_email(email_id: str, decision: str) -> dict:
    if decision not in ("approve", "deny"):
        raise HTTPException(404, "Unknown decision.")
    try:
        if decision == "approve":
            email_tools.approve_email(email_id)
        elif not email_tools.deny_email(email_id):
            raise ValueError("That email isn't waiting any more.")
    except Exception as exc:
        raise HTTPException(409, str(exc))
    return {"success": True}


@app.get("/api/actions/{action_id}/receipt-links")
def receipt_links(action_id: str) -> list[dict]:
    """Demo only: open what each affected person sees. Never on the real account,
    because a signed link lets someone flag in that person's name."""
    if using_real_google():
        raise HTTPException(403, "Only available in demo mode.")
    action = db.get_action(db.connect(), action_id)
    if action is None:
        raise HTTPException(404, "That action doesn't exist.")
    return [{**person(p), "link": "/receipt_flag?" + flag_link(action_id, p).split("?", 1)[1]}
            for p in action.affected_people]


@app.post("/api/demo/reset")
def demo_reset() -> dict:
    if using_real_google():
        raise HTTPException(403, "Only available in demo mode.")
    from fake_data.sample_data import SCENARIOS
    from fake_data.seed import seed, upcoming
    return {"loaded": len(seed(db.connect(), upcoming(SCENARIOS)))}


# ---------- receipt API (for the people affected) ----------

def _checked(action_id: str, who: str, token: str):
    who = (who or "").strip().lower()
    action = db.get_action(db.connect(), action_id) if action_id else None
    if action is None or not valid_token(action_id, who, token) or who not in action.affected_people:
        raise HTTPException(403, "This link isn't valid. Please open it straight from your email.")
    return action, who


@app.get("/api/receipt")
def receipt(action: str = "", who: str = "", token: str = "") -> dict:
    act, who = _checked(action, who, token)
    conn = db.connect()
    flagged = any(f.action_id == act.action_id and f.flagged_by == who for f in db.list_flags(conn))
    results = db.list_undo_results(conn, act.action_id)
    state = ("fixed" if act.status == "undone" else "flagged" if flagged
             else "handled" if act.status not in ("done", "flagged") else "open")
    return {"owner": person(owner_email()), "you": person(who),
            "sentence": describe(act), "asked": act.instruction, "state": state,
            "fixed_details": results[-1].details if state == "fixed" and results else ""}


class FlagRequest(BaseModel):
    action: str
    who: str
    token: str
    reason: str = ""


@app.post("/api/flag")
def flag(req: FlagRequest) -> dict:
    act, who = _checked(req.action, req.who, req.token)
    try:
        submit_flag(db.connect(), act.action_id, who, req.reason, req.token)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"success": True}


# ---------- the page ----------

app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/{path:path}", include_in_schema=False)
def page(path: str) -> FileResponse:
    """Every other address (/, /receipt_flag, ...) is the one-page app; it routes itself."""
    if path.startswith("api/"):
        raise HTTPException(404, "Unknown API address.")
    return FileResponse(STATIC / "index.html")