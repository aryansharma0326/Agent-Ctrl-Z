"""OWNER: Varuni. The demo stories can be moved to the coming days for live demos."""
from datetime import date, datetime

from fake_data.sample_data import SCENARIOS
from fake_data.seed import seed, upcoming
from shared import db


def all_times(scenarios):
    for s in scenarios:
        for e in s["events"] + s["later_changes"]:
            yield e["start"], e["end"]
        for k in ("start", "end"):
            if k in s["agent_does"].get("changes", {}):
                yield s["agent_does"]["changes"][k], s["agent_does"]["changes"][k]


def test_upcoming_moves_every_story_after_today_by_whole_weeks():
    moved = upcoming(SCENARIOS, today=date(2026, 11, 29))
    pairs = list(zip(all_times(SCENARIOS), all_times(moved)))
    for (old, _), (new, _) in pairs:
        o, n = datetime.fromisoformat(old), datetime.fromisoformat(new)
        assert (n - o).days % 7 == 0 and n.weekday() == o.weekday() and n.time() == o.time()
        assert n.date() > date(2026, 11, 29)
        assert len(new) == len(old)                     # same format, zone kept if present
    assert SCENARIOS[0]["events"][0]["start"].startswith("2026-11-20")   # original untouched


def test_upcoming_leaves_future_stories_alone():
    assert upcoming(SCENARIOS, today=date(2026, 1, 1)) == SCENARIOS


def test_seed_uses_the_moved_stories(tmp_path, monkeypatch):
    from fake_data import fake_google as g
    monkeypatch.setattr(g, "STATE_PATH", tmp_path / "fake.json")
    recs = seed(db.connect(tmp_path / "u.db"), upcoming(SCENARIOS, today=date(2026, 11, 29)))
    demo = next(r for r in recs if r.target_id == "evt_demo")
    assert demo.before["start"] >= "2026-11-30"
