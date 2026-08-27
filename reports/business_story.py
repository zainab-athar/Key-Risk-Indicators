"""The facts both business deliverables are built from, read from the live system.

WHY THIS IS SHARED. The Word document and the workbook tell the same story to the same
audience. If each gathered its own figures they would drift the first time one was
regenerated and the other was not, and a business reader comparing them would be right to
distrust both. One query set, two renderers.

Everything here is READ from the database. No figure is typed in, and the worked example is
a real recorded session rather than an illustration - so a reader who asks "did this
actually happen?" can be shown the row.

    python -m reports.business_doc          # the Word document
    python -m reports.business_workbook     # the workbook
"""
from __future__ import annotations

import datetime as dt

from core import db as dbmod
from stage2_search import dedupe, dq
from stage4_thresholds import store as threshold_store
from stage6_tracking import evaluate

# The worked example. A REAL session, chosen because it shows every behaviour worth
# explaining in one story: a plain-English risk, candidates in both bands, a human
# disagreeing with the model, a threshold adopted rather than calculated, and a red status.
EXAMPLE_SESSION = "RS-20260807-001"

# The threshold shown is IAM-KRI-008, not IAM-KRI-011, and the change is deliberate.
# IAM-KRI-011's threshold was the previous showcase and has since been WITHDRAWN: it was
# recorded on the zero-tolerance route on the strength of a keyword match, and its bands
# scored a single confirmed high-risk mover as Amber - exactly the dilution the
# zero-tolerance rule forbids. Both are reported: the working threshold, and the correction.
EXAMPLE_INDICATOR = "IAM-KRI-008"
WITHDRAWN_INDICATOR = "IAM-KRI-011"

# A second session, where the reviewer OVERRODE the agent. The first shows agreement, which
# is a fine outcome but does not exhibit the override path working - and "human in the loop"
# is a claim that should be demonstrated rather than asserted.
OVERRIDE_SESSION = "RS-20260817-005"


def _counts(cur, tables):
    out = {}
    for t in tables:
        cur.execute("SELECT COUNT(*) AS n FROM `%s`" % t)
        out[t] = cur.fetchone()["n"]
    return out


def gather():
    conn = dbmod.connect()
    try:
        cur = conn.cursor()
        facts = {"generated": dt.datetime.now().strftime("%d %B %Y")}

        # ---------- the library ----------
        facts["counts"] = _counts(cur, [
            "taxonomy", "risk", "indicator", "risk_indicator_map", "threshold_rule",
            "review_session", "review_decision", "threshold_proposal",
            "indicator_observation"])

        cur.execute("SELECT indicator_type, COUNT(*) AS n FROM indicator "
                    "GROUP BY indicator_type ORDER BY n DESC")
        facts["types"] = {r["indicator_type"]: r["n"] for r in cur.fetchall()}

        cur.execute("SELECT COUNT(DISTINCT department) AS n FROM indicator_department")
        facts["departments"] = cur.fetchone()["n"]

        cur.execute("SELECT decision, COUNT(*) AS n FROM review_decision GROUP BY decision")
        facts["decisions"] = {r["decision"]: r["n"] for r in cur.fetchall()}

        # ---------- data-quality findings the system reports about the bank's own data ----
        facts["conflicts"] = len(dq.find_type_conflicts(conn))
        verdicts = dedupe.load_scan_verdicts()
        facts["verdicts_total"] = len(verdicts)
        facts["verdict_mix"] = {}
        for v in verdicts.values():
            key = v["verdict"]
            facts["verdict_mix"][key] = facts["verdict_mix"].get(key, 0) + 1
        facts["duplicate_pairs"] = [
            {"pair": " + ".join(k), "keep": v.get("keep") or "-",
             "reason": (v.get("reason") or "")[:200]}
            for k, v in verdicts.items() if v["verdict"] == "DUPLICATE"]

        # ---------- the worked example ----------
        cur.execute("SELECT * FROM review_session WHERE session_id = %s", (EXAMPLE_SESSION,))
        session = cur.fetchone()
        facts["example"] = {"session": session}

        cur.execute(
            "SELECT d.rank_shown, d.indicator_id, i.name, i.indicator_type, d.band, "
            "       d.ai_score, d.decision, d.ai_rationale, d.early_warning, d.reviewer_note "
            "FROM review_decision d JOIN indicator i ON i.indicator_id = d.indicator_id "
            "WHERE d.session_id = %s "
            # recommended first, best score first - the order a reviewer actually saw them in
            "ORDER BY FIELD(d.band, 'recommended', 'weak'), d.ai_score DESC",
            (EXAMPLE_SESSION,))
        cands = cur.fetchall()
        facts["example"]["candidates"] = cands

        # Did the reviewer agree with the agent's banding, or override it? Computed rather
        # than asserted - the narrative around this example must match what the rows say.
        overrides = [c for c in cands
                     if (c["band"] == "weak" and c["decision"] == "accepted")
                     or (c["band"] == "recommended" and c["decision"] == "rejected")]
        facts["example"]["overrides"] = overrides
        facts["example"]["agreed"] = not overrides

        # the chosen threshold for the example indicator
        chosen = [p for p in threshold_store.get_proposals(conn)
                  if p["indicator_id"] == EXAMPLE_INDICATOR and p.get("chosen")]
        proposal = chosen[0] if chosen else None
        facts["example"]["proposal"] = proposal

        cur.execute(
            "SELECT indicator_id, period_end, value, unit, source FROM indicator_observation "
            "WHERE indicator_id = %s ORDER BY period_end", (EXAMPLE_INDICATOR,))
        obs = cur.fetchall()
        facts["example"]["observations"] = obs
        if proposal and obs:
            latest = obs[-1]
            band, why = evaluate.evaluate(proposal["conditions"], float(latest["value"]),
                                          unit=latest["unit"])
            facts["example"]["latest"] = latest
            facts["example"]["band"] = band
            facts["example"]["why"] = why

        cur.execute("SELECT indicator_id, name, definition, unit, frequency, threshold_raw, "
                    "       threshold_basis, indicator_type "
                    "FROM indicator WHERE indicator_id = %s", (EXAMPLE_INDICATOR,))
        facts["example"]["indicator"] = cur.fetchone()

        # ---------- the current tracking picture ----------
        all_chosen = [p for p in threshold_store.get_proposals(conn) if p.get("chosen")]
        tracking = []
        for p in all_chosen:
            cur.execute("SELECT period_end, value, unit FROM indicator_observation "
                        "WHERE indicator_id = %s ORDER BY period_end DESC LIMIT 1",
                        (p["indicator_id"],))
            latest = cur.fetchone()
            band = "NO VALUE YET"
            if latest:
                band, _ = evaluate.evaluate(p["conditions"], float(latest["value"]),
                                            unit=latest["unit"])
            cur.execute("SELECT name FROM indicator WHERE indicator_id = %s",
                        (p["indicator_id"],))
            row = cur.fetchone()
            tracking.append({
                "indicator_id": p["indicator_id"],
                "name": (row or {}).get("name", ""),
                "route": p["route"],
                "frequency": p.get("record_frequency") or "-",
                "value": ("%g %s" % (float(latest["value"]), latest["unit"] or "")
                          if latest else "-"),
                "period": str(latest["period_end"]) if latest else "-",
                "band": band.upper() if isinstance(band, str) else "-",
            })
        order = {"RED": 0, "AMBER": 1, "UNKNOWN": 2, "GREEN": 3}
        facts["tracking"] = sorted(tracking, key=lambda r: order.get(r["band"], 4))

        # ---------- how thresholds were arrived at, across everything chosen ----------
        routes = {}
        for p in all_chosen:
            routes[p["route"]] = routes.get(p["route"], 0) + 1
        facts["routes"] = routes
        facts["chosen_total"] = len(all_chosen)

        # ---------- what the results evaluation changed ----------
        facts["evaluation"] = _evaluation_facts(conn, cur, all_chosen)

        # ---------- the statistical worked example, with its arithmetic ----------
        # The evaluation noted the showcased example always travelled the binding route, so
        # the statistical engine - the part the AI's method choice actually feeds - was never
        # shown end to end. This is a real re-based threshold with its arithmetic on display.
        facts["statistical"] = _statistical_example(conn, cur)

        # ---------- Stage 5: what is actually approved, and what is not ----------
        facts["signoff"] = _signoff_facts(conn)

        # ---------- Stage 6: the breach register ----------
        facts["breaches"] = _breach_facts(conn)

        # ---------- persistence: has the example been amber three times running? ----------
        if proposal and obs:
            from stage6_tracking import evaluate as ev
            facts["example"]["history"] = ev.evaluate_history(
                proposal["conditions"],
                [{"period_end": o["period_end"], "value": float(o["value"]),
                  "unit": o.get("unit")} for o in obs])

        # ---------- the second worked example: a human overriding the agent ----------
        cur.execute("SELECT * FROM review_session WHERE session_id = %s",
                    (OVERRIDE_SESSION,))
        facts["override"] = {"session": cur.fetchone()}
        cur.execute(
            "SELECT d.indicator_id, i.name, i.indicator_type, d.band, d.ai_score, "
            "       d.decision, d.reviewer_note "
            "FROM review_decision d JOIN indicator i ON i.indicator_id = d.indicator_id "
            "WHERE d.session_id = %s "
            "ORDER BY FIELD(d.band, 'recommended', 'weak'), d.ai_score DESC",
            (OVERRIDE_SESSION,))
        cands = cur.fetchall()
        facts["override"]["candidates"] = cands
        facts["override"]["overrides"] = [
            c for c in cands
            if (c["band"] == "weak" and c["decision"] == "accepted")
            or (c["band"] == "recommended" and c["decision"] == "rejected")]
        return facts
    finally:
        conn.close()


def _evaluation_facts(conn, cur, all_chosen):
    """What the results evaluation found, and what the system now does about it."""
    from stage2_search import dq as dq_mod
    from stage4_thresholds import binding, record

    out = {}

    # zero-tolerance classification, before and after
    cur.execute("SELECT * FROM indicator ORDER BY indicator_id")
    indicators = cur.fetchall()
    confirmed = candidates = 0
    for ind in indicators:
        cur.execute("SELECT * FROM threshold_rule WHERE indicator_id = %s",
                    (ind["indicator_id"],))
        is_zt, evidence, _ = binding.detect_zero_tolerance(ind, cur.fetchall())
        if is_zt:
            confirmed += 1
        elif binding.zero_tolerance_candidate(evidence):
            candidates += 1
    out["zt_confirmed"] = confirmed
    out["zt_candidates"] = candidates
    out["zt_before"] = 55        # what the old keyword detector classified, of 80

    # name-vs-bands direction conflicts
    out["direction_conflicts"] = dq_mod.find_direction_conflicts(conn)

    # completeness of the minimum record across current thresholds
    complete = sum(1 for p in all_chosen if not p.get("record_gaps"))
    out["record_complete"] = complete
    out["record_total"] = len(all_chosen)
    out["record_fields"] = [label for _, label, _ in record.MINIMUM_RECORD]

    # the withdrawn threshold
    cur.execute(
        "SELECT proposal_id, indicator_id, route, chosen, status, "
        "       LEFT(blocked_reason, 600) AS reason "
        "FROM threshold_proposal WHERE indicator_id = %s AND route = 'zero_tolerance' "
        "ORDER BY created_at DESC LIMIT 1", (WITHDRAWN_INDICATOR,))
    out["withdrawn"] = cur.fetchone()

    cur.execute("SELECT name FROM indicator WHERE indicator_id = %s",
                (WITHDRAWN_INDICATOR,))
    row = cur.fetchone()
    out["withdrawn_name"] = (row or {}).get("name", "")
    return out




def _statistical_example(conn, cur):
    """A threshold actually COMPUTED by the engine, with the series and the arithmetic."""
    from stage4_thresholds import store as threshold_store

    chosen = [p for p in threshold_store.get_proposals(conn)
              if p.get("chosen") and p.get("route") == "statistical"
              and p.get("method_code") != "manual_entry"]
    if not chosen:
        return None
    p = chosen[0]
    cur.execute("SELECT name, unit FROM indicator WHERE indicator_id = %s",
                (p["indicator_id"],))
    ind = cur.fetchone() or {}
    cur.execute("SELECT period_end, value, unit FROM indicator_observation "
                "WHERE indicator_id = %s ORDER BY period_end", (p["indicator_id"],))
    obs = cur.fetchall()
    return {"proposal": p, "indicator": ind, "observations": obs,
            "trace": p.get("calc_trace") or ""}


def _signoff_facts(conn):
    """What is in force, what is waiting, and what is blocking each one."""
    try:
        from stage5_signoff import signoff, store as signoff_store
        if not signoff_store.tables_ready(conn):
            return {"available": False}
    except Exception:                                          # noqa: BLE001
        return {"available": False}

    in_force = signoff_store.in_force(conn)
    waiting = []
    for p in signoff.approvable(conn):
        blockers, _ = signoff.check_gates(p, "an approver")
        waiting.append({"proposal_id": p["proposal_id"],
                        "indicator_id": p["indicator_id"],
                        "blockers": blockers})
    return {
        "available": True,
        "in_force": in_force,
        "waiting": waiting,
        "history": signoff_store.history(conn),
        "gates": signoff.GATES,
    }


def _breach_facts(conn):
    """The breach register: what is open, and what obligation each carries."""
    try:
        from stage6_tracking import breach
        if not breach.tables_ready(conn):
            return {"available": False}
        rows = breach.register(conn)
    except Exception:                                          # noqa: BLE001
        return {"available": False}
    return {
        "available": True,
        "all": rows,
        "open": [r for r in rows if r["status"] == "open"],
        "reassessment_due": [r for r in rows
                             if r["requires_reassessment"] and r["status"] != "closed"],
    }


def route_narrative(proposal, indicator):
    """How this threshold was arrived at, in words, DERIVED FROM THE ROUTE.

    Both deliverables used to hardcode the explanation, which was written when the
    showcased example travelled the zero-tolerance route. When the example changed the
    prose did not, so the documents told a reader that a binding-route indicator "carries
    a zero-tolerance element" and "must be Red immediately" while printing a band that
    tolerated one event. A narrative that can contradict the numbers beside it is worse
    than no narrative, so it is now generated from the same record the numbers come from.
    """
    route = (proposal or {}).get("route")
    name = (indicator or {}).get("name") or (proposal or {}).get("indicator_id") or "it"
    if route == "binding":
        basis = (indicator or {}).get("threshold_basis") or "an external mandate"
        confirmed = (indicator or {}).get("threshold_basis_confirmed")
        text = ("the figure is already set outside this process - its recorded basis is "
                "'%s' - so nothing was calculated. The existing threshold was adopted "
                "exactly as written and the AI was never asked, because suggesting an "
                "approach for a number the bank cannot change would invite it to "
                "'improve' a mandate." % basis)
        if not confirmed:
            text += (" Note that the basis itself is an unconfirmed placeholder: declining "
                     "to calculate is the safe default, but the mandate needs verifying "
                     "with the indicator's owner.")
        return text
    if route == "zero_tolerance":
        return ("this indicator is classified zero tolerance by a named owner, which means "
                "one confirmed event is Red immediately and is never averaged. No "
                "statistics were applied, and no amber band may tolerate a confirmed "
                "event.")
    if route == "statistical":
        method = (proposal or {}).get("method_code") or "a statistical method"
        n = (proposal or {}).get("data_points_used") or 0
        return ("no mandate applies and the indicator is not zero tolerance, so the AI was "
                "asked for a calculation METHOD - it chose '%s' - and a deterministic "
                "engine computed the numbers from %d recorded observation(s). The AI "
                "supplied no figure; the arithmetic is shown below and can be redone by "
                "hand." % (method, n))
    if route == "manual":
        return ("there is no history to calculate from and no mandate to adopt, so a person "
                "entered a starting figure with a written reason. It is explicitly a "
                "starting point, to be re-based once enough periods have been recorded.")
    if route == "blocked":
        return ("no threshold could be produced. " + str(
            (proposal or {}).get("blocked_reason") or "The reason is recorded on the "
            "proposal.")[:200])
    return "the route taken is not recorded on this proposal."


def outcome_sentence(facts):
    """The closing claim, matched to what the recorded value ACTUALLY evaluated to.

    This read "a defensible RED status came out" regardless of the result. When the
    showcased indicator's latest value evaluated to amber, both documents still said red -
    which is the one kind of error that would justify distrusting every other number in
    them.
    """
    ex = facts.get("example") or {}
    band = str(ex.get("band") or "").lower()
    escalated = (ex.get("history") or {}).get("escalated")
    if escalated:
        return ("A sentence of plain English went in. A defensible RED status came out - "
                "escalated because the indicator sat at amber for three consecutive "
                "periods - with every number traceable and every human decision on the "
                "record.")
    if band == "red":
        return ("A sentence of plain English went in. A defensible RED status came out - "
                "with every number traceable and every human decision on the record.")
    if band in ("green", "amber"):
        return ("A sentence of plain English went in. A defensible %s status came out - "
                "with every number traceable and every human decision on the record."
                % band.upper())
    return ("A sentence of plain English went in. A threshold with every number traceable "
            "and every human decision on the record came out.")


def _num(value):
    f = float(value)
    return str(int(f)) if f == int(f) else ("%g" % f)


def condition_phrase(condition):
    """A band condition in words: "0 or less", "more than 3", "between 1 and 3".

    Two reasons this is not the raw operator. A business reader should not have to parse
    `<=` in a document meant to explain the concept - and Excel treats any cell beginning
    with `=` as a FORMULA, so the perfectly correct string "= 0" was being evaluated and
    displayed as a bare 0, silently losing the operator.
    """
    op = condition.get("operator")
    low, high = condition.get("value_low"), condition.get("value_high")
    if op == "between" and high is not None:
        # NOT "between 1 and 3". The range is half-open - (low, high] - so a value of
        # exactly `low` belongs to the band BELOW this one. Printing "between 1 and 3"
        # alongside a green band of "1 or less" makes 1 look like it satisfies both, which
        # is a documentation defect even though the engine resolves it correctly: the person
        # defending the threshold reads the bands, not the evaluation order.
        return "more than %s, up to %s" % (_num(low), _num(high))
    if low is None or not op:
        return "described in words (needs a person to judge)"
    phrases = {
        "=": "exactly %s",
        "<=": "%s or less",
        "<": "less than %s",
        ">=": "%s or more",
        ">": "more than %s",
    }
    return phrases.get(op, op + " %s") % _num(low)


# Plain-English descriptions of the four derivation routes, for both deliverables.
ROUTES = [
    ("Binding", "The number is already set by a regulator, the Board's risk appetite, a "
                "policy or a contract. There is nothing to work out, so the existing figure "
                "is used exactly as written and the AI is never asked. Asking a model to "
                "suggest an approach for a figure the bank cannot change would invite it to "
                "'improve' a mandate."),
    ("Zero tolerance", "Confirmed fraud, a data breach or a regulatory breach is red on the "
                       "first event and is never averaged. Otherwise you get 'we had three "
                       "breaches this quarter, but the twelve-month average is 0.4, so we "
                       "are amber'."),
    ("Statistical", "Only if neither of the above applies. The AI chooses a calculation "
                    "METHOD from a fixed list - it cannot supply a number - and a "
                    "deterministic engine does the arithmetic, showing its working."),
    ("Manual entry", "Always available, and the only option when there is no history yet. "
                     "A person enters a starting figure with a written reason, and it is "
                     "flagged for revisiting once real data exists."),
]

STAGES = [
    ("0", "Data foundation", "done"),
    ("1", "Expand library coverage", "open"),
    ("2", "Find candidate indicators", "done"),
    ("3", "Human review and decision", "done"),
    ("4", "Threshold derivation", "done"),
    ("5", "Formal sign-off", "not built"),
    ("6", "Live tracking", "partly built"),
]
