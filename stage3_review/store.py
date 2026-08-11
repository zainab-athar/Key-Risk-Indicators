"""Stage 3 writes: recording what a human decided.

This is the ONLY module in the agent that writes to the database, and it writes to
exactly two Stage 3 tables - review_session and review_decision. It never touches a
Stage 0 table. Keeping the writes here (rather than adding them to db.py) means
db.py stays provably read-only, so "the agent cannot alter the library" remains a
fact you can check by reading one short file.

Requires stage3_review/05_stage3_schema.sql to have been run once.
"""
import csv
import datetime as dt
import os

_EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "exports")
DECISIONS_CSV = os.path.join(_EXPORTS, "stage3_review_decisions.csv")


class Stage3NotInstalled(RuntimeError):
    """The Stage 3 tables are missing - the schema file has not been run."""


def tables_ready(conn):
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE 'review_%'")
        return {list(r.values())[0] for r in cur.fetchall()} >= {"review_session",
                                                                 "review_decision"}


def require_tables(conn):
    if not tables_ready(conn):
        raise Stage3NotInstalled(
            "Stage 3 tables not found. Run once:\n"
            "  python main.py setup"
        )


def next_session_id(conn, when=None):
    """RS-YYYYMMDD-NNN, counting only that day's sessions.

    Derived from what is already stored rather than a counter file, so it stays correct
    if two people review on the same day from different checkouts.
    """
    when = when or dt.datetime.now()
    prefix = f"RS-{when:%Y%m%d}-"
    with conn.cursor() as cur:
        cur.execute("SELECT session_id FROM review_session WHERE session_id LIKE %s "
                    "ORDER BY session_id DESC LIMIT 1", (prefix + "%",))
        row = cur.fetchone()
    last = int(row["session_id"].rsplit("-", 1)[1]) if row else 0
    return f"{prefix}{last + 1:03d}"


def save_session(conn, session):
    """Insert one review_session row. `session` keys mirror the column names."""
    cols = ["session_id", "created_at", "reviewer", "risk_input", "input_type",
            "risk_id", "model", "min_score", "relative_drop", "candidates_shown",
            "no_good_match", "agent_note", "status"]
    placeholders = ", ".join(["%s"] * len(cols))
    with conn.cursor() as cur:
        cur.execute(
            f"INSERT INTO review_session ({', '.join(cols)}) VALUES ({placeholders})",
            tuple(session.get(c) for c in cols),
        )
    conn.commit()
    return session["session_id"]


def save_decisions(conn, session_id, decisions):
    """Insert the reviewer's rulings. Re-deciding an indicator in the same session
    overwrites the earlier ruling rather than erroring, so a correction mid-session
    is not blocked by the unique key."""
    if not decisions:
        return 0
    cols = ["session_id", "indicator_id", "decision", "reviewer_note", "decided_at",
            "band", "rank_shown", "ai_score", "ai_rationale", "early_warning",
            "already_linked", "id_type_conflict"]
    placeholders = ", ".join(["%s"] * len(cols))
    updates = ", ".join(f"{c}=VALUES({c})" for c in cols if c not in
                        ("session_id", "indicator_id"))
    rows = [tuple(d.get(c) if c != "session_id" else session_id for c in cols)
            for d in decisions]
    with conn.cursor() as cur:
        cur.executemany(
            f"INSERT INTO review_decision ({', '.join(cols)}) "
            f"VALUES ({placeholders}) ON DUPLICATE KEY UPDATE {updates}",
            rows,
        )
    conn.commit()
    return len(rows)


def accepted_for_thresholds(conn, risk_id=None, session_id=None):
    """Task 3.3 - what carries forward to threshold design.

    Accepted indicators only, newest decision first, with the risk they were accepted
    against and the threshold text Stage 4 will start from.
    """
    where, params = ["d.decision = 'accepted'"], []
    if risk_id:
        where.append("s.risk_id = %s")
        params.append(risk_id)
    if session_id:
        where.append("d.session_id = %s")
        params.append(session_id)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT d.session_id, s.reviewer, s.risk_id, s.risk_input, "
            "       d.indicator_id, i.name, i.indicator_type, d.ai_score, "
            "       d.reviewer_note, d.decided_at, i.threshold_basis, i.threshold_raw "
            "FROM review_decision d "
            "JOIN review_session s ON s.session_id = d.session_id "
            "JOIN indicator i ON i.indicator_id = d.indicator_id "
            f"WHERE {' AND '.join(where)} "
            "ORDER BY d.decided_at DESC, d.indicator_id",
            tuple(params),
        )
        return cur.fetchall()


def decision_log(conn, limit=None):
    """Task 3.4 - every decision including rejections, for later ranker improvement."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT d.decided_at, d.session_id, s.reviewer, s.risk_id, s.risk_input, "
            "       d.indicator_id, i.name, d.band, d.rank_shown, d.ai_score, "
            "       d.decision, d.reviewer_note, d.ai_rationale, d.early_warning, "
            "       d.already_linked, d.id_type_conflict "
            "FROM review_decision d "
            "JOIN review_session s ON s.session_id = d.session_id "
            "JOIN indicator i ON i.indicator_id = d.indicator_id "
            "ORDER BY d.decided_at DESC, d.session_id, d.indicator_id"
            + (" LIMIT %s" if limit else ""),
            (limit,) if limit else (),
        )
        return cur.fetchall()


def export_decisions_csv(conn, path=DECISIONS_CSV):
    rows = decision_log(conn)
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not rows:
        return None
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return path


def session_summary(conn, session_id):
    with conn.cursor() as cur:
        cur.execute("SELECT decision, COUNT(*) n FROM review_decision "
                    "WHERE session_id=%s GROUP BY decision", (session_id,))
        return {r["decision"]: r["n"] for r in cur.fetchall()}
