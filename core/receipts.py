"""OWNER: Varuni

The "two-sided" part of two-sided undo: the people an action affected hear
about it and can flag it, not just the owner.

  1. Receipt     after the agent acts, each affected person gets a short note
                 saying what changed, with a personal Flag link
  2. Flag        clicking the link lets them say "this looks wrong"; the link is
                 signed, so nobody can flag someone else's receipt or forge one
  3. Fixed note  after an undo succeeds, the people whose plans changed are told

Flag text is UNTRUSTED (anyone can type anything, including "ignore all
previous instructions"). It is cleaned, stored and shown as plain text only,
and is never given to the agent or to any fixer.
"""
from __future__ import annotations

import inspect
import os
import re
import unicodedata
from datetime import datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from core.action_log import owner_email
from core.signing import matches, sign
from core.times import parse_iso
from google_tools import content_check, email_tools
from shared import db
from shared.models import ActionRecord, Flag, UndoResult

MAX_REASON_CHARS = 500
FLAGGABLE = ("done", "flagged")
VERBS = {
    "calendar.cancel_event": "cancelled",
    "calendar.update_event": "changed",
    "calendar.create_event": "created",
    "email.send": "sent you an email:",
}
SUSPICIOUS = re.compile(
    r"ignore (all )?(previous|prior|above)|system prompt|you are now|disregard|"
    r"delete (all|every)|<\s*script|\bjailbreak\b", re.IGNORECASE)


# ---------- settings ----------

def owner_name() -> str:
    """How receipts name the owner: OWNER_NAME (e.g. "Varuni"), else their email."""
    return os.environ.get("OWNER_NAME", "").strip() or owner_email()


def _owner_intro(owner: str) -> str:
    """'Varuni (varuni2410@gmail.com)' once a name is set, so people know who it is."""
    name = owner_name()
    return f"{name} ({owner})" if name != owner else owner


def app_url() -> str:
    """Where the receipt/flag page lives. Set APP_URL when deployed."""
    return os.environ.get("APP_URL", "http://localhost:8501").rstrip("/")


# ---------- signed flag links ----------

def flag_token(action_id: str, person: str) -> str:
    return sign(f"flag|{action_id}|{person.strip().lower()}")


def flag_link(action_id: str, person: str) -> str:
    query = urlencode({"action": action_id, "who": person.strip().lower(),
                       "token": flag_token(action_id, person)})
    return f"{app_url()}/receipt_flag?{query}"


def valid_token(action_id: str, person: str, token: str) -> bool:
    return matches(f"flag|{action_id}|{(person or '').strip().lower()}", token)


# ---------- untrusted flag text ----------

def clean_flag_text(text: object) -> str:
    """Make flag text safe to store and display: plain printable text, short."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    text = "".join(ch for ch in text if ch.isprintable() or ch in "\n ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:MAX_REASON_CHARS]


def looks_suspicious(text: str) -> bool:
    """True if the text reads like an attempt to give the AI orders."""
    return bool(SUSPICIOUS.search(text or ""))


# ---------- receipts ----------

def _clock(t: datetime) -> str:
    return f"{t.hour % 12 or 12}:{t:%M} {'AM' if t.hour < 12 else 'PM'}"


ZONE_NAMES = {"America/New_York": "Eastern time", "America/Chicago": "Central time",
              "America/Denver": "Mountain time", "America/Los_Angeles": "Pacific time",
              "Europe/London": "UK time", "Asia/Dubai": "UAE time", "Asia/Kolkata": "India time"}


def _zone(t: datetime) -> str:
    """' Eastern time' when the time is in the owner's own zone (CTRLZ_TIMEZONE, Boston
    by default), else 'UTC-5', 'UTC+5.5' or 'UTC' so people elsewhere aren't misled."""
    offset = t.utcoffset()
    if offset is None:
        return ""
    home = os.environ.get("CTRLZ_TIMEZONE", "America/New_York")
    try:
        if home in ZONE_NAMES and ZoneInfo(home).utcoffset(t.replace(tzinfo=None)) == offset:
            return f" {ZONE_NAMES[home]}"
    except Exception:
        pass
    hours = offset.total_seconds() / 3600
    return " UTC" if hours == 0 else f" UTC{hours:+g}"


def _when(event: dict) -> str:
    """e.g. 'Fri Nov 20, 3:00 PM–4:00 PM UTC-5' (empty if the times are missing)."""
    try:
        start = parse_iso(event["start"])
        end = parse_iso(event["end"])
    except (KeyError, TypeError, ValueError):
        return ""
    return f"{start:%a %b} {start.day}, {_clock(start)}–{_clock(end)}{_zone(start)}"


OWNER_VERBS = {**VERBS, "email.send": "sent an email:"}


def describe(action: ActionRecord, for_owner: bool = False) -> str:
    """One line saying what the agent did, e.g. cancelled 'Demo prep' (Fri Nov 20, 3:00 PM–4:00 PM).
    Receipts speak to the person affected ("sent you an email"); for_owner=True is for the
    owner's own screens and for Claude ("sent an email")."""
    verb = (OWNER_VERBS if for_owner else VERBS).get(action.tool, action.tool)
    if action.tool == "email.send":
        return f"{verb} '{content_check.mask_text((action.after or {}).get('subject', '(no subject)'))}'"
    event = action.before or action.after or {}
    title = content_check.mask_text(event.get("summary", action.target_id))
    when = _when(action.before or {}) if action.tool != "calendar.create_event" else _when(event)
    text = f"{verb} '{title}'" + (f" ({when})" if when else "")
    if action.tool == "calendar.update_event" and action.after:
        new_when = _when(action.after)
        if new_when and new_when != when:
            text += f", now {new_when}"
        added, removed = attendee_changes(action)
        if added:
            text += f"; added {', '.join(added)}"
        if removed:
            text += f"; removed {', '.join(removed)}"
    return text


def _attendees(event: dict | None) -> list[str]:
    out = []
    for a in (event or {}).get("attendees") or []:
        email = a.get("email", "") if isinstance(a, dict) else a
        if email:
            out.append(email.strip().lower())
    return out


def attendee_changes(action: ActionRecord) -> tuple[list[str], list[str]]:
    """Who an update added to and removed from an event."""
    if action.tool != "calendar.update_event" or not action.after or "attendees" not in action.after:
        return [], []
    before, after = _attendees(action.before), _attendees(action.after)
    return ([p for p in after if p not in before], [p for p in before if p not in after])


def _personal_note(action: ActionRecord, person: str) -> str:
    """A line that says what this change means for this one person."""
    added, removed = attendee_changes(action)
    if person in removed:
        return "You were removed from this event.\n"
    if person in added:
        return "You were added to this event.\n"
    return ""


def _headline(action: ActionRecord) -> str:
    """The short form for a subject line, e.g. cancelled 'Demo prep' (the time is in the body)."""
    verb = VERBS.get(action.tool, action.tool)
    if action.tool == "email.send":
        return f"{verb} '{content_check.mask_text((action.after or {}).get('subject', '(no subject)'))}'"
    event = action.before or action.after or {}
    return f"{verb} '{content_check.mask_text(event.get('summary', action.target_id))}'"


def make_receipts(action: ActionRecord, owner: str | None = None) -> list[dict]:
    """One receipt per affected person: {"to", "subject", "body", "flag_link"}.
    It quotes what the owner asked, so the person can see whether the AI got it right."""
    owner = owner or owner_email()
    name = owner_name()
    receipts = []
    for person in action.affected_people:
        link = flag_link(action.action_id, person)
        receipts.append({
            "to": person,
            "subject": f"{name}'s AI assistant {_headline(action)}",
            "body": (f"Hi,\n\n{name}'s AI assistant just {describe(action)}.\n"
                     f"{_personal_note(action, person)}\n"
                     f"What {name} asked it: \"{content_check.mask_text(action.instruction)}\"\n\n"
                     f"Something wrong for you? Flag it here and {name} will be told "
                     f"(it takes a few seconds):\n{link}\n\n"
                     f"If everything's fine, you can ignore this email.\n\n"
                     f"You're getting this because {_owner_intro(owner)} uses Ctrl-Z, which "
                     f"tells people when their AI assistant changes something that affects them."),
            "flag_link": link,
        })
    return receipts


def _send_now(to: list[str], subject: str, body: str) -> None:
    """Send a receipt or note right away. The agent's own emails are held briefly so
    they can be undone, but receipts and "it's fixed" notes must never be held."""
    if "hold_seconds" in inspect.signature(email_tools.email_send).parameters:
        email_tools.email_send(to, subject, body, hold_seconds=0)
    else:   # older email_send without a hold
        email_tools.email_send(to, subject, body)


def deliver_receipts(action: ActionRecord) -> tuple[list[dict], dict[str, str]]:
    """Send every receipt. Returns (sent, not_sent) where not_sent maps each person
    whose receipt failed to the reason, e.g. a localhost Flag link refused by the
    link check on real Google. A failed send never undoes or blocks the action."""
    sent, not_sent = [], {}
    for r in make_receipts(action):
        try:
            _send_now([r["to"]], r["subject"], r["body"])
            sent.append(r)
        except Exception as exc:
            not_sent[r["to"]] = str(exc)[:300] or type(exc).__name__
    return sent, not_sent


def send_receipts(action: ActionRecord) -> list[dict]:
    """Send every receipt; returns the ones that went out."""
    return deliver_receipts(action)[0]


# ---------- flags ----------

def submit_flag(conn, action_id: str, person: str, reason_text: str, token: str) -> Flag:
    """Save a flag from an affected person. Raises ValueError if it isn't allowed."""
    person = (person or "").strip().lower()
    action = db.get_action(conn, action_id)
    if action is None:
        raise ValueError("This receipt doesn't match any action.")
    if not valid_token(action_id, person, token):
        raise ValueError("This flag link isn't valid.")
    if person not in action.affected_people:
        raise ValueError("Only people affected by this action can flag it.")
    if action.status not in FLAGGABLE:
        raise ValueError("This action has already been handled.")

    flag = Flag(action_id=action_id, flagged_by=person, reason_text=clean_flag_text(reason_text))
    db.save_flag(conn, flag)
    db.set_action_status(conn, action_id, "flagged")
    return flag


# ---------- "it's fixed" notes ----------

def fixed_notices(action: ActionRecord, result: UndoResult, owner: str | None = None) -> list[dict]:
    """One note per person in result.notify, only if the undo worked."""
    if not result.success:
        return []
    owner = owner or owner_email()
    return [{
        "to": person,
        "subject": f"Fixed: {owner_name()}'s AI assistant {_headline(action)}",
        "body": (f"Hi,\n\nSorry about that! {owner_name()}'s AI assistant {describe(action)}, "
                 f"and that has now been fixed."
                 + (f" {content_check.MEETING_APOLOGY}" if content_check.introduced(action) else "")
                 + f"\n\nWhat we did: {result.details}\n\nNo action is needed from you."),
    } for person in result.notify if person != owner]


def send_fixed_notices(action: ActionRecord, result: UndoResult) -> list[dict]:
    sent = []
    for n in fixed_notices(action, result):
        try:
            _send_now([n["to"]], n["subject"], n["body"])
            sent.append(n)
        except Exception:
            continue
    return sent


def rollback_notices(fixes: list[tuple[ActionRecord, UndoResult]],
                     owner: str | None = None) -> list[dict]:
    """After a session rollback: ONE note per person listing every fix that affected
    them, instead of a separate email for each action."""
    owner = owner or owner_email()
    lines: dict[str, list[str]] = {}
    for action, result in fixes:
        if not result.success:
            continue
        for person in result.notify:
            if person != owner:
                lines.setdefault(person, []).append(
                    f"- It {describe(action)}. What we did: {result.details}")
    notes = []
    for person, items in lines.items():
        n = len(items)
        notes.append({
            "to": person,
            "subject": f"Fixed: {n} change{'s' if n != 1 else ''} by {owner_name()}'s AI assistant",
            "body": (f"Hi,\n\nSorry about that! {owner_name()} rolled back what their AI assistant "
                     f"did recently. Here is what was fixed for you:\n\n" + "\n".join(items)
                     + "\n\nNo action is needed from you."),
        })
    return notes


def send_rollback_notices(fixes: list[tuple[ActionRecord, UndoResult]]) -> list[dict]:
    sent = []
    for n in rollback_notices(fixes):
        try:
            _send_now([n["to"]], n["subject"], n["body"])
            sent.append(n)
        except Exception:
            continue
    return sent


# ---------- receipts for emails that haven't gone out yet ----------
# The agent's emails can be held for a few seconds, or wait for the owner's approval
# when they look risky (Visista's blast radius). A receipt saying "the AI emailed you"
# must not arrive before the email, or at all if the owner denies it. So receipts for
# those emails wait here until the email is really sent.

WAITING_TABLE = """
CREATE TABLE IF NOT EXISTS waiting_receipts (
    action_id  TEXT PRIMARY KEY,
    since      TEXT NOT NULL
);
"""
NEVER_SENT = ("stopped", "expired")


def can_track_emails() -> bool:
    """True if email_tools can say whether a held email has gone out yet."""
    return callable(getattr(email_tools, "email_status", None))


def wait_for_send(conn, action_id: str) -> None:
    conn.executescript(WAITING_TABLE)
    conn.execute("INSERT OR REPLACE INTO waiting_receipts VALUES (?, ?)",
                 (action_id, datetime.now().astimezone().isoformat(timespec="seconds")))
    conn.commit()


def waiting(conn) -> list[str]:
    conn.executescript(WAITING_TABLE)
    return [r[0] for r in conn.execute("SELECT action_id FROM waiting_receipts ORDER BY since")]


def send_due_receipts(conn) -> dict[str, list[str]]:
    """Send receipts for waiting emails that have now gone out; drop the ones that never
    will (stopped by an undo, denied or expired). Never raises."""
    done: dict[str, list[str]] = {"sent": [], "dropped": []}
    for action_id in waiting(conn):
        try:
            action = db.get_action(conn, action_id)
            status = email_tools.email_status(action.target_id) if action else None
        except Exception:
            continue                       # try again next time
        if status == "sent":
            outcome = "sent"
        elif action is None or status is None or status in NEVER_SENT:
            outcome = "dropped"
        else:
            continue                       # still held or waiting for approval
        # Claim the row before sending. Claude Desktop can run more than one copy of the
        # server, each with its own sender loop; only the copy whose delete removed the
        # row sends, so everyone gets each receipt once.
        claimed = conn.execute("DELETE FROM waiting_receipts WHERE action_id = ?",
                               (action_id,)).rowcount == 1
        conn.commit()
        if not claimed:
            continue                       # another copy got there first
        if outcome == "sent":
            deliver_receipts(action)
        done[outcome].append(action_id)
    return done