"""The minimum record must be filled by whatever writes a proposal, not only by the engine.

These tests exist because of a real defect with real consequences. engine.propose_for_indicator()
called record.populate(); choose.py and the REST API both built their own proposal dict and
did not. So a threshold created over HTTP reached the sign-off gate reported as failing NG-03
on SEVEN fields - five of which the indicator itself already carried. The two fields that
genuinely need a human were hidden among five the system should have worked out for itself,
which made an ordinary data gap look like a much bigger one.

The fix put the fill at the single write chokepoint. These tests hold it there: they assert
the behaviour through store._fill_minimum_record with a stub cursor, so no database is
needed and no future write path can reintroduce the omission without failing here.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stage4_thresholds import record, store                    # noqa: E402

INDICATOR = {
    "indicator_id": "IAM-RAI-020",
    "name": "Third-party privileged accounts without periodic recertification",
    "definition": "Count of third-party privileged accounts overdue recertification.",
    "trigger_action": "Disable account, notify sponsor and escalate repeated failure.",
    "escalation_route": "Third-Party Risk Forum; IAM Forum; Red breaches to STRM.",
    "data_owner": "Third-Party Access Owner",
    "threshold_basis": "SLA",
    "threshold_basis_confirmed": 0,
}

OWNER_ONLY = {"residual_risk_consequence", "second_line_reviewer"}


class StubCursor:
    """Answers the one SELECT the fill performs, and counts how often it is asked."""

    def __init__(self, indicator=INDICATOR):
        self.indicator, self.queries, self._row = indicator, [], None

    def execute(self, sql, params=None):
        self.queries.append((sql, params))
        self._row = self.indicator

    def fetchone(self):
        return self._row


def a_proposal(**over):
    """A proposal as the REST API used to build it: no minimum-record fields at all."""
    p = {
        "proposal_id": "TP-20260828-001",
        "indicator_id": "IAM-RAI-020",
        "route": "binding",
        "binding_source": "SLA",
        "record_frequency": "weekly",
        "chosen": 1,
        "chosen_by": "qa.alpha",
        "conditions": [],
    }
    p.update(over)
    return p


# =====================================================================================
class TheChokepointFillsWhatCanBeDerived(unittest.TestCase):

    def fill(self, proposal, indicator=INDICATOR):
        cur = StubCursor(indicator)
        return store._fill_minimum_record(cur, proposal), cur

    def test_the_breach_action_comes_from_the_indicator(self):
        filled, _ = self.fill(a_proposal())
        self.assertEqual(INDICATOR["trigger_action"], filled["breach_action"])

    def test_the_escalation_route_comes_from_the_indicator(self):
        filled, _ = self.fill(a_proposal())
        self.assertEqual(INDICATOR["escalation_route"], filled["escalation_route"])

    def test_the_breach_owner_comes_from_the_indicator_and_is_marked_unconfirmed(self):
        """Every data owner in the source workbook is an AI-suggested placeholder. Carrying
        it unmarked would present a guess as an accountable person."""
        filled, _ = self.fill(a_proposal())
        self.assertIn("Third-Party Access Owner", filled["breach_owner"])
        self.assertIn("UNCONFIRMED", filled["breach_owner"])

    def test_provenance_is_derived(self):
        filled, _ = self.fill(a_proposal())
        self.assertTrue(filled["source_provenance"])

    def test_the_review_date_is_derived_from_the_recording_frequency(self):
        filled, _ = self.fill(a_proposal(record_frequency="weekly"))
        self.assertEqual(record.next_review_date("weekly"), filled["next_review_date"])

    def test_a_proposal_written_by_the_api_path_ends_up_missing_only_the_owner_fields(self):
        """THE DEFECT, stated as a test. Seven fields were reported missing; five of them
        the indicator already held. Only these two genuinely need a person."""
        filled, _ = self.fill(a_proposal())
        still_missing = {f for f, _, _ in record.missing_fields(filled)}
        self.assertEqual(OWNER_ONLY, still_missing)


class TheChokepointDoesNotOverwriteHumanInput(unittest.TestCase):

    def fill(self, proposal):
        return store._fill_minimum_record(StubCursor(), proposal)

    def test_a_supplied_breach_action_outranks_the_indicators(self):
        filled = self.fill(a_proposal(breach_action="Freeze the account immediately."))
        self.assertEqual("Freeze the account immediately.", filled["breach_action"])

    def test_a_supplied_owner_field_survives(self):
        filled = self.fill(a_proposal(residual_risk_consequence="Residual rating moves "
                                                                "to High.",
                                      second_line_reviewer="R. Patel"))
        self.assertEqual("Residual rating moves to High.",
                         filled["residual_risk_consequence"])
        self.assertEqual("R. Patel", filled["second_line_reviewer"])

    def test_a_supplied_review_date_is_not_recomputed(self):
        import datetime as dt
        fixed = dt.date(2027, 1, 15)
        filled = self.fill(a_proposal(next_review_date=fixed))
        self.assertEqual(fixed, filled["next_review_date"])

    def test_running_the_fill_twice_changes_nothing_the_second_time(self):
        once = self.fill(a_proposal())
        twice = self.fill(dict(once))
        for field, _, _ in record.MINIMUM_RECORD:
            self.assertEqual(once.get(field), twice.get(field), field)


class TheChokepointIsCheapAndSafe(unittest.TestCase):

    def test_no_query_is_made_when_everything_derivable_is_already_present(self):
        """Every proposal insert passes through here, so a needless read per write would be
        a cost paid on the whole system for nothing."""
        complete = a_proposal(breach_action="x", escalation_route="y", breach_owner="z",
                              source_provenance="p", next_review_date="2027-01-01")
        cur = StubCursor()
        store._fill_minimum_record(cur, complete)
        self.assertEqual([], cur.queries)

    def test_exactly_one_query_is_made_when_a_field_is_missing(self):
        cur = StubCursor()
        store._fill_minimum_record(cur, a_proposal())
        self.assertEqual(1, len(cur.queries))

    def test_a_proposal_with_no_indicator_id_is_returned_untouched(self):
        p = a_proposal()
        del p["indicator_id"]
        cur = StubCursor()
        out = store._fill_minimum_record(cur, p)
        self.assertEqual([], cur.queries)
        self.assertIsNone(out.get("breach_action"))

    def test_an_unknown_indicator_does_not_raise(self):
        """A missing indicator is a data problem for the foreign key to reject, not
        something the record fill should crash on."""
        cur = StubCursor(indicator=None)
        out = store._fill_minimum_record(cur, a_proposal())
        self.assertIsNone(out.get("breach_action"))

    def test_the_fill_runs_on_the_shared_insert_path(self):
        """If someone removes the call, every other test here still passes while the defect
        returns. So the wiring itself is asserted."""
        import inspect
        source = inspect.getsource(store._insert_proposal)
        self.assertIn("_fill_minimum_record", source)


class GapsAreAttributedToWhoCanCloseThem(unittest.TestCase):
    """A report that lumps derivable fields together with owner decisions makes the second
    kind look like a bug in the system rather than a question for a person."""

    def test_the_two_owner_fields_name_a_person_as_their_source(self):
        sources = {f: src for f, _, src in record.MINIMUM_RECORD}
        for field in OWNER_ONLY:
            self.assertIn("supplied by the person", sources[field])

    def test_the_derivable_fields_name_the_library_or_a_derivation(self):
        for field, _, source in record.MINIMUM_RECORD:
            if field in OWNER_ONLY:
                continue
            self.assertTrue(source.startswith("indicator.") or source.startswith("derived"),
                            f"{field} source is {source!r}")

    def test_gaps_text_is_none_once_the_record_is_complete(self):
        complete = store._fill_minimum_record(StubCursor(), a_proposal(
            residual_risk_consequence="Residual rating moves to High.",
            second_line_reviewer="R. Patel"))
        self.assertIsNone(complete["record_gaps"])
        self.assertTrue(record.is_complete(complete))

    def test_gaps_text_names_the_missing_fields_rather_than_saying_incomplete(self):
        partial = store._fill_minimum_record(StubCursor(), a_proposal())
        text = partial["record_gaps"]
        self.assertIn("Residual-risk consequence", text)
        self.assertIn("Second-line reviewer", text)


class SignoffReadsTheIndicatorRatherThanTrustingTheProposal(unittest.TestCase):
    """_write_record_fields used to do `proposal.get("indicator") or {}` - a key nothing
    ever sets - so populate() ran against an empty dict and derived nothing. The approver
    was then asked to type fields the library already held."""

    def test_the_indicator_is_read_from_the_database(self):
        import inspect
        from stage5_signoff import signoff
        source = inspect.getsource(signoff._write_record_fields)
        self.assertIn("get_indicator_full", source)

    def test_only_the_intended_fields_can_be_written_at_approval(self):
        """An approval must not be able to rewrite the route, the bands or the chooser.

        Asserted by watching the UPDATE that is actually issued, not by reading the source:
        the question is what reaches the database.
        """
        from stage5_signoff import signoff

        written = self._capture_update(signoff, {
            "residual_risk_consequence": "Residual rating moves to High.",
            "second_line_reviewer": "R. Patel",
            # everything below is an attempt to rewrite the threshold itself
            "route": "manual",
            "chosen_by": "someone else",
            "validation_status": "passed",
            "proposal_id": "TP-FORGED-001",
        })
        columns = {part.split("=")[0].strip() for part in written.split(",")}
        self.assertIn("residual_risk_consequence", columns)
        self.assertIn("second_line_reviewer", columns)
        # asserted as a whitelist, so a NEW writable column has to be justified here too
        self.assertEqual(set(), columns - self.WRITABLE_AT_APPROVAL,
                         "approval wrote a column it has no business writing")

    def test_an_empty_value_is_not_written_over_a_real_one(self):
        from stage5_signoff import signoff
        written = self._capture_update(signoff, {"residual_risk_consequence": "",
                                                 "second_line_reviewer": None})
        self.assertNotIn("residual_risk_consequence", written)
        self.assertNotIn("second_line_reviewer", written)

    # Columns the approval step legitimately writes. Anything else appearing in its UPDATE
    # would mean approving a threshold could silently alter the threshold.
    WRITABLE_AT_APPROVAL = {
        "residual_risk_consequence", "second_line_reviewer", "breach_action",
        "escalation_route", "breach_owner", "source_provenance", "next_review_date",
        "record_gaps",
    }

    def _capture_update(self, signoff, extra):
        """Run _write_record_fields against stubs and return the columns it SET."""
        captured = {}

        class Cur:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, sql, params=None):
                captured["sql"] = sql

        class Conn:
            def cursor(self):
                return Cur()

            def commit(self):
                pass

        original = signoff.dbmod.get_indicator_full
        signoff.dbmod.get_indicator_full = lambda *_a, **_k: dict(INDICATOR)
        try:
            signoff._write_record_fields(Conn(), a_proposal(), extra)
        finally:
            signoff.dbmod.get_indicator_full = original
        # "UPDATE threshold_proposal SET a = %s, b = %s WHERE proposal_id = %s"
        return captured["sql"].split(" SET ", 1)[1].split(" WHERE ")[0]


if __name__ == "__main__":
    unittest.main(verbosity=2)
