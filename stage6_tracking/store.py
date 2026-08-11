"""Writes for Stage 6: recorded observations only.

The third and last writer in the project, and the narrowest: it inserts into
indicator_observation and nothing else. It never touches a Stage 0 table, a review
decision, or a threshold proposal.
"""
import datetime as dt


def record_value(conn, indicator_id, period_end, value, unit, source=None,
                 is_estimate=False):
    """Insert or update one observation for one indicator for one period.

    Keyed on (indicator_id, period_end), so re-entering a period CORRECTS it rather than
    creating a duplicate that would quietly distort every mean computed afterwards.
    """
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO indicator_observation "
            "  (indicator_id, period_end, value, unit, source, loaded_at, is_estimate) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON DUPLICATE KEY UPDATE value=VALUES(value), unit=VALUES(unit), "
            "  source=VALUES(source), loaded_at=VALUES(loaded_at), "
            "  is_estimate=VALUES(is_estimate)",
            (indicator_id, period_end, value, unit, source, dt.datetime.now(),
             1 if is_estimate else 0))
    conn.commit()


def observation_count(conn, indicator_id=None):
    with conn.cursor() as cur:
        if indicator_id:
            cur.execute("SELECT COUNT(*) n FROM indicator_observation "
                        "WHERE indicator_id=%s", (indicator_id,))
        else:
            cur.execute("SELECT COUNT(*) n FROM indicator_observation")
        return cur.fetchone()["n"]


def latest(conn, indicator_id):
    with conn.cursor() as cur:
        cur.execute("SELECT period_end, value, unit, is_estimate FROM indicator_observation "
                    "WHERE indicator_id=%s ORDER BY period_end DESC LIMIT 1",
                    (indicator_id,))
        return cur.fetchone()


def history(conn, indicator_id, limit=12):
    with conn.cursor() as cur:
        cur.execute("SELECT period_end, value, unit, source, is_estimate "
                    "FROM indicator_observation WHERE indicator_id=%s "
                    "ORDER BY period_end DESC LIMIT %s", (indicator_id, limit))
        return list(reversed(cur.fetchall()))
