"""Stage 6 surface: record values, and show the tracking table.

  python main.py record                     enter values for whatever is due
  python main.py record --indicator IAM-KRI-008
  python main.py track                      the table: risk / indicator / threshold / values
  python main.py track --history IAM-KRI-008
"""
import argparse
import csv
import datetime as dt
import os
import sys

from core import db as dbmod
from stage4_thresholds import store as tstore
from stage4_thresholds.choose import FREQ_DAYS, next_due_date
from stage6_tracking import evaluate, store

W = 108
_EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "exports")
TRACKING_CSV = os.path.join(_EXPORTS, "stage6_tracking_table.csv")

RAG = {"green": "GREEN", "amber": "AMBER", "red": "RED", "UNKNOWN": "  ?  "}


def ask(prompt, default=None):
    """Ctrl+C is caught here too - it used to escape as a raw KeyboardInterrupt and dump a
    traceback over a half-finished screen, which looks like a crash rather than 'you
    stopped'."""
    try:
        raw = input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        sys.stdout.write("\n")
        return "quit" if default is None else default
    return raw or (default or "")


def _num(value):
    """1 rather than 1.0000. Decimal(4dp) columns make every reading look like a
    measurement to four decimal places, which is noise in a table you are scanning."""
    if value is None:
        return "-"
    f = float(value)
    return str(int(f)) if f == int(f) else f"{f:g}"


def _condition_text(c):
    """One condition as a short phrase, without the trailing metric label."""
    op, low, high = c.get("operator"), c.get("value_low"), c.get("value_high")
    unit = c.get("unit") or ""
    if op == "between" and high is not None:
        return f"{_num(low)} to {_num(high)} {unit}".strip()
    if op and low is not None:
        return f"{op} {_num(low)} {unit}".strip()
    if c.get("qualitative_note"):
        return "(needs a human)"
    return "(no numeric rule)"


def _band_lines(conditions, current_band=None, indent="      "):
    """The threshold as three labelled lines instead of one dense run-on line.

    Conditions inside a band are joined with the joiner the source actually used (OR/AND)
    rather than a slash, because "1 account / <=1%" reads as a fraction when it means OR.
    """
    out = []
    for band in ("green", "amber", "red"):
        rows = [c for c in conditions if c["band"] == band]
        if not rows:
            continue
        parts = []
        for i, c in enumerate(rows):
            parts.append(_condition_text(c))
            joiner = (c.get("join_to_next") or "OR") if i < len(rows) - 1 else None
            if joiner:
                parts.append(joiner.lower())
        marker = "  <-- current" if band == current_band else ""
        out.append(f"{indent}{band:<7} {' '.join(parts)}{marker}")
    return "\n".join(out) + "\n"


def _band_inline(conditions):
    """Single-line form, for the compact record prompt."""
    parts = []
    for band in ("green", "amber", "red"):
        rows = [c for c in conditions if c["band"] == band]
        if rows:
            parts.append(f"{band}: " + " or ".join(_condition_text(c) for c in rows[:2]))
    return "  |  ".join(parts)


# ------------------------------------------------------------------ record
def cmd_record(w, conn, indicator_id=None, recorded_by="unknown", period=None):
    """Enter observed values. Only for indicators with a CHOSEN threshold.

    Deliberately restricted: recording a value against an indicator whose threshold nobody
    has chosen yet produces a number with nothing to compare it to.
    """
    chosen = tstore.get_chosen(conn, indicator_id)
    if not chosen:
        w("\nNo indicator has a chosen threshold yet.\n"
          "  Run 'python main.py thresholds' first - you cannot record a value against a "
          "threshold that has not been decided.\n")
        return 1

    today = dt.date.today()
    due = [p for p in chosen if p.get("next_due") is None or p["next_due"] <= today]
    queue = chosen if indicator_id else (due or chosen)

    w("\n" + "=" * W + "\n")
    w("RECORD MEASURED VALUES\n")
    w("=" * W + "\n")
    w(f"  {len(chosen)} indicator(s) have a chosen threshold; "
      f"{len(due)} due on or before {today}.\n")
    w("  Values are entered by a human - nothing here is fetched or estimated.\n")
    w("  Press Enter to skip an indicator, or type 'q' to stop.\n")

    saved = 0
    for p in queue:
        iid = p["indicator_id"]
        unit = "percent" if (p.get("indicator_unit") or "").lower() == "percentage" else "count"
        last = store.latest(conn, iid)
        w("\n  " + "-" * (W - 2) + "\n")
        w(f"  {iid}  {p['name'][:60]}\n")
        w(_band_lines(p["conditions"], indent="      "))
        w(f"      record  {p.get('record_frequency') or 'unset'}"
          + (f", due {p['next_due']}" if p.get("next_due") else "") + "\n")
        if last:
            w(f"      last    {_num(last['value'])} on {last['period_end']}\n")
        raw = ask(f"    value for the period ending "
                  f"[{period or today}] (unit: {unit}) > ")
        if raw.lower() in ("q", "quit"):
            break
        if not raw:
            continue
        try:
            value = float(raw)
        except ValueError:
            w("      not a number - skipped\n")
            continue

        # A value its unit makes impossible is almost always a typo, and it would sit in the
        # history distorting every mean and SD computed from it for a year. Caught here,
        # while the person who typed it is still looking at the prompt.
        problem = store.check_value(value, unit)
        if problem:
            w(f"      NOT RECORDED: {problem}\n")
            continue

        period_end = period or today
        source = ask("    source of this figure (optional) > ", default=recorded_by)
        store.record_value(conn, iid, period_end, value, unit, source=source)

        band, why = evaluate.evaluate(p["conditions"], value, unit=unit)
        w(f"      recorded. Evaluates to {RAG.get(band, band)} - {why}\n")

        # THREE CONSECUTIVE AMBERS CONVERT TO RED. A single period's band answers the wrong
        # question: an indicator sitting at amber period after period is not "within
        # tolerance", it is a control that has stopped working and is being tolerated
        # because no one reading ever crossed the line.
        history = store.history(conn, iid, limit=12)
        bands = [evaluate.evaluate(p["conditions"], float(h["value"]),
                                   unit=h.get("unit") or unit)[0] for h in history]
        escalated, run, note = evaluate.escalate_persistent_amber(bands)
        if escalated:
            w(f"      {RAG.get('red', 'RED')} BY PERSISTENCE - {note}\n")
        elif run:
            w(f"      ({note})\n")

        if band == "red" or escalated:
            # The system does not route a breach anywhere. So at the moment a breach is
            # recorded, the human path is printed from the threshold's own record - naming
            # it here is what makes it assignable rather than merely absent.
            w("\n      THIS IS A BREACH. Nothing is sent automatically - acting on it is a\n"
              "      human responsibility today. The path recorded on this threshold:\n")
            for label, key in (("breach action ", "breach_action"),
                               ("escalate to   ", "escalation_route"),
                               ("accountable   ", "breach_owner"),
                               ("residual risk ", "residual_risk_consequence")):
                value_text = p.get(key)
                if value_text:
                    w(f"        {label}: {str(value_text)[:110]}\n")
                else:
                    w(f"        {label}: NOT RECORDED - required by the minimum record; "
                      f"assign it before relying on this threshold\n")
        elif band == "amber":
            w("      NOTE: informational. Breach notification and escalation are not built "
              "(rest of Stage 6), and nothing is signed off (Stage 5).\n")

        if p.get("record_frequency") and FREQ_DAYS.get(p["record_frequency"]):
            nxt = next_due_date(p["record_frequency"], period_end)
            tstore.set_next_due(conn, p["proposal_id"], nxt)
            w(f"      next value due {nxt}\n")
        saved += 1

    w(f"\n{saved} value(s) recorded.\n")
    if saved:
        w("Re-run 'python main.py thresholds --list' to see them, or 'python main.py "
          "track' for the table.\n")
    return 0


# ------------------------------------------------------------------ track
def cmd_track(w, conn, export=True):
    """The table: risk, date created, indicators, thresholds, values, status."""
    chosen = tstore.get_chosen(conn)
    if not chosen:
        w("\nNothing to track yet - no threshold has been chosen.\n"
          "  Run 'python main.py thresholds'.\n")
        return 0

    # group by risk so the table reads the way the reviewer thinks about it
    by_risk = {}
    for p in chosen:
        by_risk.setdefault(p.get("risk_id") or "(free-text risk)", []).append(p)

    # evaluate everything first, so the table can be sorted worst-first and summarised
    assessed = []
    for risk_id, items in by_risk.items():
        for p in items:
            iid = p["indicator_id"]
            last = store.latest(conn, iid)
            n = store.observation_count(conn, iid)
            unit = ("percent" if (p.get("indicator_unit") or "").lower() == "percentage"
                    else "count")
            band, why = evaluate.evaluate(
                p["conditions"], last["value"] if last else None, unit=unit)
            assessed.append({"risk_id": risk_id, "p": p, "last": last, "n": n,
                             "band": band, "why": why})

    tally = {}
    for a in assessed:
        tally[a["band"]] = tally.get(a["band"], 0) + 1

    w("\n" + "=" * W + "\n")
    w("  TRACKING TABLE\n")
    w("=" * W + "\n")
    w(f"  {len(assessed)} indicator(s) tracked     "
      + "     ".join(f"{RAG.get(b, b).strip()} {tally.get(b, 0)}"
                     for b in ("red", "amber", "green", "UNKNOWN") if tally.get(b))
      + "\n")
    w("  Nothing is active or signed off - status is shown for information only.\n")

    # worst first: a table you scan should put the problems at the top
    order = {"red": 0, "amber": 1, "green": 2, "UNKNOWN": 3}
    assessed.sort(key=lambda a: (order.get(a["band"], 9), a["p"]["indicator_id"]))

    w("\n  AT A GLANCE\n")
    w("  " + "-" * (W - 2) + "\n")
    w(f"  {'STATUS':<8} {'INDICATOR':<15} {'LATEST':>8}  {'MEASURED':<12} "
      f"{'NEXT DUE':<12} {'EVERY':<11} {'OBS':>4}\n")
    for a in assessed:
        p, last = a["p"], a["last"]
        w(f"  {RAG.get(a['band'], a['band']):<8} {p['indicator_id']:<15} "
          f"{(_num(last['value']) if last else '-'):>8}  "
          f"{(str(last['period_end']) if last else 'never'):<12} "
          f"{str(p.get('next_due') or '-'):<12} "
          f"{str(p.get('record_frequency') or '-'):<11} {a['n']:>4}\n")

    rows_for_csv = []
    last_risk = None
    w("\n  DETAIL\n")
    for a in assessed:
        p, last, band, why, n = a["p"], a["last"], a["band"], a["why"], a["n"]
        iid = p["indicator_id"]
        if a["risk_id"] != last_risk:
            w("  " + "-" * (W - 2) + "\n")
            w(f"  RISK: {a['risk_id']}\n")
            last_risk = a["risk_id"]
        w("  " + "-" * (W - 2) + "\n")
        w(f"  {RAG.get(band, band)}  {iid}   {p['name'][:56]}\n")
        if last:
            w(f"      latest  {_num(last['value'])}   measured {last['period_end']}"
              f"   ({n} observation{'s' if n != 1 else ''} on file)\n")
        else:
            w("      latest  none recorded yet - choose 'Record this period's values'\n")
        w(_band_lines(p["conditions"], current_band=band, indent="      "))
        if last:
            w(f"      why     {why}\n")
        w(f"      set     {str(p['chosen_at'])[:10] if p.get('chosen_at') else '-'} "
          f"by {p.get('chosen_by') or '-'}   method: {p['method_code']}"
          f"   record: {p.get('record_frequency') or 'unset'}\n")
        rows_for_csv.append({
            "risk_id": a["risk_id"], "indicator_id": iid, "indicator_name": p["name"],
            "chosen_at": str(p["chosen_at"])[:10] if p.get("chosen_at") else None,
            "chosen_by": p.get("chosen_by"),
            "route": p["route"], "method_code": p["method_code"],
            "method_source": p["method_source"], "direction": p["direction"],
            "record_frequency": p.get("record_frequency"),
            "next_due": p.get("next_due"),
            "threshold": _band_inline(p["conditions"]),
            "latest_value": last["value"] if last else None,
            "latest_period": last["period_end"] if last else None,
            "status": band, "status_explanation": why,
            "observations_recorded": n,
            "validation_status": p["validation_status"],
            "proposal_id": p["proposal_id"],
        })

    # only worth printing for indicators whose threshold could actually be re-based
    rebasable = [a for a in assessed
                 if a["p"]["method_code"] == "manual_entry"
                 or a["p"]["route"] == "statistical"]
    if rebasable:
        w("\n  " + "-" * (W - 2) + "\n")
        w("  PROGRESS TOWARDS A STATISTICAL THRESHOLD\n")
        w("  (mandated and zero-tolerance thresholds are not re-based - their numbers are "
          "fixed)\n")
        for a in rebasable:
            p, n = a["p"], a["n"]
            if p["method_code"] == "manual_entry":
                note = (f"{max(0, 3 - n)} more observation(s) before a 3-period mean can "
                        f"replace the hand-entered threshold" if n < 3 else
                        "enough history to re-base on a 3-period mean now")
            else:
                note = "statistical threshold in use"
            w(f"    {p['indicator_id']:<15} {n:>3} recorded   {note}\n")

    if export and rows_for_csv:
        path = os.path.abspath(TRACKING_CSV)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows_for_csv[0].keys()))
            writer.writeheader()
            writer.writerows(rows_for_csv)
        w(f"\nExported: {path}\n")
    return 0


def cmd_history(w, conn, indicator_id):
    rows = store.history(conn, indicator_id, limit=24)
    if not rows:
        w(f"\nNo observations recorded for {indicator_id}.\n")
        return 0
    chosen = tstore.get_chosen(conn, indicator_id)
    conditions = chosen[0]["conditions"] if chosen else []
    unit = ("percent" if chosen and (chosen[0].get("indicator_unit") or "").lower()
            == "percentage" else "count")
    w(f"\n{indicator_id} - {len(rows)} recorded value(s)\n")
    w(f"  {'PERIOD END':<13} {'VALUE':>10} {'STATUS':<8} SOURCE\n")
    for r in rows:
        band, _ = evaluate.evaluate(conditions, r["value"], unit=unit)
        w(f"  {str(r['period_end']):<13} {str(r['value']):>10} "
          f"{RAG.get(band, band):<8} {r.get('source') or '-'}\n")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Stage 6 - record values and track thresholds.")
    ap.add_argument("--record", action="store_true", help="enter measured values")
    ap.add_argument("--indicator", help="limit to one indicator")
    ap.add_argument("--recorded-by", default=None, help="who is entering the values")
    ap.add_argument("--period", help="period end date YYYY-MM-DD (default today)")
    ap.add_argument("--history", metavar="INDICATOR_ID", help="show recorded values")
    ap.add_argument("--no-export", action="store_true", help="skip the CSV export")
    args = ap.parse_args()

    w = sys.stdout.write
    conn = dbmod.connect()
    try:
        try:
            tstore.require_tables(conn)
        except tstore.Stage4NotInstalled as exc:
            w(f"\n{exc}\n")
            return 2

        if args.history:
            return cmd_history(w, conn, args.history)
        if args.record:
            who = args.recorded_by or ask("Your name (recorded as the source) > ") or "unknown"
            period = None
            if args.period:
                try:
                    period = dt.date.fromisoformat(args.period)
                except ValueError:
                    w("--period must be YYYY-MM-DD\n")
                    return 2
            return cmd_record(w, conn, args.indicator, who, period)
        return cmd_track(w, conn, export=not args.no_export)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
