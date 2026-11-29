"""OWNER: Aryan. Tests for ui_theme.py: labels can't inject anything, and the styles
never hide the sidebar or the button that reopens it."""
import re

import pytest

import ui_theme as ui
from repair.blast_radius import TIERS as BLAST_TIERS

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
