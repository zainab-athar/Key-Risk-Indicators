"""Task 4.5 - threshold validation. The last gate before a proposal is recorded.

Checks fall into three severities:

  FAIL     the threshold is wrong and must not be recorded as proposed. Overlapping
           bands, bands running the wrong way for the direction, or a zero-tolerance
           indicator that has acquired a tolerated non-zero range.
  WARN     the threshold is usable but a reviewer must look. Thin data, unit
           mismatches, qualitative conditions nobody can evaluate automatically.
  INFO     worth stating so it is not mistaken for an omission.

The dilution check is the one that matters most. Task 4.2 makes a confirmed fraud or
breach Red on the first event; the failure mode is that a later, well-meaning revision
adds "amber: 1-2 events" and the bank now formally tolerates two breaches a quarter.
Nothing about that looks wrong in a spreadsheet, so it is checked in code.
"""

from core import bands
from stage4_thresholds import binding

FAIL, WARN, INFO = "FAIL", "WARN", "INFO"

BAND_ORDER = {"green": 0, "amber": 1, "red": 2}

# Methods that smooth a series. None of these may be applied to a zero-tolerance metric,
# because smoothing is precisely how a confirmed event gets averaged out of existence.
AVERAGING_METHODS = frozenset({"mean_3m", "mean_sd_12m", "percentile_12m", "best_observed"})


def _numeric(conditions):
    """Conditions that can actually be compared. Qualitative ones are checked separately."""
    return [c for c in conditions
            if c.get("value_low") is not None and c.get("unit") != "other"]


def _edge(condition):
    """The value that separates this band from the next, as a float."""
    high = condition.get("value_high")
    low = condition.get("value_low")
    return float(high if high is not None else low)


def check(proposal, conditions, indicator):
    """Returns (status, findings) where status is 'passed' | 'warnings' | 'failed'.

    `findings` is a list of (severity, message) so the caller can print them all -
    stopping at the first problem would hide the rest from whoever has to fix them.
    """
    findings = []
    direction = proposal.get("direction")
    zero_tol = bool(proposal.get("zero_tolerance"))

    # ---- 1. is there anything at all? -------------------------------------
    if not conditions:
        findings.append((FAIL, "No threshold conditions were produced."))
        return "failed", findings

    bands_present = {c["band"] for c in conditions}
    if "green" not in bands_present:
        findings.append((FAIL, "No green band - there is no defined 'acceptable' state."))
    if "red" not in bands_present:
        findings.append((FAIL, "No red band - nothing would ever escalate."))

    # ---- 2. zero-tolerance dilution (the important one) --------------------
    #
    # Two refinements, both learned from real data rather than theory:
    #
    # SCOPE. Zero tolerance applies to SUBJECTS, not to whole indicators. IAM-RAI-020
    # reads "green: 0 privileged accounts / amber: 1 NON-privileged account" - zero
    # tolerance for privileged plus a deliberately tolerated band for everything else.
    # Only a tolerant band covering a SCOPED subject is dilution.
    #
    # AUTHORITY. You cannot dilute a threshold you adopted verbatim. On the binding
    # route the numbers came from a regulation, an SLA or the Board and we have no
    # authority to change them, so a graduated band there is reported for confirmation,
    # not failed. Dilution is a FAIL only where THIS engine constructed the bands.
    # ---- 2a. an unresolved zero-tolerance nomination ----------------------
    # The concept paper makes the authoritative zero-tolerance catalogue a management
    # decision required BEFORE production, so an indicator the detector nominated but
    # nobody has ruled on cannot quietly proceed as though the question were settled. It is
    # a WARN, not a FAIL: the threshold on the normal route may well be right, but a
    # reviewer must see that a classification decision is outstanding before signing it.
    if proposal.get("zero_tolerance_candidate") and not zero_tol:
        findings.append((WARN,
            "ZERO-TOLERANCE CLASSIFICATION UNRESOLVED: this indicator was nominated as "
            "possibly zero-tolerance but no owner has confirmed it, so the normal route was "
            "used. If it IS zero tolerance, one confirmed event must be Red and any amber "
            "band here is dilution. An owner must rule and the decision be recorded in the "
            "zero-tolerance catalogue. Evidence: "
            + str(proposal.get("zero_tolerance_evidence") or "not recorded")))

    # ---- 2b. averaging a zero-tolerance metric ----------------------------
    # The paper's first mandatory negative test. A zero-tolerance metric offered a moving
    # average must be REJECTED: averaging is how "three confirmed breaches this quarter, but
    # the twelve-month mean is 0.4, so we are amber" happens. The engine routes zero
    # tolerance before the model is ever asked, so this should be unreachable - which is
    # exactly why it is asserted rather than assumed. A guard that only holds because of the
    # order of two branches is one refactor away from not holding.
    if zero_tol:
        method = (proposal.get("method_code") or "").lower()
        if method in AVERAGING_METHODS:
            findings.append((FAIL,
                f"AVERAGING A ZERO-TOLERANCE METRIC: method '{method}' smooths the series, "
                f"but one confirmed event on this indicator must be Red on its own. An "
                f"average lets confirmed breaches cancel against clean periods, which is "
                f"the failure the zero-tolerance rule exists to prevent. Use the "
                f"zero-tolerance bands (Green = 0, Red on the first event)."))

    if zero_tol:
        authored_here = proposal.get("route") != "binding"
        severity = FAIL if authored_here else WARN
        scope = proposal.get("zero_tolerance_scope") or []
        evidence = proposal.get("zero_tolerance_evidence") or "evidence not recorded"

        def _tolerant(band):
            out = []
            for c in conditions:
                if c["band"] != band or c.get("value_low") is None:
                    continue
                permits = (float(c["value_low"]) > 0 or
                           (c.get("value_high") is not None and float(c["value_high"]) > 0))
                if permits and binding.condition_in_zero_tolerance_scope(c, scope):
                    out.append(c)
            return out

        for band in ("green", "amber"):
            offenders = _tolerant(band)
            if not offenders:
                continue
            labels = ", ".join(f"'{c.get('metric_label') or band}'" for c in offenders[:3])
            if authored_here:
                findings.append((severity,
                    f"ZERO-TOLERANCE DILUTION: this indicator is zero-tolerance ({evidence}) "
                    f"but the {band} band tolerates a non-zero count for a scoped subject "
                    f"({labels}). One confirmed event must be Red. Remove the band or drop "
                    f"the zero-tolerance classification - not both silently."))
            else:
                findings.append((severity,
                    f"Zero-tolerance element present ({evidence}), and the mandated {band} "
                    f"band tolerates a non-zero count for {labels}. This was adopted VERBATIM "
                    f"from the binding source, so it is not dilution by this engine - but "
                    f"confirm the mandate really intends a tolerated range for that subject."))

        if not any(c["band"] == "red" for c in conditions):
            findings.append((FAIL, "Zero-tolerance indicator with no red band."))
        elif scope:
            findings.append((INFO,
                f"Zero tolerance is scoped to: {', '.join(scope)}. Bands covering other "
                f"populations may legitimately tolerate a non-zero count."))

    # ---- 3. band ordering and overlap -------------------------------------
    # Compare per unit: a count condition and a percent condition are different
    # measurements and are not expected to be ordered against each other.
    by_unit = {}
    for c in _numeric(conditions):
        by_unit.setdefault(c.get("unit") or "unspecified", []).append(c)

    for unit, group in by_unit.items():
        edges = {}
        for c in group:
            edges.setdefault(c["band"], []).append(_edge(c))
        if len(edges) < 2:
            continue
        ordered = sorted(edges.items(), key=lambda kv: BAND_ORDER[kv[0]])
        seq = [(band, max(vals) if direction == "lower_is_better" else min(vals))
               for band, vals in ordered]

        for (b1, v1), (b2, v2) in zip(seq, seq[1:]):
            if direction == "lower_is_better" and v1 > v2:
                findings.append((FAIL,
                    f"Bands out of order in {unit}: {b1} edge {v1} is above {b2} edge {v2}, "
                    f"but lower is better - {b2} must be the higher value. As written the "
                    f"indicator would go green while getting worse."))
            elif direction == "higher_is_better" and v1 < v2:
                findings.append((FAIL,
                    f"Bands out of order in {unit}: {b1} edge {v1} is below {b2} edge {v2}, "
                    f"but higher is better - {b2} must be the lower value."))

        # Overlap is checked by asking whether any value actually satisfies TWO bands, not
        # by comparing edge numbers. Contiguous bands always share an edge number - amber
        # 'between g..r' ends exactly where red '> r' begins - so the old equality test
        # warned "the boundary is ambiguous" on every well-formed threshold this engine
        # produces. That is noise, and noise is how the real findings stop being read.
        # A genuine overlap means one recorded value would be reported as two bands.
        for i, c1 in enumerate(group):
            for c2 in group[i + 1:]:
                if c1["band"] == c2["band"]:
                    continue
                shared = bands.overlapping_values(c1, c2)
                if not shared:
                    continue
                # a single shared value is resolved by the documented boundary convention
                # (core/bands.py: it belongs to the better band), so it is stated rather
                # than failed; anything wider is a real ambiguity in the threshold
                pretty = ", ".join(f"{v:g}" for v in shared[:3])
                severity = INFO if len(shared) == 1 else FAIL
                better, worse = sorted((c1["band"], c2["band"]), key=BAND_ORDER.get)
                if severity is INFO:
                    findings.append((INFO,
                        f"{pretty} {unit} sits exactly on the {better}/{worse} boundary and "
                        f"is reported as {better} - a value on a shared edge belongs to the "
                        f"better band."))
                else:
                    findings.append((FAIL,
                        f"{worse} and {better} OVERLAP in {unit} at {pretty} - the same "
                        f"recorded value would satisfy both bands, so the reported status "
                        f"would depend on evaluation order rather than on the threshold."))

    # ---- 4. percentage sanity ---------------------------------------------
    for c in conditions:
        if c.get("unit") == "percent":
            for key in ("value_low", "value_high"):
                v = c.get(key)
                if v is not None and not (0 <= float(v) <= 100):
                    findings.append((FAIL,
                        f"{c['band']} band has {key} = {v} with unit 'percent' - outside 0-100."))

    # ---- 5. unit consistency with the indicator ---------------------------
    ind_unit = (indicator.get("unit") or "").strip().lower()
    cond_units = {c.get("unit") for c in conditions if c.get("unit")}
    mapped = {"percentage": "percent", "count": "count",
              "hours / days as defined": None, "other": None}.get(ind_unit, None)
    if mapped and cond_units and mapped not in cond_units:
        findings.append((WARN,
            f"The indicator's unit is '{indicator.get('unit')}' but the bands are expressed "
            f"in {sorted(u for u in cond_units if u)}. Compound thresholds legitimately mix "
            f"units, so this is not automatically wrong - but confirm the indicator-level "
            f"unit is right."))

    # ---- 6. data adequacy (COMPUTED statistical thresholds only) ----------
    # A hand-entered threshold is exempt: having no observations is the entire reason it
    # exists. Judging it by the data-adequacy rule for computed bands failed every manual
    # entry on the statistical route, which is precisely the case manual entry is for.
    is_manual = proposal.get("method_code") == "manual_entry"
    if proposal.get("route") == "statistical" and not is_manual:
        n = proposal.get("data_points_used") or 0
        if n == 0:
            findings.append((FAIL, "Statistical route with zero observations used."))
        elif n < 6:
            findings.append((WARN,
                f"Only {n} observation(s) behind these bands. Thin history makes the numbers "
                f"unstable; re-base once more periods are recorded."))
    elif is_manual:
        findings.append((WARN,
            "Hand-entered threshold with no statistical basis. It is a starting point so "
            "measurement can begin - re-base it once enough periods are recorded."))

    # ---- 7. conditions a machine cannot evaluate --------------------------
    manual = [c for c in conditions if c.get("needs_human")]
    if manual:
        labels = ", ".join(sorted({(c.get("metric_label") or c["band"]) for c in manual})[:4])
        findings.append((WARN,
            f"{len(manual)} condition(s) need human interpretation ({labels}). These are "
            f"qualitative or were parsed with low confidence, and are carried through as "
            f"text rather than dropped - Stage 6 cannot evaluate them automatically."))

    # ---- 8. unconfirmed mandate -------------------------------------------
    if proposal.get("route") == "binding" and not indicator.get("threshold_basis_confirmed"):
        findings.append((WARN,
            "Adopted as a binding threshold, but threshold_basis is an AI-suggested "
            "placeholder that nobody has confirmed (Stage 0 finding 6.5). Verify the mandate "
            "with the indicator owner before Stage 5 sign-off."))

    # ---- 9. the minimum recommendation record (NG-03) ---------------------
    # A threshold has to be complete enough to challenge, test and audit. Reported rather
    # than failed: two of the seven fields do not exist anywhere in the source workbook, so
    # failing on them would block every threshold in the library rather than improve any
    # record. The gap is named field by field so it can be closed, and it travels on the
    # proposal in `record_gaps` as well as appearing here.
    from stage4_thresholds import record as record_mod

    missing = record_mod.missing_fields(proposal)
    if missing:
        findings.append((WARN,
            "MINIMUM RECORD INCOMPLETE (NG-03): a threshold recommendation must be complete "
            "enough to challenge, test and audit. Still missing - "
            + "; ".join(label for _, label, _ in missing)
            + ". Until these are supplied this is a partial recommendation, not an "
              "auditable record."))
    else:
        findings.append((INFO,
            "Minimum recommendation record (NG-03) is complete: breach action, escalation "
            "route, residual-risk consequence, breach owner, second-line reviewer, "
            "provenance and next review date are all recorded."))

    if any(sev == FAIL for sev, _ in findings):
        return "failed", findings
    if any(sev == WARN for sev, _ in findings):
        return "warnings", findings
    findings.append((INFO, "All checks passed."))
    return "passed", findings


def format_findings(findings, indent="    "):
    return "\n".join(f"{indent}[{sev}] {msg}" for sev, msg in findings)
