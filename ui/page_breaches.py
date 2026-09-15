"""Stage 6: a breach becomes a governed event, and somebody is told.

A single Red - or three consecutive ambers converting to Red - raises a durable event
carrying the threshold's own breach action, escalation route and accountable owner. It stays
open until a named person acknowledges it, and it CANNOT be closed while a required 5x5
impact-and-likelihood reassessment is outstanding.

THE NOTIFICATION RULE THIS SCREEN MAKES VISIBLE: nothing is ever shown as delivered unless a
transport accepted it. With the default transport a message is written to an outbox and
recorded QUEUED - never SENT - because a system that logged a delivery it never made would
leave everyone assuming somebody had been told. The delivery outcome is printed against each
breach for exactly that reason.
"""
from __future__ import annotations

import streamlit as st

from ui import data, theme

NOTIFY_TONE = {"sent": "good", "queued": "warn", "failed": "stop",
               "skipped": "info", "pending": "warn"}


def render():
    theme.page_title(
        "Breach register",
        "Every Red, who must act on it, what they must do, and whether anyone was "
        "actually told.")

    reviewer = (st.session_state.get("reviewer") or "").strip()

    col_a, col_b, col_c, col_d = st.columns([1, 1, 1, 2])
    with col_a:
        if st.button("Re-scan", help="Re-derive the register from every recorded value"):
            _scan()
    with col_b:
        if st.button("Notify", type="primary"):
            _notify(dry_run=False)
    with col_c:
        if st.button("Preview notify", help="Show who would be told, and send nothing"):
            _notify(dry_run=True)
    with col_d:
        show_closed = st.checkbox("Include acknowledged and closed", value=False)

    _transport_line()

    outcome = st.session_state.pop("uc_notify_outcome", None)
    if outcome is not None:
        _notify_result(outcome)

    scanned = st.session_state.pop("uc_scan_result", None)
    if scanned is not None:
        theme.alert(
            "Every threshold was re-evaluated against its recorded values. "
            "<b>%d</b> breach event(s) are current.<br><br>"
            "The register is derivable at any moment &mdash; it does not depend on somebody "
            "having been watching when a value went in." % len(scanned),
            tone="info", title="Scan complete")

    events = data.breach_register(include_closed=show_closed)
    if not events:
        theme.alert(
            "Nothing is open. A breach appears here as soon as a recorded value evaluates "
            "Red, or after three consecutive ambers &mdash; an indicator sitting at amber "
            "quarter after quarter is a control that has stopped working and is being "
            "tolerated.",
            tone="good", title="Register clear")
        return

    pending = [e for e in events
               if (e.get("notification_status") or "pending") in ("pending", "failed")]
    if pending:
        theme.alert(
            "<b>%d</b> breach(es) have not been notified. Use <b>Notify</b> above."
            % len(pending),
            tone="warn", title="Not yet notified")

    for event in events:
        _event_card(event, reviewer)


def _transport_line():
    settings = data.notify_settings()
    recipients = ", ".join(settings.default_to) if settings.default_to else None
    body = (
        "Transport <b>%s</b>. " % theme.escape(settings.transport.upper())
        + (("Recipients: <b>%s</b>." % theme.escape(recipients)) if recipients
           else "No recipients are configured &mdash; set <b>NOTIFY_TO</b> in .env."))
    if settings.transport == "outbox":
        body += ("<br><br>The outbox transport writes each message to "
                 "<b>exports/breach_notifications/</b> and records it <b>QUEUED, not "
                 "delivered</b>. Set <b>NOTIFY_TRANSPORT=smtp</b> with <b>SMTP_HOST</b> to "
                 "send by email.")
    theme.alert(body, tone="info", title="Notification")


def _scan():
    try:
        st.session_state["uc_scan_result"] = data.breach_scan()
    except Exception as exc:                                   # noqa: BLE001
        theme.alert(f"{theme.escape(type(exc).__name__)} &mdash; "
                    f"{theme.escape(str(exc)[:300])}",
                    tone="stop", title="Scan failed")
        return
    st.rerun()


def _notify(dry_run):
    try:
        st.session_state["uc_notify_outcome"] = (dry_run, data.breach_notify(dry_run=dry_run))
    except Exception as exc:                                   # noqa: BLE001
        theme.alert(f"{theme.escape(type(exc).__name__)} &mdash; "
                    f"{theme.escape(str(exc)[:300])}",
                    tone="stop", title="Notification failed")
        return
    st.rerun()


def _notify_result(outcome):
    dry_run, results = outcome
    if not results:
        theme.alert("Nothing was awaiting a notification.", tone="info",
                    title="Nothing to send")
        return
    lines = "".join(
        f"<div style='margin-top:0.3rem'>{theme.pill(r['status'].upper(), NOTIFY_TONE.get(r['status'],'info'))}"
        f" <b>{theme.escape(r['indicator_id'])}</b> "
        f"<span style='color:#8b949e'>{theme.escape(r['event_id'])}</span>"
        f"<div style='font-size:0.82rem;color:#8b949e;line-height:1.55;"
        f"margin-left:0.1rem'>{theme.escape(r['detail'])}</div></div>"
        for r in results)
    theme.alert(
        lines + ("<br>Nothing was sent &mdash; this was a preview." if dry_run else ""),
        tone="info",
        title="Preview" if dry_run else "Notification attempted")


def _event_card(event, reviewer):
    status = str(event.get("status") or "").upper()
    notify_status = (event.get("notification_status") or "pending").lower()

    header = (
        f"<div style='display:flex;justify-content:space-between;align-items:flex-start;"
        f"gap:1rem'>"
        f"<div><span style='font-weight:650;color:#e6edf3'>"
        f"{theme.escape(event['indicator_id'])}</span>"
        f"<div style='color:#8b949e;font-size:0.82rem;margin-top:0.2rem'>"
        f"{theme.escape(event['event_id'])} &middot; period ending "
        f"{data.fmt_date(event.get('period_end'))}</div></div>"
        f"<div style='text-align:right;white-space:nowrap'>"
        f"{theme.band_pill(event.get('effective_band'))}"
        f"<div style='margin-top:0.3rem'>{theme.pill(status, 'info')}</div></div></div>")

    trigger = ("escalated to Red after %s consecutive amber period(s)"
               % event.get("amber_run")
               if event.get("escalation_trigger") == "persistent_amber"
               else "a single Red reading")

    with st.container():
        st.markdown(f"<div class='uc-panel'>{header}</div>", unsafe_allow_html=True)

        theme.kv([
            ("Recorded", data.fmt_number(event.get("observed_value"), event.get("unit"))),
            ("Trigger", theme.escape(trigger)),
            ("Breach action", theme.escape(event.get("breach_action"))
             or _unassigned()),
            ("Escalate to", theme.escape(event.get("escalation_route")) or _unassigned()),
            ("Accountable", theme.escape(event.get("breach_owner")) or _unassigned()),
            ("Residual-risk impact",
             theme.escape(event.get("residual_risk_consequence")) or _unassigned()),
            ("Notified", _notified_text(event, notify_status)),
        ])

        if event.get("requires_reassessment"):
            theme.alert(
                theme.escape(event.get("reassessment_reason") or "")
                + "<br><br>This breach <b>cannot be closed</b> until the reassessment is "
                  "confirmed as done. Detecting that one is due is what the system can "
                  "honestly do; performing it is a judgement people make against the risk "
                  "register.",
                tone="warn", title="5x5 reassessment required")

        if event.get("status") != "closed":
            _actions(event, reviewer)

    theme.rule()


def _notified_text(event, notify_status):
    tone = NOTIFY_TONE.get(notify_status, "info")
    text = theme.pill(notify_status.upper(), tone)
    if event.get("notified_to"):
        text += " to %s" % theme.escape(event["notified_to"])
    if event.get("notified_at"):
        text += " at %s" % data.fmt_datetime(event["notified_at"])
    if event.get("notification_attempts"):
        text += " (attempt %s)" % event["notification_attempts"]
    if notify_status in ("queued", "failed") and event.get("notification_detail"):
        text += ("<div style='font-size:0.8rem;color:#8b949e;margin-top:0.2rem;"
                 "line-height:1.55'>%s</div>"
                 % theme.escape(event["notification_detail"]))
    return text


def _unassigned():
    return ("<span style='color:#d29922'>NOT RECORDED &mdash; assign it</span>")


def _actions(event, reviewer):
    event_id = event["event_id"]
    disabled = not reviewer

    if event.get("status") == "open":
        if st.button("Acknowledge", key="ack_%s" % event_id, disabled=disabled):
            try:
                n = data.breach_acknowledge(event_id, reviewer)
            except Exception as exc:                           # noqa: BLE001
                theme.alert(theme.escape(str(exc)[:300]), tone="stop",
                            title="Not acknowledged")
                return
            if n:
                st.rerun()

    with st.expander("Close this breach"):
        note = st.text_input("Closure note", key="cn_%s" % event_id,
                             placeholder="What was done")
        done = False
        if event.get("requires_reassessment"):
            done = st.checkbox(
                "The 5x5 impact and likelihood reassessment was performed",
                key="cr_%s" % event_id)
        if st.button("Close", key="cl_%s" % event_id, disabled=disabled):
            n, problem = data.breach_close(event_id, reviewer,
                                           (note or "").strip() or "closed",
                                           reassessment_done=done)
            if problem:
                theme.alert(
                    theme.escape(problem)
                    + "<br><br>Nothing changed. Closing a breach that required a "
                      "reassessment without one would lose the governed follow-up this "
                      "use case exists to produce.",
                    tone="stop", title="Not closed")
            elif n:
                st.rerun()
    if disabled:
        theme.note("Type your name in the sidebar to acknowledge or close a breach.")
