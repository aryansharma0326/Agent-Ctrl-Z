"""Load every demo story into the fake calendar AND undo.db.

Run:  python -m fake_data.seed

After this, undo.db has one action per story (most of them flagged), and the
fake calendar shows the world right AFTER the agent's mistakes. Handy for
building the dashboard, receipts and undo without running the agent.
Running it again starts fresh.

From the command line the stories are moved forward by whole weeks so they always
happen in the coming days (same weekdays and times): a live demo never shows
meetings that are already in the past. Tests call seed() with the fixed dates.
"""
from __future__ import annotations

import copy
from datetime import date, datetime, timedelta

from fake_data import fake_google as g
from fake_data.sample_data import SCENARIOS
from shared import db
from shared.models import ActionRecord, Flag


TIME_FIELDS = ("start", "end")


def _shift(value: str, by: timedelta) -> str:
    """Move one ISO time string, keeping its exact format (with or without a zone)."""
    moved = datetime.fromisoformat(value) + by
    return moved.isoformat(timespec="minutes") if len(value) <= 16 else moved.isoformat()


def _shift_times(item, by: timedelta):
    if isinstance(item, dict):
        return {k: _shift(v, by) if k in TIME_FIELDS and isinstance(v, str) else _shift_times(v, by)
                for k, v in item.items()}
    if isinstance(item, list):
        return [_shift_times(v, by) for v in item]
    return item


def upcoming(scenarios: list[dict], today: date | None = None) -> list[dict]:
    """The stories moved forward by whole weeks so the earliest starts after today."""
    today = today or date.today()
    starts = [datetime.fromisoformat(e["start"]).date()
              for s in scenarios for e in s["events"] + s["later_changes"]]
    weeks = max(0, (today - min(starts)).days // 7 + 1) if starts else 0
    return _shift_times(copy.deepcopy(scenarios), timedelta(weeks=weeks))


def seed(conn, scenarios: list[dict] | None = None) -> list[ActionRecord]:
    scenarios = scenarios if scenarios is not None else SCENARIOS
    conn.executescript("DELETE FROM undo_results; DELETE FROM flags; DELETE FROM actions;")
    g.reset([e for s in scenarios for e in s["events"]])

    records = []
    for s in scenarios:
        do = s["agent_does"]
        if do["tool"] == "calendar.cancel_event":
            before, after = g.get_event(do["target_id"]), None
            g.delete_event(do["target_id"])
            target = do["target_id"]
        elif do["tool"] == "calendar.update_event":
            before = g.get_event(do["target_id"])
            after = g.update_event(do["target_id"], copy.deepcopy(do["changes"]))
            target = do["target_id"]
        elif do["tool"] == "email.send":
            before = None
            after = g.send_email(do["to"], do["subject"], do["body"])
            target = after["id"]
        else:
            raise ValueError(f"Unknown tool in story {s['key']}: {do['tool']}")

        rec = ActionRecord(tool=do["tool"], target_id=target, before=before, after=after,
                           affected_people=s["affected"], instruction=s["instruction"])
        db.save_action(conn, rec)

        for e in s["later_changes"]:
            g.add_event_as_is(e)

        if s["flag"]:
            db.save_flag(conn, Flag(action_id=rec.action_id, flagged_by=s["flag"]["by"],
                                    reason_text=s["flag"]["reason"]))
            db.set_action_status(conn, rec.action_id, "flagged")
            rec.status = "flagged"
        records.append(rec)
    return records


if __name__ == "__main__":
    recs = seed(db.connect(), upcoming(SCENARIOS))
    print(f"Loaded {len(recs)} stories into undo.db and the fake calendar:")
    for r, s in zip(recs, SCENARIOS):
        print(f"  {r.action_id}  [{r.status:7}]  {s['title']}")
