"""Build the SET of threshold options a reviewer chooses between.

engine.py answers "what is the correct route for this indicator". This module answers the
question the reviewer actually asks: **"what are my choices, and what would each one
mean in real numbers?"**

The important distinction, and the reason this file exists rather than letting the AI
answer directly: the reviewer does get to see candidate VALUES, but the AI never produces
them. For each applicable method the deterministic calculator computes the bands, and the
reviewer compares computed outcomes. The AI's only contribution is marking which method it
would pick and why. So "show me what values we could use" is satisfied without a model
ever inventing a number.

What comes back depends on the route:

  BINDING          one option - adopt the mandate verbatim. Plus an explicit
                   manual-override option, because a reviewer who believes the mandate is
                   wrong must be able to say so on the record rather than silently.
  ZERO TOLERANCE   the same shape: the zero-tolerance bands, or a recorded override.
  STATISTICAL      one option PER METHOD the available history can support, each with
                   real computed numbers, with the AI's pick flagged. When there is not
                   enough history there are no computed options, so the choices become
                   "enter a starting threshold by hand" or "wait for N more periods" -
                   and the module says exactly how many are needed.
"""
from stage4_thresholds import binding, calculator, methods, recommend, validate


def _validated(proposal_shell, conditions, indicator):
    status, findings = validate.check(proposal_shell, conditions, indicator)
    return status, findings


def build_options(conn, indicator, observations, llm=None, ai_advice=None):
    """Return (options, context).

    Each option is a dict the CLI can print and the store can save:
      key            what the reviewer types to pick it
      label          one-line description
      method_code    from methods.CATALOGUE, or 'manual_entry'
      route          binding / zero_tolerance / statistical / manual
      recommended    True for the one the system suggests by default
      ai_pick        True if the AI chose this method
      conditions     the bands (empty for manual_entry - the reviewer supplies them)
      trace          how the numbers were arrived at
      validation     (status, findings)
      needs_reason   True if choosing it is an override that must be justified
    """
    rules = indicator.get("threshold_rules") or []
    n_obs = len(observations)

    is_zero_tol, zt_evidence, zt_scope = binding.detect_zero_tolerance(indicator, rules)
    binding_source, binding_note = binding.detect_binding(indicator)
    direction = binding.infer_direction(indicator, rules)

    context = {
        "direction": direction,
        "zero_tolerance": is_zero_tol,
        "zero_tolerance_evidence": zt_evidence if is_zero_tol else None,
        "zero_tolerance_scope": zt_scope,
        "binding_source": binding_source,
        "binding_note": binding_note,
        "observations": n_obs,
        "route": None,
        "ai_advice": None,
    }

    options = []

    # ---------------------------------------------------------------- binding
    if binding_source and rules:
        context["route"] = methods.ROUTE_BINDING
        conditions = binding.adopt_binding_conditions(rules)
        shell = {"route": methods.ROUTE_BINDING, "direction": direction,
                 "zero_tolerance": 1 if is_zero_tol else 0,
                 "zero_tolerance_evidence": zt_evidence if is_zero_tol else None,
                 "zero_tolerance_scope": zt_scope}
        options.append({
            "key": "1",
            "label": f"Adopt the mandated threshold as written ({binding_source})",
            "method_code": "adopt_binding_rule",
            "route": methods.ROUTE_BINDING,
            "method_source": "rule",
            "recommended": True,
            "ai_pick": False,
            "conditions": conditions,
            "trace": ("BINDING - no calculation performed.\n"
                      f"  {binding_note}\n"
                      f"  {len(rules)} parsed condition(s) adopted verbatim.\n"
                      "  The AI was NOT consulted: the figure is set outside this process."),
            "validation": _validated(shell, conditions, indicator),
            "needs_reason": False,
        })

    # ---------------------------------------------------- zero tolerance
    elif is_zero_tol:
        context["route"] = methods.ROUTE_ZERO_TOLERANCE
        if rules:
            conditions = binding.adopt_binding_conditions(rules)
            trace = ("ZERO TOLERANCE - no statistics applied.\n"
                     f"  evidence: {zt_evidence}\n"
                     f"  scope: {', '.join(zt_scope) or 'unscoped'}\n"
                     f"  {len(rules)} existing condition(s) PRESERVED - they already carry "
                     "the zero-tolerance element plus any tier for the non-scoped "
                     "population.")
        else:
            conditions = binding.zero_tolerance_conditions(rules)
            trace = ("ZERO TOLERANCE - no statistics applied.\n"
                     f"  evidence: {zt_evidence}\n"
                     "  Green = 0 confirmed events, Red on the first. No amber.")
        shell = {"route": methods.ROUTE_ZERO_TOLERANCE, "direction": direction,
                 "zero_tolerance": 1, "zero_tolerance_evidence": zt_evidence,
                 "zero_tolerance_scope": zt_scope}
        options.append({
            "key": "1",
            "label": "Zero tolerance - one confirmed event is Red, never averaged",
            "method_code": "zero_tolerance",
            "route": methods.ROUTE_ZERO_TOLERANCE,
            "method_source": "rule",
            "recommended": True,
            "ai_pick": False,
            "conditions": conditions,
            "trace": trace,
            "validation": _validated(shell, conditions, indicator),
            "needs_reason": False,
        })

    # ------------------------------------------------------- statistical
    else:
        context["route"] = methods.ROUTE_STATISTICAL
        advice = ai_advice or recommend.recommend_method(indicator, n_obs, llm=llm)
        context["ai_advice"] = advice
        ai_direction = advice.get("direction") or direction
        unit = "percent" if (indicator.get("unit") or "").lower() == "percentage" else "count"

        key = 1
        for method in methods.AI_SELECTABLE:
            if n_obs < method.min_points:
                continue                       # cannot be computed; listed in `shortfall`
            try:
                conditions, trace = calculator.calculate(
                    method.code, observations, ai_direction, unit=unit,
                    metric_label=indicator.get("name"))
            except calculator.InsufficientData:
                continue
            shell = {"route": methods.ROUTE_STATISTICAL, "direction": ai_direction,
                     "zero_tolerance": 0, "data_points_used": n_obs,
                     "zero_tolerance_scope": []}
            is_ai = method.code == advice["method_code"]
            options.append({
                "key": str(key),
                "label": method.label + ("   <- AI suggests this" if is_ai else ""),
                "method_code": method.code,
                "route": methods.ROUTE_STATISTICAL,
                "method_source": "ai" if is_ai else "rule",
                "recommended": is_ai,
                "ai_pick": is_ai,
                "conditions": conditions,
                "trace": trace,
                "validation": _validated(shell, conditions, indicator),
                "needs_reason": False,
            })
            key += 1

        # what history each unavailable method still needs - the answer to "when can I
        # do this properly?"
        context["shortfall"] = [
            {"code": m.code, "label": m.label, "needs": m.min_points,
             "short_by": m.min_points - n_obs}
            for m in methods.AI_SELECTABLE if n_obs < m.min_points
        ]

    # ------------------------------------------- manual entry, always available
    #
    # Present on every route. On the statistical route with no history it is the ONLY way
    # to start tracking, which matters: without it an indicator with no history can never
    # be measured, and it can never acquire history without being measured. On the binding
    # route it is how a reviewer records disagreement with a mandate instead of silently
    # accepting it.
    manual_key = str(len(options) + 1)
    options.append({
        "key": manual_key,
        "label": ("Enter a starting threshold by hand"
                  + (" (the only option until history exists)"
                     if context["route"] == methods.ROUTE_STATISTICAL and not any(
                         o["route"] == methods.ROUTE_STATISTICAL for o in options)
                     else " - overrides the above, reason required")),
        "method_code": "manual_entry",
        "route": "manual",
        "method_source": "rule",
        "recommended": False,
        "ai_pick": False,
        "conditions": [],                      # filled in by the reviewer
        "trace": None,
        "validation": (None, []),
        "needs_reason": True,
    })

    return options, context


def manual_conditions(green_edge, red_edge, direction, unit, metric_label, entered_by):
    """Turn two numbers a reviewer typed into the three bands.

    Reuses the calculator's own band builder so a hand-entered threshold has exactly the
    same shape, ordering and direction handling as a computed one - and so validate.py
    checks it just as strictly.
    """
    rows = calculator._bands(float(green_edge), float(red_edge), direction, unit,
                             metric_label)
    conditions = calculator._finish(rows, unit, metric_label)
    for c in conditions:
        c["qualitative_note"] = f"Entered by hand by {entered_by}, not computed."
        c["needs_human"] = 0
    return conditions
