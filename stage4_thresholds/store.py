"""Stage 4 writes: recording proposed thresholds.

The second of only two modules in the project that write to the database (the other is
stage3_review/store.py). Both write only to their own stage's tables and never touch a
Stage 0 table, which is what keeps core/db.py provably read-only.

Nothing here activates a threshold. `threshold_proposal.status` never becomes 'approved'
from this module - approval with an effective date and a version number is Stage 5.
"""
import csv
import datetime as dt
import os

_EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "exports")
PROPOSALS_CSV = os.path.join(_EXPORTS, "stage4_threshold_proposals.csv")


class Stage4NotInstalled(RuntimeError):
    """The Stage 4 tables are missing - the schema file has not been run."""


def tables_ready(conn):
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE 'threshold_proposal%'")
        found = {list(r.values())[0] for r in cur.fetchall()}
        cur.execute("SHOW TABLES LIKE 'indicator_observation'")
        found |= {list(r.values())[0] for r in cur.fetchall()}
    return found >= {"threshold_proposal", "threshold_proposal_condition",
                     "indicator_observation"}


def require_tables(conn):
    if not tables_ready(conn):
        raise Stage4NotInstalled(
            "Stage 4 tables not found. Run once:\n  python main.py setup")


def next_proposal_id(conn, when=None, offset=0):
    """TP-YYYYMMDD-NNN, derived from stored rows rather than a counter file.

    Read-then-insert races under the concurrent API, so `offset` lets the caller retry
    with the next number after a primary-key collision - see save_chosen_proposal().
    """
    when = when or dt.datetime.now()
    prefix = f"TP-{when:%Y%m%d}-"
    with conn.cursor() as cur:
        cur.execute("SELECT proposal_id FROM threshold_proposal WHERE proposal_id LIKE %s "
                    "ORDER BY proposal_id DESC LIMIT 1", (prefix + "%",))
        row = cur.fetchone()
    last = int(row["proposal_id"].rsplit("-", 1)[1]) if row else 0
    return f"{prefix}{last + 1 + offset:03d}"


HEADER_COLS = [
    "proposal_id", "created_at", "created_by", "indicator_id", "risk_id",
    "source_session_id", "route", "binding_source", "method_code", "method_source",
    "ai_rationale", "direction", "data_points_used", "data_window", "calc_trace",
    "zero_tolerance", "zero_tolerance_evidence", "validation_status",
    "validation_notes", "status", "blocked_reason",
    # human choice + recording schedule
    "chosen", "chosen_at", "chosen_by", "chosen_reason", "record_frequency", "next_due",
    # the concept paper's minimum recommendation record (NG-03) - see migrate.py
    "breach_action", "escalation_route", "residual_risk_consequence", "breach_owner",
    "second_line_reviewer", "source_provenance", "next_review_date", "record_gaps",
]

CONDITION_COLS = [
    "proposal_id", "band", "condition_seq", "metric_label", "operator",
    "value_low", "value_high", "unit", "join_to_next", "carried_from_rule_id",
    "qualitative_note", "needs_human",
]


def save_chosen_proposal(conn, proposal, when=None, max_attempts=5):
    """Supersede any current threshold AND record the new one in ONE transaction.

    Previously save_proposal() committed the new chosen row and supersede_chosen() then
    un-chose the old one in a second transaction. A crash or a concurrent request in that
    window left TWO chosen thresholds for one indicator - precisely the ambiguous state the
    rest of the code works to prevent, because Stage 6 would not know which bands to judge
    a value against.

    Also retries on a proposal-id collision, which read-then-insert makes possible under
    the concurrent API.

    Use this for anything with chosen=1. save_proposal() remains correct for alternatives
    and blocked records, which never become current.
    """
    import pymysql

    indicator_id = proposal["indicator_id"]
    for attempt in range(max_attempts):
        proposal_id = proposal.get("proposal_id") or next_proposal_id(conn, when, attempt)
        try:
            with conn.cursor() as cur:
                # order matters only for readability - both statements are in one
                # transaction, so no window exists in which both are visible
                _supersede(cur, indicator_id, except_proposal_id=proposal_id)
                _insert_proposal(cur, dict(proposal, proposal_id=proposal_id), when)
            conn.commit()
            return proposal_id
        except pymysql.err.IntegrityError:
            conn.rollback()
            if proposal.get("proposal_id") or attempt == max_attempts - 1:
                raise
        except Exception:
            conn.rollback()
            raise
    raise RuntimeError("could not allocate a proposal id")    # pragma: no cover


def _fill_minimum_record(cur, proposal):
    """Derive the minimum-record fields that CAN be derived, at the moment of writing.

    WHY HERE AND NOT ONLY IN THE ENGINE. engine.propose_for_indicator() already calls
    record.populate(), but it is not the only path that writes a proposal: choose.py builds
    its own dict from a selected option, and the REST API builds another. Both wrote
    proposals with breach_action, escalation_route, breach_owner, provenance and
    next_review_date left NULL - even though the indicator carried all of them - so a
    threshold could reach the sign-off gate reported as failing NG-03 on fields the system
    could have filled itself. That is the worst kind of gap: it looks like missing owner
    data and hides the two fields that genuinely need a human.

    This is the one chokepoint every write passes through, so putting it here means no
    future caller can reintroduce the same omission. record.populate() never overwrites a
    value already on the proposal, so a human-supplied residual-risk consequence still
    outranks anything derivable, and re-running it is harmless.
    """
    from stage4_thresholds import record as record_mod

    indicator_id = proposal.get("indicator_id")
    if not indicator_id:
        return proposal
    derivable = ("breach_action", "escalation_route", "breach_owner",
                 "source_provenance", "next_review_date")
    if all(proposal.get(f) for f in derivable):
        return proposal
    cur.execute("SELECT * FROM indicator WHERE indicator_id = %s", (indicator_id,))
    indicator = cur.fetchone()
    if not indicator:
        return proposal
    return record_mod.populate(proposal, indicator)


def _insert_proposal(cur, proposal, when=None):
    """Insert the header and its conditions. No commit - the caller owns the transaction."""
    proposal_id = proposal["proposal_id"]
    proposal = _fill_minimum_record(cur, proposal)
    header = {c: proposal.get(c) for c in HEADER_COLS}
    header.update({
        "proposal_id": proposal_id,
        "created_at": when or dt.datetime.now(),
        "created_by": proposal.get("created_by") or "unknown",
        "status": proposal.get("status") or "proposed",
    })
    placeholders = ", ".join(["%s"] * len(HEADER_COLS))
    cur.execute(
        f"INSERT INTO threshold_proposal ({', '.join(HEADER_COLS)}) "
        f"VALUES ({placeholders})", tuple(header[c] for c in HEADER_COLS))

    rows = []
    for c in proposal.get("conditions") or []:
        row = {k: c.get(k) for k in CONDITION_COLS}
        row["proposal_id"] = proposal_id
        rows.append(tuple(row[k] for k in CONDITION_COLS))
    if rows:
        cur.executemany(
            f"INSERT INTO threshold_proposal_condition ({', '.join(CONDITION_COLS)}) "
            f"VALUES ({', '.join(['%s'] * len(CONDITION_COLS))})", rows)
    return proposal_id


def _supersede(cur, indicator_id, except_proposal_id=None):
    """Un-choose earlier current thresholds for this indicator. No commit."""
    where = ["chosen = 1", "indicator_id = %s"]
    params = [indicator_id]
    if except_proposal_id:
        where.append("proposal_id <> %s")
        params.append(except_proposal_id)
    cur.execute(
        "UPDATE threshold_proposal SET chosen = 0, "
        "  blocked_reason = CONCAT(COALESCE(blocked_reason,''), %s), "
        "  record_frequency = NULL, next_due = NULL "
        f"WHERE {' AND '.join(where)}",
        tuple(["\n[superseded] replaced by a newer chosen threshold"] + params))
    return cur.rowcount


def save_proposal(conn, proposal, when=None):
    """Insert one proposal plus its conditions. Returns the proposal_id.

    For anything with chosen=1 use save_chosen_proposal() instead, which supersedes the
    previous current threshold in the SAME transaction.

    A BLOCKED proposal is still recorded, with status='blocked' and the reason. That is
    deliberate: "we could not set a threshold for this indicator and here is exactly
    why" is a governance fact worth keeping, and it stops the same indicator being
    silently retried and re-blocked with no trail.
    """
    proposal_id = proposal.get("proposal_id") or next_proposal_id(conn, when)
    try:
        with conn.cursor() as cur:
            _insert_proposal(cur, dict(proposal, proposal_id=proposal_id), when)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return proposal_id


def save_alternatives(conn, chosen_proposal, options, picked, created_by=None):
    """Record the derived-but-not-taken options, so the comparison stays auditable.

    Shared by the CLI and the API. It lived only in stage4_thresholds/choose.py, so a
    threshold chosen over HTTP left a weaker audit trail than the identical decision made
    at the terminal - "we considered a 12-period mean and rejected it" was answerable in
    one interface and not the other.

    Stored with chosen=0 and status='withdrawn', and never superseding anything.
    """
    saved = 0
    for option in options or []:
        if option["key"] == picked["key"] or option["method_code"] == "manual_entry":
            continue
        if not option.get("conditions"):
            continue
        status, findings = option.get("validation", (None, []))
        from stage4_thresholds import validate

        alt = dict(chosen_proposal)
        alt.update({
            "proposal_id": None,
            "method_code": option["method_code"],
            "method_source": option["method_source"],
            "route": option["route"],
            "calc_trace": option.get("trace"),
            "conditions": option["conditions"],
            "validation_status": status or "warnings",
            "validation_notes": validate.format_findings(findings, indent=""),
            "status": "withdrawn",
            "blocked_reason": f"Not selected. Reviewer chose {picked['method_code']}.",
            "chosen": 0, "chosen_at": None, "chosen_by": None, "chosen_reason": None,
            "record_frequency": None, "next_due": None,
        })
        if created_by:
            alt["created_by"] = created_by
        save_proposal(conn, alt)
        saved += 1
    return saved


def indicators_with_proposals(conn):
    """Indicator ids that already have a proposal, so the queue does not re-do them."""
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT indicator_id FROM threshold_proposal")
        return {r["indicator_id"] for r in cur.fetchall()}


def chosen_indicators(conn):
    """Indicator ids where a human has CHOSEN a threshold.

    Distinct from indicators_with_proposals(): an indicator can have several derived
    alternatives and still be awaiting a decision, so the interactive queue keys off
    this rather than mere existence of a row.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT indicator_id FROM threshold_proposal WHERE chosen = 1")
        return {r["indicator_id"] for r in cur.fetchall()}


def get_chosen(conn, indicator_id=None):
    """The chosen threshold(s) with their bands and recording schedule."""
    where, params = ["p.chosen = 1"], []
    if indicator_id:
        where.append("p.indicator_id = %s")
        params.append(indicator_id)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT p.*, i.name, i.indicator_type, i.unit AS indicator_unit, "
            "       i.frequency AS library_frequency "
            "FROM threshold_proposal p JOIN indicator i ON i.indicator_id = p.indicator_id "
            f"WHERE {' AND '.join(where)} ORDER BY p.risk_id, p.indicator_id",
            tuple(params))
        rows = cur.fetchall()
        for p in rows:
            cur.execute(
                "SELECT band, condition_seq, metric_label, operator, value_low, "
                "       value_high, unit, join_to_next, qualitative_note, needs_human "
                "FROM threshold_proposal_condition WHERE proposal_id = %s "
                "ORDER BY FIELD(band,'green','amber','red'), condition_seq",
                (p["proposal_id"],))
            p["conditions"] = cur.fetchall()
    return rows


def supersede_chosen(conn, indicator_id, risk_id=None, except_proposal_id=None):
    """Un-choose any earlier chosen threshold for this indicator.

    Exactly one threshold can be current per indicator, otherwise the tracking table shows
    the same indicator twice with two different sets of bands and no way to tell which one
    a recorded value should be judged against.

    The old row is NOT deleted - it keeps chosen=0 and gains a superseded note, so the
    history of what was decided and when stays intact. Re-basing a threshold later (once
    enough history exists to replace a hand-entered one) is a normal event, not an error.
    """
    try:
        with conn.cursor() as cur:
            n = _supersede(cur, indicator_id, except_proposal_id)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return n


def set_next_due(conn, proposal_id, next_due):
    with conn.cursor() as cur:
        cur.execute("UPDATE threshold_proposal SET next_due=%s WHERE proposal_id=%s",
                    (next_due, proposal_id))
    conn.commit()


def get_proposals(conn, status=None, indicator_id=None):
    where, params = [], []
    if status:
        where.append("p.status = %s")
        params.append(status)
    if indicator_id:
        where.append("p.indicator_id = %s")
        params.append(indicator_id)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT p.*, i.name, i.indicator_type, i.unit AS indicator_unit "
            "FROM threshold_proposal p JOIN indicator i ON i.indicator_id = p.indicator_id "
            f"{clause} ORDER BY p.created_at DESC, p.proposal_id", tuple(params))
        proposals = cur.fetchall()
        for p in proposals:
            cur.execute(
                "SELECT band, condition_seq, metric_label, operator, value_low, value_high, "
                "       unit, join_to_next, qualitative_note, needs_human "
                "FROM threshold_proposal_condition WHERE proposal_id = %s "
                "ORDER BY FIELD(band,'green','amber','red'), condition_seq",
                (p["proposal_id"],))
            p["conditions"] = cur.fetchall()
    return proposals


def withdraw(conn, proposal_id, reason):
    """Mark a proposal withdrawn. Never deletes - the record of what was proposed stays."""
    with conn.cursor() as cur:
        cur.execute("UPDATE threshold_proposal SET status='withdrawn', "
                    "blocked_reason=CONCAT(COALESCE(blocked_reason,''), %s) "
                    "WHERE proposal_id=%s",
                    (f"\n[withdrawn] {reason}", proposal_id))
    conn.commit()
    return cur.rowcount


def export_proposals_csv(conn, path=PROPOSALS_CSV):
    """Flatten proposals + conditions to one CSV for review outside the tool."""
    proposals = get_proposals(conn)
    if not proposals:
        return None
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cols = ["proposal_id", "created_at", "indicator_id", "name", "route", "binding_source",
            "method_code", "method_source", "direction", "zero_tolerance",
            "validation_status", "status", "band", "condition_seq", "metric_label",
            "operator", "value_low", "value_high", "unit", "join_to_next",
            "needs_human", "qualitative_note", "data_points_used", "blocked_reason"]
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for p in proposals:
            base = {k: p.get(k) for k in cols}
            if not p["conditions"]:
                writer.writerow(base)
                continue
            for c in p["conditions"]:
                row = dict(base)
                row.update({k: c.get(k) for k in
                            ("band", "condition_seq", "metric_label", "operator",
                             "value_low", "value_high", "unit", "join_to_next",
                             "needs_human", "qualitative_note")})
                writer.writerow(row)
    return path


def summary(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT route, status, COUNT(*) n FROM threshold_proposal "
                    "GROUP BY route, status")
        return cur.fetchall()
