"""The rest of Stage 6: a breach becomes a governed event, not a colour on a screen.

    python main.py breaches                 the open breach register
    python main.py breaches --all           including acknowledged and closed
    python main.py breaches --ack BE-...    acknowledge one, as a named person
    python main.py breaches --close BE-...  close one, with a note
    python main.py breaches --notify        deliver anything not yet notified
    python main.py breaches --notify --dry-run   show what would go, send nothing

WHAT THIS BUILDS. When a recorded value evaluates Red - or when three consecutive ambers
convert to Red - a durable breach event is raised carrying the threshold's own breach
action, escalation route and accountable owner, plus a flag for whether the concept
paper's 5x5 impact-and-likelihood reassessment is required. It stays open until a named
person acknowledges it and closes it with a note.

HOW ANYONE IS TOLD. Delivery is a pluggable transport (see notify.py), because the last
hop depends on the bank's own mail infrastructure and this project cannot assume it. The
default transport writes each notification to exports/breach_notifications/ and records it
as QUEUED - deliberately NOT as delivered - so nothing is ever claimed to have arrived that
did not. Setting NOTIFY_TRANSPORT=smtp with SMTP_HOST and NOTIFY_TO sends by email and
records SENT with the server's response; a failure is recorded as FAILED and retried on the
next run rather than raised, so one unreachable server cannot stop the rest of the register
being notified. Every outcome is written to the breach row, so "was anyone actually told
about this breach?" has an answer instead of an assumption.

WHAT THIS STILL DOES NOT DO: post to a channel, page anyone, or parse the escalation route
into mailboxes. That route is prose - "IAM Forum; STRM dashboard; Red breaches to STRM and
applicable risk committee" - so it is carried in the message body where a person reads it,
and delivery goes to the configured distribution list. Guessing an address from a forum
name would send governance mail to nobody, silently.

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
    ap.add_argument("--notify", action="store_true",
                    help="attempt delivery for every breach awaiting a notification")
    ap.add_argument("--dry-run", action="store_true",
                    help="with --notify, show what would be sent and send nothing")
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

        if args.notify:
            from core.config import notify_settings
            settings = notify_settings()
            w(f"\n{'-' * W}\nNOTIFICATIONS  transport={settings.transport.upper()}"
              + (f"  to={', '.join(settings.default_to)}" if settings.default_to
                 else "  (no recipients configured - set NOTIFY_TO)") + "\n")
            outcomes = dispatch(conn, dry_run=args.dry_run, w=w)
            if not outcomes:
                w("  Nothing awaiting a notification.\n")
            elif settings.transport == "outbox" and not args.dry_run:
                w("  QUEUED, NOT DELIVERED. The outbox transport writes each message to\n"
                  "  exports/breach_notifications/ for collection - it is recorded as\n"
                  "  queued, never as sent. Set NOTIFY_TRANSPORT=smtp with SMTP_HOST and\n"
                  "  NOTIFY_TO to deliver by email.\n")

        rows = register(conn) if args.all else register(conn, status="open")
        title = "BREACH REGISTER" + ("" if args.all else " - OPEN ITEMS")
        w(f"\n{'=' * W}\n{title}\n{'=' * W}\n")
        if not rows:
            w("Nothing open. Re-check with:  python main.py breaches --scan\n")
            return 0

        pending = sum(1 for e in rows
                      if (e.get("notification_status") or "pending") in
                      ("pending", "failed"))
        w("Each breach below records who must act and what they must do. The 'notified'\n"
          "line is the delivery outcome as it actually happened - QUEUED means the\n"
          "message was written to the outbox and NOT delivered.\n")
        if pending:
            w(f"{pending} breach(es) have not been notified. Send them with:\n"
              f"    python main.py breaches --notify\n")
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
            state = (e.get("notification_status") or "pending").upper()
            when = e.get("notified_at")
            w(f"  notified       : {state}"
              + (f" to {e['notified_to']}" if e.get("notified_to") else "")
              + (f" at {when:%Y-%m-%d %H:%M}" if when else "")
              + (f"  (attempt {e['notification_attempts']})"
                 if e.get("notification_attempts") else "") + "\n")
            if e.get("notification_detail") and state in ("FAILED", "QUEUED"):
                for line in _wrap(str(e["notification_detail"]), 68):
                    w(f"      {line}\n")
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


# =====================================================================================
# Notification dispatch
# =====================================================================================
def pending_notification(conn):
    """Breaches that still need a notification attempt.

    A FAILED attempt is included again on the next run - a mail server that was down when
    the breach was raised must not mean nobody is ever told. A SENT or QUEUED one is not,
    because re-sending the same breach every time the command runs trains people to ignore
    it.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM breach_event "
            "WHERE status <> 'closed' "
            "  AND notification_status IN ('pending', 'failed') "
            "ORDER BY detected_at")
        return cur.fetchall()


def record_notification(conn, event_id, status, detail, recipients):
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE breach_event SET notification_status = %s, notification_detail = %s, "
            "  notified_to = %s, notified_at = %s, "
            "  notification_attempts = notification_attempts + 1 "
            "WHERE event_id = %s",
            (status, detail, ", ".join(recipients) if recipients else None,
             dt.datetime.now(), event_id))
    conn.commit()


def dispatch(conn, dry_run=False, w=None):
    """Attempt delivery for every breach awaiting one. Returns the outcomes."""
    from stage6_tracking import notify as notifier

    w = w or (lambda _s: None)
    settings = notifier.notify_settings()
    outcomes = []
    for event in pending_notification(conn):
        status, detail, to = notifier.notify(event, settings, dry_run=dry_run)
        if not dry_run:
            record_notification(conn, event["event_id"], status, detail, to)
        outcomes.append({"event_id": event["event_id"],
                         "indicator_id": event["indicator_id"],
                         "status": status, "detail": detail, "recipients": to})
        w("  %-17s %-8s %s\n" % (event["event_id"], status.upper(), detail[:90]))
    return outcomes
