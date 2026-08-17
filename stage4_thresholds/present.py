"""Formatting a threshold condition for a human to read.

WHY THIS IS NOT IN cli.py. `choose.py` needs to print bands, and `cli.py` needs to call
`choose.py` - so cli.py imported choose at module level while choose.py imported cli from
INSIDE a function to break the cycle. A deferred import that exists only to dodge a circular
dependency is a note saying "these two modules are the wrong shape", and it fails in the
least helpful way possible: at call time rather than at import, on whichever path happens to
run first.

These helpers depend on nothing but a condition dict, so they belong below both. cli.py and
choose.py now both import DOWNWARDS from here and neither imports the other for formatting.

Presentation only. Nothing here decides anything - `>` versus `>=` is rendered exactly as
the stored condition says, because a reviewer approving a threshold has to see the operator
that will actually be evaluated, not a tidied-up version of it.
"""

W = 84
BAND_SYMBOL = {"green": "GREEN", "amber": "AMBER", "red": "RED  "}
BAND_ORDER = ("green", "amber", "red")


def banner(text, char="="):
    return f"\n{char * W}\n{text}\n{char * W}\n"


def num(value):
    """A stored DECIMAL as a human would write it.

    DECIMAL(18,4) arrives as '4.0000', which reads as a measurement to four decimal places
    rather than the integer 4 somebody typed in.
    """
    if value is None:
        return "-"
    f = float(value)
    return str(int(f)) if f == int(f) else f"{f:g}"


def fmt_condition(condition):
    """One band condition as a readable inequality."""
    op = condition.get("operator")
    low, high = condition.get("value_low"), condition.get("value_high")
    unit = condition.get("unit") or ""
    if op == "between" and high is not None:
        # spelled out rather than shown as "between": the range is half-open, and a reviewer
        # signing off a threshold needs to know which end is included
        expr = f"> {num(low)} and <= {num(high)} {unit}".strip()
    elif op and low is not None:
        expr = f"{op} {num(low)} {unit}".strip()
    elif condition.get("qualitative_note"):
        expr = "(qualitative - see note)"
    else:
        expr = "(no numeric condition)"
    label = condition.get("metric_label") or ""
    join = f"  {condition['join_to_next']}" if condition.get("join_to_next") else ""
    flag = "  [NEEDS HUMAN]" if condition.get("needs_human") else ""
    return f"{expr}{('   ' + label) if label else ''}{join}{flag}"


def print_conditions(w, conditions, indent="        "):
    """All three bands in order, saying so when a band has no conditions at all.

    An absent band is printed rather than skipped: "no red band" means nothing would ever
    escalate, and that is not something a reader should have to notice by its absence.
    """
    for band in BAND_ORDER:
        rows = [c for c in conditions if c["band"] == band]
        if not rows:
            w(f"{indent}{BAND_SYMBOL[band]}  (none)\n")
            continue
        for i, condition in enumerate(rows):
            prefix = BAND_SYMBOL[band] if i == 0 else "     "
            w(f"{indent}{prefix}  {fmt_condition(condition)}\n")
