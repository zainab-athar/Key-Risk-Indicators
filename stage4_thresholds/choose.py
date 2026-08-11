"""The interactive threshold session: options in, one choice out, then a schedule.

Per indicator:
  1. show every threshold option WITH ITS REAL NUMBERS (see options.py - the values are
     computed by the deterministic engine, never supplied by the AI)
  2. the reviewer picks one, or enters one by hand with a reason
  3. the reviewer confirms HOW OFTEN the value will be recorded
  4. the choice is saved as the chosen proposal; the alternatives are saved too, so
     "why this one and not that one" stays answerable

Nothing is activated. A chosen proposal is still a proposal - Stage 5 is sign-off.
"""
import datetime as dt
import sys

from core import db as dbmod
from core.llm import make_llm
from stage3_review import store as review_store
from stage4_thresholds import options as opt_mod, store, validate

W = 84

# label -> (days between recordings, human label)
FREQUENCIES = [
    ("1", "daily", 1), ("2", "weekly", 7), ("3", "fortnightly", 14),
    ("4", "monthly", 30), ("5", "quarterly", 91), ("6", "semiannual", 182),
    ("7", "annual", 365), ("8", "per_event", None),
]
FREQ_BY_KEY = {k: (name, days) for k, name, days in FREQUENCIES}
FREQ_DAYS = {name: days for _, name, days in FREQUENCIES}

# the library's frequency text is often a range ("Monthly / Quarterly"); a schedule
# cannot be a range, so this maps to the STRICTER end and the reviewer confirms
LIBRARY_FREQ_HINT = [
    ("daily", "daily"), ("weekly", "weekly"), ("fortnight", "fortnightly"),
    ("monthly", "monthly"), ("quarterly", "quarterly"), ("semi", "semiannual"),
    ("annual", "annual"), ("event", "per_event"),
]


def ask(prompt, default=None):
    """Ctrl+C is caught so stopping mid-session prints a line, not a traceback."""
    try:
        raw = input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        sys.stdout.write("\n")
        return default if default is not None else "quit"
    return raw or (default or "")


def suggest_frequency(indicator):
    """Strictest frequency mentioned in the library text, as a starting suggestion."""
    text = (indicator.get("frequency") or "").lower()
    for needle, name in LIBRARY_FREQ_HINT:
        if needle in text:
            return name
    return "monthly"


def _print_conditions(w, conditions, indent="        "):
    from stage4_thresholds.cli import _fmt_condition, BAND_SYMBOL
    for band in ("green", "amber", "red"):
        rows = [c for c in conditions if c["band"] == band]
        if not rows:
            w(f"{indent}{BAND_SYMBOL[band]}  (none)\n")
            continue
        for i, c in enumerate(rows):
            prefix = BAND_SYMBOL[band] if i == 0 else "     "
            w(f"{indent}{prefix}  {_fmt_condition(c)}\n")


def show_options(w, indicator, options, context):
    w("\n" + "=" * W + "\n")
    w(f"{indicator['indicator_id']}  {indicator['name']}\n")
    w("=" * W + "\n")
    w(f"  measures     : {(indicator.get('definition') or '-')[:150]}\n")
    w(f"  unit / freq  : {indicator.get('unit') or '-'} / "
      f"{indicator.get('frequency') or '-'}\n")
    w(f"  direction    : {context['direction']}"
      + ("   (higher is better)" if context["direction"] == "higher_is_better"
         else "   (lower is better)") + "\n")
    w(f"  route        : {str(context['route']).upper()}\n")
    if context.get("binding_source"):
        w(f"  mandated by  : {context['binding_source']} - {context['binding_note']}\n")
    if context.get("zero_tolerance"):
        w(f"  ZERO TOL.    : {context['zero_tolerance_evidence']}\n")
    w(f"  history      : {context['observations']} recorded observation(s)\n")

    advice = context.get("ai_advice")
    if advice:
        w(f"\n  AI suggests  : {advice['method_code']}"
          f"  [chosen by {advice['method_source'].upper()}]\n")
        if advice.get("rationale"):
            w(f"                 {advice['rationale']}\n")
        if advice.get("concerns"):
            w(f"                 concerns: {advice['concerns']}\n")
        w("  (the AI names a METHOD only - every number below was computed by the "
          "engine)\n")

    w(f"\n  YOUR OPTIONS\n")
    for o in options:
        star = " *RECOMMENDED*" if o["recommended"] else ""
        w(f"\n    [{o['key']}] {o['label']}{star}\n")
        if o["conditions"]:
            _print_conditions(w, o["conditions"])
            status, findings = o["validation"]
            if status and status != "passed":
                w(f"        validation: {status.upper()}\n")
                for sev, msg in findings:
                    if sev in ("FAIL", "WARN"):
                        w(f"          [{sev}] {msg[:150]}\n")
        elif o["method_code"] == "manual_entry":
            w("        you will be asked for the green and red edges\n")

    short = context.get("shortfall") or []
    if short:
        w("\n  NOT AVAILABLE YET - these need more recorded history:\n")
        for s in short:
            w(f"    {s['code']:<16} {s['label']:<38} needs {s['needs']} periods "
              f"({s['short_by']} more)\n")


def choose_frequency(w, indicator, chosen_by):
    """Step 3 of the flow: how often will the value be recorded?"""
    suggested = suggest_frequency(indicator)
    w(f"\n  HOW OFTEN will this indicator's value be recorded?\n")
    w(f"    The library says '{indicator.get('frequency') or 'unspecified'}' -> "
      f"suggesting '{suggested}'.\n")
    w("    " + "   ".join(f"{k}={name}" for k, name, _ in FREQUENCIES) + "\n")
    while True:
        raw = ask(f"  frequency [Enter = {suggested}] > ", default=suggested).lower()
        if raw in FREQ_BY_KEY:
            return FREQ_BY_KEY[raw][0]
        if raw in FREQ_DAYS:
            return raw
        w("    Pick a number from the list, or type the name.\n")


def next_due_date(frequency, from_date=None):
    days = FREQ_DAYS.get(frequency)
    if days is None:
        return None                    # per_event has no schedule
    return (from_date or dt.date.today()) + dt.timedelta(days=days)


def _manual_entry(w, indicator, context, chosen_by):
    """Reviewer types the two edges. Validated exactly like a computed threshold."""
    unit = "percent" if (indicator.get("unit") or "").lower() == "percentage" else "count"
    direction = context["direction"]
    better = "lower" if direction == "lower_is_better" else "higher"
    w(f"\n  Entering a threshold by hand. This indicator is '{direction}', so "
      f"{better} numbers are better.\n")
    w(f"  Unit assumed: {unit}.\n")

    def _num(prompt):
        while True:
            raw = ask(prompt)
            if raw.lower() in ("quit", "q"):
                return None
            try:
                return float(raw)
            except ValueError:
                w("    Enter a number (or 'quit').\n")

    green = _num("    GREEN edge - the worst value still acceptable > ")
    if green is None:
        return None, None
    red = _num("    RED edge - the value at which it is unacceptable > ")
    if red is None:
        return None, None

    conditions = opt_mod.manual_conditions(green, red, direction, unit,
                                           indicator.get("name"), chosen_by)
    trace = (f"ENTERED BY HAND by {chosen_by} - not computed.\n"
             f"  green edge = {green}  red edge = {red}  unit = {unit}\n"
             f"  direction = {direction}\n"
             "  No statistical basis: this is a starting point so measurement can begin. "
             "Re-base it once enough history is recorded.")
    return conditions, trace


def review_one(w, conn, indicator_id, risk_id, session_id, chosen_by, llm):
    """Walk one indicator through options -> choice -> frequency -> save."""
    indicator = dbmod.get_indicator_full(conn, indicator_id)
    if indicator is None:
        w(f"  unknown indicator {indicator_id}\n")
        return "continue"
    observations = dbmod.get_observations(conn, indicator_id)

    options, context = opt_mod.build_options(conn, indicator, observations, llm=llm)
    show_options(w, indicator, options, context)

    keys = {o["key"]: o for o in options}
    while True:
        raw = ask(f"\n  Choose a threshold for {indicator_id} "
                  f"({'/'.join(sorted(keys))}, 's' skip, 'q' quit) > ").lower()
        if raw in ("q", "quit"):
            return "quit"
        if raw in ("s", "skip"):
            w("  Skipped - nothing recorded for this indicator.\n")
            return "continue"
        if raw in keys:
            picked = keys[raw]
            break
        w("    Type one of the option numbers.\n")

    conditions, trace = picked["conditions"], picked["trace"]
    reason = None

    if picked["method_code"] == "manual_entry":
        conditions, trace = _manual_entry(w, indicator, context, chosen_by)
        if conditions is None:
            return "continue"
        reason = ask("    Why a hand-entered threshold rather than the options above? "
                     "(required) > ")
        while not reason:
            reason = ask("    A reason is required for a hand-entered threshold > ")
    elif not picked["recommended"]:
        reason = ask("    You picked something other than the recommendation. Why? "
                     "(required) > ")
        while not reason:
            reason = ask("    A reason is required when overriding the recommendation > ")

    # ---- validate whatever we ended up with -------------------------------
    shell = {
        "route": picked["route"] if picked["route"] != "manual" else context["route"],
        "method_code": picked["method_code"],       # validate.py exempts manual_entry
                                                    # from the data-adequacy rule
        "direction": context["direction"],
        "zero_tolerance": 1 if context["zero_tolerance"] else 0,
        "zero_tolerance_evidence": context["zero_tolerance_evidence"],
        "zero_tolerance_scope": context["zero_tolerance_scope"],
        "data_points_used": context["observations"] if picked["route"] == "statistical" else None,
    }
    status, findings = validate.check(shell, conditions, indicator)
    w(f"\n  validation: {status.upper()}\n")
    if findings:
        w(validate.format_findings(findings, indent="      ") + "\n")
    if status == "failed":
        w("  This threshold FAILED validation. It will be recorded as BLOCKED so the "
          "reason is on the record, and no schedule will be set.\n")

    frequency, due = None, None
    if status != "failed":
        frequency = choose_frequency(w, indicator, chosen_by)
        due = next_due_date(frequency)
        if due:
            w(f"    -> first value due by {due}\n")
        else:
            w("    -> recorded per event, no fixed due date\n")

    proposal = {
        "indicator_id": indicator_id,
        "risk_id": risk_id,
        "source_session_id": session_id,
        "route": shell["route"] if status != "failed" else "blocked",
        "binding_source": context.get("binding_source"),
        "method_code": picked["method_code"],
        "method_source": picked["method_source"],
        "ai_rationale": _ai_note(context),
        "direction": context["direction"],
        "data_points_used": shell["data_points_used"],
        "data_window": None,
        "calc_trace": trace,
        "zero_tolerance": shell["zero_tolerance"],
        "zero_tolerance_evidence": shell["zero_tolerance_evidence"],
        "validation_status": status,
        "validation_notes": validate.format_findings(findings, indent=""),
        "status": "blocked" if status == "failed" else "proposed",
        "blocked_reason": ("Failed validation at selection time." if status == "failed"
                          else None),
        "conditions": conditions,
        "created_by": chosen_by,
        "chosen": 0 if status == "failed" else 1,
        "chosen_at": dt.datetime.now(),
        "chosen_by": chosen_by,
        "chosen_reason": reason,
        "record_frequency": frequency,
        "next_due": due,
    }
    pid = store.save_proposal(conn, proposal)

    # exactly one current threshold per indicator - re-basing supersedes rather than
    # duplicating, otherwise the tracking table shows the indicator twice with two
    # different sets of bands and no way to know which a value should be judged against
    if proposal["chosen"]:
        superseded = store.supersede_chosen(conn, indicator_id, risk_id,
                                            except_proposal_id=pid)
        if superseded:
            w(f"\n  Superseded {superseded} earlier threshold(s) for {indicator_id} "
              f"(kept on the record, no longer current).\n")

    w(f"\n  Saved {pid}: {picked['method_code']}"
      + (f", recording {frequency}, first value due {due}" if frequency else "")
      + ".\n")
    w("  This is a PROPOSAL. No threshold is active - sign-off is Stage 5.\n")

    # keep the alternatives on the record, unchosen
    _save_alternatives(conn, proposal, options, picked, context, chosen_by)
    return "continue"


def _ai_note(context):
    advice = context.get("ai_advice") or {}
    bits = [advice.get("rationale"), advice.get("concerns")]
    return "  ".join(b for b in bits if b) or None


def _save_alternatives(conn, chosen_proposal, options, picked, context, chosen_by):
    """Record the options NOT taken, so the comparison is auditable.

    Without this, "we considered a 12-period mean and rejected it" is a claim nobody can
    check. Alternatives are stored with chosen=0 and no schedule.
    """
    saved = 0
    for o in options:
        if o["key"] == picked["key"] or o["method_code"] == "manual_entry":
            continue
        if not o["conditions"]:
            continue
        status, findings = o["validation"]
        alt = dict(chosen_proposal)
        alt.update({
            "proposal_id": None,
            "method_code": o["method_code"],
            "method_source": o["method_source"],
            "route": o["route"],
            "calc_trace": o["trace"],
            "conditions": o["conditions"],
            "validation_status": status or "warnings",
            "validation_notes": validate.format_findings(findings, indent=""),
            "status": "withdrawn",                 # considered, not selected
            "blocked_reason": f"Not selected. Reviewer chose {picked['method_code']}.",
            "chosen": 0, "chosen_at": None, "chosen_by": None, "chosen_reason": None,
            "record_frequency": None, "next_due": None,
        })
        store.save_proposal(conn, alt)
        saved += 1
    return saved


def run(conn, chosen_by, llm=None, indicator_id=None, limit=None):
    """Entry point. Walks the Stage 3 accepted queue, or one named indicator."""
    w = sys.stdout.write
    llm = llm or make_llm()

    if indicator_id:
        queue = [{"indicator_id": indicator_id, "risk_id": None, "session_id": None}]
    else:
        accepted = review_store.accepted_for_thresholds(conn)
        done = store.chosen_indicators(conn)
        queue, seen = [], set()
        for row in accepted:
            key = (row["indicator_id"], row.get("risk_id"))
            if row["indicator_id"] in done or key in seen:
                continue
            seen.add(key)
            queue.append(row)
        if limit:
            queue = queue[:limit]
        # count DISTINCT indicators, not accepted rows - an indicator accepted in two
        # sessions was being counted twice, so this line said "9 accepted" while the
        # dashboard said 6 and neither was obviously wrong
        w(f"\n{len({a['indicator_id'] for a in accepted})} indicator(s) accepted · "
          f"{len(done)} already have a chosen threshold · {len(queue)} to decide now\n")
        if not queue:
            w("\nNothing to decide. Accept indicators in Stage 3 first "
              "('python main.py review'), or see what exists with "
              "'python main.py thresholds --list'.\n")
            return 0

    for row in queue:
        outcome = review_one(w, conn, row["indicator_id"], row.get("risk_id"),
                             row.get("session_id"), chosen_by, llm)
        if outcome == "quit":
            w("\nStopped. Thresholds already saved are kept.\n")
            break
    return 0
