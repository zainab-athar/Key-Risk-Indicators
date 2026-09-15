"""Writes and reads for Stage 5 approvals. The fourth writer in the project.

It touches `threshold_approval` and nothing else. A threshold proposal is never edited
by sign-off: approving one creates an approval row that POINTS at it, so the proposal
remains exactly what Stage 4 recorded and the approval is a separate, dated act. If
approval mutated the proposal there would be no way to show what was approved as
distinct from what was proposed.
"""
from __future__ import annotations

import datetime as dt

import pymysql

APPROVAL_COLS = [
    "approval_id", "proposal_id", "indicator_id", "risk_id", "version", "status",
    "approved_by", "approved_at", "approval_note", "self_approval_reason",
    "effective_from", "effective_to", "supersedes_approval_id",
]


class Stage5NotInstalled(RuntimeError):
    """The approval table is missing."""


def tables_ready(conn):
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE 'threshold_approval'")
        return cur.fetchone() is not None


def require_tables(conn):
    if not tables_ready(conn):
        raise Stage5NotInstalled(
            "The Stage 5 approval table is missing. Run:  python main.py setup")


def next_approval_id(conn, when=None, offset=0):
    when = when or dt.date.today()
    prefix = f"TA-{when:%Y%m%d}-"
    with conn.cursor() as cur:
        cur.execute("SELECT approval_id FROM threshold_approval "
                    "WHERE approval_id LIKE %s ORDER BY approval_id DESC LIMIT 1",
                    (prefix + "%",))
        row = cur.fetchone()
    last = int(row["approval_id"].rsplit("-", 1)[1]) if row else 0
    return f"{prefix}{last + 1 + offset:03d}"


def next_version(conn, indicator_id):
    with conn.cursor() as cur:
        cur.execute("SELECT COALESCE(MAX(version), 0) AS v FROM threshold_approval "
                    "WHERE indicator_id = %s", (indicator_id,))
        return int(cur.fetchone()["v"]) + 1


def in_force(conn, indicator_id=None):
    """The approval currently in force, per indicator or for one."""
    sql = ("SELECT a.*, p.route, p.method_code, p.validation_status, p.record_frequency "
           "FROM threshold_approval a "
           "LEFT JOIN threshold_proposal p ON p.proposal_id = a.proposal_id "
           "WHERE a.status = 'approved' AND a.effective_to IS NULL")
    params = ()
    if indicator_id:
        sql += " AND a.indicator_id = %s"
        params = (indicator_id,)
    sql += " ORDER BY a.indicator_id"
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def history(conn, indicator_id=None):
    """Every approval ever made, newest first - including superseded and withdrawn."""
    sql = ("SELECT a.*, p.route, p.method_code FROM threshold_approval a "
           "LEFT JOIN threshold_proposal p ON p.proposal_id = a.proposal_id")
    params = ()
    if indicator_id:
        sql += " WHERE a.indicator_id = %s"
        params = (indicator_id,)
    sql += " ORDER BY a.indicator_id, a.version DESC"
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def in_force_on(conn, indicator_id, when):
    """Which approval was in force on a given date - the auditor's actual question."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM threshold_approval "
            "WHERE indicator_id = %s AND effective_from <= %s "
            "  AND (effective_to IS NULL OR effective_to > %s) "
            "  AND status IN ('approved', 'superseded') "
            "ORDER BY version DESC LIMIT 1",
            (indicator_id, when, when))
        return cur.fetchone()


def save_approval(conn, approval, supersede_previous=True, max_attempts=5):
    """Insert an approval and close the previous one, in ONE transaction.

    Two commits would leave a window with either two effective approvals or none, and
    the database's uniqueness guard would reject the second insert anyway - so the
    supersede and the insert belong together. The id-collision retry mirrors the Stage 3
    and Stage 4 writers: two people approving in the same second must not lose one.
    """
    indicator_id = approval["indicator_id"]
    for attempt in range(max_attempts):
        approval_id = approval.get("approval_id") or next_approval_id(
            conn, offset=attempt)
        payload = dict(approval, approval_id=approval_id)
        payload.setdefault("approved_at", dt.datetime.now())
        payload.setdefault("effective_from", dt.date.today())
        payload.setdefault("status", "approved")
        payload.setdefault("version", next_version(conn, indicator_id))
        try:
            with conn.cursor() as cur:
                previous = None
                if supersede_previous:
                    cur.execute(
                        "SELECT approval_id FROM threshold_approval "
                        "WHERE indicator_id = %s AND status = 'approved' "
                        "  AND effective_to IS NULL", (indicator_id,))
                    row = cur.fetchone()
                    if row:
                        previous = row["approval_id"]
                        cur.execute(
                            "UPDATE threshold_approval "
                            "SET status = 'superseded', effective_to = %s "
                            "WHERE approval_id = %s",
                            (payload["effective_from"], previous))
                payload["supersedes_approval_id"] = previous
                cols = ", ".join(APPROVAL_COLS)
                marks = ", ".join(["%s"] * len(APPROVAL_COLS))
                cur.execute(f"INSERT INTO threshold_approval ({cols}) VALUES ({marks})",
                            tuple(payload.get(c) for c in APPROVAL_COLS))
            conn.commit()
            return approval_id
        except pymysql.err.IntegrityError:
            conn.rollback()
            if approval.get("approval_id") or attempt == max_attempts - 1:
                raise
        except Exception:
            conn.rollback()
            raise


def withdraw(conn, approval_id, by, reason):
    """Take an approved threshold out of force. The row stays."""
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE threshold_approval "
            "SET status = 'withdrawn', effective_to = %s, withdrawn_by = %s, "
            "    withdrawn_at = %s, withdrawn_reason = %s "
            "WHERE approval_id = %s AND status = 'approved'",
            (dt.date.today(), by, dt.datetime.now(), reason, approval_id))
        affected = cur.rowcount
    conn.commit()
    return affected
