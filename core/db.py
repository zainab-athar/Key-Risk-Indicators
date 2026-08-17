"""Database access for the agent - READ-ONLY helpers over kri_system.

Every statement in this file is a SELECT. The only modules that write are
stage3_review/store.py (review decisions) and stage4_thresholds/store.py (threshold
proposals), and neither touches a Stage 0 table - so "the agent cannot alter the
library" stays something you can verify by reading one short file.
"""
import pymysql

from core.config import db_settings


def connect():
    s = db_settings()
    return pymysql.connect(host=s.host, port=s.port, user=s.user,
                           password=s.password, database=s.database,
                           charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor)


def ensure_alive(conn):
    """Reconnect if the server has dropped an idle connection. Returns the usable conn.

    The interactive sessions hold ONE connection for their whole length, and that length is
    set by a human: reading a shortlist, deciding on six indicators, going to a meeting and
    coming back. MySQL's `wait_timeout` (8 hours by default, but commonly cut to minutes on a
    managed instance) closes the socket underneath, and the next statement then fails with
    "MySQL server has gone away" - after the reviewer has already typed their decisions.
    Losing recorded governance work to an idle timeout is not an acceptable failure mode.

    `ping(reconnect=True)` is one round trip and is called before each interactive action
    rather than restructuring the sessions around short-lived connections: reconnecting
    mid-session is safe here precisely BECAUSE nothing spans actions - each save is its own
    transaction (see stage3_review.store.save_review and stage4_thresholds.store), so there
    is never an open transaction for a reconnect to silently discard.

    The API is unaffected - it already opens a connection per request.
    """
    try:
        conn.ping(reconnect=True)
    except Exception:                                          # noqa: BLE001
        # the old handle is unusable either way; a fresh one is the only useful answer
        return connect()
    return conn


def get_indicator_catalog(conn):
    """Catalogue of all indicators (one row per indicator).

    formula/unit/frequency are here for duplicate detection, not for the ranking
    prompt - two indicators computing the same formula at the same frequency are
    the strongest duplicate signal there is. search.py renders only a subset of
    these columns into the prompt.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT indicator_id, indicator_type, name, risk_theme_raw, definition, "
            "formula, unit, frequency "
            "FROM indicator ORDER BY indicator_id"
        )
        rows = cur.fetchall()
        # attach departments
        cur.execute("SELECT indicator_id, GROUP_CONCAT(department SEPARATOR '; ') dept "
                    "FROM indicator_department GROUP BY indicator_id")
        depts = {r["indicator_id"]: r["dept"] for r in cur.fetchall()}
    for r in rows:
        r["departments"] = depts.get(r["indicator_id"], "")
    return rows


def find_existing_risk(conn, risk_id):
    with conn.cursor() as cur:
        cur.execute("SELECT risk_id, title, statement, l1_domain, l2_category, "
                    "residual_band FROM risk WHERE risk_id=%s", (risk_id,))
        return cur.fetchone()


def linked_indicator_ids(conn, risk_id):
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT indicator_id FROM risk_indicator_map WHERE risk_id=%s",
                    (risk_id,))
        return [r["indicator_id"] for r in cur.fetchall()]


def get_indicator_full(conn, indicator_id):
    """Everything a human needs to judge one indicator (Stage 3 task 3.1).

    Includes the `*_confirmed` flags, because data_owner, data_source and
    threshold_basis are AI-SUGGESTED placeholders for all 80 indicators (Stage 0
    finding 6.5). A reviewer shown an owner name without being told nobody has
    confirmed it will reasonably assume it is agreed - so the flags travel with
    the values, always.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT indicator_id, name, indicator_type, risk_theme_raw, definition, "
            "       formula, unit, frequency, example_risk_scenario, "
            "       data_source, data_source_confirmed, data_owner, data_owner_confirmed, "
            "       threshold_basis, threshold_basis_confirmed, threshold_raw, "
            "       evidence_requirement, trigger_action, escalation_route, report_to, "
            "       status, validation_required, source_reference "
            "FROM indicator WHERE indicator_id=%s", (indicator_id,))
        row = cur.fetchone()
        if not row:
            return None
        cur.execute("SELECT department FROM indicator_department WHERE indicator_id=%s "
                    "ORDER BY department", (indicator_id,))
        row["departments"] = [r["department"] for r in cur.fetchall()]
        cur.execute("SELECT band, condition_seq, metric_label, operator, value_low, "
                    "       value_high, unit, parse_confidence, raw_fragment "
                    "FROM threshold_rule WHERE indicator_id=%s "
                    "ORDER BY FIELD(band,'green','amber','red'), condition_seq",
                    (indicator_id,))
        row["threshold_rules"] = cur.fetchall()
        cur.execute("SELECT risk_id, risk_title FROM risk_indicator_map "
                    "WHERE indicator_id=%s ORDER BY risk_id", (indicator_id,))
        row["linked_risks"] = cur.fetchall()
    return row


def get_observations(conn, indicator_id, limit=None):
    """Measured history for one indicator, oldest first (Stage 4 task 4.3).

    Returns [] when the table does not exist yet, so Stage 4 can report "no history"
    rather than crashing on a database that has not had 06_stage4_schema.sql applied.

    `is_estimate` rows are returned but the calculator excludes them - an estimate must
    never silently become part of a baseline.
    """
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE 'indicator_observation'")
        if not cur.fetchone():
            return []
        cur.execute(
            "SELECT observation_id, indicator_id, period_end, value, unit, source, "
            "       is_estimate "
            "FROM indicator_observation WHERE indicator_id=%s "
            "ORDER BY period_end ASC" + (" LIMIT %s" if limit else ""),
            (indicator_id, limit) if limit else (indicator_id,))
        return cur.fetchall()


def get_indicators_by_ids(conn, ids):
    if not ids:
        return []
    placeholders = ",".join(["%s"] * len(ids))
    with conn.cursor() as cur:
        cur.execute(f"SELECT indicator_id, indicator_type, name, threshold_raw, "
                    f"threshold_basis, data_owner FROM indicator "
                    f"WHERE indicator_id IN ({placeholders})", tuple(ids))
        return cur.fetchall()
