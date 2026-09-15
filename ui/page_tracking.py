"""Stage 6: record a measured value, and see every tracked indicator's current state.

Two screens. Recording is a write and is keyed on (indicator, period): re-entering a period
CORRECTS it rather than adding a second row, because a duplicate would distort every mean
computed afterwards. The tracking table is a read - risk, indicator, threshold, recorded
value and status in one place, worst first.

VALUES ARE CHECKED AGAINST THEIR OWN UNIT, not against what looks surprising. A count of
-4 and a percentage of 250 are impossible and are refused; a count of 4,000 is alarming and
real, and is accepted. A check that blocked outliers would simply be worked around, and the
outlier is usually the thing worth looking at.
"""
from __future__ import annotations

import datetime as dt

import streamlit as st

from ui import data, theme


# ===================================================================== record
def render_record():
    theme.page_title(
        "Record a value",
        "Enter what was measured for a period. It is evaluated against the threshold "
        "immediately, and re-entering a period corrects it rather than duplicating it.")

    chosen = data.chosen_thresholds()
    if not chosen:
        theme.alert(
            "No indicator has a chosen threshold, so a recorded value would have nothing "
            "to be evaluated against. Set one in <b>Set a threshold</b> first.",
            tone="info", title="Nothing to record against")
        return

    labels = {"%s   %s" % (p["indicator_id"], _trim(p.get("name"), 56)): p
              for p in chosen}
    picked = st.selectbox("Indicator", list(labels), key="rec_indicator")
    proposal = labels[picked]
    indicator_id = proposal["indicator_id"]

    unit = _unit_of(proposal)
    theme.kv([
        ("Route", theme.escape(str(proposal.get("route") or "").replace("_", " "))),
        ("Unit", theme.escape(unit)),
        ("Recording frequency", theme.escape(proposal.get("record_frequency"))),
        ("Next due", data.fmt_date(proposal.get("next_due"))),
    ])

    with st.form("record"):
        col_a, col_b = st.columns(2)
        with col_a:
            value = st.number_input("Measured value", value=0.0, step=1.0, format="%g")
        with col_b:
            period = st.date_input("Period ending", value=dt.date.today())
        source = st.text_input("Where the figure came from",
                               placeholder="e.g. IAM monthly recertification extract")
        estimate = st.checkbox(
            "This is an estimate",
            help="Estimates are flagged and excluded from statistics, so a placeholder "
                 "cannot quietly become part of a baseline.")
        submitted = st.form_submit_button("Record", type="primary")

    if submitted:
        _record(indicator_id, value, period, source, estimate)

    saved = st.session_state.get("uc_observation_saved")
    if saved:
        band = saved.get("band")
        tone = {"red": "stop", "amber": "warn", "green": "good"}.get(band, "info")
        theme.alert(
            "%s for period ending %s recorded as <b>%s</b>. It evaluates to "
            "%s.<br><br>%s%s"
            % (theme.escape(saved["indicator_id"]),
               data.fmt_date(saved.get("period_end")),
               data.fmt_number(saved.get("value"), saved.get("unit")),
               theme.band_pill(band),
               theme.escape(saved.get("explanation") or ""),
               ("<br><br>A Red raises a breach event. Open the <b>Breach register</b> "
                "and run a scan to see it." if band == "red" else "")),
            tone=tone, title="Recorded")

    st.markdown("## Recent values for this indicator")
    history = data.observations(indicator_id, limit=12)
    if not history:
        theme.note("Nothing recorded yet.")
        return
    rows = "".join(
        f"<tr><td class='k'>{data.fmt_date(h.get('period_end'))}</td>"
        f"<td>{data.fmt_number(h.get('value'), h.get('unit'))}"
        + ("  " + theme.pill("ESTIMATE", "warn") if h.get("is_estimate") else "")
        + f"<div style='color:#6e7681;font-size:0.8rem'>"
          f"{theme.escape(h.get('source'))}</div></td></tr>"
        for h in reversed(history))
    st.markdown(f"<table class='uc-kv'>{rows}</table>", unsafe_allow_html=True)


def _record(indicator_id, value, period, source, estimate):
    try:
        saved = data.record_observation(
            indicator_id=indicator_id, value=float(value), period_end=period,
            source=(source or "").strip() or None, is_estimate=bool(estimate))
    except Exception as exc:                                   # noqa: BLE001
        message = str(exc)
        if "impossible" in message.lower() or "unit" in message.lower():
            theme.alert(
                theme.escape(message)
                + "<br><br>Nothing was recorded. An observation feeds the calculator, so a "
                  "typo'd value would sit in the history pulling every mean and standard "
                  "deviation for twelve periods afterwards.",
                tone="warn", title="Value refused")
        else:
            theme.alert(f"{theme.escape(type(exc).__name__)} &mdash; "
                        f"{theme.escape(message[:300])}",
                        tone="stop", title="Not recorded")
        return
    st.session_state["uc_observation_saved"] = saved
    st.rerun()


# ===================================================================== table
def render_table():
    theme.page_title(
        "Live tracking",
        "Every indicator with a threshold set: what it measures, what was last recorded, "
        "and where that sits. Worst first.")

    try:
        table = data.tracking_table()
    except Exception as exc:                                   # noqa: BLE001
        theme.alert(f"{theme.escape(type(exc).__name__)} &mdash; "
                    f"{theme.escape(str(exc)[:300])}",
                    tone="stop", title="Could not read the tracking table")
        return

    rows = table.get("indicators") or []
    if not rows:
        theme.alert("No indicator has a chosen threshold yet.", tone="info",
                    title="Nothing tracked")
        return

    counts = table.get("counts") or {}
    theme.metrics([
        (table.get("tracked", 0), "Tracked"),
        (counts.get("red", 0), "Red"),
        (counts.get("amber", 0), "Amber"),
        (counts.get("green", 0), "Green"),
        (counts.get("UNKNOWN", 0), "Not yet measured"),
    ])

    theme.note(
        "A Red here does not stay a colour on a screen: it raises a breach event that names "
        "who must act and what they must do, and generates a notification for them. See "
        "<b>Breach register</b>.")

    for row in rows:
        _row_card(row)


def _row_card(row):
    band = row.get("band")
    value = (data.fmt_number(row.get("latest_value"), _unit_of(row))
             if row.get("latest_value") is not None else "not yet measured")

    st.markdown(
        f"<div class='uc-panel'>"
        f"<div style='display:flex;justify-content:space-between;align-items:flex-start;"
        f"gap:1rem'>"
        f"<div><span style='font-weight:650;color:#e6edf3'>"
        f"{theme.escape(row['indicator_id'])}</span>"
        f"<div style='color:#adbac7;font-size:0.88rem;margin-top:0.2rem;line-height:1.5'>"
        f"{theme.escape(row.get('name'))}</div></div>"
        f"<div style='text-align:right;white-space:nowrap'>{theme.band_pill(band)}"
        f"<div style='font-size:1.05rem;font-weight:600;color:#e6edf3;"
        f"margin-top:0.3rem'>{theme.escape(value)}</div>"
        f"<div style='font-size:0.72rem;color:#6e7681'>"
        f"{data.fmt_date(row.get('latest_period'))}</div></div></div>"
        f"<div style='font-size:0.82rem;color:#8b949e;margin-top:0.55rem;line-height:1.6'>"
        f"route {theme.escape(str(row.get('route') or '').replace('_',' '))} &middot; "
        f"{theme.escape(row.get('record_frequency') or 'frequency unset')} &middot; "
        f"{row.get('observations_recorded', 0)} value(s) on file"
        + (f" &middot; next due {data.fmt_date(row.get('next_due'))}"
           if row.get("next_due") else "")
        + "</div>"
        + (f"<div style='font-size:0.84rem;color:#adbac7;margin-top:0.4rem;"
           f"line-height:1.6'>{theme.escape(row.get('explanation'))}</div>"
           if row.get("explanation") else "")
        + (f"<div style='font-size:0.82rem;color:#d29922;margin-top:0.4rem;"
           f"line-height:1.6'>{theme.escape(row.get('rebase_note'))}</div>"
           if row.get("rebase_note") else "")
        + "</div>", unsafe_allow_html=True)


def _unit_of(record):
    """The unit the threshold is expressed in, read off its first condition."""
    for condition in record.get("conditions") or []:
        if condition.get("unit"):
            return condition["unit"]
    return ""


def _trim(text, limit):
    text = str(text or "")
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "..."
