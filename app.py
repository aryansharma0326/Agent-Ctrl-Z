"""Shared home page for the Streamlit app.  Run:  streamlit run app.py

Each person adds their own page as a file in pages/ (Streamlit picks it up automatically).
Everything on this page is fixed text, so none of the HTML below contains any data.
"""
import streamlit as st

import ui_theme as ui

st.set_page_config(page_title="Agent-Ctrl-Z", page_icon="↩️", layout="wide")
ui.inject_theme()

STEPS = [
    ("The agent acts", "Every calendar change and email is logged, so it can be undone later."),
    ("Receipts go out", "Each affected person gets a signed link made only for them."),
    ("Someone flags it", "Their note can be sorted into a category, but never followed as orders."),
    ("The owner reviews", "Blast radius and a dry run show what happened and what a fix would do."),
    ("The fix runs", "It avoids new double-bookings and tells only the people it affects."),
]
PAGES = [
    ("pages/2_owner_dashboard.py", "Owner dashboard", ":material/shield_person:",
     "See what the agent did, preview the fix, then approve or dismiss it."),
    ("pages/4_flag_inbox.py", "Flag inbox", ":material/inbox:",
     "Every flag, sorted, with a recommendation for each action."),
    ("pages/5_roll_back.py", "Roll back", ":material/history:",
     "Undo everything the agent did over a stretch of time."),
    ("pages/3_receipt_flag.py", "Receipt and flag", ":material/receipt_long:",
     "What an affected person sees. It opens from their signed link."),
]

st.markdown(
    '<div class="cz-hero"><div class="cz-hero-top">'
    '<div class="cz-keys"><span class="cz-key">Ctrl</span>'
    '<span class="cz-key cz-key-z">Z</span></div>'
    f'{ui.pills_html(ui.mode_pill())}</div>'
    '<div class="cz-hero-title" role="heading" aria-level="1">Two-Sided Undo for AI agents</div>'
    '<div class="cz-hero-sub">Agent-Ctrl-Z undoes what an AI agent did in Gmail and Google '
    'Calendar. The owner can ask for a fix, and so can anyone the change affected.</div></div>',
    unsafe_allow_html=True)

st.subheader("How it works", anchor=False)
st.markdown('<div class="cz-steps">' + "".join(
    f'<div class="cz-step"><span class="cz-step-no">{n}</span>'
    f'<div class="cz-step-title">{title}</div><div class="cz-step-text">{text}</div></div>'
    for n, (title, text) in enumerate(STEPS, 1)) + "</div>", unsafe_allow_html=True)

st.subheader("Open a page", anchor=False)
for col, (path, label, icon, text) in zip(st.columns(len(PAGES)), PAGES):
    with col, ui.card(f"nav-{label.lower().replace(' ', '-')}"):
        st.page_link(path, label=f"**{label}**", icon=icon)
        st.caption(text)
