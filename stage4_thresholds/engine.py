"""Stage 4 orchestration - runs the four checks in the order governance requires.

    1. BINDING?        (4.1)  a mandate already sets the number -> adopt it verbatim
    2. ZERO TOLERANCE? (4.2)  one event is Red -> fixed bands, never averaged
    3. otherwise       (4.4)  ask the AI for a METHOD, then (4.3) compute deterministically
    4. VALIDATE        (4.5)  and refuse to record anything that fails

The order is the control. Asking the AI first and checking mandates afterwards would
mean a model had already suggested an approach for a figure the bank has no authority
to change - and whoever read that suggestion would be anchored by it.

Nothing here activates a threshold. Everything produced is a PROPOSAL for Stage 5.
"""
from core import db as dbmod
from stage4_thresholds import (binding, calculator, methods, recommend, record,
                              validate)


def propose_for_indicator(conn, indicator_id, risk_id=None, source_session_id=None,
                          llm=None, observations=None):
    """Derive one threshold proposal. Returns a dict ready for store.save_proposal().

    `observations` may be passed in to compute from an explicit series without touching
    the database - used by the calculator demo so the arithmetic can be shown before
    Stage 6 exists. Anything passed that way is marked in the trace and is NOT recorded.
    """
    indicator = dbmod.get_indicator_full(conn, indicator_id)
    if indicator is None:
        raise ValueError(f"unknown indicator: {indicator_id}")

    rules = indicator.get("threshold_rules") or []
    supplied = observations is not None
    if not supplied:
        observations = dbmod.get_observations(conn, indicator_id)

    proposal = {
        "indicator_id": indicator_id,
        "risk_id": risk_id,
        "source_session_id": source_session_id,
        "indicator": indicator,               # kept for printing; not persisted
        "ai_rationale": None,
        "data_points_used": None,
        "data_window": None,
        "blocked_reason": None,
    }

    # ---- 4.2 first as a classification (it changes what a valid threshold looks like)
    # The scope travels with the verdict: zero tolerance applies to subjects (privileged,
    # critical, fraud), not to the whole indicator, and validate.py needs it to tell a
    # legitimate carve-out from real dilution.
    is_zero_tol, zt_evidence, zt_scope = binding.detect_zero_tolerance(indicator, rules)
    proposal["zero_tolerance"] = 1 if is_zero_tol else 0
    proposal["zero_tolerance_evidence"] = zt_evidence if is_zero_tol else None
    proposal["zero_tolerance_scope"] = zt_scope           # not persisted; validation only

    # A NOMINATION nobody has ruled on. Only an owner-confirmed entry takes the
    # zero-tolerance route, so this indicator continues on its normal route - but the open
    # question travels WITH the proposal rather than being dropped, because "we thought this
    # might be zero tolerance and never decided" is exactly what has to reach a reviewer.
    proposal["zero_tolerance_candidate"] = (
        1 if (not is_zero_tol and binding.zero_tolerance_candidate(zt_evidence)) else 0)
    if proposal["zero_tolerance_candidate"]:
        proposal["zero_tolerance_evidence"] = zt_evidence

    # ---- 4.1 binding rules -------------------------------------------------
    binding_source, binding_note = binding.detect_binding(indicator)
    direction = binding.infer_direction(indicator, rules)

    if binding_source and rules:
        proposal.update({
            "route": methods.ROUTE_BINDING,
            "binding_source": binding_source,
            "method_code": "adopt_binding_rule",
            "method_source": "rule",
            "direction": direction,
            "calc_trace": ("BINDING - no calculation performed.\n"
                           f"  {binding_note}\n"
                           f"  {len(rules)} parsed condition(s) adopted verbatim from "
                           f"threshold_rule.\n"
                           "  The AI was NOT consulted: the figure is set outside this "
                           "process, so there was no method to choose."),
        })
        conditions = binding.adopt_binding_conditions(rules)

    elif binding_source and not rules:
        # A mandate exists but Stage 0 could not parse it into conditions. Guessing the
        # numbers would be inventing a mandated threshold - the worst possible failure.
        proposal.update({
            "route": "blocked",
            "binding_source": binding_source,
            "method_code": "adopt_binding_rule",
            "method_source": "rule",
            "direction": direction,
            "calc_trace": None,
            "blocked_reason": (
                f"Threshold is externally mandated ({binding_source}) but no structured "
                "conditions were parsed from the source text, so there is nothing to adopt. "
                "The mandated figure must be entered by hand from the source document - it "
                "cannot be inferred or computed."),
        })
        conditions = []

    # ---- 4.2 zero tolerance ------------------------------------------------
    elif is_zero_tol:
        # Two sub-cases, and the difference matters.
        #
        # If the indicator ALREADY has parsed bands, they are kept. Those bands typically
        # encode the zero-tolerance element correctly AND a graduated tier for the
        # non-scoped population - e.g. IAM-KRI-002: "0 critical/privileged orphans AND
        # <=1% total; amber 1 critical OR >1-3% total". Replacing that with a flat
        # "green 0 / red >=1 count" would delete the percentage tiers and the
        # privileged/total distinction. Substituting a cruder rule for a richer one is
        # itself a form of the dilution this stage exists to prevent.
        #
        # Only when there are no parsed bands at all does the engine construct the
        # canonical zero-tolerance pair.
        if rules:
            conditions = binding.adopt_binding_conditions(rules)
            trace = ("ZERO TOLERANCE - no statistics applied.\n"
                     f"  evidence: {zt_evidence}\n"
                     f"  scope: {', '.join(zt_scope) or 'unscoped'}\n"
                     f"  {len(rules)} existing parsed condition(s) PRESERVED rather than "
                     "replaced: they already encode the zero-tolerance element plus any "
                     "graduated tier for the non-scoped population, and substituting a "
                     "flat 0/1 count would delete that detail.\n"
                     "  The AI was NOT consulted - averaging is prohibited here.")
        else:
            conditions = binding.zero_tolerance_conditions(rules)
            trace = ("ZERO TOLERANCE - no statistics applied.\n"
                     f"  evidence: {zt_evidence}\n"
                     f"  scope: {', '.join(zt_scope) or 'unscoped'}\n"
                     "  No existing parsed bands, so the canonical pair was constructed: "
                     "Green = 0 confirmed events, Red on the first.\n"
                     "  No amber band: a tolerated non-zero range would contradict the "
                     "classification (see validate.py dilution check).\n"
                     "  The AI was NOT consulted - averaging is prohibited here.")
        proposal.update({
            "route": methods.ROUTE_ZERO_TOLERANCE,
            "binding_source": None,
            "method_code": "zero_tolerance",
            "method_source": "rule",
            "direction": direction if rules else methods.LOWER_IS_BETTER,
            "calc_trace": trace,
        })

    # ---- 4.4 + 4.3 statistical route ---------------------------------------
    else:
        advice = recommend.recommend_method(indicator, len(observations), llm=llm)
        method_code = advice["method_code"]
        direction = advice.get("direction") or direction
        method = methods.get(method_code)

        proposal.update({
            "route": methods.ROUTE_STATISTICAL,
            "binding_source": None,
            "method_code": method_code,
            "method_source": advice["method_source"],
            "direction": direction,
            "ai_rationale": _combine(advice.get("rationale"), advice.get("concerns")),
        })

        unit = "percent" if (indicator.get("unit") or "").lower() == "percentage" else "count"
        try:
            # A MATERIAL DENOMINATOR CHANGE BLOCKS THE RECOMMENDATION, before any
            # arithmetic runs. A rate computed across a period where the in-scope population
            # moved attributes a change in the denominator to a change in the risk - and the
            # resulting threshold looks derived from a year of evidence while resting on two
            # incomparable halves. Refused rather than rebased: choosing which periods are
            # comparable is a judgement, and guessing it manufactures a plausible wrong
            # baseline.
            calculator.check_denominator(observations)

            conditions, trace = calculator.calculate(
                method_code, observations, direction, unit=unit,
                metric_label=indicator.get("name"))

            # Where the population is not recorded at all, the check above cannot fire.
            # Say so on the record instead of letting silence read as a clean result.
            known, total, note = calculator.denominator_confidence(observations)
            if known < total:
                trace += "\n  denominator: " + note
            proposal["data_points_used"] = len(observations)
            proposal["data_window"] = _window(observations)
            proposal["calc_trace"] = (
                (trace + "\n  NOTE: computed from a SUPPLIED series, not from recorded "
                         "observations. Illustrative only - not recorded as a proposal.")
                if supplied else trace)
        except calculator.DenominatorChanged as exc:
            proposal.update({
                "route": "blocked",
                "calc_trace": None,
                "data_points_used": len(observations),
                "blocked_reason": (
                    f"MATERIAL DENOMINATOR CHANGE - no threshold computed. {exc} "
                    f"This is a mandatory block: the series is not comparable end to end, so "
                    f"any statistic derived from it would be measuring the population change "
                    f"as if it were a change in risk."),
            })
            conditions = []
        except calculator.InsufficientData as exc:
            proposal.update({
                "route": "blocked",
                "calc_trace": None,
                "data_points_used": len(observations),
                "blocked_reason": (
                    f"{exc}. The statistical route needs measured history and "
                    f"indicator_observation holds {len(observations)} row(s) for this "
                    f"indicator. Populating it is Stage 6 (Turn On Live Tracking). "
                    f"No threshold is proposed rather than one computed from too little "
                    f"data or invented."),
            })
            conditions = []

    # ---- the minimum recommendation record (NG-03) --------------------------
    # Filled BEFORE validation, so the validator can report on the record's completeness
    # rather than only on the bands. conditions are attached first because provenance for
    # the binding route cites the parsed rule ids it carried across.
    proposal["conditions"] = conditions
    record.populate(proposal, indicator)

    # ---- 4.5 validation ----------------------------------------------------
    if conditions:
        status, findings = validate.check(proposal, conditions, indicator)
    elif proposal["route"] == "blocked":
        status, findings = "failed", [(validate.INFO, proposal["blocked_reason"])]
        # An open classification question survives a block. "No threshold was produced AND
        # nobody has ruled on whether this is zero-tolerance" is two facts a reviewer needs,
        # and dropping the second because the first happened would hide it exactly when
        # somebody is looking at this indicator.
        if proposal.get("zero_tolerance_candidate"):
            findings.append((validate.WARN,
                "ZERO-TOLERANCE CLASSIFICATION UNRESOLVED: nominated as possibly "
                "zero-tolerance, but no owner has confirmed it. If it IS zero tolerance, one "
                "confirmed event must be Red and no amber band is permissible. Evidence: "
                + str(proposal.get("zero_tolerance_evidence") or "not recorded")))
        if proposal.get("record_gaps"):
            findings.append((validate.WARN, proposal["record_gaps"]))
    else:
        status, findings = "failed", [(validate.FAIL, "No conditions produced.")]

    proposal["validation_status"] = status
    proposal["validation_findings"] = findings
    proposal["validation_notes"] = validate.format_findings(findings, indent="")
    proposal["conditions"] = conditions
    proposal["status"] = "blocked" if proposal["route"] == "blocked" else (
        "blocked" if status == "failed" else "proposed")
    return proposal


def _combine(rationale, concerns):
    parts = [p for p in (rationale, concerns) if p]
    return "  ".join(parts) if parts else None


def _window(observations):
    if not observations:
        return None
    ends = sorted(str(o["period_end"]) for o in observations if o.get("period_end"))
    return f"{ends[0]} to {ends[-1]}" if ends else None


def propose_for_queue(conn, llm=None, created_by="unknown", limit=None):
    """Run the engine over everything Stage 3 accepted and has no proposal for yet.

    This is the seam between the stages: Stage 3's `accepted_for_thresholds()` is
    literally the input queue here, so an indicator only reaches the threshold engine
    after a human accepted it against a specific risk.
    """
    from stage3_review import store as review_store
    from stage4_thresholds import store as threshold_store

    accepted = review_store.accepted_for_thresholds(conn)
    done = threshold_store.indicators_with_proposals(conn)

    queue, seen = [], set()
    for row in accepted:
        key = (row["indicator_id"], row.get("risk_id"))
        if row["indicator_id"] in done or key in seen:
            continue
        seen.add(key)
        queue.append(row)
    if limit:
        queue = queue[:limit]

    results = []
    for row in queue:
        proposal = propose_for_indicator(
            conn, row["indicator_id"], risk_id=row.get("risk_id"),
            source_session_id=row.get("session_id"), llm=llm)
        proposal["created_by"] = created_by
        results.append(proposal)
    return results, len(accepted), len(done)
