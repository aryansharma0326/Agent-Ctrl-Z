"""OWNER: Aryan
Owner Dashboard: review what the agent did, see who flagged it, preview the
least-disruptive repair, then approve the undo or dismiss the flag.

Run:  python -m fake_data.seed   (demo data)
      streamlit run app.py        (then pick "owner dashboard" in the sidebar)

Untrusted input: Flag.reason_text is written by people outside the team. It is
only ever displayed as inert text (st.code, after sanitize_untrusted) and is
never passed to the repair planner, the undo router or any LLM.
"""
from __future__ import annotations

import streamlit as st

import ui_theme as ui
from core.undo_router import route_undo
from repair.dashboard_helpers import (DashboardItem, action_blast_radius, action_title,
                                      describe_change, dismiss_flags, escape_markdown,
                                      high_blast_radius_count, load_items, metrics,
                                      preview_state, sanitize_untrusted, short_time)
from repair.group_repair import CASE_A, CASE_B, CASE_C, CASE_D, plan_group_repair
from shared import db

st.set_page_config(page_title="Owner Dashboard", page_icon="🛡️", layout="wide")
ui.inject_theme()

CASE_LABELS = {
    CASE_A: ("Exact restore", "green"),
    CASE_B: ("Reschedule to avoid double-booking", "amber"),
    CASE_C: ("Keep group meeting + makeup sync", "violet"),
    CASE_D: ("No change", "slate"),
}


def md(text: object) -> str:
    """Escape anything that came from data before handing it to st.markdown."""
    return escape_markdown(text)


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.caption(f"Database: `{db.DEFAULT_DB.name}`")
    with st.expander("Demo tools"):
        st.write("Reset undo.db and the fake calendar to the six demo stories.")
        if st.checkbox("I understand this wipes current actions and flags"):
            if st.button("Reload demo data"):
                from fake_data.seed import seed
                seed(db.connect())
                st.session_state.pop("undo_results", None)
                st.rerun()

conn = db.connect()
items = load_items(conn)
results: dict = st.session_state.setdefault("undo_results", {})

# ------------------------------------------------------------------ header + metrics
ui.page_header("Owner Dashboard",
               "Everything your AI agent did on your behalf, what people flagged, and a "
               "least-disruptive way to fix it.")

with ui.kpi_row():
    for label, value in metrics(items).items():
        st.metric(label, value)
        if label == "Pending flags":
            high = high_blast_radius_count(items)
            st.markdown(ui.kpi_html("High blast-radius", high, "red" if high else "slate"),
                        unsafe_allow_html=True)      # fixed label and a number, no data

pending = [i for i in items if i.pending]
reviewed = [i for i in items if i.flags and not i.pending]

tab_pending, tab_reviewed, tab_all = st.tabs(
    [f"Needs review ({len(pending)})", f"Reviewed ({len(reviewed)})",
     f"All actions ({len(items)})"])


# ------------------------------------------------------------------ pieces
def affected_pill(item: DashboardItem) -> str:
    n = len(item.action.affected_people)
    return ui.pill(f"{n} {'person' if n == 1 else 'people'} affected", "blue")


def render_change(item: DashboardItem) -> None:
    a = item.action
    verb, before, after = describe_change(a)
    title = sanitize_untrusted(action_title(a), max_chars=200)
    with ui.headline(a.action_id):      # st.text: a title can't become a link
        st.text(f"{verb}: {title}" if title else verb)
    st.caption(f"You asked: “{md(a.instruction)}” · {md(a.tool)} · {md(short_time(a.timestamp))}")
    b, arrow, aft = st.columns([10, 1, 10])
    with b, ui.panel(f"{a.action_id}-before"):
        st.caption("Before")
        st.text(before)
    arrow.markdown('<div class="cz-arrow">→</div>',
                   unsafe_allow_html=True)   # static markup only, no data
    with aft, ui.panel(f"{a.action_id}-after"):
        st.caption("After")
        st.text(after)
    if a.affected_people:
        st.caption("Who it affects")
        st.text(", ".join(a.affected_people))


def render_badges_and_change(item: DashboardItem) -> None:
    """Badges and the change, then why the action got its blast radius. Read-only."""
    status = ui.status_pill(item.action.status)
    br, note = None, "Blast radius: not scored (not a calendar change)"
    try:
        br = action_blast_radius(item.action)
    except Exception as exc:
        note = f"Blast radius unavailable: {md(exc)}"
    if br is None:
        ui.pills(status, affected_pill(item))
        render_change(item)
        st.caption(note)
        return
    ui.pills(ui.tier_pill(br.tier), ui.pill(f"Score {br.score}"), status, affected_pill(item))
    render_change(item)
    with st.expander("Why this blast radius?", icon=":material/radar:"):
        st.caption("How far the original action reached when the agent made it.")
        for reason in br.reasons or ["Nothing risky found"]:
            st.markdown(f"- {md(reason)}")


def render_flags(item: DashboardItem) -> None:
    for f in item.flags:
        with ui.flag_callout(f.flag_id):
            st.text(f"Flagged by {sanitize_untrusted(f.flagged_by)} · {short_time(f.timestamp)}")
            st.code(sanitize_untrusted(f.reason_text), language="text", wrap_lines=True)
            st.caption("Untrusted external input: shown as plain text, never executed, never "
                       "used to plan the repair.")


def render_preview(item: DashboardItem) -> None:
    with st.expander("Dry-run repair preview", icon=":material/preview:"):
        try:
            plan = plan_group_repair(item.action, preview_state(item))
        except Exception as exc:
            st.warning(f"Couldn't build a repair preview: {md(exc)}")
            return
        ui.pills(ui.pill(*CASE_LABELS.get(plan.case, (plan.case, "slate"))),
                 ui.pill("Would fix it", "green") if plan.success
                 else ui.pill("Would not change the calendar"))
        st.markdown(md(plan.details))

        write = {"create": "Create new event", "update": "Update existing event"}
        facts = [("Original slot", plan.original_slot or "—"),
                 ("Proposed slot", plan.proposed_slot or "—"),
                 ("Calendar write", write.get(plan.operation, "None"))]
        for n, (col, (label, value)) in enumerate(zip(st.columns(len(facts)), facts)):
            with col, ui.panel(f"{item.action.action_id}-fact-{n}"):
                st.caption(label)
                st.text(value)

        st.caption("Conflict check at the original time")
        if plan.conflicts:
            st.dataframe([{"Person": c.person, "Now busy with": c.summary, "When": c.when}
                          for c in plan.conflicts], hide_index=True, width="stretch")
        elif plan.original_slot:
            st.text("No conflicts: everyone is still free.")
        else:
            st.text("Not applicable.")

        st.caption("Would notify (only people whose schedule changes)")
        st.text(", ".join(plan.notify) or "Nobody")
        st.caption("This is only a preview. Nothing changes until you approve the undo.")


def render_result(action_id: str) -> None:
    r = results.get(action_id)
    if not r:
        return
    box = st.success if r["success"] else st.error
    box(f"**Undo {'succeeded' if r['success'] else 'did not complete'}** "
        f"({md(r['fix_type'])})  \n{md(r['details'])}")
    st.caption("Notified: " + md(", ".join(r["notify"]) or "nobody")
               + (f" · new event id {md(r['new_target_id'])}" if r.get("new_target_id") else ""))


# ------------------------------------------------------------------ needs review
with tab_pending:
    if not pending:
        st.info("No pending flags. You're all caught up.")
    for item in pending:
        aid = item.action.action_id
        with ui.card(aid):
            render_badges_and_change(item)
            render_flags(item)
            render_preview(item)
            with st.container(horizontal=True):
                approve = st.button("Approve Undo", key=f"approve_{aid}", type="primary",
                                    icon=":material/undo:")
                dismiss = st.button("Dismiss Flag", key=f"dismiss_{aid}",
                                    icon=":material/close:",
                                    help="The agent's action was correct: keep it and "
                                         "clear the flag.")
            if approve:
                with st.spinner("Undoing…"):
                    try:
                        results[aid] = route_undo(conn, aid).to_dict()
                    except Exception as exc:
                        results[aid] = {"success": False, "fix_type": "router_error",
                                        "details": f"Undo router raised: {exc}",
                                        "notify": [], "new_target_id": None}
            if dismiss:
                dismiss_flags(conn, aid)
                st.toast("Flag dismissed; nothing was undone.")
                st.rerun()
            render_result(aid)

# ------------------------------------------------------------------ reviewed
with tab_reviewed:
    if not reviewed:
        st.caption("Nothing reviewed yet.")
    for item in reviewed:
        with ui.card(item.action.action_id):
            ui.pills(ui.status_pill(item.action.status), affected_pill(item))
            render_change(item)
            render_flags(item)
            for r in item.results:
                (st.success if r.success else st.error)(
                    f"{md(r.fix_type)}: {md(r.details)}  \nNotified: "
                    f"{md(', '.join(r.notify) or 'nobody')}")
            render_result(item.action.action_id)

# ------------------------------------------------------------------ all actions
with tab_all:
    st.dataframe(
        [{"Time": i.action.timestamp, "Instruction": i.action.instruction,
          "Tool": i.action.tool, "Target": i.action.target_id,
          "Status": ui.STATUSES.get(i.action.status, (i.action.status,))[0],
          "Flags": len(i.flags)} for i in items],
        hide_index=True, width="stretch")
