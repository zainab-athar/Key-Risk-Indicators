"""The minimum recommendation record (NG-03) - what a threshold must carry to be auditable.

The concept paper requires every threshold recommendation to be complete enough to
CHALLENGE, TEST and AUDIT, and names the minimum content. Bands plus a chooser's name does
not meet that bar: without the breach action and escalation route a committee cannot tell
what happens when the threshold is breached, without the residual-risk consequence it cannot
tell why the breach matters, and without provenance it cannot tell where the figure came
from at all.

THREE OF THE SEVEN FIELDS COME FROM THE LIBRARY and are filled automatically. The rest do
not exist in the source workbook, so they cannot be invented - they are collected from the
person setting the threshold, and until they are supplied the record names its own gaps in
`record_gaps`. An incomplete record that says which fields are missing can be acted on; one
that simply omits them looks finished and is not.

Nothing here blocks a threshold. The paper makes these Stage-4 obligations, but the two
fields that are absent from the bank's own data are absent for everybody - failing every
threshold in the library would stop the pilot rather than improve the record. So the gap is
reported loudly, on the proposal and in every report, and closing it is a data task with a
named owner.
"""
from __future__ import annotations

import datetime as dt

# field -> (human label, where it comes from)
MINIMUM_RECORD = [
    ("breach_action", "Breach action - what is done when the threshold is breached",
     "indicator.trigger_action"),
    ("escalation_route", "Escalation route - who is told, and in what forum",
     "indicator.escalation_route"),
    ("residual_risk_consequence",
     "Residual-risk consequence - what a breach means for the residual risk rating",
     "supplied by the person setting the threshold"),
    ("breach_owner", "Breach owner - accountable for responding",
     "indicator.data_owner (UNCONFIRMED placeholder)"),
    ("second_line_reviewer", "Second-line reviewer - independent challenge",
     "supplied by the person setting the threshold"),
    ("source_provenance", "Provenance - where the figure came from",
     "derived from the route"),
    ("next_review_date", "Recalibration / next review date",
     "derived from the recording frequency"),
]

# How long a threshold may stand before it must be revisited, by recording frequency. A
# threshold with no review date is a threshold nobody ever re-examines.
REVIEW_MONTHS = {
    "daily": 3, "weekly": 3, "fortnightly": 6, "monthly": 6,
    "quarterly": 12, "semiannual": 12, "annual": 12, "per_event": 12,
}

_PLACEHOLDER_MARKER = " [UNCONFIRMED placeholder - no owner has signed this off]"


def _provenance(proposal, indicator):
    """Where this threshold's numbers came from, in words a committee can check."""
    route = proposal.get("route")
    if route == "binding":
        basis = indicator.get("threshold_basis") or "unspecified basis"
        confirmed = indicator.get("threshold_basis_confirmed")
        carried = [c.get("carried_from_rule_id") for c in (proposal.get("conditions") or [])
                   if c.get("carried_from_rule_id")]
        text = (f"ADOPTED VERBATIM from the indicator's existing threshold. "
                f"threshold_basis = '{basis}'. "
                f"Source text: \"{(indicator.get('threshold_raw') or '')[:200]}\"")
        if carried:
            text += f" Parsed rule id(s) carried across: {sorted(set(carried))}."
        if not confirmed:
            text += _PLACEHOLDER_MARKER
        return text
    if route == "zero_tolerance":
        return ("Zero-tolerance classification: one confirmed event is Red and is never "
                "averaged. Evidence: "
                + str(proposal.get("zero_tolerance_evidence") or "not recorded"))
    if route == "statistical":
        return (f"COMPUTED by the deterministic engine using method "
                f"'{proposal.get('method_code')}' over "
                f"{proposal.get('data_points_used') or 0} recorded observation(s)"
                + (f" ({proposal.get('data_window')})" if proposal.get("data_window") else "")
                + ". The full arithmetic is in the derivation trace on this record.")
    if route == "manual":
        return ("ENTERED BY HAND with a written reason - no statistical basis. "
                "Re-base once enough periods have been recorded. Reason given: "
                + str(proposal.get("chosen_reason") or "not recorded"))
    if route == "blocked":
        return ("NO THRESHOLD PRODUCED. " + str(proposal.get("blocked_reason") or
                                                "reason not recorded")
                + " Nothing was adopted, so there is no figure to attribute.")
    return "Route not recorded."


def next_review_date(frequency, when=None):
    when = when or dt.date.today()
    months = REVIEW_MONTHS.get((frequency or "").lower(), 12)
    # month arithmetic without dateutil: normalise to a month index
    total = (when.year * 12 + when.month - 1) + months
    year, month = divmod(total, 12)
    day = min(when.day, 28)            # 28 keeps every month valid without extra logic
    return dt.date(year, month + 1, day)


def populate(proposal, indicator):
    """Fill what the library can supply, then name what is still missing.

    Called at propose time so the record reflects the indicator as it was when the
    threshold was derived. Values already on the proposal are never overwritten - a
    residual-risk consequence supplied by a human outranks anything derivable.
    """
    proposal.setdefault("breach_action", None)
    proposal.setdefault("escalation_route", None)
    proposal.setdefault("residual_risk_consequence", None)
    proposal.setdefault("breach_owner", None)
    proposal.setdefault("second_line_reviewer", None)

    if not proposal.get("breach_action"):
        proposal["breach_action"] = indicator.get("trigger_action") or None
    if not proposal.get("escalation_route"):
        proposal["escalation_route"] = indicator.get("escalation_route") or None
    if not proposal.get("breach_owner"):
        owner = indicator.get("data_owner")
        # Every data owner in the source workbook is an AI-suggested placeholder that nobody
        # has confirmed. Carrying it unmarked would present a guess as an accountable person.
        proposal["breach_owner"] = (owner + _PLACEHOLDER_MARKER) if owner else None

    proposal["source_provenance"] = _provenance(proposal, indicator)
    if proposal.get("record_frequency") and not proposal.get("next_review_date"):
        proposal["next_review_date"] = next_review_date(proposal["record_frequency"])

    proposal["record_gaps"] = gaps_text(proposal)
    return proposal


def missing_fields(proposal):
    """Which minimum-record fields are still absent, as (field, label, source) triples."""
    out = []
    for field, label, source in MINIMUM_RECORD:
        value = proposal.get(field)
        if value is None or not str(value).strip():
            out.append((field, label, source))
    return out


def gaps_text(proposal):
    missing = missing_fields(proposal)
    if not missing:
        return None
    return ("INCOMPLETE against the minimum recommendation record (NG-03). Missing: "
            + "; ".join(f"{label} (source: {source})" for _, label, source in missing))


def is_complete(proposal):
    return not missing_fields(proposal)
