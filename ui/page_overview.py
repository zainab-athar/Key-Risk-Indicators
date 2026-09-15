"""The front page: what is in the system right now, and what each stage has produced.

Every number is counted from MySQL when the page is drawn. There is no seeded demo data and
no fallback, on purpose - a screen that quietly shows invented figures when the database is
away is worse than one that stops, because the audience cannot tell the difference.
"""
from __future__ import annotations

import streamlit as st

from ui import data, theme


def render():
    theme.page_title(
        "Overview",
        "What the system holds and what each stage has produced. Every figure is counted "
        "from the database as this page is drawn.")

    counts = data.overview_counts()
    ready = data.stage_tables_ready()

    # ---------------------------------------------------------------- the library
    st.markdown("## The library it works from")
    theme.metrics([
        (counts["indicators"], "Indicators"),
        (counts["risks"], "Risks"),
        (counts["links"], "Risk-indicator links"),
        (counts["rules"], "Threshold rules parsed"),
    ])
    theme.note(
        "Loaded from the bank's own workbook. The agent reads this catalogue and ranks "
        "within it &mdash; it cannot add an indicator, and any id it returns that is not in "
        "this table is dropped before a reviewer ever sees it.")

    # ---------------------------------------------------------------- the pipeline
    st.markdown("## What the pipeline has produced")

    missing = [name for name, ok in (("review", ready.get("review")),
                                     ("thresholds", ready.get("thresholds")),
                                     ("sign-off", ready.get("signoff")),
                                     ("breach register", ready.get("breach"))) if not ok]
    if missing:
        theme.alert(
            "These tables have not been created yet: <b>%s</b>. Run "
            "<b>python main.py setup</b> once &mdash; it is additive and cannot lose a "
            "recorded decision." % ", ".join(missing),
            tone="warn", title="Setup incomplete")

    theme.metrics([
        (_n(counts["sessions"]), "Review sessions"),
        (_n(counts["decisions"]), "Decisions recorded"),
        (_n(counts["chosen"]), "Thresholds chosen"),
        (_n(counts["in_force"]), "Thresholds in force"),
    ])
    theme.metrics([
        (_n(counts["observations"]), "Values recorded"),
        (_n(counts["breaches_open"]), "Breaches open"),
        (_n(counts["blocked"]), "Proposals blocked"),
        (_n(counts["accepted"]), "Indicators accepted"),
    ])

    col_a, col_b = st.columns([1, 1], gap="large")

    with col_a:
        st.markdown("### Chosen, but not yet a rule")
        waiting = data.signoff_waiting() if ready.get("signoff") else []
        if not waiting:
            theme.note("Nothing is waiting for approval.")
        else:
            for item in waiting:
                p = item["proposal"]
                blockers = item["blockers"]
                state = (theme.pill("CANNOT APPROVE", "warn") if blockers
                         else theme.pill("READY", "good"))
                theme.panel(
                    f"<div style='display:flex;justify-content:space-between;"
                    f"align-items:center;gap:0.6rem'>"
                    f"<span style='font-weight:600;color:#e6edf3'>"
                    f"{theme.escape(p['indicator_id'])}</span>{state}</div>"
                    f"<div style='font-size:0.82rem;color:#8b949e;margin-top:0.25rem'>"
                    f"{theme.escape(p['proposal_id'])} &middot; route "
                    f"{theme.escape(p.get('route'))}</div>"
                    + (f"<div style='font-size:0.82rem;color:#adbac7;margin-top:0.4rem;"
                       f"line-height:1.55'>{theme.escape(_short(blockers[0]))}</div>"
                       if blockers else ""))

    with col_b:
        st.markdown("### Open breaches")
        breaches = data.breach_register() if ready.get("breach") else []
        if not breaches:
            theme.note("Nothing is open. A breach appears here as soon as a recorded value "
                       "evaluates Red, or after three consecutive ambers.")
        else:
            for event in breaches[:6]:
                theme.panel(
                    f"<div style='display:flex;justify-content:space-between;"
                    f"align-items:center;gap:0.6rem'>"
                    f"<span style='font-weight:600;color:#e6edf3'>"
                    f"{theme.escape(event['indicator_id'])}</span>"
                    f"{theme.band_pill(event.get('effective_band'))}</div>"
                    f"<div style='font-size:0.82rem;color:#8b949e;margin-top:0.25rem'>"
                    f"{theme.escape(event['event_id'])} &middot; period ending "
                    f"{data.fmt_date(event.get('period_end'))} &middot; "
                    f"{theme.escape(str(event.get('status','')).upper())}</div>")

    # ---------------------------------------------------------------- the principle
    st.markdown("## How it stays trustworthy")
    _guardrails()

    # ---------------------------------------------------------------- data findings
    st.markdown("## What the system found in the bank's own data")
    dq = data.services()["dq"].id_type_conflicts()
    theme.alert(
        f"<b>{dq['conflicts']} of {dq['indicators_checked']} indicators have an id that "
        f"contradicts their recorded type.</b> An id like IAM-RAI-020 looks as though it "
        f"declares the indicator's type, but the middle segment is only a serial "
        f"namespace. The type column is treated as authoritative and the clash is flagged "
        f"wherever a reviewer sees it &mdash; never quietly resolved one way or the other."
        f"<br><br>{dq['clean']} indicators agree with their own id.",
        tone="warn", title="Pre-existing data finding")
    theme.note(
        "All 80 data owners, data sources and threshold bases in the library are "
        "AI-suggested placeholders that nobody has confirmed. They are stamped "
        "UNCONFIRMED wherever they appear, including on an approved threshold's record, so "
        "a guess is never presented as an accountable person.")


def _guardrails():
    rows = [
        ("AI recommends",
         "The model ranks within the fixed catalogue and picks a <i>method</i>. It is never "
         "asked for a number &mdash; the response schema has no field one could arrive in, "
         "and digits in its prose are masked."),
        ("Rules calculate",
         "Every band is computed by plain Python that emits its own arithmetic, so any "
         "figure can be re-derived by hand from the same inputs."),
        ("Data proves",
         "Too little history and the engine refuses rather than estimating. A threshold "
         "computed from three readings would look authoritative and mean nothing."),
        ("Humans approve",
         "Nothing here activates itself. A threshold becomes the rule only when a named "
         "person clears five gates that no flag can skip."),
    ]
    for head, body in rows:
        st.markdown(
            f"<div class='uc-panel'><div style='font-weight:650;color:#4c8dd9;"
            f"font-size:0.86rem;letter-spacing:0.02em;margin-bottom:0.3rem'>{head}</div>"
            f"<div style='font-size:0.88rem;color:#adbac7;line-height:1.6'>{body}</div>"
            f"</div>", unsafe_allow_html=True)


def _n(value):
    return "&mdash;" if value is None else value


def _short(text, limit=150):
    text = str(text or "")
    # blockers are prefixed "[gate] " - the gate name is shown by the pill already
    if text.startswith("["):
        text = text.split("]", 1)[-1].strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "..."
