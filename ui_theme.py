"""OWNER: Aryan
Shared look for every Streamlit page: colours, KPI cards, pill badges, cards.

Use it like this, right after st.set_page_config():

    import ui_theme as ui
    ui.inject_theme()
    ui.page_header("Owner Dashboard", "What your agent did, and how to fix it.")
    with ui.card(action_id):
        ui.pills(ui.tier_pill("ask_owner"), ui.status_pill("flagged"))
        st.text(untrusted_text)

Safety rule: data never goes into raw HTML. The HTML helpers here (pill, kpi_html) are
for our own fixed labels and numbers, and still escape whatever they are given. Flag
text, event titles, instructions and emails stay in Streamlit's own elements (st.text,
st.code, or st.markdown with escape_markdown and no HTML). card(), panel() and
flag_callout() only style the container around those elements.

Sidebar rule: the button that reopens a collapsed sidebar lives inside Streamlit's
header, so nothing here hides, moves or covers the header, toolbar or sidebar.

Light and dark: each colour is light-dark(light value, dark value), which follows
whichever Streamlit theme the viewer picked. .streamlit/config.toml sets the same
palette for the parts CSS can't reach, such as tables.
"""
from __future__ import annotations

import streamlit as st

from google_tools.backend import using_real_google
from repair.blast_radius import ACT_NOW, ASK_OWNER, HOLD_BRIEFLY
from repair.dashboard_helpers import sanitize_untrusted

ACCENT = "#F97316"
TONES = ("green", "amber", "red", "blue", "violet", "slate", "accent")

TIERS = {
    ACT_NOW: ("Low blast radius · act now", "green"),
    HOLD_BRIEFLY: ("Medium blast radius · 60 s hold", "amber"),
    ASK_OWNER: ("High blast radius · ask owner", "red"),
}
STATUSES = {
    "done": ("Done", "slate"),
    "flagged": ("Flagged", "accent"),
    "undone": ("Undone", "green"),
    "undo_failed": ("Undo failed", "red"),
}

CSS = """
:root {
  --cz-accent: #F97316;
  --cz-accent-hover: #FB8A3C;
  --cz-on-accent: #1A0E05;
  --cz-text: light-dark(#0F172A, #F1F5F9);
  --cz-muted: light-dark(#475569, #A9B6CA);
  --cz-card: light-dark(#FFFFFF, #1A2438);
  --cz-inset: light-dark(#F1F5F9, #111A2B);
  --cz-border: light-dark(#DCE3EC, #2E3B52);
  --cz-border-strong: light-dark(#94A3B8, #64748B);
  --cz-shadow: 0 1px 2px light-dark(rgba(15,23,42,.06), rgba(0,0,0,.30)),
               0 6px 18px light-dark(rgba(15,23,42,.06), rgba(0,0,0,.22));
  --cz-radius: 14px;
}

/* page: clear of Streamlit's 60px header */
[data-testid="stMainBlockContainer"] { padding-top: 4.75rem; padding-bottom: 4rem; }
[data-testid="stMain"] h1 { font-weight: 700; letter-spacing: -.02em; text-wrap: balance; }

/* Streamlit pulls the next element up 1rem after markdown, which makes our blocks and
   titles overlap whatever follows them */
[data-testid="stMarkdownContainer"]:has(> [class^="cz-"]),
[class*="st-key-cz-header"] [data-testid="stHeading"] [data-testid="stMarkdownContainer"] {
  margin-bottom: 0; }

/* Streamlit fades captions to 60%; use our readable muted colour instead */
[data-testid="stMain"] [data-testid="stCaptionContainer"],
[data-testid="stMain"] [data-testid="stCaptionContainer"] p {
  color: var(--cz-muted); opacity: 1; }

/* page header */
[class*="st-key-cz-header"] { gap: .35rem; padding-bottom: .5rem; }
[class*="st-key-cz-header"] h1 { font-size: 2.1rem; padding: 0; }
[class*="st-key-cz-header"] [data-testid="stCaptionContainer"] p {
  font-size: 1rem; line-height: 1.5; max-width: 68ch; color: var(--cz-muted); }

/* pill badges */
.cz-pills { display: flex; flex-wrap: wrap; gap: .4rem; align-items: center; }
.cz-pill {
  --tone: #94A3B8; --ink: light-dark(#334155, #CBD5E1);
  display: inline-flex; align-items: center; gap: .4rem; padding: .16rem .65rem;
  border-radius: 999px; font-size: .8rem; font-weight: 600; line-height: 1.5;
  color: var(--ink); background: color-mix(in srgb, var(--tone) 15%, transparent);
  border: 1px solid color-mix(in srgb, var(--tone) 45%, transparent); }
.cz-pill::before { content: ""; flex: none; width: .45rem; height: .45rem;
  border-radius: 50%; background: var(--tone); }
.cz-pill.cz-green  { --tone: #22C55E; --ink: light-dark(#14532D, #86EFAC); }
.cz-pill.cz-amber  { --tone: #EAB308; --ink: light-dark(#713F12, #FDE047); }
.cz-pill.cz-red    { --tone: #EF4444; --ink: light-dark(#991B1B, #FCA5A5); }
.cz-pill.cz-blue   { --tone: #3B82F6; --ink: light-dark(#1E40AF, #93C5FD); }
.cz-pill.cz-violet { --tone: #8B5CF6; --ink: light-dark(#5B21B6, #C4B5FD); }
.cz-pill.cz-accent { --tone: #F97316; --ink: light-dark(#9A3412, #FDBA74); }

/* KPI cards: st.metric and kpi_html share one look */
[class*="st-key-cz-kpis"] {
  display: grid; gap: .85rem;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 9.5rem), 1fr)); }
[class*="st-key-cz-kpis"] > * { width: 100%; min-width: 0; }
[class*="st-key-cz-kpis"] [data-testid="stMetric"], .cz-kpi {
  box-sizing: border-box; min-height: 6.5rem; padding: .9rem 1.1rem;
  background: var(--cz-card); border: 1px solid var(--cz-border);
  border-radius: var(--cz-radius); box-shadow: var(--cz-shadow); }
[class*="st-key-cz-kpis"] [data-testid="stMetricLabel"],
[class*="st-key-cz-kpis"] [data-testid="stMetricLabel"] p, .cz-kpi-label {
  font-size: .85rem; font-weight: 500; line-height: 1.5; color: var(--cz-muted); }
[class*="st-key-cz-kpis"] [data-testid="stMetricValue"], .cz-kpi-value {
  font-size: 2rem; font-weight: 700; line-height: 1.5; padding: 0;
  color: var(--cz-text); font-variant-numeric: tabular-nums; }
.cz-kpi-label { line-height: 1.5rem; }       /* same height as st.metric's label */
.cz-kpi.cz-red .cz-kpi-value { color: light-dark(#B91C1C, #FCA5A5); }

/* cards, inner panels and the flag callout */
[class*="st-key-cz-card-"] {
  box-sizing: border-box; gap: .8rem; padding: 1.15rem 1.3rem 1.3rem;
  background: var(--cz-card); border: 1px solid var(--cz-border);
  border-radius: var(--cz-radius); box-shadow: var(--cz-shadow); }
[class*="st-key-cz-headline-"] [data-testid="stText"],
[class*="st-key-cz-headline-"] p {
  font-size: 1.15rem; font-weight: 700; line-height: 1.4; overflow-wrap: anywhere; }
[class*="st-key-cz-flag-"] [data-testid="stText"] { font-weight: 600; }
[class*="st-key-cz-panel-"] {
  box-sizing: border-box; height: 100%; gap: .2rem; padding: .7rem .9rem;
  background: var(--cz-inset); border: 1px solid var(--cz-border); border-radius: 10px; }
[data-testid="stLayoutWrapper"]:has(> [class*="st-key-cz-panel-"]),
[data-testid="stLayoutWrapper"]:has(> [class*="st-key-cz-card-nav-"]) { flex: 1 1 auto; }
[class*="st-key-cz-card-nav-"] { height: 100%; }
[class*="st-key-cz-flag-"] {
  box-sizing: border-box; gap: .45rem; padding: .8rem .95rem .95rem; border-radius: 10px;
  background: color-mix(in srgb, var(--cz-accent) 8%, transparent);
  border: 1px solid color-mix(in srgb, var(--cz-accent) 38%, transparent); }
[class*="st-key-cz-flag-"] [data-testid="stCode"] pre { background: var(--cz-inset); }
[class*="st-key-cz-"] [data-testid="stText"] { overflow-wrap: anywhere; white-space: pre-wrap; }
.cz-arrow { text-align: center; padding-top: 1.4rem; font-size: 1.2rem; color: var(--cz-muted); }

/* expanders and forms */
[data-testid="stMain"] [data-testid="stExpander"] details {
  background: var(--cz-inset); border: 1px solid var(--cz-border); border-radius: 10px; }
[data-testid="stMain"] [data-testid="stExpander"] summary { font-weight: 600; }
[data-testid="stMain"] [data-testid="stForm"] {
  background: var(--cz-card); border: 1px solid var(--cz-border);
  border-radius: var(--cz-radius); box-shadow: var(--cz-shadow); }

/* buttons: dark text on orange (6.8:1; white is only 2.8:1), outlined secondary */
[data-testid="stMain"] button[data-testid^="stBaseButton-primary"] {
  background: var(--cz-accent); border: 1px solid var(--cz-accent);
  color: var(--cz-on-accent); font-weight: 700; }
[data-testid="stMain"] button[data-testid^="stBaseButton-primary"]:hover:not(:disabled) {
  background: var(--cz-accent-hover); border-color: var(--cz-accent-hover);
  color: var(--cz-on-accent); }
[data-testid="stMain"] button[data-testid^="stBaseButton-secondary"] {
  background: transparent; border: 1px solid var(--cz-border-strong);
  color: var(--cz-text); font-weight: 600; }
[data-testid="stMain"] button[data-testid^="stBaseButton-secondary"]:hover:not(:disabled) {
  border-color: var(--cz-accent); background: var(--cz-inset); color: var(--cz-text); }
[data-testid="stMain"] button[data-testid^="stBaseButton-"]:disabled { opacity: .5; }
[data-testid="stMain"] button[data-testid^="stBaseButton-"]:focus-visible {
  outline: 2px solid var(--cz-accent); outline-offset: 2px; }

/* home page */
.cz-hero {
  padding: 2rem; border-radius: 18px; color: var(--cz-text);
  border: 1px solid var(--cz-border); box-shadow: var(--cz-shadow);
  background: radial-gradient(34rem 16rem at 92% 0%,
              color-mix(in srgb, var(--cz-accent) 24%, transparent), transparent 70%),
              var(--cz-card); }
.cz-hero-top { display: flex; flex-wrap: wrap; align-items: center;
  justify-content: space-between; gap: 1rem; margin-bottom: 1.1rem; }
.cz-keys { display: flex; align-items: center; gap: .45rem; }
.cz-key {
  padding: .25rem .8rem; border-radius: 9px; font-weight: 700; font-size: 1rem;
  color: var(--cz-text); background: var(--cz-inset);
  border: 1px solid var(--cz-border-strong); border-bottom-width: 4px; }
.cz-key.cz-key-z { color: var(--cz-on-accent); background: var(--cz-accent);
  border-color: light-dark(#C2410C, #C2570F); }
.cz-hero-title { font-size: clamp(1.8rem, 4.5vw, 2.8rem); font-weight: 700;
  line-height: 1.15; letter-spacing: -.025em; text-wrap: balance; }
.cz-hero-sub { margin-top: .6rem; max-width: 62ch; font-size: 1.08rem; line-height: 1.55;
  color: var(--cz-muted); }
.cz-steps { display: grid; gap: .85rem; grid-template-columns: repeat(5, minmax(0, 1fr)); }
.cz-step { padding: 1rem 1.1rem; background: var(--cz-card); color: var(--cz-text);
  border: 1px solid var(--cz-border); border-radius: var(--cz-radius); }
.cz-step-no { display: inline-grid; place-items: center; width: 1.7rem; height: 1.7rem;
  border-radius: 50%; font-size: .85rem; font-weight: 700;
  color: var(--cz-on-accent); background: var(--cz-accent); }
.cz-step-title { margin: .6rem 0 .25rem; font-weight: 700; line-height: 1.3; }
.cz-step-text { font-size: .9rem; line-height: 1.5; color: var(--cz-muted); }
@media (max-width: 1200px) {          /* one list instead of a row with a leftover step */
  .cz-steps { grid-template-columns: minmax(0, 1fr); }
  .cz-step { display: grid; grid-template-columns: auto minmax(0, 1fr); column-gap: .9rem; }
  .cz-step-no { grid-row: span 2; }
  .cz-step-title { margin: 0 0 .15rem; }
}
@media (max-width: 640px) {
  .cz-hero { padding: 1.35rem; }
  [class*="st-key-cz-kpis"] { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  [class*="st-key-cz-kpis"] > :last-child:nth-child(odd) { grid-column: 1 / -1; }
}
"""


# ------------------------------------------------------------------ HTML pieces
def inert(text: object) -> str:
    """Text that can't become HTML or markdown: every ASCII symbol is written as a
    numeric entity (so "<", "*", "[" and "$" only ever show as themselves)."""
    clean = " ".join(sanitize_untrusted(text).split())
    return "".join(ch if ch.isalnum() or ch == " " or ord(ch) > 127 else f"&#{ord(ch)};"
                   for ch in clean)


def _tone(tone: str) -> str:
    return tone if tone in TONES else "slate"


def pill(label: object, tone: str = "slate") -> str:
    """HTML for one badge. Show it with pills()."""
    return f'<span class="cz-pill cz-{_tone(tone)}">{inert(label)}</span>'


def tier_pill(tier: str) -> str:
    return pill(*TIERS.get(tier, (tier, "slate")))


def status_pill(status: str) -> str:
    return pill(*STATUSES.get(status, (status, "slate")))


def mode_pill() -> str:
    """Which calendar and mailbox this app is really connected to."""
    return (pill("Live Google", "green") if using_real_google()
            else pill("Demo mode · fake calendar", "blue"))


def kpi_html(label: object, value: int, tone: str = "slate") -> str:
    """A KPI card that matches st.metric inside kpi_row()."""
    return (f'<div class="cz-kpi cz-{_tone(tone)}"><div class="cz-kpi-label">{inert(label)}'
            f'</div><div class="cz-kpi-value">{int(value)}</div></div>')


# ------------------------------------------------------------------ page pieces
def inject_theme() -> None:
    """Add the styles, plus the mode pill under the sidebar's page list.

    They go in the sidebar so they take no space at the top of the page. They still
    apply when the sidebar is collapsed, because Streamlit keeps its content loaded."""
    st.sidebar.markdown(f"<style>{CSS}</style>{pills_html(mode_pill())}",
                        unsafe_allow_html=True)


def pills_html(*html: str) -> str:
    return f'<div class="cz-pills">{"".join(html)}</div>'


def pills(*html: str) -> None:
    """Show badges made by pill(), tier_pill(), status_pill() or mode_pill()."""
    st.markdown(pills_html(*html), unsafe_allow_html=True)


def page_header(title: str, subtitle: str = "") -> None:
    """The same title block on every page."""
    with st.container(key="cz-header"):
        st.title(title, anchor=False)
        if subtitle:
            st.caption(subtitle)


def kpi_row(key: str = "main"):
    """Container that lays out st.metric and kpi_html() cards in an even, wrapping row."""
    return st.container(key=f"cz-kpis-{key}")


def card(key: object):
    """A raised card. `key` must be unique on the page."""
    return st.container(key=f"cz-card-{key}")


def headline(key: object):
    """Container for a card's one-line summary. Use st.text for titles that came from
    data: markdown turns web and email addresses into links, even escaped ones."""
    return st.container(key=f"cz-headline-{key}")


def panel(key: object):
    """A quieter panel inside a card, e.g. Before and After."""
    return st.container(key=f"cz-panel-{key}")


def flag_callout(key: object):
    """Tinted box around one person's flag. Show their words with st.code or st.text."""
    return st.container(key=f"cz-flag-{key}")
