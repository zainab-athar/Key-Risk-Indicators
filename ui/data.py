"""Everything the pages need from the database and the model, in one place.

THE APP CALLS THE SAME CODE THE TERMINAL DOES. Nothing here re-implements a rule. The
search, review and threshold pages go through api/services, which is the layer the REST API
already uses; sign-off and the breach register call stage5_signoff and stage6_tracking
directly because they have no service wrapper yet. Either way the quality bar, the four
derivation routes, the five approval gates and the breach rules are the ones in the stage
modules - so a demo cannot diverge from what the CLI would do, and a fix in a stage module
reaches the demo without anyone remembering to mirror it.

CONNECTIONS ARE PER ACTION, NEVER CACHED. Streamlit reruns the whole script on every widget
interaction, and a pymysql connection held in st.cache_resource would be shared across
browser sessions and Streamlit's own threads, which pymysql does not support - and would sit
idle long enough for MySQL's wait_timeout to close the socket underneath it. The services
already take a connection PROVIDER and open one per call, so the same discipline applies
here: open, use, close.

The one thing that is cached is the search shortlist, and deliberately. A recorded decision
must carry the scores the model actually produced for the candidate that was shown, not
whatever a later call happens to return - so the shortlist is held and the review reads back
from it, exactly as the REST API does.
"""
from __future__ import annotations

import contextlib
import datetime as dt

import streamlit as st

from core import db as dbmod


# ===================================================================== connection
@contextlib.contextmanager
def connection():
    """One connection, opened and closed around a single action."""
    conn = dbmod.connect()
    try:
        yield conn
    finally:
        try:
            conn.close()
        except Exception:                                      # noqa: BLE001
            pass


def db_ready():
    """(ok, detail). Used by the shell to show a status line rather than a traceback."""
    try:
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT DATABASE() AS db, VERSION() AS v")
                row = cur.fetchone() or {}
        return True, "%s on MySQL %s" % (row.get("db"), str(row.get("v", "")).split("-")[0])
    except Exception as exc:                                   # noqa: BLE001
        return False, "%s: %s" % (type(exc).__name__, str(exc)[:160])


# ===================================================================== services
@st.cache_resource(show_spinner=False)
def _shortlist_cache():
    """Holds each search's candidates so the recorded review carries the model's own scores.

    cache_resource rather than session_state: the object is created once for the process and
    enforces its own TTL and size cap, which is what the REST API does with it.
    """
    from api.services.cache import InMemorySearchResultStore
    from api.settings import api_settings

    s = api_settings()
    return InMemorySearchResultStore(ttl_seconds=s.search_cache_ttl_seconds,
                                     max_entries=s.search_cache_max_entries)


def _llm():
    from core.llm import make_llm
    return make_llm()


@st.cache_resource(show_spinner=False)
def services():
    """The service objects the pages call. Built once; each call opens its own connection."""
    from api.services.catalogue import (DataQualityService, HealthService, IndicatorService,
                                        StatusService)
    from api.services.review import ReviewService
    from api.services.search import SearchService
    from api.services.thresholds import ThresholdService
    from api.services.tracking import TrackingService
    from api.settings import api_settings
    import os

    cache = _shortlist_cache()
    settings = api_settings()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return {
        "search": SearchService(dbmod.connect, _llm, cache),
        "review": ReviewService(dbmod.connect, cache),
        "thresholds": ThresholdService(dbmod.connect, _llm),
        "tracking": TrackingService(dbmod.connect),
        "indicators": IndicatorService(dbmod.connect),
        "dq": DataQualityService(dbmod.connect),
        "health": HealthService(dbmod.connect, settings, cache),
        "status": StatusService(os.path.join(root, "steps.json")),
    }


def shortlist_cache():
    return _shortlist_cache()


# ===================================================================== read helpers
def overview_counts():
    """The figures on the front page. One connection, one pass."""
    out = {}
    with connection() as conn:
        with conn.cursor() as cur:
            # Every count goes through _count, which checks the table exists first. A
            # missing table then renders as a dash instead of taking the whole front page
            # down - which matters most on a machine where setup has not been run, since
            # that is exactly when somebody needs the screen to tell them so.
            out["indicators"] = _count(cur, "indicator")
            out["risks"] = _count(cur, "risk")
            out["links"] = _count(cur, "risk_indicator_map")
            out["rules"] = _count(cur, "threshold_rule")

            out["decisions"] = _count(cur, "review_decision")
            out["sessions"] = _count(cur, "review_session")
            out["accepted"] = _count(cur, "review_decision", "decision = 'accepted'")
            out["proposals"] = _count(cur, "threshold_proposal")
            out["chosen"] = _count(cur, "threshold_proposal", "chosen = 1")
            out["blocked"] = _count(cur, "threshold_proposal", "status = 'blocked'")
            out["observations"] = _count(cur, "indicator_observation")
            out["in_force"] = _count(cur, "threshold_approval",
                                     "status = 'approved' AND effective_to IS NULL")
            out["breaches_open"] = _count(cur, "breach_event", "status <> 'closed'")
            out["breaches_all"] = _count(cur, "breach_event")
    return out


def _count(cur, table, where=None):
    """COUNT(*) that returns None when the table has not been created yet."""
    cur.execute("SHOW TABLES LIKE %s", (table,))
    if not cur.fetchone():
        return None
    cur.execute("SELECT COUNT(*) n FROM `%s`%s"
                % (table, (" WHERE " + where) if where else ""))
    return (cur.fetchone() or {}).get("n", 0)


def stage_tables_ready():
    """Which stages are installed, so a page can say 'run setup' instead of failing."""
    ready = {}
    try:
        with connection() as conn:
            from stage3_review import store as s3
            from stage4_thresholds import store as s4
            from stage5_signoff import store as s5
            ready["review"] = s3.tables_ready(conn)
            ready["thresholds"] = s4.tables_ready(conn)
            ready["signoff"] = s5.tables_ready(conn)
            with conn.cursor() as cur:
                cur.execute("SHOW TABLES LIKE 'breach_event'")
                ready["breach"] = cur.fetchone() is not None
    except Exception:                                          # noqa: BLE001
        return {k: False for k in ("review", "thresholds", "signoff", "breach")}
    return ready


def accepted_queue():
    """Indicators a reviewer accepted and that have no chosen threshold yet."""
    with connection() as conn:
        from stage3_review import store as review_store
        return review_store.accepted_for_thresholds(conn)


def decision_log(limit=200):
    with connection() as conn:
        from stage3_review import store as review_store
        return review_store.decision_log(conn, limit=limit)


def proposals(status=None, indicator_id=None):
    with connection() as conn:
        from stage4_thresholds import store as threshold_store
        return threshold_store.get_proposals(conn, status=status, indicator_id=indicator_id)


def chosen_thresholds():
    with connection() as conn:
        from stage4_thresholds import store as threshold_store
        return threshold_store.get_chosen(conn)


def indicator(indicator_id):
    with connection() as conn:
        return dbmod.get_indicator_full(conn, indicator_id)


def observations(indicator_id, limit=24):
    with connection() as conn:
        from stage6_tracking import store as tracking_store
        return tracking_store.history(conn, indicator_id, limit=limit)


# ===================================================================== stage 5
def signoff_in_force(indicator_id=None):
    with connection() as conn:
        from stage5_signoff import store as signoff_store
        if not signoff_store.tables_ready(conn):
            return []
        return signoff_store.in_force(conn, indicator_id)


def signoff_history(indicator_id=None):
    with connection() as conn:
        from stage5_signoff import store as signoff_store
        if not signoff_store.tables_ready(conn):
            return []
        return signoff_store.history(conn, indicator_id)


def signoff_waiting():
    """Chosen thresholds not yet in force, each with its blockers and warnings."""
    with connection() as conn:
        from stage5_signoff import signoff as signoff_mod
        from stage5_signoff import store as signoff_store
        if not signoff_store.tables_ready(conn):
            return []
        out = []
        for p in signoff_mod.approvable(conn):
            blockers, warnings = signoff_mod.check_gates(p, "preview")
            # "preview" is not a real approver, so the approver gate always objects. It is
            # dropped here because the page has not been told who is approving yet; it is
            # re-checked for real, with the typed name, at the moment of approval.
            blockers = [b for b in blockers if not b.startswith("[approver]")]
            out.append({"proposal": p, "blockers": blockers, "warnings": warnings})
        return out


def signoff_gates():
    from stage5_signoff.signoff import GATES
    return GATES


def record_missing(proposal):
    from stage4_thresholds import record as record_mod
    return record_mod.missing_fields(proposal)


OWNER_ONLY_FIELDS = {"residual_risk_consequence", "second_line_reviewer"}


def supply_record_fields(indicator_id, extra):
    """Write the owner-supplied minimum-record fields onto the waiting proposal."""
    with connection() as conn:
        from stage5_signoff import signoff as signoff_mod
        waiting = [p for p in signoff_mod.approvable(conn)
                   if p["indicator_id"] == indicator_id.upper()]
        if not waiting:
            raise ValueError("No chosen threshold is awaiting approval for %s."
                             % indicator_id.upper())
        return signoff_mod._write_record_fields(conn, waiting[0], extra)


def approve(proposal_id, approver, note=None, self_approval_reason=None, extra=None):
    """Approve one waiting threshold. Raises ValueError listing every gate it failed."""
    with connection() as conn:
        from stage5_signoff import signoff as signoff_mod
        waiting = {p["proposal_id"]: p for p in signoff_mod.approvable(conn)}
        proposal = waiting.get(proposal_id)
        if proposal is None:
            raise ValueError("%s is no longer awaiting approval." % proposal_id)
        return signoff_mod.approve(conn, proposal, approver, note=note,
                                   self_approval_reason=self_approval_reason,
                                   extra_record=extra or None)


def withdraw_approval(approval_id, by, reason):
    with connection() as conn:
        from stage5_signoff import store as signoff_store
        return signoff_store.withdraw(conn, approval_id, by, reason)


# ===================================================================== stage 6
def tracking_table():
    return services()["tracking"].tracking_table()


def record_observation(indicator_id, value, period_end, source, unit=None,
                       is_estimate=False):
    """Record one measured value. unit=None lets the service take it from the threshold."""
    return services()["tracking"].record(
        indicator_id=indicator_id, value=value, period_end=period_end,
        unit=unit, source=source, is_estimate=is_estimate)


def breach_register(include_closed=False):
    with connection() as conn:
        from stage6_tracking import breach as breach_mod
        if not breach_mod.tables_ready(conn):
            return []
        return (breach_mod.register(conn) if include_closed
                else breach_mod.register(conn, status="open"))


def breach_scan():
    with connection() as conn:
        from stage6_tracking import breach as breach_mod
        breach_mod.require_tables(conn)
        return breach_mod.scan(conn)


def breach_acknowledge(event_id, by):
    with connection() as conn:
        from stage6_tracking import breach as breach_mod
        return breach_mod.acknowledge(conn, event_id, by)


def breach_close(event_id, by, note, reassessment_done=False):
    with connection() as conn:
        from stage6_tracking import breach as breach_mod
        return breach_mod.close(conn, event_id, by, note,
                                reassessment_done=reassessment_done)


def breach_notify(dry_run=False):
    with connection() as conn:
        from stage6_tracking import breach as breach_mod
        breach_mod.require_tables(conn)
        return breach_mod.dispatch(conn, dry_run=dry_run)


def notify_settings():
    from core.config import notify_settings as _ns
    return _ns()


# ===================================================================== formatting
def fmt_date(value):
    if value in (None, ""):
        return ""
    if isinstance(value, (dt.date, dt.datetime)):
        return value.strftime("%Y-%m-%d")
    return str(value)


def fmt_datetime(value):
    if value in (None, ""):
        return ""
    if isinstance(value, dt.datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    return str(value)


def fmt_number(value, unit=None):
    if value in (None, ""):
        return ""
    try:
        text = ("%g" % float(value))
    except (TypeError, ValueError):
        text = str(value)
    return f"{text} {unit}".strip() if unit else text
