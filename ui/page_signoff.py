"""Stage 5: the gates a proposal must clear before it becomes an approved rule.

Approving a threshold is what turns it into THE RULE: effective-dated, versioned, with a
named approver. Five gates, and none of them can be skipped by a flag - there is no
auto-approve control on this screen because there is none in the system.

An approval SUPERSEDES its predecessor rather than replacing it. The old row keeps its
effective_from and gains an effective_to, which is what lets anyone ask "which threshold was
in force on this date, and who approved it?" and get an answer. That question is the entire
reason the stage exists, so the history is shown beside the in-force list rather than hidden.

TWO FIELDS ARE NEVER DEFAULTED. The residual-risk consequence and the second-line reviewer
exist nowhere in the source library. The screen asks for them and refuses without them,
because inventing either would put fabricated governance content behind somebody's name.
"""
from __future__ import annotations

import streamlit as st

from ui import data, theme

OWNER_LABELS = {
    "residual_risk_consequence": "Residual-risk consequence",
    "second_line_reviewer": "Second-line reviewer",
}


def render():
    theme.page_title(
        "Sign-off",
        "A proposal becomes the rule only when a named person clears five gates. "
        "Superseded versions are kept, never overwritten.")

    tab_wait, tab_force, tab_gates = st.tabs(
        ["Awaiting approval", "In force", "The five gates"])

    with tab_wait:
        _awaiting()
    with tab_force:
        _in_force()
    with tab_gates:
        _gates()


# ===================================================================== awaiting
def _awaiting():
    waiting = data.signoff_waiting()

    # WHERE DID MY INDICATOR GO. This list holds only thresholds that are chosen and NOT
    # yet in force, which is correct and completely opaque from the outside: an indicator
    # already approved simply is not here, and the screen used to give no hint why. Naming
    # the ones that are already in force answers the question before it is asked.
    in_force = data.signoff_in_force()
    if in_force:
        theme.note(
            "Already approved and therefore not listed here: <b>%s</b>. They are on the "
            "<b>In force</b> tab. A threshold leaves this list the moment it becomes the "
            "rule."
            % ", ".join(theme.escape(r["indicator_id"]) for r in in_force))

    if not waiting:
        theme.alert(
            "Nothing is awaiting approval. A threshold arrives here once somebody has "
            "chosen it in <b>Set a threshold</b>, and leaves once it is approved.",
            tone="info", title="Nothing waiting")
        return

    reviewer = (st.session_state.get("reviewer") or "").strip()
    if not reviewer:
        theme.alert("Type your name in the sidebar. Every approval records who gave it.",
                    tone="warn", title="Name required")

    labels = {"%s   %s" % (i["proposal"]["indicator_id"], i["proposal"]["proposal_id"]): i
              for i in waiting}
    picked = st.selectbox("Threshold", list(labels), key="so_pick")
    item = labels[picked]
    proposal = item["proposal"]
    blockers = list(item["blockers"])
    warnings = item["warnings"]

    theme.kv([
        ("Proposal", theme.escape(proposal["proposal_id"])),
        ("Indicator", theme.escape(proposal["indicator_id"])),
        ("Route", theme.escape(str(proposal.get("route") or "").replace("_", " "))),
        ("Chosen by", theme.escape(proposal.get("chosen_by"))),
        ("Validation", theme.escape(proposal.get("validation_status"))),
        ("Recording frequency", theme.escape(proposal.get("record_frequency"))),
    ])

    # ---- what the record is still missing -----------------------------------
    missing = data.record_missing(proposal)
    owner_missing = [f for f, _, _ in missing if f in data.OWNER_ONLY_FIELDS]
    derivable_missing = [(f, label, src) for f, label, src in missing
                         if f not in data.OWNER_ONLY_FIELDS]

    if derivable_missing:
        theme.alert(
            "These are fields the system derives for itself, and they are missing: "
            + "; ".join(theme.escape(label) for _, label, _ in derivable_missing)
            + ".<br><br>Run <b>python main.py revalidate --apply</b> to fill them.",
            tone="warn", title="Derivable fields outstanding")

    supplied = {}
    if owner_missing:
        st.markdown("### What only a risk owner can answer")
        theme.note(
            "Neither of these exists anywhere in the source library, and neither is "
            "defaulted. A residual-risk consequence states what a breach means for the "
            "bank's residual risk rating; a second-line reviewer names the person who gave "
            "independent challenge. Inventing either would put fabricated governance "
            "content behind your name.")
        if "residual_risk_consequence" in owner_missing:
            supplied["residual_risk_consequence"] = st.text_area(
                OWNER_LABELS["residual_risk_consequence"], key="so_rrc", height=80,
                placeholder="What a breach of this threshold means for the residual risk "
                            "rating")
        if "second_line_reviewer" in owner_missing:
            supplied["second_line_reviewer"] = st.text_input(
                OWNER_LABELS["second_line_reviewer"], key="so_slr",
                placeholder="Name of the independent reviewer")

    supplied = {k: v.strip() for k, v in supplied.items() if (v or "").strip()}

    # The record gate is re-evaluated against what has been typed, so the screen does not
    # keep objecting to a field the user has just filled in.
    still_missing = [f for f in owner_missing if f not in supplied] + \
                    [f for f, _, _ in derivable_missing]
    blockers = [b for b in blockers if not b.startswith("[record]")]
    if still_missing:
        blockers.append(
            "[record] The minimum recommendation record is incomplete. Missing: "
            + "; ".join(OWNER_LABELS.get(f, f) for f in still_missing))

    # ---- self-approval -------------------------------------------------------
    self_reason = None
    is_self = (proposal.get("chosen_by") or "").strip().lower() == reviewer.lower() \
        and bool(reviewer)
    if is_self:
        theme.alert(
            "You chose this threshold, so approving it is a <b>self-approval</b> with no "
            "independent check. That is permitted in a pilot but never silently &mdash; the "
            "record has to show that nobody else looked.",
            tone="warn", title="Four eyes not available")
        self_reason = st.text_input(
            "Why are you approving your own threshold?", key="so_self",
            placeholder="Required. Recorded on the approval.")

    note = st.text_input("Note for the record (optional)", key="so_note")

    # ---- the gates -----------------------------------------------------------
    st.markdown("### Gates")
    if blockers:
        for blocker in blockers:
            gate, text = _split_gate(blocker)
            theme.alert(theme.escape(text), tone="stop",
                        title="Gate not met: %s" % theme.escape(gate))
    else:
        theme.alert(
            "Every gate is satisfied. Approving will make this the rule for "
            "<b>%s</b>, effective today, with your name on it."
            % theme.escape(proposal["indicator_id"]),
            tone="good", title="Ready to approve")

    for warning in warnings:
        theme.alert(theme.escape(warning), tone="warn", title="Approving as read")

    col_a, col_b = st.columns([1, 3])
    with col_a:
        do_approve = st.button("Approve", type="primary",
                               disabled=bool(blockers) or not reviewer)
    with col_b:
        if owner_missing and supplied:
            if st.button("Save these fields without approving"):
                _supply(proposal["indicator_id"], supplied)

    if do_approve:
        _approve(proposal, reviewer, note, self_reason, supplied, is_self)

    done = st.session_state.get("uc_signoff_done")
    if done:
        theme.alert(
            "Approved as <b>%s</b>, effective <b>%s</b>. The previous version, if there was "
            "one, is now marked superseded with an end date &mdash; it was not deleted."
            % (theme.escape(done["approval_id"]), theme.escape(done["effective_from"])),
            tone="good", title="In force")


def _supply(indicator_id, supplied):
    try:
        data.supply_record_fields(indicator_id, supplied)
    except Exception as exc:                                   # noqa: BLE001
        theme.alert(theme.escape(str(exc)[:300]), tone="stop", title="Not saved")
        return
    theme.alert("Saved onto the proposal. It is still a proposal &mdash; nothing was "
                "approved.", tone="good", title="Saved")
    st.rerun()


def _approve(proposal, reviewer, note, self_reason, supplied, is_self):
    import datetime as dt

    if is_self and not (self_reason or "").strip():
        theme.alert(
            "A self-approval needs a written reason. Nothing was approved.",
            tone="warn", title="Reason required")
        return
    try:
        approval_id, warnings = data.approve(
            proposal["proposal_id"], reviewer, note=(note or "").strip() or None,
            self_approval_reason=(self_reason or "").strip() or None,
            extra=supplied)
    except ValueError as exc:
        theme.alert(
            "<br>".join(theme.escape(line) for line in str(exc).split("\n")),
            tone="stop", title="Not approved")
        return
    except Exception as exc:                                   # noqa: BLE001
        theme.alert(f"{theme.escape(type(exc).__name__)} &mdash; "
                    f"{theme.escape(str(exc)[:300])}",
                    tone="stop", title="Not approved")
        return

    st.session_state["uc_signoff_done"] = {
        "approval_id": approval_id,
        "effective_from": dt.date.today().isoformat(),
    }
    st.rerun()


# ===================================================================== in force
def _in_force():
    rows = data.signoff_in_force()
    if not rows:
        theme.alert(
            "No threshold is in force. Until one is approved, every threshold in the "
            "system is a proposal by the system's own account &mdash; which is what should "
            "be true before anybody has signed anything.",
            tone="info", title="Nothing in force")
    else:
        st.markdown("## In force (%d)" % len(rows))
        for row in rows:
            theme.panel(
                f"<div style='display:flex;justify-content:space-between;"
                f"align-items:center;gap:0.8rem'>"
                f"<span style='font-weight:650;color:#e6edf3'>"
                f"{theme.escape(row['indicator_id'])}</span>"
                f"{theme.pill('VERSION %s' % row.get('version'), 'good')}</div>"
                f"<table class='uc-kv' style='margin-top:0.45rem'>"
                f"<tr><td class='k'>Approval</td><td>"
                f"{theme.escape(row['approval_id'])}</td></tr>"
                f"<tr><td class='k'>Approved by</td><td>"
                f"{theme.escape(row.get('approved_by'))}</td></tr>"
                f"<tr><td class='k'>Effective from</td><td>"
                f"{data.fmt_date(row.get('effective_from'))}</td></tr>"
                + (f"<tr><td class='k'>Self-approval reason</td><td>"
                   f"{theme.escape(row.get('self_approval_reason'))}</td></tr>"
                   if row.get("self_approval_reason") else "")
                + "</table>")

    history = data.signoff_history()
    superseded = [h for h in history if h.get("status") != "approved"
                  or h.get("effective_to")]
    if superseded:
        st.markdown("## Superseded and withdrawn (%d)" % len(superseded))
        theme.note(
            "Kept, not deleted. This is what makes 'which threshold was in force on this "
            "date, and who approved it?' an answerable question.")
        for row in superseded:
            theme.kv([
                ("Approval", theme.escape(row["approval_id"])),
                ("Indicator", theme.escape(row["indicator_id"])),
                ("Version", row.get("version")),
                ("Status", theme.pill(str(row.get("status", "")).upper(), "plain")),
                ("In force", "%s to %s" % (data.fmt_date(row.get("effective_from")),
                                           data.fmt_date(row.get("effective_to"))
                                           or "present")),
                ("Withdrawal reason", theme.escape(row.get("withdrawn_reason"))),
            ])
            theme.rule()


# ===================================================================== gates
def _gates():
    theme.note(
        "Sign-off is what turns a proposal into an approved, effective-dated rule with a "
        "named approver. None of these can be skipped by a flag &mdash; there is no "
        "auto-approve switch in the system, so there is none on this screen.")
    for i, (code, what, why) in enumerate(data.signoff_gates(), 1):
        st.markdown(
            f"<div class='uc-panel'>"
            f"<div style='font-weight:650;color:#e6edf3;font-size:0.93rem'>"
            f"{i}. {theme.escape(what)}"
            f"<span style='margin-left:0.6rem'>{theme.pill(code, 'info')}</span></div>"
            f"<div style='font-size:0.87rem;color:#8b949e;margin-top:0.4rem;"
            f"line-height:1.6'>{theme.escape(why)}</div></div>",
            unsafe_allow_html=True)


def _split_gate(blocker):
    text = str(blocker or "")
    if text.startswith("[") and "]" in text:
        gate, rest = text[1:].split("]", 1)
        return gate, rest.strip()
    return "gate", text
