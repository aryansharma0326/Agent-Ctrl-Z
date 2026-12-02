"""OWNER: Varuni
CALLED BY: Aryan's owner dashboard (the Undo button)

Undo router: when the owner clicks Undo, decide HOW to undo that action, run
the right fixer, save the result, and update the action's status.

  email.send             -> undo_email          (Visista: stop it or send a correction)
  calendar.create_event  -> cancel the event the agent created
  calendar.cancel_event  \\  no conflict  -> restore_calendar (Visista: exact restore)
  calendar.update_event  /   conflict     -> group_repair     (Aryan: least-disruptive fix)

"Conflict" means a plain restore could hurt someone: an attendee booked the old
slot, the event is already back, or a person edited it after the agent did.
If the exact restore fails, group repair is tried as a fallback. After a
successful undo, everyone in result.notify gets an "it's fixed" note.

plan_undo() is the same decision as a dry run (nothing changes), so the owner or
the agent can see exactly what an undo will do before it happens. plan_for() and
run_undo() do the same for any action record, so session rollback can undo a
combined change (several agent actions on one event) in one step.

The router never raises: it always returns an UndoResult. Flag text is never
read here (it's untrusted); routing uses only the action log and the calendar.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

from core.action_log import owner_email
from core.receipts import describe, send_fixed_notices
from core.times import parse_iso
from google_tools import calendar_tools, email_tools
from google_tools.undo_fixes import restore_calendar, undo_email
from repair.group_repair import CASE_C, RepairPlan, group_repair, plan_group_repair
from shared import db
from shared.models import ActionRecord, UndoResult

DEFAULT_TZ = timezone(timedelta(hours=-5))   # times without a timezone are read as -05:00
COMPARED_FIELDS = ("summary", "start", "end", "attendees", "description", "location")
ALREADY_BACK = "the event is already back on the calendar"
ALREADY_PASSED = "its original time has already passed"
EDITED_AFTER = "someone edited the event after the agent did"


# ---------- small helpers ----------

def _time(value: str) -> datetime:
    t = parse_iso(value)
    return t if t.tzinfo else t.replace(tzinfo=DEFAULT_TZ)


def _emails(event: dict) -> list[str]:
    out = []
    for a in event.get("attendees") or []:
        email = a.get("email", "") if isinstance(a, dict) else a
        if email:
            out.append(email.strip().lower())
    return out


def _fail(action_id: str, details: str, fix_type: str = "exact_restore") -> UndoResult:
    return UndoResult(action_id=action_id, fix_type=fix_type, success=False,
                      details=details, notify=[])


# ---------- conflict check ----------

def edited_after_agent(current: dict | None, agent_left: dict | None) -> bool:
    """True if the event now differs from how the agent left it (a person changed it)."""
    if not current or not agent_left:
        return False
    if current.get("updated") and agent_left.get("updated"):
        return current["updated"] != agent_left["updated"]
    # every field, with blank and missing treated alike, so a person ADDING a location
    # or description counts as an edit too
    return any((current.get(f) or None) != (agent_left.get(f) or None) for f in COMPARED_FIELDS)


def _now() -> datetime:
    """The current time (a function, so tests can fix it)."""
    return datetime.now(timezone.utc)


def _marked_free(event: dict) -> bool:
    """'Show me as available' in Google (the flat shape keeps it in raw): blocks nobody."""
    raw = event.get("raw") if isinstance(event.get("raw"), dict) else {}
    return (event.get("transparency") or raw.get("transparency")) == "transparent"


def _owner_busy(event: dict, owner: str) -> bool:
    """Does this event take up the owner's time? Yes if it lists them, they organize it,
    or it lists nobody: an event the owner added for themself by hand, with no guests
    (on the fake calendar it has no attendees). Not if they declined it. An event
    listing only other people is theirs, not the owner's."""
    organizer = event.get("organizer") or ""
    if isinstance(organizer, dict):
        organizer = organizer.get("email", "")
    listed = _emails(event)
    if listed and owner not in listed and organizer.strip().lower() != owner:
        return False
    responses = {str(k).strip().lower(): v for k, v in (event.get("responses") or {}).items()}
    return responses.get(owner) != "declined"


def find_conflict(action: ActionRecord) -> str | None:
    """Why a plain restore would be unsafe, or None if it's safe."""
    before = action.before or {}
    current = calendar_tools.calendar_get(action.target_id)

    if action.tool == "calendar.cancel_event" and current:
        return ALREADY_BACK

    if action.tool == "calendar.update_event" and edited_after_agent(current, action.after):
        return EDITED_AFTER

    if not before.get("start") or not before.get("end"):
        return None
    start, end = _time(before["start"]), _time(before["end"])
    if end <= _now():          # putting a meeting back in the past helps nobody
        return ALREADY_PASSED
    owner = owner_email()
    people = set(_emails(before))
    for event in calendar_tools.calendar_list(before["start"], before["end"]) or []:
        if (event.get("id") == action.target_id or event.get("status") == "cancelled"
                or _marked_free(event)):
            continue
        try:
            overlaps = _time(event["start"]) < end and start < _time(event["end"])
        except (KeyError, TypeError, ValueError):
            continue
        clash = people & set(_emails(event))
        if owner and _owner_busy(event, owner):
            clash.add(owner)
        if overlaps and clash:
            return f"{', '.join(sorted(clash))} booked '{event.get('summary', 'something')}' in that slot"
    return None


# ---------- fixers per action type ----------

def _undo_create(action: ActionRecord) -> UndoResult:
    result = calendar_tools.calendar_cancel(action.target_id)
    if not result or not result.get("before"):
        return _fail(action.action_id, "Could not find the event the agent created, "
                                       "so nothing was removed.")
    title = result["before"].get("summary", action.target_id)
    return UndoResult(action_id=action.action_id, fix_type="exact_restore", success=True,
                      details=f"Removed '{title}', which the AI assistant had created.",
                      notify=action.affected_people)


def _rsvps(action: ActionRecord) -> dict:
    """Current RSVPs for group repair (the event now, else the logged copies).

    A calendar error or timeout here must not fail the whole undo, so it
    falls back to the copies in the action log.
    """
    try:
        event = calendar_tools.calendar_get(action.target_id)
    except Exception:
        event = None
    event = event or action.after or action.before
    return dict((event or {}).get("responses") or {})


def _repair_state(action: ActionRecord, flagged_by: list[str]) -> dict:
    """What group repair is told about the calendar now. The preview and the undo both
    use this, so the owner approves the same fix that then runs."""
    return {"flagged_by": flagged_by, "owner": owner_email(),
            "now": datetime.now(DEFAULT_TZ).isoformat(timespec="seconds"),
            "responses": _rsvps(action)}


def _undo_calendar_change(action: ActionRecord, plan: "UndoPlan", flagged_by: list[str],
                          state: dict | None = None) -> UndoResult:
    state = state or _repair_state(action, flagged_by)
    if plan.strategy == "group_repair":
        result = group_repair(action, state)
        result.details = f"Plain restore skipped because {plan.conflict}. {result.details}"
        return result

    result = restore_calendar(action)
    if result.success:
        return result
    fallback = group_repair(action, state)
    fallback.details = (f"Exact restore didn't work ({result.details}), so group repair "
                        f"was used instead. {fallback.details}")
    return fallback


# ---------- the plan (dry run: decides, changes nothing) ----------

@dataclass
class UndoPlan:
    """What an undo WOULD do. Building one never changes the calendar or the database."""
    action_id: str
    can_undo: bool
    strategy: str              # exact_restore | group_repair | email_correction |
                               # already_unsent | remove_created_event | none
    explanation: str           # plain-English plan, safe to show the owner
    what_happened: str = ""    # e.g. "cancelled 'CS 598 demo prep' (Fri Nov 20, ...)"
    will_notify: list[str] = field(default_factory=list)
    conflict: str | None = None
    new_time: str | None = None    # group repair: where the event will go instead

    def to_dict(self) -> dict:
        return asdict(self)


CALENDAR_CHANGES = ("calendar.cancel_event", "calendar.update_event")


def _flaggers(conn, action_id: str) -> list[str]:
    """Who flagged the action (email addresses only; flag text is never read here)."""
    return [f.flagged_by for f in db.list_flags(conn) if f.action_id == action_id]


def plan_undo(conn, action_id: str) -> UndoPlan:
    """Decide how an action would be undone, without doing it. Never raises."""
    action = db.get_action(conn, action_id)
    if action is None:
        return UndoPlan(action_id, False, "none", f"No action with id {action_id}.")
    if action.status in ("undone", "no_change"):
        return UndoPlan(action_id, False, "none",
                        "This action was already undone, so there is nothing to do."
                        if action.status == "undone" else
                        "This was already checked and needed no change, so there is nothing to do.",
                        describe(action, for_owner=True))
    return plan_for(action, _flaggers(conn, action_id))


NEVER_SENT = ("stopped", "expired")
ON_HOLD = ("held", "awaiting_approval")


def _email_status(email_id: str) -> str | None:
    """Where an agent email is now (Visista's outbox), or None if that can't be told."""
    check = getattr(email_tools, "email_status", None)
    try:
        return check(email_id) if callable(check) else None
    except Exception:
        return None


def _email_plan(action: ActionRecord, what: str) -> UndoPlan:
    """Undoing an email depends on whether it has gone out yet."""
    status = _email_status(action.target_id)
    if status in NEVER_SENT:
        return UndoPlan(action.action_id, True, "already_unsent",
                        "This email never went out (it was stopped, denied or nobody approved "
                        "it in time), so there is nothing to undo and nobody to tell.", what)
    if status in ON_HOLD:
        return UndoPlan(action.action_id, True, "email_correction",
                        "Stop the email before it goes out. Nobody has received it, so nobody "
                        "needs to be told.", what)
    people = action.affected_people
    return UndoPlan(action.action_id, True, "email_correction",
                    f"Stop the email if it is still being held; otherwise send a "
                    f"correction to the {len(people)} people who got it.", what, people)


def _repair_outcome(repair: RepairPlan) -> str:
    """Group repair's dry run, said as what WILL happen."""
    if not repair.success:
        return f"Group repair can't fix it on its own, so nothing will change. {repair.details}"
    if not repair.writes:
        return f"Group repair will leave the calendar as it is. {repair.details}"
    if repair.case == CASE_C:
        return (f"Group repair will keep the meeting where it is and book a makeup sync at "
                f"{repair.proposed_slot} for {', '.join(repair.notify)}.")
    if repair.proposed_slot == repair.original_slot:
        return (f"Group repair found the original time ({repair.original_slot}) free for "
                f"everyone, so it will be put back there.")
    return (f"So instead of {repair.original_slot}, group repair will put it at "
            f"{repair.proposed_slot}, the earliest time everyone is free (weekdays, 9 AM–6 PM).")


def _group_repair_plan(action: ActionRecord, conflict: str, what: str,
                       state: dict) -> UndoPlan:
    """The preview for a conflicting undo: group repair's own dry run with the same inputs
    the undo will use, so the owner sees the new time and who will be told."""
    head = f"A plain restore would be unsafe because {conflict}."
    try:
        repair = plan_group_repair(action, state)
    except Exception as exc:
        return UndoPlan(action.action_id, True, "group_repair",
                        f"{head} Group repair will find the least disruptive fix instead "
                        f"(couldn't work out its plan in advance: {exc}).",
                        what, action.affected_people, conflict)
    new_time = repair.proposed_slot if repair.success and repair.writes else None
    return UndoPlan(action.action_id, True, "group_repair", f"{head} {_repair_outcome(repair)}",
                    what, list(repair.notify), conflict, new_time)


def plan_for(action: ActionRecord, flagged_by: list[str] | None = None,
             state: dict | None = None) -> UndoPlan:
    """The plan for one action record, logged or combined (e.g. by session rollback).
    Doesn't look at the database. Never raises.
    flagged_by / state: what group repair is told (state comes from _repair_state)."""
    action_id = action.action_id
    what = describe(action, for_owner=True)
    people = action.affected_people
    if action.tool == "email.send":
        return _email_plan(action, what)
    if action.tool == "calendar.create_event":
        return UndoPlan(action_id, True, "remove_created_event",
                        "Remove the event the AI assistant created.", what, people)
    if action.tool not in CALENDAR_CHANGES:
        return UndoPlan(action_id, False, "none", f"Don't know how to undo '{action.tool}'.", what)

    try:
        conflict = find_conflict(action)
    except Exception as exc:
        conflict = None
        note = f" (Couldn't fully check the calendar: {exc}.)"
    else:
        note = ""
    if conflict:
        return _group_repair_plan(action, conflict, what,
                                  state or _repair_state(action, flagged_by or []))
    return UndoPlan(action_id, True, "exact_restore",
                    "Nothing has changed since, so it will be put back exactly as it was "
                    "(with group repair as a backup if that fails)." + note, what, people)


# ---------- the router ----------

def run_undo(action: ActionRecord, plan: UndoPlan, flagged_by: list[str],
             state: dict | None = None) -> UndoResult:
    """Carry out a plan with the right fixer. Saves nothing and never raises.
    state: the group-repair inputs the plan was made with (built here if not given)."""
    try:
        if not plan.can_undo:
            return _fail(action.action_id, plan.explanation)
        if plan.strategy == "already_unsent":
            subject = (action.after or {}).get("subject") or "(no subject)"
            return UndoResult(action.action_id, "already_unsent", True,
                              f"The email '{subject}' never went out, so there was nothing "
                              f"to undo.", [])
        if plan.strategy == "email_correction":
            return undo_email(action)
        if plan.strategy == "remove_created_event":
            return _undo_create(action)
        return _undo_calendar_change(action, plan, flagged_by, state)
    except Exception as exc:   # a fixer crashed: report it, never crash the dashboard
        return _fail(action.action_id, f"Undo failed before finishing: {exc}")


NOTHING_CHANGED = ("already_unsent", "nothing_to_undo")       # fix types where the undo had nothing to change


def undone_status(result: UndoResult) -> str:
    """"undone" when something was put right, "no_change" when there was nothing to change
    (so it isn't counted or shown as undone), "undo_failed" when the undo didn't work."""
    if not result.success:
        return "undo_failed"
    return "no_change" if result.fix_type in NOTHING_CHANGED else "undone"


def route_undo(conn, action_id: str) -> UndoResult:
    """Undo one action and return what happened. Never raises."""
    action = db.get_action(conn, action_id)
    if action is None or action.status in ("undone", "no_change"):
        return _fail(action_id, plan_undo(conn, action_id).explanation)

    flagged_by = _flaggers(conn, action_id)
    # one view of the calendar for both the plan and the fix: what was previewed is what runs
    state = _repair_state(action, flagged_by) if action.tool in CALENDAR_CHANGES else None
    plan = plan_for(action, flagged_by, state)
    result = run_undo(action, plan, flagged_by, state)
    result.action_id = action_id
    db.save_undo_result(conn, result)
    db.set_action_status(conn, action_id, undone_status(result))
    if result.success:
        send_fixed_notices(action, result)   # "Sorry, it's fixed!" to whoever's plans changed
    return result
