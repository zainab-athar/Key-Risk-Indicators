"""The campaign teardown deletes from the governance tables, so its safety needs proving.

The failure it fixes was real: fourteen campaign runs had left fourteen chosen thresholds on
IAM-RAI-020 behind, the newest was the LIVE threshold for that indicator, and it had raised a
breach event that appeared in the register as a genuine outstanding breach with no breach
action recorded. Test data was being shown to reviewers as real governance content.

The failure it could CAUSE is worse: this module issues DELETE against threshold_proposal,
threshold_approval, breach_event and review_decision. If its WHERE clauses were loose it
would destroy recorded human decisions, which is the one thing the whole system is built to
prevent. So these tests assert the clauses are narrow, that they key on the campaign's own
principals rather than on dates, and that the deletion order respects the foreign keys.

No database. The SQL is captured from a stub connection and inspected.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import teardown as td                               # noqa: E402


class StubCursor:
    def __init__(self, log, existing):
        self.log, self.existing = log, existing
        self._row, self.rowcount = None, 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=None):
        if sql.startswith("SHOW TABLES LIKE"):
            self._row = {"t": params[0]} if params[0] in self.existing else None
            return
        self.log.append((sql, params))
        self.rowcount = 1

    def fetchone(self):
        return self._row


class StubConn:
    def __init__(self, existing):
        self.log, self.existing = [], set(existing)
        self.commits, self.rollbacks = 0, 0

    def cursor(self):
        return StubCursor(self.log, self.existing)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        pass


ALL_TABLES = [t for t, _ in td.STEPS]


def run_teardown(existing=None):
    conn = StubConn(existing if existing is not None else ALL_TABLES)
    td.teardown(conn=conn, verbose=False)
    return conn


# =====================================================================================
class EveryDeleteIsScoped(unittest.TestCase):

    def test_no_step_deletes_a_whole_table(self):
        """The single most dangerous mistake this module could make."""
        for table, where in td.STEPS:
            self.assertTrue(where.strip(), f"{table} has an empty WHERE clause")
            self.assertNotIn("1=1", where.replace(" ", ""))
            self.assertNotEqual("TRUE", where.strip().upper())

    def test_every_delete_carries_a_where_clause(self):
        conn = run_teardown()
        for sql, _ in conn.log:
            self.assertIn("WHERE", sql, sql)

    def test_every_clause_keys_on_the_campaign_principals_or_its_own_marker(self):
        """A clause that matched anything else could reach a real user's work."""
        for table, where in td.STEPS:
            keyed = "%(who)s" in where or "%(obs)s" in where
            self.assertTrue(keyed, f"{table} is not keyed on a campaign identity: {where}")

    def test_nothing_is_deleted_by_date(self):
        """A date window is the tempting shortcut and the wrong answer: it would eventually
        catch somebody's real work, and it gets more dangerous the longer it survives."""
        for table, where in td.STEPS:
            lowered = where.lower()
            for temptation in ("created_at", "chosen_at", "loaded_at", "detected_at",
                              "curdate", "now()", "interval"):
                self.assertNotIn(temptation, lowered,
                                 f"{table} deletes by date: {where}")

    def test_the_principals_are_the_ones_the_campaign_authenticates_as(self):
        """If these drifted apart, teardown would leave the campaign's real rows behind
        while matching nothing - a silent no-op."""
        from tests import campaign
        for principal in td.CAMPAIGN_PRINCIPALS:
            self.assertIn(principal, campaign.API_KEYS + " API Test",
                          f"{principal} is not a principal the campaign uses")

    def test_a_real_users_row_would_not_match_any_clause(self):
        """Read as a property of the parameters: no clause matches on anything a real user
        controls except an identity that is not theirs."""
        conn = run_teardown()
        for _, params in conn.log:
            self.assertEqual(td.CAMPAIGN_PRINCIPALS, params["who"])
            self.assertTrue(params["obs"].startswith(td.OBSERVATION_SOURCE_PREFIX))


class DeletionOrderRespectsTheForeignKeys(unittest.TestCase):

    def order(self):
        return [t for t, _ in td.STEPS]

    def test_approvals_and_breaches_go_before_the_proposals_they_reference(self):
        order = self.order()
        self.assertLess(order.index("threshold_approval"),
                        order.index("threshold_proposal"))
        self.assertLess(order.index("breach_event"), order.index("threshold_proposal"))

    def test_conditions_go_before_their_proposal(self):
        order = self.order()
        self.assertLess(order.index("threshold_proposal_condition"),
                        order.index("threshold_proposal"))

    def test_decisions_go_before_their_session(self):
        order = self.order()
        self.assertLess(order.index("review_decision"), order.index("review_session"))

    def test_the_steps_run_in_the_declared_order(self):
        conn = run_teardown()
        ran = [sql.split("`")[1] for sql, _ in conn.log]
        self.assertEqual(self.order(), ran)


class ItSurvivesAnIncompleteSchema(unittest.TestCase):

    def test_a_missing_table_is_skipped_rather_than_erroring(self):
        conn = run_teardown(existing=["threshold_proposal"])
        self.assertEqual(1, len(conn.log))
        self.assertIn("threshold_proposal", conn.log[0][0])

    def test_a_database_with_none_of_the_tables_does_nothing(self):
        conn = run_teardown(existing=[])
        self.assertEqual([], conn.log)

    def test_no_database_at_all_returns_empty_rather_than_raising(self):
        """The campaign must not fail because teardown could not connect - but it must say
        so, which is asserted by the message going to stdout in the verbose path."""
        import contextlib
        import io

        import core.db as dbmod
        buf = io.StringIO()
        saved = dbmod.connect
        dbmod.connect = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no database"))
        try:
            with contextlib.redirect_stdout(buf):
                result = td.teardown(verbose=True)
        finally:
            dbmod.connect = saved
        self.assertEqual({}, result)
        self.assertIn("SKIPPED", buf.getvalue())


class TheCampaignActuallyCallsIt(unittest.TestCase):
    """Every assertion above is worthless if the campaign never invokes teardown."""

    def test_the_campaign_main_calls_teardown(self):
        import inspect
        from tests import campaign
        source = inspect.getsource(campaign.main)
        self.assertIn("teardown", source)

    def test_teardown_runs_even_when_the_campaign_failed(self):
        """A failing run leaves the same test data behind as a passing one, so cleanup must
        not sit behind the success path."""
        import inspect
        from tests import campaign
        source = inspect.getsource(campaign.main)
        teardown_at = source.index("teardown_mod.teardown()")
        exit_code_at = source.index('return 1 if payload["counts"]')
        self.assertLess(teardown_at, exit_code_at,
                        "teardown must run before the exit code is decided")

    def test_keeping_the_data_is_opt_in_and_says_what_it_means(self):
        import inspect
        from tests import campaign
        source = inspect.getsource(campaign.main)
        self.assertIn("keep_data", source)
        self.assertIn("governance register", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
