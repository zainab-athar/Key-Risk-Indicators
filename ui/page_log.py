"""The audit trail: every decision, including the rejections.

REJECTIONS ARE THE POINT OF THIS SCREEN. A log of what was accepted proves only that
somebody clicked; a log that also holds what was turned down, by whom, and what the model
had said about it at the time is what lets a challenge six months later be answered. So the
default view is everything, and the AI's own score and wording are shown beside each
decision as they were captured, not as the model would phrase them today.
"""
from __future__ import annotations

import streamlit as st

from ui import data, theme

DECISION_TONE = {"accepted": "good", "rejected": "stop", "deferred": "warn"}


def render():
    theme.page_title(
        "Decision log",
        "Every human decision, with the model's own score and wording as captured at the "
        "moment it was made.")

    try:
        rows = data.decision_log(limit=300)
    except Exception as exc:                                   # noqa: BLE001
        theme.alert(f"{theme.escape(type(exc).__name__)} &mdash; "
                    f"{theme.escape(str(exc)[:300])}",
                    tone="stop", title="Could not read the log")
        return

    if not rows:
        theme.alert(
            "Nothing has been recorded yet. Run a search and decide on the shortlist.",
            tone="info", title="Empty")
        return

    counts = {}
    for row in rows:
        counts[row["decision"]] = counts.get(row["decision"], 0) + 1
    theme.metrics([
        (len(rows), "Decisions"),
        (counts.get("accepted", 0), "Accepted"),
        (counts.get("rejected", 0), "Rejected"),
        (counts.get("deferred", 0), "Deferred"),
    ])

    which = st.radio("Show", ["all", "accepted", "rejected", "deferred"],
                     horizontal=True, label_visibility="collapsed")
    if which != "all":
        rows = [r for r in rows if r["decision"] == which]

    theme.note(
        "A rejection is as much a recorded judgement as an acceptance. Keeping both is what "
        "makes the trail answerable when somebody asks why an indicator was not used.")

    for row in rows:
        _entry(row)


def _entry(row):
    decision = str(row.get("decision") or "")
    flags = []
    if row.get("id_type_conflict"):
        flags.append(theme.pill("ID/TYPE CONFLICT", "warn"))
    if row.get("early_warning"):
        flags.append(theme.pill("EARLY WARNING", "good"))
    if row.get("already_linked"):
        flags.append(theme.pill("ALREADY LINKED", "info"))
    if str(row.get("band") or "") == "weak":
        flags.append(theme.pill("WAS BELOW THE BAR", "warn"))

    st.markdown(
        f"<div class='uc-panel'>"
        f"<div style='display:flex;justify-content:space-between;align-items:flex-start;"
        f"gap:1rem'>"
        f"<div><span style='font-weight:650;color:#e6edf3'>"
        f"{theme.escape(row.get('indicator_id'))}</span>"
        f"<span style='color:#6e7681;font-size:0.82rem;margin-left:0.5rem'>"
        f"{theme.escape(row.get('name'))}</span>"
        f"<div style='color:#8b949e;font-size:0.8rem;margin-top:0.25rem'>"
        f"{theme.escape(row.get('reviewer'))} &middot; "
        f"{data.fmt_datetime(row.get('decided_at'))} &middot; "
        f"{theme.escape(row.get('session_id'))}</div></div>"
        f"<div style='text-align:right;white-space:nowrap'>"
        f"{theme.pill(decision.upper(), DECISION_TONE.get(decision, 'info'))}"
        + (f"<div style='font-size:1.05rem;font-weight:650;color:#8b949e;"
           f"margin-top:0.3rem'>{row.get('ai_score')}</div>"
           f"<div style='font-size:0.68rem;color:#6e7681;letter-spacing:0.07em'>"
           f"AI SCORE</div>" if row.get("ai_score") is not None else "")
        + "</div></div>"
        + (f"<div style='margin-top:0.5rem'>{' '.join(flags)}</div>" if flags else "")
        + (f"<div style='font-size:0.85rem;color:#cdd9e5;margin-top:0.5rem;"
           f"line-height:1.6'><b>Reviewer:</b> "
           f"{theme.escape(row.get('reviewer_note'))}</div>"
           if row.get("reviewer_note") else "")
        + (f"<div style='font-size:0.82rem;color:#8b949e;margin-top:0.4rem;"
           f"line-height:1.6'><b>Model said:</b> "
           f"{theme.escape(row.get('ai_rationale'))}</div>"
           if row.get("ai_rationale") else "")
        + "</div>", unsafe_allow_html=True)
