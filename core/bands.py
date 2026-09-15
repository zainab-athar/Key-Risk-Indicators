"""How a single condition is compared to a value, and who owns a shared boundary.

WHY THIS IS ITS OWN MODULE. Two places need this rule: Stage 6 decides which band a
recorded value falls into, and Stage 4's validator checks whether the bands it just built
overlap. They were using different logic for the same question - the validator compared
bare edge NUMBERS while the evaluator compared with OPERATORS - and they disagreed. The
validator warned "amber and red share the same edge, a value on the boundary is ambiguous"
on every single threshold the calculator produces, because `amber between g..r` always ends
exactly where `red > r` begins. That warning was noise on well-formed output, and noise is
how the real warnings stop being read. One implementation, used by both.

THE BOUNDARY CONVENTION. Bands are contiguous, so some value sits exactly on the line
between two of them. The rule, stated once:

    A value sitting exactly on the edge shared by two adjacent bands belongs to the
    BETTER band.

`between` is half-open - `(low, high]` - which already satisfies that when green is the
LOW band, i.e. for every lower-is-better metric. It cannot when green is the HIGH band: a
higher-is-better green of `>= 90.29` and amber of `between 88.59..90.29` both claim 90.29,
and worst-band-wins reported the computed GREEN EDGE as amber - a pass rate exactly at its
own target read as a warning. The convention is therefore applied explicitly in
`resolve_band` rather than left to the operator vocabulary.
"""
from __future__ import annotations

# Worst first: where a value genuinely satisfies conditions in more than one band, the
# worst one wins. Under-reporting a breach is the expensive direction of this error.
BANDS_WORST_FIRST = ("red", "amber", "green")


def matches(condition, value):
    """Does `value` satisfy this one condition?

    Returns True, False, or None where the condition could not be evaluated at all. None
    is NOT False: "no operator was parsed" must never be read as "the value is fine".
    """
    operator = condition.get("operator")
    low, high = condition.get("value_low"), condition.get("value_high")
    if operator is None or low is None:
        return None
    low = float(low)
    high = float(high) if high is not None else None
    v = float(value)
    if operator == "=":
        return v == low
    if operator == ">":
        return v > low
    if operator == ">=":
        return v >= low
    if operator == "<":
        return v < low
    if operator == "<=":
        return v <= low
    if operator == "between":
        if high is None:
            return None
        lo, hi = min(low, high), max(low, high)
        # half-open at the bottom, so it does not overlap the band below it
        return lo < v <= hi
    return None


def is_on_edge(condition, value):
    """Is `value` exactly one of this condition's own boundary numbers?

    Used to tell a boundary hit apart from a hit somewhere inside a band's span. Only the
    former is resolved by the boundary convention.
    """
    v = float(value)
    for key in ("value_low", "value_high"):
        edge = condition.get(key)
        if edge is not None and float(edge) == v:
            return True
    return False


def resolve_band(hits, value):
    """Pick one band from the conditions a value satisfied. `hits` is (band, condition)
    pairs in worst-first order.

    Worst-band-wins, with one exception: if EVERY matching condition matched at its own
    exact edge, the value is sitting on a shared boundary rather than inside overlapping
    spans, and the boundary convention gives it to the better band.

    The exception is deliberately narrow. A value inside two genuinely overlapping bands -
    a real defect in the threshold - still resolves to the worse band and is still flagged
    by the validator.
    """
    if not hits:
        return None
    if len(hits) > 1 and all(is_on_edge(condition, value) for _, condition in hits):
        return hits[-1]                     # worst-first, so the last hit is the best band
    return hits[0]


def overlapping_values(condition_a, condition_b):
    """Values that satisfy BOTH conditions - evidence of a genuine overlap.

    Probed at sample points rather than by interval algebra: the two conditions' own edges,
    plus the MIDPOINT between each pair of adjacent edges. The midpoints are what separate
    the two cases that matter. Contiguous bands touch at exactly one edge value - a
    boundary, resolved by the convention above. Bands that genuinely overlap share a whole
    span, and only a midpoint probe sees that: green `<= 10` and amber `(5, 10]` collide at
    every value in between, but at the edges alone they look like they merely touch at 10.

    Returns a sorted list of witnesses, empty when the two do not overlap. One witness
    means a shared boundary; more than one means a real overlap.
    """
    edges = set()
    for condition in (condition_a, condition_b):
        for key in ("value_low", "value_high"):
            edge = condition.get(key)
            if edge is not None:
                edges.add(float(edge))
    probes = set(edges)
    ordered = sorted(edges)
    for low, high in zip(ordered, ordered[1:]):
        probes.add((low + high) / 2.0)
    both = [v for v in sorted(probes)
            if matches(condition_a, v) is True and matches(condition_b, v) is True]
    return both
