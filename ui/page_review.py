"""Stage 2 and Stage 3: find candidate indicators, then decide on each one.

Two screens because they are two different acts. Searching is free and records nothing - a
reviewer can look as often as they like. Deciding is a governance event: it names the person,
captures what the model said at the moment it said it, and cannot be taken back except by a
later decision that is also recorded.

WHY THE SHORTLIST IS HELD BETWEEN THE TWO SCREENS. A recorded decision must carry the score
and wording the model actually produced for the candidate that was shown. Re-running the
search at the moment of recording could return different numbers - models are not
deterministic - and the audit trail would then describe a shortlist nobody ever saw. So the
search result is cached and the review reads back from it, which is exactly what the REST API
does.
"""
from __future__ import annotations

import streamlit as st

from ui import data, theme


# ===================================================================== Stage 2
def render_search():
    theme.page_title(
        "Find indicators",
        "Describe a risk in plain English, or give an existing Risk ID. The agent ranks "
        "the bank's own catalogue and returns a shortlist. Nothing is recorded here.")

    with st.form("search"):
        risk = st.text_area(
            "The risk",
            value=st.session_state.get("last_risk", ""),
            height=110,
            placeholder="Staff who change role keep access they no longer need, so "
                        "privileges accumulate and nobody notices.")
        col_a, col_b = st.columns([1, 3])
        with col_a:
            top_k = st.number_input("Candidates to consider", min_value=3, max_value=15,
                                    value=8, step=1)
        submitted = st.form_submit_button("Search", type="primary")

    if submitted:
        if not risk.strip():
            theme.alert("Type a risk, or paste a Risk ID such as IAM-RSK-001.",
                        tone="warn", title="Nothing to search for")
            return
        st.session_state["uc_last_risk"] = risk
        with st.spinner("Ranking the catalogue..."):
            try:
                result = data.services()["search"].search(risk.strip(), int(top_k))
            except Exception as exc:                           # noqa: BLE001
                _search_failed(exc)
                return
        st.session_state["uc_search"] = result

    result = st.session_state.get("uc_search")
    if not result:
        theme.note(
            "The whole catalogue goes to the model, which returns a ranked shortlist. "
            "Three guards then run in code, after the reply: any id that is not in the "
            "database is dropped, candidates that fail the quality bar are held back with "
            "the reason shown, and near-duplicates are flagged.")
        return

    theme.rule()
    _show_result(result)


def _search_failed(exc):
    text = str(exc)
    if "LLMError" in type(exc).__name__ or "401" in text or "key" in text.lower():
        theme.alert(
            "The model provider rejected or could not be reached with the configured "
            "credential, so no ranking was produced. Nothing was recorded.<br><br>"
            "Set <b>OPENROUTER_API_KEY</b> in <b>.env</b> and reload. Every other screen "
            "in this application works without the model &mdash; only ranking and "
            "duplicate detection need it.",
            tone="stop", title="Model unavailable")
    else:
        theme.alert(f"{theme.escape(type(exc).__name__)} &mdash; "
                    f"{theme.escape(str(exc)[:300])}",
                    tone="stop", title="Search failed")


def _show_result(result):
    resolved = result.get("resolved_as")
    bar = result.get("quality_bar") or {}

    theme.kv([
        ("Read as", ("an existing risk in the library" if resolved == "risk_id"
                     else "a free-text description")),
        ("Risk ID", theme.escape(result.get("risk_id")) if result.get("risk_id") else None),
        ("Model", theme.escape(result.get("model"))),
        ("Quality bar", "score at least %s, and within %s points of the top candidate"
         % (bar.get("min_score"), bar.get("relative_drop"))),
    ])

    dropped = result.get("hallucinated_ids_dropped") or []
    if dropped:
        theme.alert(
            "The model returned %d id(s) that do not exist in the library: <b>%s</b>. They "
            "were dropped in code before this screen was drawn. This is the guard working, "
            "not a fault &mdash; an invented id must never reach a reviewer."
            % (len(dropped), ", ".join(theme.escape(d) for d in dropped)),
            tone="warn", title="Fabricated ids dropped")

    if result.get("no_good_match"):
        theme.alert(
            (theme.escape(result.get("no_good_match_reason"))
             or "Nothing in the library clears the quality bar for this risk.")
            + "<br><br>The agent is <b>abstaining</b>, which is the designed answer when the "
              "catalogue does not cover a risk. Forcing a weak match would put a real "
              "threshold on an indicator that does not measure the thing anybody is worried "
              "about.",
            tone="warn", title="No good match")

    if result.get("agent_note"):
        theme.alert(theme.escape(result["agent_note"]), tone="info", title="Agent note")

    recommended = result.get("recommended") or []
    held_back = result.get("held_back") or []

    st.markdown("## Recommended (%d)" % len(recommended))
    if not recommended:
        theme.note("Nothing cleared the bar.")
    for c in recommended:
        _candidate_card(c)

    if held_back:
        st.markdown("## Held back (%d)" % len(held_back))
        theme.note(
            "These were returned by the model but did not clear the quality bar. They are "
            "shown with the reason rather than hidden, because a reviewer may still know "
            "something the score does not. Accepting one is an override and needs a written "
            "reason.")
        for c in held_back:
            _candidate_card(c, weak=True)

    overlaps = result.get("overlaps") or []
    if overlaps:
        st.markdown("## Possible duplicates")
        theme.note("Accepting both of a pair that measure the same thing in different words "
                   "produces two thresholds for one control.")
        for o in overlaps:
            theme.alert(
                f"<b>{theme.escape(o['indicator_a'])}</b> and "
                f"<b>{theme.escape(o['indicator_b'])}</b> &mdash; "
                f"{theme.escape(o.get('reason') or o.get('verdict'))}",
                tone="warn", title=theme.escape(str(o.get("verdict", "suspected"))))

    theme.rule()
    theme.alert(
        "Nothing above has been recorded. Go to <b>Review and decide</b> to accept or "
        "reject each candidate on the record.",
        tone="info", title="Not yet recorded")


def _candidate_card(c, weak=False):
    flags = []
    if c.get("already_linked"):
        flags.append(theme.pill("ALREADY LINKED", "info"))
    if c.get("early_warning"):
        flags.append(theme.pill("EARLY WARNING", "good"))
    if c.get("id_prefix_conflict"):
        flags.append(theme.pill("ID/TYPE CONFLICT", "warn"))
    if weak:
        flags.insert(0, theme.pill("BELOW THE BAR", "warn"))

    score = c.get("score")
    score_colour = "#d29922" if weak else "#3fb950"

    st.markdown(
        f"<div class='uc-panel'>"
        f"<div style='display:flex;justify-content:space-between;align-items:flex-start;"
        f"gap:1rem'>"
        f"<div><span style='font-weight:650;color:#e6edf3'>"
        f"{theme.escape(c['indicator_id'])}</span>"
        f"<span style='color:#6e7681;margin-left:0.5rem;font-size:0.8rem'>"
        f"{theme.escape(c.get('type'))}</span>"
        f"<div style='color:#adbac7;font-size:0.9rem;margin-top:0.2rem;line-height:1.5'>"
        f"{theme.escape(c.get('name'))}</div></div>"
        f"<div style='text-align:right;white-space:nowrap'>"
        f"<div style='font-size:1.25rem;font-weight:650;color:{score_colour}'>"
        f"{score if score is not None else '&mdash;'}</div>"
        f"<div style='font-size:0.68rem;color:#6e7681;letter-spacing:0.07em'>SCORE</div>"
        f"</div></div>"
        + (f"<div style='margin-top:0.5rem'>{' '.join(flags)}</div>" if flags else "")
        + (f"<div style='font-size:0.85rem;color:#8b949e;margin-top:0.55rem;"
           f"line-height:1.6'>{theme.escape(c.get('rationale'))}</div>"
           if c.get("rationale") else "")
        + (f"<div style='font-size:0.82rem;color:#d29922;margin-top:0.45rem;"
           f"line-height:1.6'>{theme.escape(c.get('band_reason'))}</div>"
           if weak and c.get("band_reason") else "")
        + "</div>", unsafe_allow_html=True)


# ===================================================================== Stage 3
def render_review():
    theme.page_title(
        "Review and decide",
        "Accept or reject each candidate. This is the governance event: it names you, "
        "captures what the model said at the moment it said it, and is permanent.")

    result = st.session_state.get("uc_search")
    if not result:
        theme.alert(
            "Run a search first. A decision is recorded against the exact shortlist that "
            "was shown, so there has to be one.",
            tone="info", title="Nothing to review")
        return

    reviewer = (st.session_state.get("reviewer") or "").strip()
    if not reviewer:
        theme.alert(
            "Every decision carries the name of the person who made it. Type yours in the "
            "sidebar before recording anything.",
            tone="warn", title="Name required")

    candidates = (result.get("recommended") or []) + (result.get("held_back") or [])
    if not candidates:
        theme.alert(
            "The agent abstained on this risk, so there is nothing to accept or reject. "
            "That outcome is itself worth recording as a signal that the library needs a "
            "new indicator &mdash; which today is a Stage 1 task, not something the agent "
            "can do.",
            tone="warn", title="No candidates")
        return

    theme.kv([
        ("Risk", theme.escape(result.get("risk_input"))),
        ("Read as", ("an existing risk in the library"
                     if result.get("resolved_as") == "risk_id"
                     else "a free-text description")),
        ("Candidates shown", len(candidates)),
    ])

    st.markdown("## Your decisions")
    theme.note(
        "Deferring records that you looked and did not settle it, which is different from "
        "rejecting. Accepting a candidate marked BELOW THE BAR overrides the quality bar "
        "and requires a reason &mdash; the system will refuse without one.")

    decisions = {}
    notes = {}
    for c in candidates:
        weak = c["band"] == "weak"
        with st.container():
            st.markdown(
                f"<div style='margin-top:0.9rem;font-weight:600;color:#e6edf3'>"
                f"{theme.escape(c['indicator_id'])}"
                f"<span style='color:#6e7681;font-weight:400;margin-left:0.5rem;"
                f"font-size:0.85rem'>{theme.escape(c.get('name'))}</span>"
                + (f"  {theme.pill('BELOW THE BAR', 'warn')}" if weak else "")
                + "</div>", unsafe_allow_html=True)
            col_a, col_b = st.columns([1, 2.4], gap="medium")
            with col_a:
                decisions[c["indicator_id"]] = st.radio(
                    "Decision", ["accept", "reject", "defer"],
                    key="dec_%s" % c["indicator_id"],
                    horizontal=True, label_visibility="collapsed", index=2)
            with col_b:
                notes[c["indicator_id"]] = st.text_input(
                    "Note", key="note_%s" % c["indicator_id"],
                    label_visibility="collapsed",
                    placeholder=("Reason is required to accept this one"
                                 if weak else "Note (optional)"))

    theme.rule()
    if st.button("Record these decisions", type="primary", disabled=not reviewer):
        _record(result, candidates, decisions, notes, reviewer)

    recorded = st.session_state.get("uc_recorded")
    if recorded:
        theme.alert(
            "Session <b>%s</b> recorded by <b>%s</b>. Accepted: %s.<br><br>"
            "%s"
            % (theme.escape(recorded["session_id"]), theme.escape(recorded["reviewer"]),
               ", ".join(theme.escape(i) for i in recorded["queued_for_thresholds"])
               or "none",
               "The accepted indicators are now queued for <b>Set a threshold</b>."
               if recorded["queued_for_thresholds"] else
               "Nothing was accepted, so nothing is queued for a threshold."),
            tone="good", title="Recorded")


def _record(result, candidates, decisions, notes, reviewer):
    """Send the decisions through the same service the REST API uses."""
    from types import SimpleNamespace

    # The service maps "accept" to the stored value "accepted"; it validates the rest,
    # including refusing to accept a below-the-bar candidate with no written reason.
    mapped = {"accept": "accepted", "reject": "rejected", "defer": "deferred"}
    payload = [
        SimpleNamespace(indicator_id=c["indicator_id"],
                        decision=mapped[decisions[c["indicator_id"]]],
                        note=(notes.get(c["indicator_id"]) or "").strip() or None)
        for c in candidates
    ]

    try:
        recorded = data.services()["review"].record(
            search_id=result["search_id"], reviewer=reviewer, decisions=payload)
    except Exception as exc:                                   # noqa: BLE001
        details = getattr(exc, "details", None) or {}
        if details.get("needs_reason"):
            theme.alert(
                "Accepting a held-back candidate overrides the quality bar, so it needs a "
                "written reason. Missing for: <b>%s</b>.<br><br>Nothing was recorded &mdash; "
                "the whole session is written in one transaction, so a refusal leaves no "
                "half-saved review behind."
                % ", ".join(theme.escape(i) for i in details["needs_reason"]),
                tone="warn", title="Reason required")
        elif "expired" in str(exc).lower() or "unknown" in str(exc).lower():
            theme.alert(
                "The shortlist this review refers to has expired, so the model's original "
                "scores are no longer available to record against it. Run the search again "
                "and decide on the new shortlist &mdash; recording against scores nobody "
                "saw would make the audit trail describe a review that never happened.",
                tone="warn", title="Shortlist expired")
        else:
            theme.alert(f"{theme.escape(type(exc).__name__)} &mdash; "
                        f"{theme.escape(str(exc)[:300])}",
                        tone="stop", title="Not recorded")
        return

    st.session_state["uc_recorded"] = recorded
    st.rerun()
