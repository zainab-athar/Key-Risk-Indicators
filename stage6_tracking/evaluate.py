"""Work out which band a recorded value falls into. Deterministic, no AI.

Compound thresholds make this less obvious than it looks. A band can hold several
conditions in different units joined by AND/OR - IAM-KRI-001's amber is "1 account
(count) OR <=1% non-critical breach (percent)". A single recorded number cannot satisfy a
multi-unit compound band on its own, so this module is explicit about what it CANNOT
decide rather than guessing:

  * only conditions whose unit matches the recorded value's unit are evaluated
  * if nothing could be evaluated, the result is UNKNOWN, not green

`needs_human` conditions are the subtle case. A condition can carry BOTH a usable numeric
rule and a qualitative rider - IAM-RAI-020's red is "> 1 non-privileged expired account,
or any privileged expired account". Skipping the whole condition threw away the numeric
half, so a recorded 3 against "red if > 1" came back UNKNOWN instead of RED: a real breach
presented as unclassifiable. Now the numeric part IS evaluated and the rider is reported
as still needing a human check. A condition with no numeric rule at all is still only
reported, never guessed at.

Reporting a breach as green - or as unknown - because the machine would not read half a
rule it could read is worse than either answer being slightly incomplete.
"""

from core import bands as bandrules

BANDS = bandrules.BANDS_WORST_FIRST   # worst first - the worst matching band wins

# The comparison rule and the shared-boundary convention live in core/bands.py, because
# Stage 4's validator has to ask the same question about the bands it builds and the two
# had drifted into answering it differently. Kept as a module-level name so the rest of
# Stage 6 and its tests still read naturally.
_matches = bandrules.matches


def evaluate(conditions, value, unit=None):
    """Return (band, explanation).

    band is 'green' | 'amber' | 'red' | 'UNKNOWN'. The worst matching band wins, so a
    value satisfying both amber and red is reported red.
    """
    if value is None:
        return "UNKNOWN", "no value recorded"
    if not conditions:
        return "UNKNOWN", "no threshold conditions to evaluate against"

    def _has_numeric_rule(condition):
        return condition.get("operator") is not None and condition.get("value_low") is not None

    def _unit_matches(condition):
        return unit is None or condition.get("unit") is None or condition.get("unit") == unit

    # every condition flagged for a human is REPORTED, whether or not it also had a
    # numeric rule we could use
    manual = [c for c in conditions if c.get("needs_human")]
    # ...but a numeric rule is still evaluated even when the same condition carries a
    # qualitative rider, so half a readable rule is not discarded
    comparable = [c for c in conditions if _unit_matches(c) and _has_numeric_rule(c)]

    if not comparable:
        note = "no condition matches the recorded unit"
        if manual:
            note += f"; {len(manual)} condition(s) need a human"
        return "UNKNOWN", note

    hits, evaluated = [], 0
    for band in BANDS:
        for c in comparable:
            if c["band"] != band:
                continue
            result = _matches(c, value)
            if result is None:
                continue
            evaluated += 1
            if result:
                hits.append((band, c))

    if not evaluated:
        return "UNKNOWN", "no condition could be evaluated (missing operator or value)"
    if not hits:
        # value fell outside every defined band - a real gap in the threshold, worth saying
        return "UNKNOWN", (f"{value} matches no defined band - the threshold has a gap "
                           f"between its conditions")

    # Worst-band-wins, except where the value sits exactly on a boundary two adjacent bands
    # share - then it belongs to the better band. Without that, a higher-is-better metric
    # reported its own computed GREEN EDGE as amber, because green '>= 90.29' and amber
    # 'between 88.59..90.29' both claim 90.29.
    band, condition = bandrules.resolve_band(hits, value)
    label = condition.get("metric_label") or band
    # _fmt on the value too: DECIMAL(18,4) columns render as "4.0000", which reads as a
    # measurement to four decimal places rather than the integer 4 that was entered
    detail = f"{_fmt(value)} satisfies {band} ({condition.get('operator')} " \
             f"{_fmt(condition.get('value_low'))}" \
             + (f"..{_fmt(condition.get('value_high'))}" if condition.get("value_high") is not None else "") \
             + f" {condition.get('unit') or ''})".rstrip() + f" [{label}]"
    if manual:
        detail += f"  +{len(manual)} condition(s) still need a human check"
    return band, detail


def _fmt(v):
    if v is None:
        return "-"
    f = float(v)
    return str(int(f)) if f == int(f) else f"{f:g}"


# =====================================================================================
# Persistent amber escalation
# =====================================================================================
# The concept paper's second mandatory rule: three consecutive Amber periods convert to
# Red. The reason is that a single period's band answers the wrong question. An indicator
# sitting at amber quarter after quarter is not "within tolerance" - it is a control that
# has stopped working and is being tolerated because no single reading ever crossed the
# line. Escalating on persistence is what turns a dashboard into a control.
#
# This does NOT rewrite the recorded band for a period. The stored evaluation of each
# period stays exactly what the value and the threshold said at the time - rewriting
# history would destroy the audit trail. The escalation is a SEPARATE verdict computed
# across periods, reported alongside the latest band.
CONSECUTIVE_AMBER_LIMIT = 3


def escalate_persistent_amber(bands, limit=CONSECUTIVE_AMBER_LIMIT):
    """Given recorded bands OLDEST FIRST, decide whether persistence forces Red.

    Returns (escalated, run_length, explanation). `escalated` is True only when the most
    recent `limit` periods are all amber - a run that ended two periods ago is history, not
    a live breach, and reporting it as one would be crying wolf.
    """
    clean = [str(b or "").lower() for b in (bands or [])]
    run = 0
    for band in reversed(clean):
        if band == "amber":
            run += 1
        else:
            break
    if run >= limit:
        return True, run, (
            f"ESCALATED TO RED BY PERSISTENCE: the last {run} consecutive periods were all "
            f"amber. No single period breached, which is precisely the problem - a control "
            f"that sits in amber indefinitely has stopped working and is being tolerated. "
            f"The paper's rule is that {limit} consecutive ambers convert to Red.")
    if run:
        return False, run, (
            f"{run} consecutive amber period(s); {limit} would escalate to Red.")
    return False, 0, "No current run of amber periods."


def evaluate_history(conditions, observations, unit=None, limit=CONSECUTIVE_AMBER_LIMIT):
    """Evaluate a whole series and apply the persistence rule.

    `observations` oldest first, each a dict with `value` and optionally `unit`.
    Returns a dict carrying the per-period bands, the latest band, and the effective band
    after persistence is taken into account - keeping the two apart so a report can show
    both "this period was amber" and "but it has been amber three times running".
    """
    periods = []
    for obs in observations or []:
        value = obs.get("value")
        band, why = evaluate(conditions, value, unit=obs.get("unit") or unit)
        periods.append({"period_end": obs.get("period_end"), "value": value,
                        "band": band, "why": why})

    latest = periods[-1]["band"] if periods else "UNKNOWN"
    escalated, run, note = escalate_persistent_amber([p["band"] for p in periods], limit)
    return {
        "periods": periods,
        "latest_band": latest,
        "amber_run": run,
        "escalated": escalated,
        "effective_band": "red" if escalated else latest,
        "escalation_note": note,
    }
