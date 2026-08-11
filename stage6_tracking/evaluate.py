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

BANDS = ("red", "amber", "green")      # worst first - the worst matching band wins


def _matches(condition, value):
    """Does `value` satisfy this one condition? None = could not be evaluated."""
    op = condition.get("operator")
    low, high = condition.get("value_low"), condition.get("value_high")
    if op is None or low is None:
        return None
    low = float(low)
    high = float(high) if high is not None else None
    v = float(value)
    if op == "=":
        return v == low
    if op == ">":
        return v > low
    if op == ">=":
        return v >= low
    if op == "<":
        return v < low
    if op == "<=":
        return v <= low
    if op == "between":
        if high is None:
            return None
        lo, hi = min(low, high), max(low, high)
        return lo < v <= hi
    return None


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

    band, condition = hits[0]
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
