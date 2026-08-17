"""Writes for Stage 6: recorded observations only.

The third and last writer in the project, and the narrowest: it inserts into
indicator_observation and nothing else. It never touches a Stage 0 table, a review
decision, or a threshold proposal.
"""
import datetime as dt


class ImpossibleValue(ValueError):
    """A recorded value that its own unit makes impossible."""


def check_value(value, unit):
    """Reject values the unit makes impossible. Returns the reason, or None if it is fine.

    Worth doing at the point of entry rather than leaving to a reviewer, because an
    observation is not just displayed - it feeds `calculator.calculate`, and a typo'd -12 or
    a 3000% sits in the history for twelve periods pulling every mean and standard deviation
    computed from it. By the time the threshold looks wrong, the cause is a year old.

    Only impossibilities are rejected, not surprises. A count of 4,000 might be alarming but
    it is a real number someone may need to record; a count of -4 is not a measurement.
    """
    if value is None:
        return "no value was supplied"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return f"{value!r} is not a number"
    if v != v or v in (float("inf"), float("-inf")):        # NaN or infinity
        return f"{value!r} is not a finite number"
    unit = (unit or "").strip().lower()
    if unit == "count" and v < 0:
        return (f"a count cannot be negative (got {v:g}) - counts of breaches, gaps or "
                f"accounts have a floor of zero")
    if unit == "percent" and not (0 <= v <= 100):
        return (f"a percentage must be between 0 and 100 (got {v:g}) - if this is a ratio "
                f"rather than a percentage, record it with the right unit")
    if unit in ("days", "hours") and v < 0:
        return f"elapsed {unit} cannot be negative (got {v:g})"
    return None


def record_value(conn, indicator_id, period_end, value, unit, source=None,
                 is_estimate=False):
    """Insert or update one observation for one indicator for one period.

    Keyed on (indicator_id, period_end), so re-entering a period CORRECTS it rather than
    creating a duplicate that would quietly distort every mean computed afterwards.

    Raises ImpossibleValue if the value contradicts its unit - see check_value.
    """
    problem = check_value(value, unit)
    if problem:
        raise ImpossibleValue(problem)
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
