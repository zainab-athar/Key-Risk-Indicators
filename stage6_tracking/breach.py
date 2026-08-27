"""The rest of Stage 6: a breach becomes a governed event, not a colour on a screen.

    python main.py breaches                 the open breach register
    python main.py breaches --all           including acknowledged and closed
    python main.py breaches --ack BE-...    acknowledge one, as a named person
    python main.py breaches --close BE-...  close one, with a note

WHAT THIS BUILDS. When a recorded value evaluates Red - or when three consecutive ambers
convert to Red - a durable breach event is raised carrying the threshold's own breach
action, escalation route and accountable owner, plus a flag for whether the concept
paper's 5x5 impact-and-likelihood reassessment is required. It stays open until a named
person acknowledges it and closes it with a note.

WHAT THIS DOES NOT DO, said plainly because the distinction matters: it does not send
email, post to a channel, or page anyone. Transport is an integration with the bank's own
systems, and a module that claimed to alert while sending nothing would be worse than the
gap it replaced - it would let everyone assume somebody had been told. What it guarantees
instead is that no breach is silently lost, every breach names who must act and what they
must do, and the outstanding ones can be listed at any moment.

WHY REASSESSMENT IS A FLAG AND NOT AN ACTION. The paper requires a KRI Red with
regulatory, financial or availability impact to trigger a 5x5 reassessment of impact and
likelihood. Performing that reassessment is a judgement made by people against the risk
register; what this can honestly do is detect that one is due, say why, and refuse to let
the breach close while it is outstanding.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys

from core import db as dbmod
from stage4_thresholds import store as threshold_store
from stage6_tracking import evaluate, store as tracking_store

W = 84

# Impact categories that make a Red breach a governance event rather than an operational
# one, per the paper's breach-governance rules. Matched against the linked risk's own
# category and statement, and against what the indicator measures.
REASSESSMENT_TRIGGERS = [
    ("regulatory", r"regulat|compliance|sama|basel|gdpr|pci|reportable|statutory"),
    ("financial", r"financial|fraud|loss|monetary|settlement|payment"),
    ("availability", r"availability|outage|downtime|disruption|resilience|continuity"),
]


class Stage6NotInstalled(RuntimeError):
    """The breach register is missing."""


def tables_ready(conn):
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE 'breach_event'")
        return cur.fetchone() is not None


def require_tables(conn):
    if not tables_ready(conn):
        raise Stage6NotInstalled(
            "The breach register is missing. Run:  python main.py setup")


def next_event_id(conn, when=None, offset=0):
    when = when or dt.date.today()
    prefix = f"BE-{when:%Y%m%d}-"
    with conn.cursor() as cur:
        cur.execute("SELECT event_id FROM breach_event WHERE event_id LIKE %s "
                    "ORDER BY event_id DESC LIMIT 1", (prefix + "%",))
        row = cur.fetchone()
    last = int(row["event_id"].rsplit("-", 1)[1]) if row else 0
    return f"{prefix}{last + 1 + offset:03d}"


def reassessment_required(indicator, risk):
    """Does this breach oblige a 5x5 impact and likelihood reassessment?

    Returns (required, reason). Conservative by design: where the impact category cannot
    be determined the answer is YES with that stated, because the cost of an unnecessary
    reassessment is an hour of somebody's time and the cost of a missed one is a
    regulatory finding.
    """
    import re

    text = " ".join(str(x or "") for x in (
        (indicator or {}).get("name"), (indicator or {}).get("definition"),
        (risk or {}).get("title"), (risk or {}).get("statement"),
        (risk or {}).get("risk_category")))
    if not text.strip():
        return True, ("The impact category could not be determined from the indicator or "
                      "its linked risk, so a reassessment is assumed to be required. "
                      "Confirm the category and record it.")
    hits = [name for name, pattern in REASSESSMENT_TRIGGERS
            if re.search(pattern, text, flags=re.I)]
    if hits:
        return True, ("A Red on this indicator carries %s impact, which the "
                      "breach-governance rules require to trigger a 5x5 reassessment of "
                      "impact and likelihood against the risk register."
                      % " and ".join(hits))
    return False, ("No regulatory, financial or availability impact was identified for "
                   "this indicator, so no 5x5 reassessment is automatically required. "
                   "The breach still needs acting on.")


def evaluate_and_raise(conn, indicator_id, period_end=None, when=None):
    """Evaluate the latest value for an indicator and raise a breach if it is a breach.

    Idempotent per period: re-recording a value CORRECTS its breach rather than raising a
    second one, because Stage 6 is keyed on (indicator, period) and a typo plus its
    correction must not both sit in the register. Returns the event dict, or None when
    there is nothing to raise.
    """
    chosen = [p for p in threshold_store.get_proposals(conn)
              if p["indicator_id"] == indicator_id and p.get("chosen")]
    if not chosen:
        return None
    proposal = chosen[0]

    history = tracking_store.history(conn, indicator_id, limit=12)
    if not history:
        return None
    if period_end:
        history = [h for h in history if str(h["period_end"]) <= str(period_end)]
        if not history:
            return None
    latest = history[-1]

    unit = latest.get("unit")
    result = evaluate.evaluate_history(
        proposal["conditions"],
        [{"period_end": h["period_end"], "value": float(h["value"]),
          "unit": h.get("unit")} for h in history],
        unit=unit)

    recorded = result["latest_band"]
    effective = result["effective_band"]
    if effective != "red":
        # Not a breach. If a breach was previously raised for this period - because the
        # value has since been corrected - it is closed rather than left standing.
        _resolve_corrected(conn, indicator_id, latest["period_end"], recorded, effective)
        return None

    trigger = "persistent_amber" if result["escalated"] and recorded != "red" \
        else "single_red"

    indicator = dbmod.get_indicator_full(conn, indicator_id)
    risk = None
    if proposal.get("risk_id"):
        risk = dbmod.find_existing_risk(conn, proposal["risk_id"])
    required, reason = reassessment_required(indicator, risk)

    approval = None
    try:
        from stage5_signoff import store as signoff_store
        if signoff_store.tables_ready(conn):
            rows = signoff_store.in_force(conn, indicator_id)
            approval = rows[0]["approval_id"] if rows else None
    except Exception:                                          # noqa: BLE001
        approval = None

    event = {
        "indicator_id": indicator_id,
        "risk_id": proposal.get("risk_id"),
        "proposal_id": proposal["proposal_id"],
        "approval_id": approval,
        "period_end": latest["period_end"],
        "observed_value": float(latest["value"]),
        "unit": unit,
        "recorded_band": recorded,
        "effective_band": effective,
        "escalation_trigger": trigger,
        "amber_run": result["amber_run"],
        "requires_reassessment": 1 if required else 0,
        "reassessment_reason": reason,
        "breach_action": proposal.get("breach_action"),
        "escalation_route": proposal.get("escalation_route"),
        "breach_owner": proposal.get("breach_owner"),
        "residual_risk_consequence": proposal.get("residual_risk_consequence"),
        "detected_at": when or dt.datetime.now(),
    }
    event["event_id"] = _upsert(conn, event)
    event["escalation_note"] = result["escalation_note"]
    return event


COLS = ["event_id", "indicator_id", "risk_id", "proposal_id", "approval_id", "period_end",
        "observed_value", "unit", "recorded_band", "effective_band",
        "escalation_trigger", "amber_run", "requires_reassessment",
        "reassessment_reason", "breach_action", "escalation_route", "breach_owner",
        "residual_risk_consequence", "detected_at"]


def _upsert(conn, event, max_attempts=5):
    """Insert, or correct the existing event for that (indicator, period)."""
    for attempt in range(max_attempts):
        event_id = event.get("event_id") or next_event_id(conn, offset=attempt)
        payload = dict(event, event_id=event_id)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT event_id FROM breach_event "
                    "WHERE indicator_id = %s AND period_end = %s",
                    (event["indicator_id"], event["period_end"]))
                row = cur.fetchone()
                if row:
                    updates = [c for c in COLS if c not in ("event_id", "indicator_id",
                                                            "period_end")]
                    sets = ", ".join(f"{c} = %s" for c in updates)
                    cur.execute(
                        f"UPDATE breach_event SET {sets} WHERE event_id = %s",
                        tuple(payload.get(c) for c in updates) + (row["event_id"],))
                    conn.commit()
                    return row["event_id"]
                marks = ", ".join(["%s"] * len(COLS))
                cur.execute(
                    f"INSERT INTO breach_event ({', '.join(COLS)}) VALUES ({marks})",
                    tuple(payload.get(c) for c in COLS))
            conn.commit()
            return event_id
        except Exception:
            conn.rollback()
            if event.get("event_id") or attempt == max_attempts - 1:
                raise


def _resolve_corrected(conn, indicator_id, period_end, recorded, effective):
    """A previously-raised breach whose value has since been corrected below Red."""
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE breach_event "
            "SET status = 'closed', closed_at = %s, closed_by = 'system', "
            "    closure_note = CONCAT(COALESCE(closure_note, ''), %s) "
            "WHERE indicator_id = %s AND period_end = %s AND status <> 'closed'",
            (dt.datetime.now(),
             f"\n[{dt.date.today()}] Closed automatically: the recorded value for this "
             f"period was corrected and now evaluates {effective.upper()}, so the breach "
             f"no longer stands. The original event is retained.",
             indicator_id, period_end))
        affected = cur.rowcount
    conn.commit()
    return affected


def scan(conn, when=None):
    """Evaluate every indicator with a chosen threshold and raise any breaches."""
    raised = []
    seen = set()
    for p in threshold_store.get_proposals(conn):
        if not p.get("chosen") or p["indicator_id"] in seen:
            continue
        seen.add(p["indicator_id"])
        event = evaluate_and_raise(conn, p["indicator_id"], when=when)
        if event:
            raised.append(event)
    return raised


def register(conn, status=None):
    sql = "SELECT * FROM breach_event"
    params = ()
    if status:
        sql += " WHERE status = %s"
        params = (status,)
    sql += " ORDER BY FIELD(status,'open','acknowledged','closed'), detected_at DESC"
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def acknowledge(conn, event_id, by):
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE breach_event SET status = 'acknowledged', acknowledged_by = %s, "
            "  acknowledged_at = %s WHERE event_id = %s AND status = 'open'",
            (by, dt.datetime.now(), event_id))
        n = cur.rowcount
    conn.commit()
    return n


def classify_trigger(recorded_band, escalated):
    """Which kind of breach this is. A single Red and a run of ambers are not the same
    event, and a report that conflated them would hide the more interesting one."""
    if escalated and recorded_band != "red":
        return "persistent_amber"
    return "single_red"


def can_close(event, reassessment_done=False):
    """May this breach be closed? Returns (allowed, reason_if_not).

    Separated from the database write so the rule itself is testable, and so the same
    rule applies wherever a breach gets closed from. The obligation is the point: a
    breach that required a 5x5 reassessment and was closed without one has lost the
    governed follow-up the use case exists to produce.
    """
    if not event:
        return False, "no such breach event"
    if event.get("status") == "closed":
        return False, "already closed"
    if event.get("requires_reassessment") and not reassessment_done:
        return False, ("this breach requires a 5x5 impact and likelihood reassessment, "
                       "which has not been confirmed as done. Closing it now would lose "
                       "the obligation - confirm the reassessment, or withdraw the "
                       "requirement with a reason")
    return True, None


def close(conn, event_id, by, note, reassessment_done=False):
    """Close a breach. Refuses while an outstanding reassessment is still required."""
    with conn.cursor() as cur:
        cur.execute("SELECT requires_reassessment, status FROM breach_event "
                    "WHERE event_id = %s", (event_id,))
        row = cur.fetchone()
        allowed, problem = can_close(row, reassessment_done)
        if not allowed:
            return 0, problem
        cur.execute(
            "UPDATE breach_event SET status = 'closed', closed_by = %s, closed_at = %s, "
            "  closure_note = CONCAT(COALESCE(closure_note,''), %s) WHERE event_id = %s",
            (by, dt.datetime.now(), f"\n[{dt.date.today()}] {note}", event_id))
        n = cur.rowcount
    conn.commit()
    return n, None


# ---------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser(description="Stage 6 - the breach register.")
    ap.add_argument("--all", action="store_true", help="include acknowledged and closed")
    ap.add_argument("--scan", action="store_true",
                    help="re-evaluate every threshold and raise any breaches")
    ap.add_argument("--ack", metavar="EVENT_ID")
    ap.add_argument("--close", metavar="EVENT_ID")
    ap.add_argument("--by", default=None, help="your name")
    ap.add_argument("--note", default=None)
    ap.add_argument("--reassessment-done", action="store_true",
                    help="confirm the 5x5 reassessment was performed")
    args = ap.parse_args()
    w = sys.stdout.write

    conn = dbmod.connect()
    try:
        try:
            require_tables(conn)
        except Stage6NotInstalled as exc:
            w(f"\n{exc}\n")
            return 2

        if args.ack:
            who = args.by or "unknown"
            n = acknowledge(conn, args.ack, who)
            w(f"{'Acknowledged' if n else 'Not open (or no such event)'}: {args.ack}\n")
            return 0 if n else 2

        if args.close:
            note = args.note or "closed"
            n, problem = close(conn, args.close, args.by or "unknown", note,
                               reassessment_done=args.reassessment_done)
            if problem:
                w(f"NOT closed - {problem}.\n")
                return 2
            w(f"{'Closed' if n else 'No such event'}: {args.close}\n")
            return 0 if n else 2

        if args.scan:
            raised = scan(conn)
            w(f"\nScanned every threshold. {len(raised)} breach event(s) current.\n")

        rows = register(conn) if args.all else register(conn, status="open")
        title = "BREACH REGISTER" + ("" if args.all else " - OPEN ITEMS")
        w(f"\n{'=' * W}\n{title}\n{'=' * W}\n")
        if not rows:
            w("Nothing open. Re-check with:  python main.py breaches --scan\n")
            return 0

        w("NOTHING IS SENT AUTOMATICALLY. This register records every breach, who must\n"
          "act, and what they must do. Transport (email, Teams) is an integration that\n"
          "is not built - so acting on these is a human responsibility today.\n")
        for e in rows:
            w(f"\n{'-' * W}\n{e['event_id']}  {e['indicator_id']}  "
              f"period ending {e['period_end']}\n")
            w(f"  status          : {e['status'].upper()}\n")
            w(f"  recorded        : {e['observed_value']:g} {e['unit'] or ''} "
              f"-> {e['effective_band'].upper()}")
            if e["escalation_trigger"] == "persistent_amber":
                w(f"  (escalated: {e['amber_run']} consecutive amber periods)")
            w("\n")
            if e["requires_reassessment"]:
                w("  REASSESSMENT DUE: a 5x5 impact and likelihood reassessment is "
                  "required.\n")
                for line in _wrap(str(e["reassessment_reason"] or ""), 72):
                    w(f"      {line}\n")
            for label, key in (("breach action  ", "breach_action"),
                               ("escalate to    ", "escalation_route"),
                               ("accountable    ", "breach_owner"),
                               ("residual risk  ", "residual_risk_consequence")):
                value = e.get(key)
                w(f"  {label}: {str(value)[:100] if value else 'NOT RECORDED - assign it'}\n")
            if e["status"] == "open":
                w(f"  ->  python main.py breaches --ack {e['event_id']} --by \"your name\"\n")
        w(f"\n{len(rows)} item(s).\n")
        return 0
    finally:
        conn.close()


def _wrap(text, width):
    words, line, out = text.split(), "", []
    for word in words:
        if len(line) + len(word) + 1 > width:
            out.append(line)
            line = word
        else:
            line = (line + " " + word).strip()
    if line:
        out.append(line)
    return out


if __name__ == "__main__":
    raise SystemExit(main())
