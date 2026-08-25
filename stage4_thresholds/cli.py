"""Stage 4 command surface. Reached through main.py.

  python main.py thresholds                    propose for everything Stage 3 accepted
  python main.py thresholds --indicator IAM-KRI-001
  python main.py thresholds --list             proposals recorded so far
  python main.py thresholds --explain          how the four routes are chosen
  python main.py thresholds --demo-calc "12,15,9,22,11,14,18,10,13,16,12,19"
                                               prove the arithmetic on a supplied series
  python main.py thresholds --dry-run          derive and print, record nothing
"""
import argparse
import os
import sys

from core import db as dbmod
from core.llm import make_llm
from stage4_thresholds import calculator, engine, methods, present, store, validate

# Shared with choose.py, which also has to print bands. Defined in present.py rather than
# here so the two modules do not have to import each other - see present.py's docstring.
W = present.W
BAND_SYMBOL = present.BAND_SYMBOL
banner = present.banner
_fmt_condition = present.fmt_condition
_num = present.num


def print_proposal(w, p, show_trace=True):
    ind = p.get("indicator") or {}
    name = ind.get("name") or p.get("name") or ""
    w(f"\n{'-' * W}\n")
    w(f"{p['indicator_id']}  {name}\n")
    if p.get("risk_id"):
        w(f"  for risk        : {p['risk_id']}\n")
    w(f"  route           : {p['route'].upper()}"
      + (f"  (source: {p['binding_source']})" if p.get("binding_source") else "") + "\n")
    w(f"  method          : {p['method_code']}  [chosen by {p['method_source'].upper()}]\n")
    w(f"  direction       : {p['direction']}\n")
    if p.get("zero_tolerance"):
        w(f"  ZERO TOLERANCE  : yes - {p.get('zero_tolerance_evidence')}\n")
    if p.get("ai_rationale"):
        w(f"  AI said         : {p['ai_rationale']}\n")
    if p.get("data_points_used") is not None:
        w(f"  observations    : {p['data_points_used']}"
          + (f"  ({p['data_window']})" if p.get("data_window") else "") + "\n")

    conditions = p.get("conditions") or []
    if conditions:
        w(f"\n  PROPOSED BANDS\n")
        for band in ("green", "amber", "red"):
            rows = [c for c in conditions if c["band"] == band]
            if not rows:
                w(f"    {BAND_SYMBOL[band]}  (none)\n")
                continue
            for i, c in enumerate(rows):
                prefix = BAND_SYMBOL[band] if i == 0 else "     "
                w(f"    {prefix}  {_fmt_condition(c)}\n")
                if c.get("qualitative_note"):
                    w(f"            note: {c['qualitative_note'][:150]}\n")

    if show_trace and p.get("calc_trace"):
        w(f"\n  HOW THE NUMBERS WERE DERIVED\n")
        for line in p["calc_trace"].splitlines():
            w(f"    {line}\n")

    status = p.get("validation_status", "?")
    w(f"\n  validation      : {status.upper()}\n")
    findings = p.get("validation_findings")
    if findings:
        w(validate.format_findings(findings, indent="      ") + "\n")
    elif p.get("validation_notes"):
        for line in str(p["validation_notes"]).splitlines():
            w(f"      {line}\n")
    if p.get("blocked_reason"):
        w(f"\n  BLOCKED         : {p['blocked_reason']}\n")


def cmd_explain(w):
    w(banner("STAGE 4 - HOW A THRESHOLD IS DERIVED"))
    w("The four routes are tried in this order. The order IS the control.\n\n")
    w("  1. BINDING (task 4.1)\n"
      "     Is the number already dictated - by regulation, Board risk appetite, policy,\n"
      "     a contractual SLA, or an existing approved threshold? Then there is nothing to\n"
      "     calculate. The parsed conditions are adopted VERBATIM and the AI is never asked.\n"
      "     Asking a model to suggest an approach for a figure the bank cannot move would\n"
      "     invite it to 'improve' a mandate.\n\n")
    w("  2. ZERO TOLERANCE (task 4.2)\n"
      "     Confirmed fraud, data breach or regulatory breach: RED on the first event,\n"
      "     never averaged. Green = 0 and there is deliberately NO amber, because a\n"
      "     tolerated non-zero range contradicts the classification.\n\n")
    w("  3. AI RECOMMENDS THE METHOD (task 4.4)\n"
      "     Only if neither above applies. The AI picks one code from a closed list and\n"
      "     may not supply any number - the response has no field for one, and digits in\n"
      "     its prose are stripped. Available methods:\n")
    for m in methods.CATALOGUE:
        tag = "AI may choose" if m.ai_selectable else "rule only"
        w(f"       {m.code:<20} {m.label:<38} [{tag}, needs {m.min_points} periods]\n")
    w("\n  4. THE ENGINE COMPUTES (task 4.3)\n"
      "     Plain Python, no AI. Every method emits a trace showing the arithmetic so a\n"
      "     human can re-derive the figures by hand. Too few observations = refuse, never\n"
      "     estimate.\n\n")
    w("  5. VALIDATE (task 4.5)\n"
      "     Overlapping or reversed bands, percentages outside 0-100, thin data,\n"
      "     conditions no machine can evaluate, and above all ZERO-TOLERANCE DILUTION -\n"
      "     an amber band creeping onto an indicator where one event must be red.\n"
      "     A FAIL is recorded as 'blocked', never as a proposal.\n\n")
    w("Nothing here activates anything. Every output is a PROPOSAL for Stage 5 sign-off.\n")
    return 0


def cmd_demo_calc(w, series):
    """Show the deterministic engine working on a series the user supplies.

    Exists because indicator_observation is empty until Stage 6, so the statistical route
    would otherwise be undemonstrable. NOTHING here is written to the database and no
    observation is invented - the numbers come from the command line and are labelled.
    """
    try:
        values = [float(x) for x in series.replace(" ", "").split(",") if x]
    except ValueError:
        w("Could not read the series. Give comma-separated numbers, e.g.\n"
          '  --demo-calc "12,15,9,22,11,14,18,10,13,16,12,19"\n')
        return 2
    if not values:
        w("Empty series.\n")
        return 2

    observations = [{"value": v, "period_end": None, "is_estimate": False} for v in values]
    w(banner(f"DETERMINISTIC CALCULATOR - {len(values)} supplied observation(s)"))
    w("These numbers came from the command line. They are NOT stored, and no observation\n"
      "has been invented - this only demonstrates the arithmetic each method performs.\n")

    for method in methods.AI_SELECTABLE:
        w(f"\n{'-' * W}\n{method.code}  ({method.label})\n")
        for direction in (methods.LOWER_IS_BETTER, methods.HIGHER_IS_BETTER):
            try:
                conditions, trace = calculator.calculate(
                    method.code, observations, direction, unit="count",
                    metric_label="supplied series")
            except calculator.InsufficientData as exc:
                w(f"  {direction}: SKIPPED - {exc}\n")
                continue
            w(f"  {direction}:\n")
            for c in conditions:
                w(f"      {BAND_SYMBOL[c['band']]}  {_fmt_condition(c)}\n")
            if direction == methods.LOWER_IS_BETTER:
                for line in trace.splitlines():
                    w(f"      {line}\n")
    w("\nSame inputs always give the same output - re-run it and check.\n")
    return 0


def cmd_list(w, conn):
    proposals = store.get_proposals(conn)
    if not proposals:
        w("\nNo threshold proposals recorded yet. Run:  python main.py thresholds\n")
        return 0
    w(banner(f"THRESHOLD PROPOSALS ({len(proposals)}) - awaiting Stage 5 sign-off"))
    for p in proposals:
        print_proposal(w, p, show_trace=False)
    for row in store.summary(conn):
        w(f"\n  {row['route']:<16} {row['status']:<12} {row['n']}")
    w("\n")
    path = store.export_proposals_csv(conn)
    if path:
        w(f"\nExported: {path}\n")
    return 0


def _who(supplied, prompt):
    """The name to record. Never raises on a closed stdin.

    `input()` here used to raise a bare EOFError, so any non-interactive invocation - a
    scripted demo, CI, or piping input - ended in a traceback wall instead of a message
    naming the flag that fixes it.
    """
    if supplied:
        return supplied
    try:
        return input(prompt).strip() or "unknown"
    except (EOFError, KeyboardInterrupt):
        sys.stdout.write(
            "\n\nThis command records against a name, and stdin is not a terminal.\n"
            "Pass it explicitly:  python main.py thresholds --created-by \"A. Khan\"\n"
            "Or derive without recording anything:  python main.py thresholds --dry-run\n")
        raise SystemExit(2)


def main():
    ap = argparse.ArgumentParser(description="Stage 4 - propose green/amber/red thresholds.")
    ap.add_argument("--indicator", help="derive for one indicator id")
    ap.add_argument("--created-by", default=None, help="your name (recorded on proposals)")
    ap.add_argument("--list", action="store_true", help="show recorded proposals, then exit")
    ap.add_argument("--explain", action="store_true", help="explain the four routes, then exit")
    ap.add_argument("--demo-calc", metavar="SERIES",
                    help="comma-separated numbers: show the calculator's arithmetic")
    ap.add_argument("--dry-run", action="store_true",
                    help="derive and print, but record nothing")
    ap.add_argument("--limit", type=int, default=None, help="cap how many queued items to do")
    ap.add_argument("--auto", action="store_true",
                    help="derive without asking - takes the recommended option for each "
                         "indicator and sets no recording schedule (the old behaviour)")
    args = ap.parse_args()

    w = sys.stdout.write

    if args.explain:
        return cmd_explain(w)
    if args.demo_calc:
        return cmd_demo_calc(w, args.demo_calc)

    # Interactive by default: show the options WITH their numbers, let a human choose, then
    # capture the recording frequency. --auto keeps the non-interactive path for scripting.
    # --dry-run belongs on the non-interactive path: it derives and prints, and its
    # whole point is that nothing is recorded. Sending it into the interactive
    # session meant the flag was silently IGNORED and a recording flow started -
    # worse than an error, because the user asked not to write anything.
    if not args.auto and not args.list and not args.dry_run:
        # make_llm is already imported at module level. Re-importing it HERE made it a
        # local for the whole function, so the later `llm = make_llm()` on the
        # non-interactive path raised UnboundLocalError - latent until --dry-run started
        # using that path.
        from stage4_thresholds import choose
        conn = dbmod.connect()
        try:
            try:
                store.require_tables(conn)
            except store.Stage4NotInstalled as exc:
                w(f"\n{exc}\n")
                return 2
            who = _who(args.created_by,
                       "Your name (recorded against each choice) > ")
            w(banner("STAGE 4 - CHOOSE A THRESHOLD"))
            w("For each indicator you get every option that its data supports, WITH the "
              "actual numbers.\n"
              "The AI names a method; a deterministic engine computes every figure you "
              "see.\n"
              "You choose. Then you say how often the value will be recorded.\n"
              "Nothing is activated - sign-off is Stage 5.\n")
            return choose.run(conn, who, llm=make_llm(),
                              indicator_id=args.indicator, limit=args.limit)
        finally:
            conn.close()

    conn = dbmod.connect()
    try:
        try:
            store.require_tables(conn)
        except store.Stage4NotInstalled as exc:
            w(f"\n{exc}\n")
            return 2

        if args.list:
            return cmd_list(w, conn)

        # A dry run records nothing, so there is nobody to attribute and no reason to ask.
        # Asking anyway made --dry-run unusable non-interactively, which is most of what it
        # is for: a scripted demo, or checking a derivation in CI.
        created_by = ("dry-run (not recorded)" if args.dry_run
                      else _who(args.created_by,
                                "Your name (recorded on each proposal) > "))
        llm = make_llm()

        w(banner("STAGE 4 - THRESHOLD ENGINE"))
        w("AI recommends the METHOD. A deterministic engine computes the NUMBERS.\n"
          "Binding mandates and zero-tolerance rules are applied BEFORE the AI is asked.\n"
          "Everything produced is a PROPOSAL - nothing is activated (that is Stage 5).\n")

        if args.indicator:
            proposals = [engine.propose_for_indicator(conn, args.indicator, llm=llm)]
            proposals[0]["created_by"] = created_by
            w(f"\nDeriving for {args.indicator}...\n")
        else:
            w("\nReading the queue of indicators a human accepted in Stage 3...\n")
            proposals, n_accepted, n_done = engine.propose_for_queue(
                conn, llm=llm, created_by=created_by, limit=args.limit)
            w(f"  {n_accepted} accepted in Stage 3 · {n_done} already have proposals · "
              f"{len(proposals)} to derive now\n")
            if not proposals:
                w("\nNothing to do. Accept indicators in Stage 3 first "
                  "('python main.py review'), or see existing proposals with --list.\n")
                return 0

        for p in proposals:
            print_proposal(w, p)

        if args.dry_run:
            w(f"\n{'=' * W}\nDRY RUN - nothing was recorded.\n")
            return 0

        w(f"\n{'=' * W}\n")
        saved, blocked = [], []
        for p in proposals:
            pid = store.save_proposal(conn, p)
            (blocked if p["status"] == "blocked" else saved).append((pid, p))
        w(f"Recorded {len(saved) + len(blocked)} proposal(s): "
          f"{len(saved)} proposed, {len(blocked)} blocked.\n")
        for pid, p in saved:
            w(f"  {pid}  {p['indicator_id']:<14} {p['route']:<14} "
              f"validation={p['validation_status']}\n")
        for pid, p in blocked:
            w(f"  {pid}  {p['indicator_id']:<14} BLOCKED - "
              f"{(p.get('blocked_reason') or '')[:60]}...\n")
        w("\nBlocked items are recorded too, with the reason - so the same indicator is not\n"
          "silently retried and re-blocked with no trail.\n")
        w("\nNEXT: Stage 5 (sign-off) does not exist yet. Nothing here is active.\n")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
