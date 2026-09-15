"""Task 4.3 - the deterministic statistical calculator.

THERE IS NO AI IN THIS FILE, and that is the point. The project's principle is
"AI recommends. Rules calculate." The AI may say *"use a 12-period mean plus standard
deviation"*; the arithmetic that turns that into numbers happens here, in plain Python,
so every figure can be re-derived by hand from the same observations.

Two consequences of that stance:

  * every method returns a `trace` - the arithmetic in words. A threshold nobody can
    reproduce cannot be defended to a committee or an auditor, and "the model said so"
    is not a derivation.

  * nothing here invents data. If the observations are missing or too few, the method
    refuses and says what it needed. `indicator_observation` is empty until Stage 6
    populates it, so today the statistical route mostly refuses - which is the correct
    behaviour, not a gap to paper over.

Direction is honoured throughout: for `lower_is_better` metrics the bands ascend
(green low, red high); for `higher_is_better` they descend. Getting that backwards
would turn green on exactly when a control is failing.
"""
import statistics

from stage4_thresholds import methods


class InsufficientData(Exception):
    """Not enough observations for the requested method. Carries what was needed."""

    def __init__(self, needed, got, method_code):
        self.needed, self.got, self.method_code = needed, got, method_code
        super().__init__(
            f"method '{method_code}' needs at least {needed} observation(s), got {got}")


def _round(value):
    """2dp is finer than any of these metrics is measured to, and keeps traces readable."""
    return round(float(value) + 0.0, 2)


def _bands(green_edge, red_edge, direction, unit, metric_label):
    """Turn two edges into the three bands, the right way round for `direction`.

    green_edge = the worst value still acceptable.
    red_edge   = the value at which it becomes unacceptable.
    Amber is the span between them, so the three bands are contiguous with no gap and
    no overlap - validate.py checks that independently rather than trusting this.

    THE BOUNDARY VALUES ARE NOT SYMMETRIC BETWEEN THE TWO DIRECTIONS, and pretending
    otherwise produced two real defects. `between` is half-open, `(low, high]`, which
    mirrors correctly only while green is the LOW band:

      lower is better   green <= g | amber (g, r] | red > r      g -> green, r -> amber
      higher is better  green >= g | amber (r, g] | red <= r     g -> green, r -> red

    For higher-is-better, amber cannot both start at r inclusively and stop below g, so red
    is `<= r` rather than `< r`. With `<`, the red edge itself matched NO band and a value
    sitting exactly on it came back UNKNOWN - a genuine gap. Taking the stricter reading of
    that one value closes it; on a risk threshold, strict is the safe direction to err.
    The green edge is green in both directions, which is the boundary that matters, and
    core/bands.py enforces it where the operators alone cannot.
    """
    g, r = _round(green_edge), _round(red_edge)
    if direction == methods.LOWER_IS_BETTER:
        return [
            {"band": "green", "operator": "<=", "value_low": g},
            {"band": "amber", "operator": "between", "value_low": g, "value_high": r},
            {"band": "red", "operator": ">", "value_low": r},
        ]
    return [
        {"band": "green", "operator": ">=", "value_low": g},
        {"band": "amber", "operator": "between", "value_low": r, "value_high": g},
        {"band": "red", "operator": "<=", "value_low": r},
    ]


def _finish(rows, unit, metric_label):
    """Attach the shared per-condition fields the store expects."""
    out = []
    for row in rows:
        out.append({
            "band": row["band"],
            "condition_seq": 1,
            "metric_label": metric_label,
            "operator": row["operator"],
            "value_low": row.get("value_low"),
            "value_high": row.get("value_high"),
            "unit": unit,
            "join_to_next": None,
            "carried_from_rule_id": None,
            "qualitative_note": None,
            "needs_human": 0,
        })
    return out


# ---------------------------------------------------------------- methods
def mean_3m(values, direction, unit, metric_label):
    mean = statistics.fmean(values)
    # The multiplier has to follow the direction. For a failure count, twice the mean is
    # worse; for a pass rate, twice the mean is BETTER - so red would end up above green
    # and the bands would read "red when performing well". Halving is the correct move
    # when higher is better.
    if direction == methods.LOWER_IS_BETTER:
        green, red = mean, mean * 2
        how = "red edge   = mean x 2"
    else:
        green, red = mean, mean * 0.5
        how = "red edge   = mean x 0.5  (halved, not doubled: higher is better here)"
    trace = (f"3-period rolling mean.\n"
             f"  observations ({len(values)}): {[_round(v) for v in values]}\n"
             f"  mean = {_round(mean)}\n"
             f"  green edge = mean = {_round(green)}\n"
             f"  {how} = {_round(red)}\n"
             f"  amber = the span between them")
    return _finish(_bands(green, red, direction, unit, metric_label), unit, metric_label), trace


def mean_sd_12m(values, direction, unit, metric_label):
    mean = statistics.fmean(values)
    sd = statistics.stdev(values)          # sample SD; n>=12 is enforced upstream
    if direction == methods.LOWER_IS_BETTER:
        green, red = mean + sd, mean + 2 * sd
    else:
        green, red = mean - sd, mean - 2 * sd
    sign = "+" if direction == methods.LOWER_IS_BETTER else "-"
    trace = (f"12-period mean + standard deviation.\n"
             f"  observations ({len(values)}): {[_round(v) for v in values]}\n"
             f"  mean = {_round(mean)}   sample SD = {_round(sd)}\n"
             f"  green edge = mean {sign} 1 SD = {_round(green)}\n"
             f"  red edge   = mean {sign} 2 SD = {_round(red)}\n"
             f"  direction = {direction}, so bands run "
             f"{'ascending' if direction == methods.LOWER_IS_BETTER else 'descending'}")
    return _finish(_bands(green, red, direction, unit, metric_label), unit, metric_label), trace


def percentile_12m(values, direction, unit, metric_label):
    ordered = sorted(values)

    def pct(p):
        # linear interpolation between the two nearest ranks - the textbook definition,
        # spelled out rather than delegated, so the trace can show the index
        idx = (len(ordered) - 1) * p
        lo, hi = int(idx), min(int(idx) + 1, len(ordered) - 1)
        return ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo)

    if direction == methods.LOWER_IS_BETTER:
        green, red = pct(0.75), pct(0.90)
    else:
        green, red = pct(0.25), pct(0.10)
    labels = ("75th", "90th") if direction == methods.LOWER_IS_BETTER else ("25th", "10th")
    trace = (f"12-period percentiles (used instead of mean+SD when history is spiky, "
             f"because a few large spikes inflate an SD).\n"
             f"  observations ({len(values)}) sorted: {[_round(v) for v in ordered]}\n"
             f"  green edge = {labels[0]} percentile = {_round(green)}\n"
             f"  red edge   = {labels[1]} percentile = {_round(red)}")
    return _finish(_bands(green, red, direction, unit, metric_label), unit, metric_label), trace


def best_observed(values, direction, unit, metric_label):
    median = statistics.median(values)
    lower_better = direction == methods.LOWER_IS_BETTER
    best = min(values) if lower_better else max(values)
    # hold the demonstrated best, with a 20% tolerance
    green = best * 1.2 if lower_better else best * 0.8

    # The median is the intended red edge, but on a tightly-clustered history it can land
    # on the wrong side of green (best*1.2 can exceed the median when the spread is
    # small), which would produce green and red the wrong way round. Fall back to a
    # multiple of green in that case and SAY SO in the trace rather than emitting
    # reversed bands for validate.py to reject.
    red, note = median, "red edge   = median"
    if lower_better and red <= green:
        red = green * 1.5
        note = (f"red edge   = green x 1.5 = {_round(red)}  (median {_round(median)} was not "
                f"worse than green, so it could not serve as the red edge)")
    elif not lower_better and red >= green:
        red = green * 0.67
        note = (f"red edge   = green x 0.67 = {_round(red)}  (median {_round(median)} was not "
                f"worse than green, so it could not serve as the red edge)")
    else:
        note = f"red edge   = median = {_round(red)}"

    trace = (f"Best observed period, holding a demonstrated best rather than an average.\n"
             f"  observations ({len(values)}): {[_round(v) for v in values]}\n"
             f"  best = {_round(best)}   median = {_round(median)}\n"
             f"  green edge = best {'x 1.2' if lower_better else 'x 0.8'}"
             f" = {_round(green)}  (20% tolerance on the best period)\n"
             f"  {note}")
    return _finish(_bands(green, red, direction, unit, metric_label), unit, metric_label), trace


CALCULATORS = {
    "mean_3m": mean_3m,
    "mean_sd_12m": mean_sd_12m,
    "percentile_12m": percentile_12m,
    "best_observed": best_observed,
}


def calculate(method_code, observations, direction, unit="count", metric_label=None):
    """Run one statistical method over its OWN window. Returns (conditions, trace).

    Observations arrive oldest-first (core/db.get_observations orders by period_end ASC),
    so the window is the LAST `method.window` values.

    Raises InsufficientData rather than computing from too few points - a "12-month
    baseline" derived from four numbers is worse than no threshold, because it looks
    authoritative.
    """
    method = methods.get(method_code)
    if method is None or method_code not in CALCULATORS:
        raise ValueError(f"unknown or non-statistical method: {method_code}")

    values = [float(o["value"]) for o in observations
              if o.get("value") is not None and not o.get("is_estimate")]
    if len(values) < method.min_points:
        raise InsufficientData(method.min_points, len(values), method_code)

    # Honour the method's window. Without this a "3-period rolling mean" handed two years
    # of history averaged all of it and printed 24 observations under a 3-period label.
    available = len(values)
    if method.window:
        values = values[-method.window:]

    conditions, trace = CALCULATORS[method_code](values, direction, unit,
                                                metric_label or "measured value")
    if method.window and available > method.window:
        trace += (f"\n  window: the {method.window} most recent of {available} recorded "
                  f"observation(s) were used, as the method defines.")
    return conditions, trace


# =====================================================================================
# Denominator stability
# =====================================================================================
# The paper's third mandatory rule: a material denominator change must BLOCK the
# recommendation. Almost every indicator here is a rate - "(count meeting the criterion /
# total in-scope population) x 100" - and a statistical threshold computed across periods
# silently assumes the population was comparable across all of them.
#
# It often is not. Onboard a business unit, bring a new estate into scope, or change what
# counts as "in-scope", and the denominator moves. The rate then shifts for a reason that has
# nothing to do with the risk, and a baseline computed straight through that break produces a
# threshold that looks derived from twelve months of evidence and is not.
#
# The check refuses rather than adjusting. Rebasing the series would require knowing which
# periods are comparable and how to weight them, and guessing that is how a plausible wrong
# baseline gets built.
MATERIAL_DENOMINATOR_CHANGE = 0.20          # 20% swing period-on-period


class DenominatorChanged(Exception):
    """The in-scope population moved materially, so the series is not comparable."""

    def __init__(self, message, changes):
        self.changes = changes
        super().__init__(message)


def denominator_changes(observations, tolerance=MATERIAL_DENOMINATOR_CHANGE):
    """Period-on-period population swings above `tolerance`. Empty when stable or unknown.

    Silent when the population is not recorded - which it currently is not, for any
    indicator. That is deliberate: inventing a denominator to check would be worse than not
    checking, and `denominator_confidence` reports the absence so it is never mistaken for
    a clean result.
    """
    populations = [(o.get("period_end"), o.get("population")) for o in observations or []]
    known = [(p, float(v)) for p, v in populations if v is not None and float(v) > 0]
    changes = []
    for (prev_period, prev), (period, current) in zip(known, known[1:]):
        swing = abs(current - prev) / prev
        if swing >= tolerance:
            changes.append({
                "from_period": prev_period, "to_period": period,
                "from_population": prev, "to_population": current,
                "change_pct": round(swing * 100, 1),
            })
    return changes


def denominator_confidence(observations):
    """How much of the series carries a recorded population. (known, total, note)."""
    total = len(observations or [])
    known = sum(1 for o in (observations or []) if o.get("population") is not None)
    if total == 0:
        return 0, 0, "no observations"
    if known == 0:
        return 0, total, (
            "The in-scope population is NOT recorded for any period, so a denominator "
            "change cannot be detected. Any statistical threshold derived from this series "
            "assumes the population was stable throughout - an assumption nobody has "
            "checked. Record `population` alongside each value to close this.")
    if known < total:
        return known, total, (
            f"The population is recorded for only {known} of {total} periods, so a change "
            f"in the remainder cannot be detected.")
    return known, total, "The population is recorded for every period."


def check_denominator(observations, tolerance=MATERIAL_DENOMINATOR_CHANGE):
    """Raise DenominatorChanged if the series spans a material population change."""
    changes = denominator_changes(observations, tolerance)
    if not changes:
        return
    worst = max(changes, key=lambda c: c["change_pct"])
    raise DenominatorChanged(
        "the in-scope population changed by %.1f%% between %s and %s (%g -> %g). A "
        "threshold computed across that break would attribute a change in the denominator "
        "to a change in the risk. Re-base from the periods after the change, or state "
        "explicitly which periods are comparable."
        % (worst["change_pct"], worst["from_period"], worst["to_period"],
           worst["from_population"], worst["to_population"]),
        changes)
