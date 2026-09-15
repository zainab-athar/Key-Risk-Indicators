"""Stage 4: derive the options for an indicator, then record the one a human picks.

FOUR ROUTES, TRIED IN A FIXED ORDER, AND THE ORDER IS THE CONTROL.

  1  Binding        Is the figure already dictated by regulation, Board appetite, policy or
                    an SLA? Then the parsed conditions are adopted verbatim and the model is
                    never asked. Inviting a model to suggest an approach for a figure the
                    bank cannot move would invite it to improve a mandate.
  2  Zero tolerance Confirmed fraud, a data breach or a regulatory breach is Red on the
                    first event and never averaged.
  3  AI picks       Only if neither applies. One method code from a closed catalogue, no
                    numbers - the response schema has no field a value could arrive in.
  4  Engine computes  Plain Python that emits its own arithmetic. Too few observations and
                    it refuses rather than estimating.

The screen shows the trace for whatever is selected, because the point of the stage is that
every number can be re-derived by hand. Choosing anything other than the recommended option
requires a written reason, and a hand-entered threshold always does.
"""
from __future__ import annotations

import streamlit as st

from ui import data, theme

SEVERITY_TONE = {"FAIL": "stop", "WARN": "warn", "INFO": "info"}


def render():
    theme.page_title(
        "Set a threshold",
        "The engine derives every option it can, shows the arithmetic behind each, and "
        "records the one you pick. The agent never sets a threshold.")

    queue = data.accepted_queue()
    chosen = {p["indicator_id"] for p in data.chosen_thresholds()}

    if not queue:
        theme.alert(
            "Nothing is queued. An indicator reaches this screen only after a reviewer "
            "accepted it in <b>Review and decide</b> &mdash; a threshold cannot be set on "
            "something nobody agreed to measure.",
            tone="info", title="Nothing queued")
        return

    labels = {}
    for row in queue:
        mark = "  [threshold already set]" if row["indicator_id"] in chosen else ""
        labels["%s  %s%s" % (row["indicator_id"], _trim(row.get("name"), 58), mark)] = row

    picked_label = st.selectbox("Indicator", list(labels), key="thr_indicator")
    row = labels[picked_label]
    indicator_id = row["indicator_id"]

    if indicator_id in chosen:
        theme.alert(
            "This indicator already has a current threshold. Recording another one "
            "supersedes it: the previous row is kept and marked superseded, never deleted, "
            "so the history stays answerable.",
            tone="warn", title="Already set")

    if st.button("Derive the options", type="primary") or \
            st.session_state.get("uc_opt_for") == indicator_id:
        with st.spinner("Deriving..."):
            try:
                result = data.services()["thresholds"].options(indicator_id)
            except Exception as exc:                           # noqa: BLE001
                _options_failed(exc)
                return
        st.session_state["uc_opt_for"] = indicator_id
        st.session_state["uc_options"] = result

    result = st.session_state.get("uc_options")
    if not result or st.session_state.get("uc_opt_for") != indicator_id:
        theme.note("Choose an indicator and derive its options. Nothing is recorded until "
                   "you pick one and confirm.")
        return

    theme.rule()
    _show_context(result)
    _show_options(result, indicator_id)


def _options_failed(exc):
    text = str(exc).lower()
    if "llm" in type(exc).__name__.lower() or "model" in text or "key" in text:
        theme.alert(
            "The binding and zero-tolerance routes need no model at all, but this "
            "indicator reached the route where the AI picks a method, and the provider "
            "could not be reached. Nothing was recorded.<br><br>"
            "Set <b>OPENROUTER_API_KEY</b> in <b>.env</b>, or pick an indicator whose "
            "threshold is already dictated by a mandate.",
            tone="stop", title="Model unavailable")
    else:
        theme.alert(f"{theme.escape(type(exc).__name__)} &mdash; "
                    f"{theme.escape(str(exc)[:300])}",
                    tone="stop", title="Could not derive options")


def _show_context(result):
    st.markdown("## %s" % theme.escape(result["name"]))
    theme.kv([
        ("Indicator", theme.escape(result["indicator_id"])),
        ("Route taken", theme.pill(str(result.get("route") or "").replace("_", " ").upper(),
                                   "info")),
        ("Direction", theme.escape(str(result.get("direction") or "").replace("_", " "))),
        ("Observations on file", result.get("observations")),
        ("Binding source", theme.escape(result.get("binding_source"))),
    ])

    if result.get("binding_note"):
        theme.alert(theme.escape(result["binding_note"]), tone="info",
                    title="Figure already dictated")

    if result.get("zero_tolerance"):
        theme.alert(
            theme.escape(result.get("zero_tolerance_evidence")
                         or "Nominated as zero tolerance.")
            + "<br><br>If this <b>is</b> zero tolerance, one confirmed event must be Red "
              "and no amber band is permissible. Nobody has ruled yet, so the "
              "classification is an open question that sign-off will refuse to settle by "
              "accident.",
            tone="warn", title="Zero-tolerance candidate")

    if result.get("ai_method"):
        theme.alert(
            "The model chose the method <b>%s</b>. It was given no field in which to "
            "return a number, and digits in its prose are masked &mdash; the figures below "
            "are computed by the engine.%s"
            % (theme.escape(result["ai_method"]),
               "<br><br>" + theme.escape(result["ai_rationale"])
               if result.get("ai_rationale") else ""),
            tone="info", title="AI picked the method, not the number")
        if result.get("ai_concerns"):
            theme.note("Model's own concerns: " + theme.escape(result["ai_concerns"]))

    shortfall = result.get("unavailable_methods") or []
    if shortfall:
        theme.alert(
            "These methods were not offered because the data does not support them: "
            + "; ".join(theme.escape(str(s)) for s in shortfall)
            + ".<br><br>The engine refuses rather than estimating. A twelve-period baseline "
              "computed from three readings would look authoritative and mean nothing.",
            tone="warn", title="Refused for want of data")


def _show_options(result, indicator_id):
    options = result.get("options") or []
    if not options:
        theme.alert("No option could be derived for this indicator.", tone="stop",
                    title="Nothing to choose")
        return

    st.markdown("## The options")
    for opt in options:
        _option_card(opt)

    theme.rule()
    st.markdown("## Record your choice")

    reviewer = (st.session_state.get("reviewer") or "").strip()
    if not reviewer:
        theme.alert("Type your name in the sidebar. A chosen threshold records who chose "
                    "it.", tone="warn", title="Name required")

    by_key = {o["key"]: o for o in options}
    default = next((o["key"] for o in options if o.get("recommended")), options[0]["key"])
    keys = list(by_key)

    key = st.selectbox(
        "Option", keys, index=keys.index(default),
        format_func=lambda k: "%s  %s%s" % (
            k, _trim(by_key[k]["label"], 72),
            "   (recommended)" if by_key[k].get("recommended") else ""),
        key="thr_option")
    picked = by_key[key]

    frequency = st.selectbox(
        "Recording frequency",
        ["(take it from the library)", "daily", "weekly", "fortnightly", "monthly",
         "quarterly", "semiannual", "annual", "per_event"],
        key="thr_freq")

    needs_reason = picked.get("needs_reason") or not picked.get("recommended")
    manual = picked["method_code"] == "manual_entry"

    green_edge = red_edge = None
    edges_wrong = False
    if manual:
        theme.alert(
            "A hand-entered threshold has no statistical basis. It is recorded as a "
            "starting point so measurement can begin, flagged as entered by hand, and "
            "marked for re-basing once real history exists.",
            tone="warn", title="Entered by hand")
        _edge_guidance(result)
        col_a, col_b = st.columns(2)
        with col_a:
            green_edge = st.number_input("Green edge", value=0.0, step=0.5,
                                         key="thr_green")
        with col_b:
            red_edge = st.number_input("Red edge", value=0.0, step=0.5, key="thr_red")
        edges_wrong = _check_edges(result, green_edge, red_edge)

    reason = st.text_area(
        "Reason" + (" (required)" if needs_reason or manual else " (optional)"),
        key="thr_reason", height=80,
        placeholder=("Why this option rather than the recommended one"
                     if needs_reason else "Optional note for the record"))

    if st.button("Record this threshold", type="primary",
                 disabled=not reviewer or edges_wrong):
        _choose(indicator_id, key, reviewer, frequency, reason, manual,
                green_edge, red_edge)

    saved = st.session_state.get("uc_threshold_saved")
    if saved:
        _saved_outcome(saved, reviewer)


def _saved_outcome(saved, reviewer):
    """Report what actually happened, which is not always success.

    A threshold that fails validation is not rejected by the service - it is RECORDED as
    blocked, with chosen = 0, so the attempt and its reason survive instead of vanishing.
    That is the right storage behaviour and the wrong thing to congratulate somebody for:
    this screen used to print "Recorded" in green either way, so a reviewer who had just
    entered reversed bands was told their threshold was saved and would have gone looking
    for it at sign-off, where it can never appear.
    """
    blocked = (saved.get("status") == "blocked"
               or saved.get("validation_status") == "failed"
               or not saved.get("chosen"))

    if not blocked:
        theme.alert(
            "Proposal <b>%s</b> recorded for <b>%s</b> by <b>%s</b>.<br><br>"
            "It is a <b>proposal</b>, not yet a rule. Take it to <b>Sign-off</b>, where "
            "five gates decide whether it can become one."
            % (theme.escape(saved.get("proposal_id")),
               theme.escape(saved.get("indicator_id")),
               theme.escape(reviewer)),
            tone="good", title="Recorded")
        return

    theme.alert(
        "<b>%s was NOT set as the threshold for %s.</b> The bands you entered failed "
        "validation, so the attempt was stored as <b>blocked</b> with its reason &mdash; "
        "it is not current, and it will not appear at sign-off.<br><br>"
        "The record is kept rather than thrown away so the attempt and why it was refused "
        "stay answerable. Correct the bands and record again."
        % (theme.escape(saved.get("proposal_id")),
           theme.escape(saved.get("indicator_id"))),
        tone="stop", title="Blocked - not recorded as a threshold")

    notes = saved.get("validation_notes")
    if notes:
        st.markdown("**Why it was refused**")
        theme.trace(notes)


# The CHECK constraints on threshold_proposal_condition, in the words a reviewer needs.
# These are the LAST line of defence, below the validator and below this screen: they are
# enforced by MySQL, so a threshold that reaches one is one that got past everything else.
# Left untranslated it reads "OperationalError (3819, Check constraint 'ck_tpc_percent_range'
# is violated)", which tells a reviewer nothing about the two numbers they just typed.
_CONSTRAINTS = {
    "ck_tpc_percent_range": (
        "One of these values is outside 0 to 100, and this indicator is measured as a "
        "<b>percentage</b>. Nothing was recorded.<br><br>The database itself refuses it, "
        "which is deliberate: a percentage of 250 would evaluate every future reading "
        "against a band that cannot be reached."),
    "ck_tpc_between_has_both_ends": (
        "The amber band has no upper bound, so there would be no value at which amber "
        "becomes red and the status could not be decided. Nothing was recorded."),
    "ck_tpc_condition_is_usable": (
        "One of the bands has neither a comparison nor explanatory text, so nothing could "
        "ever be evaluated against it. Nothing was recorded."),
    "uq_one_current_threshold_per_indicator": (
        "This indicator already has a current threshold and the previous one could not be "
        "superseded cleanly, so nothing was changed. Reload the page and try again."),
}


def _constraint_in(message):
    """Return a readable explanation if the database refused this, else None."""
    for name, explanation in _CONSTRAINTS.items():
        if name in message:
            return explanation
    return None


def _edge_guidance(result):
    """Say which way round the two numbers go, before anybody types them.

    The direction is a property of the indicator, not a preference: for an indicator where
    lower is better - overdue items, failures, breaches - green is the SMALL number. For one
    where higher is better - completion rates, coverage - green is the LARGE one. Getting it
    backwards produces bands that overlap, and the validator rejects the whole threshold.
    """
    lower_better = str(result.get("direction") or "") == "lower_is_better"
    if lower_better:
        body = ("For this indicator <b>lower is better</b>, so the green edge is the "
                "<b>smaller</b> number and the red edge is the <b>larger</b> one."
                "<br><br>Green: at or below the green edge. Amber: between the two. "
                "Red: above the red edge.")
    else:
        body = ("For this indicator <b>higher is better</b>, so the green edge is the "
                "<b>larger</b> number and the red edge is the <b>smaller</b> one."
                "<br><br>Green: at or above the green edge. Amber: between the two. "
                "Red: below the red edge.")
    theme.alert(body, tone="info", title="Which way round")


def _check_edges(result, green_edge, red_edge):
    """Warn about reversed or equal edges as they are typed. Returns True if unusable.

    The validator catches this anyway - reversed bands overlap, and it refuses the whole
    threshold. But it only catches it on submit, and the refusal then arrives as three
    overlap errors that read like a fault in the system rather than two numbers the wrong
    way round. Saying so here, in the words that describe what was typed, is the difference
    between a correction and a mystery.
    """
    if green_edge is None or red_edge is None:
        return False
    lower_better = str(result.get("direction") or "") == "lower_is_better"

    if float(green_edge) == float(red_edge):
        theme.alert(
            "The green and red edges are the same number, so there is no amber band "
            "between them and a value on the edge would satisfy two bands at once. "
            "Give them different values.",
            tone="stop", title="Edges are identical")
        return True

    reversed_edges = (float(green_edge) > float(red_edge)) if lower_better \
        else (float(green_edge) < float(red_edge))
    if reversed_edges:
        theme.alert(
            "These are the wrong way round. Lower is %s for this indicator, so green "
            "should be the %s number &mdash; you have green at <b>%g</b> and red at "
            "<b>%g</b>.<br><br>As entered, the three bands would overlap and the same "
            "recorded value would count as green and red at once, so the threshold would "
            "be refused."
            % ("better" if lower_better else "worse",
               "smaller" if lower_better else "larger",
               float(green_edge), float(red_edge)),
            tone="stop", title="Green and red are reversed")
        return True
    return False


def _option_card(opt):
    flags = []
    if opt.get("recommended"):
        flags.append(theme.pill("RECOMMENDED", "good"))
    if opt.get("ai_pick"):
        flags.append(theme.pill("AI PICKED THE METHOD", "info"))
    if opt.get("needs_reason"):
        flags.append(theme.pill("NEEDS A REASON", "warn"))
    status = str(opt.get("validation_status") or "").lower()
    if status == "failed":
        flags.append(theme.pill("VALIDATION FAILED", "stop"))
    elif status == "warnings":
        flags.append(theme.pill("WARNINGS", "warn"))

    with st.expander("%s   %s" % (opt["key"], opt["label"]),
                     expanded=bool(opt.get("recommended"))):
        st.markdown(" ".join(flags), unsafe_allow_html=True)
        theme.kv([
            ("Method", theme.escape(opt.get("method_code"))),
            ("Route", theme.escape(str(opt.get("route") or "").replace("_", " "))),
            ("Where the method came from", theme.escape(opt.get("method_source"))),
        ])

        conditions = opt.get("conditions") or []
        if conditions:
            st.markdown("**The bands**")
            rows = "".join(
                f"<tr><td style='padding:0.3rem 0.8rem 0.3rem 0'>"
                f"{theme.band_pill(c['band'])}</td>"
                f"<td style='padding:0.3rem 0;color:#cdd9e5;font-size:0.88rem'>"
                f"{theme.escape(_condition_text(c))}</td></tr>"
                for c in conditions)
            st.markdown(f"<table class='uc-kv'>{rows}</table>", unsafe_allow_html=True)

        for finding in opt.get("validation_findings") or []:
            theme.alert(theme.escape(finding["message"]),
                        tone=SEVERITY_TONE.get(finding["severity"], "info"),
                        title=theme.escape(finding["severity"]))

        if opt.get("trace"):
            st.markdown("**How the numbers were arrived at**")
            theme.trace(opt["trace"])


def _condition_text(c):
    if c.get("qualitative_note"):
        return c["qualitative_note"]
    op = (c.get("operator") or "").lower()
    low, high, unit = c.get("value_low"), c.get("value_high"), c.get("unit") or ""
    words = {"lt": "less than", "lte": "at most", "gt": "more than", "gte": "at least",
             "eq": "exactly", "between": "more than %s, up to" % low}
    if op == "between":
        return "%s %s %s".strip() % (words["between"], high, unit)
    return "%s %s %s".strip() % (words.get(op, op), low, unit)


def _choose(indicator_id, option_key, reviewer, frequency, reason, manual,
            green_edge, red_edge):
    from types import SimpleNamespace

    freq = None if frequency.startswith("(") else frequency
    bands = None
    if manual:
        if green_edge is None or red_edge is None:
            theme.alert("A hand-entered threshold needs both edges.", tone="warn",
                        title="Incomplete")
            return
        bands = SimpleNamespace(green_edge=float(green_edge), red_edge=float(red_edge))

    request = SimpleNamespace(
        indicator_id=indicator_id, option_key=option_key, chosen_by=reviewer,
        risk_id=None, record_frequency=freq,
        reason=(reason or "").strip() or None, manual=bands)

    try:
        saved = data.services()["thresholds"].choose(request)
    except Exception as exc:                                   # noqa: BLE001
        message = str(exc)
        constraint = _constraint_in(message)
        if "reason" in message.lower() and not constraint:
            theme.alert(
                theme.escape(message)
                + "<br><br>Nothing was recorded. Choosing anything other than the "
                  "recommended option is an override, and an override that nobody had to "
                  "justify is indistinguishable from a mistake six months later.",
                tone="warn", title="Reason required")
        elif constraint:
            theme.alert(constraint, tone="stop", title="Refused by the database")
        else:
            theme.alert(f"{theme.escape(type(exc).__name__)} &mdash; "
                        f"{theme.escape(message[:400])}",
                        tone="stop", title="Not recorded")
        return

    st.session_state["uc_threshold_saved"] = saved
    st.session_state.pop("uc_options", None)
    st.session_state.pop("uc_opt_for", None)
    st.rerun()


def _trim(text, limit):
    text = str(text or "")
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "..."
