"""Removing what the test campaign created, so test data never sits in the register.

WHY THIS EXISTS. The campaign needs a real chosen threshold to exercise the uniqueness
constraint and the record-value path, so it creates one on IAM-RAI-020 as the authenticated
principal `qa.alpha`. Nothing removed it afterwards. Fourteen runs had left fourteen
proposals behind; the newest was the LIVE threshold for that indicator, and it had raised a
genuine-looking breach event in the governance register with no breach action, no escalation
route and no accountable owner recorded against it.

That is a worse failure than any of the checks the campaign runs. A reviewer opening
`python main.py breaches` saw test data presented as a real outstanding breach, and the four
thresholds reported as unapprovable included one that was never a real threshold at all.

HOW IT IS SAFE. Every row is identified by the principals the campaign authenticates as -
never by date. A date window would eventually catch somebody's real work, and this deletes
from the governance tables. Deletion order follows the foreign keys inward: approvals and
breaches before the proposals they reference, conditions before their proposal, decisions
before their session.

A teardown failure does not fail the campaign - but it is always printed, because silently
leaving test data in the register is the exact problem this module exists to prevent.
"""
from __future__ import annotations

import sys

# The identities the campaign runs as. Anything created under these names is test data.
CAMPAIGN_PRINCIPALS = ("qa.alpha", "qa.beta", "API Test")

# The observation source string the campaign writes. Observations carry no principal, so
# this is what identifies them.
OBSERVATION_SOURCE_PREFIX = "campaign run"

_FROM_CAMPAIGN_PROPOSALS = (
    "proposal_id IN (SELECT proposal_id FROM ("
    "  SELECT proposal_id FROM threshold_proposal WHERE created_by IN %(who)s) AS p)")

# (table, WHERE clause). %(who)s is the principal tuple.
STEPS = [
    ("threshold_approval",
     "approved_by IN %(who)s OR " + _FROM_CAMPAIGN_PROPOSALS),
    ("breach_event", _FROM_CAMPAIGN_PROPOSALS),
    ("threshold_proposal_condition", _FROM_CAMPAIGN_PROPOSALS),
    ("threshold_proposal", "created_by IN %(who)s"),
    ("indicator_observation", "source LIKE %(obs)s"),
    ("review_decision",
     "session_id IN (SELECT session_id FROM ("
     "  SELECT session_id FROM review_session WHERE reviewer IN %(who)s) AS s)"),
    ("review_session", "reviewer IN %(who)s"),
]


def _table_exists(cur, table):
    cur.execute("SHOW TABLES LIKE %s", (table,))
    return cur.fetchone() is not None


def teardown(conn=None, verbose=True, principals=None):
    """Remove everything the campaign created. Returns {table: rows_deleted}."""
    w = sys.stdout.write if verbose else (lambda _s: None)
    who = tuple(principals or CAMPAIGN_PRINCIPALS)
    params = {"who": who, "obs": OBSERVATION_SOURCE_PREFIX + "%"}
    removed = {}

    own_connection = conn is None
    if own_connection:
        try:
            from core import db as dbmod
            conn = dbmod.connect()
        except Exception as exc:                               # noqa: BLE001
            w("\n  Teardown SKIPPED - no database (%s)\n" % str(exc)[:70])
            w("  Campaign data may remain. Re-run:  python -m tests.teardown\n")
            return removed

    try:
        for table, where in STEPS:
            try:
                with conn.cursor() as cur:
                    if not _table_exists(cur, table):
                        continue
                    cur.execute("DELETE FROM `%s` WHERE %s" % (table, where), params)
                    if cur.rowcount:
                        removed[table] = cur.rowcount
                conn.commit()
            except Exception as exc:                           # noqa: BLE001
                conn.rollback()
                w("  Teardown could NOT clean %s - %s\n" % (table, str(exc)[:90]))
                w("  Test data may remain in the register. Check it:  "
                  "python main.py breaches --all\n")
    finally:
        if own_connection:
            conn.close()

    if removed:
        w("\n  Teardown: removed %s.\n"
          % ", ".join("%d from %s" % (n, t) for t, n in removed.items()))
        w("  The governance register is left as it was before this run.\n")
    else:
        w("\n  Teardown: nothing to remove.\n")
    return removed


def main():
    return 0 if teardown() is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
