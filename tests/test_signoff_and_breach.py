"""Stage 5 sign-off and the Stage 6 breach register - the two capabilities that were
missing, and the reason each gate exists.

These are the last two blocking items from the results evaluation. Before them, every
threshold in the system was a proposal by the system's own account - so nothing could be
the system of record - and a Red status reached nobody, so the governed breach response
the use case exists to produce stopped at a colour on a screen.

Both are tested as PURE FUNCTIONS against dictionaries, with no database, for the same
reason the rest of the suite is: the gates and the escalation rules are the part where a
regression produces a wrong governance outcome that nothing downstream would catch. The
database round-trip is covered by the campaign.
"""
import datetime as dt
import unittest

from stage4_thresholds import record as record_mod
from stage5_signoff import signoff
from stage6_tracking import breach


def _complete_proposal(**overrides):
    """A chosen, validated proposal with a complete minimum record."""
    base = {
        "proposal_id": "TP-TEST-001",
        "indicator_id": "TST-KRI-001",
        "risk_id": None,
        "route": "binding",
        "method_code": "adopt_binding_rule",
        "chosen": 1,
        "chosen_by": "R. Manager",
        "record_frequency": "monthly",
        "validation_status": "passed",
        "validation_notes": "[INFO] All checks passed.",
        "zero_tolerance": 0,
        "zero_tolerance_candidate": 0,
        "breach_action": "Remove the access and re-run the check.",
        "escalation_route": "IAM Forum; risk committee for Red.",
        "residual_risk_consequence": "Residual rating moves to High until cleared.",
        "breach_owner": "IAM Operations Lead",
        "second_line_reviewer": "Second Line Risk",
        "source_provenance": "Adopted verbatim from the indicator's SLA.",
        "next_review_date": dt.date(2027, 2, 1),
    }
    base.update(overrides)
    return base


# =====================================================================================
class SignOffGates(unittest.TestCase):
    """Five gates. A refusal must name which one, or it is not actionable."""

    def test_a_complete_proposal_is_approvable(self):
        blockers, warnings = signoff.check_gates(_complete_proposal(), "A. Approver")
        self.assertEqual(blockers, [], blockers)
        self.assertEqual(warnings, [])

    def test_an_unchosen_proposal_is_refused(self):
        blockers, _ = signoff.check_gates(_complete_proposal(chosen=0), "A. Approver")
        self.assertTrue(any("[chosen]" in b for b in blockers),
                        "approving something nobody selected would make sign-off the "
                        "FIRST human act rather than the last")

    def test_a_failed_validation_is_refused(self):
        blockers, _ = signoff.check_gates(
            _complete_proposal(validation_status="failed",
                               validation_notes="[FAIL] Bands out of order"),
            "A. Approver")
        self.assertTrue(any("[validation]" in b for b in blockers))
        self.assertTrue(any("Bands out of order" in b for b in blockers),
                        "the refusal must carry the reason the validator gave")

    def test_warnings_are_surfaced_but_do_not_block(self):
        blockers, warnings = signoff.check_gates(
            _complete_proposal(validation_status="warnings",
                               validation_notes="[WARN] Thin history"),
            "A. Approver")
        self.assertEqual(blockers, [])
        self.assertTrue(any("approving as read" in w for w in warnings),
                        "an approver signing over a warning must be told they are doing it")

    def test_an_incomplete_minimum_record_is_refused(self):
        for field in ("breach_action", "escalation_route",
                      "residual_risk_consequence", "breach_owner",
                      "second_line_reviewer", "source_provenance", "next_review_date"):
            blockers, _ = signoff.check_gates(
                _complete_proposal(**{field: None}), "A. Approver")
            self.assertTrue(any("[record]" in b for b in blockers),
                            "missing %s must block approval" % field)

    def test_an_unresolved_zero_tolerance_classification_is_refused(self):
        blockers, _ = signoff.check_gates(
            _complete_proposal(zero_tolerance_candidate=1), "A. Approver")
        self.assertTrue(any("[classification]" in b for b in blockers),
                        "approving it would settle an open policy question by accident")

    def test_an_unnamed_approver_is_refused(self):
        for who in ("", "   ", None):
            blockers, _ = signoff.check_gates(_complete_proposal(), who)
            self.assertTrue(any("[approver]" in b for b in blockers), repr(who))

    def test_a_self_approval_without_a_reason_is_refused(self):
        blockers, _ = signoff.check_gates(_complete_proposal(), "R. Manager")
        self.assertTrue(any("SELF-APPROVAL" in b for b in blockers),
                        "setting a threshold and approving it are two different acts")

    def test_a_self_approval_with_a_reason_is_permitted_but_recorded(self):
        blockers, warnings = signoff.check_gates(
            _complete_proposal(), "R. Manager",
            self_approval_reason="Single-user pilot; no second line assigned yet.")
        self.assertEqual(blockers, [])
        self.assertTrue(any("SELF-APPROVAL" in w for w in warnings),
                        "permitted, but never silently")

    def test_the_approver_check_ignores_case_and_spacing(self):
        blockers, _ = signoff.check_gates(_complete_proposal(), "  r. MANAGER ")
        self.assertTrue(any("SELF-APPROVAL" in b for b in blockers),
                        "a different capitalisation of the same person is the same person")

    def test_every_gate_is_documented(self):
        codes = {code for code, _, _ in signoff.GATES}
        self.assertEqual(codes, {"chosen", "validation", "record", "classification",
                                 "approver"})
        for code, what, why in signoff.GATES:
            self.assertTrue(what and why, code)

    def test_several_failures_are_all_reported(self):
        # stopping at the first would hide the rest from whoever has to fix them
        blockers, _ = signoff.check_gates(
            _complete_proposal(chosen=0, validation_status="failed",
                               residual_risk_consequence=None,
                               zero_tolerance_candidate=1), "")
        self.assertGreaterEqual(len(blockers), 4, blockers)


class ReviewDateDerivation(unittest.TestCase):
    """A threshold with no review date is one nobody ever re-examines."""

    def test_a_review_date_is_derived_from_the_recording_frequency(self):
        base = dt.date(2026, 1, 15)
        monthly = record_mod.next_review_date("monthly", base)
        annual = record_mod.next_review_date("annual", base)
        self.assertGreater(monthly, base)
        self.assertGreater(annual, monthly,
                           "a less frequently recorded indicator may stand for longer")

    def test_an_unknown_frequency_falls_back_to_a_year(self):
        base = dt.date(2026, 1, 15)
        self.assertEqual(record_mod.next_review_date("fortnightly-ish", base),
                         record_mod.next_review_date("annual", base))

    def test_the_month_arithmetic_does_not_produce_an_invalid_date(self):
        # 31 January + 1 month has no 31st; the helper must not raise
        for day in (28, 29, 30, 31):
            try:
                base = dt.date(2026, 1, day)
            except ValueError:
                continue
            for freq in ("daily", "monthly", "quarterly", "annual"):
                record_mod.next_review_date(freq, base)


# =====================================================================================
class BreachReassessmentTrigger(unittest.TestCase):
    """The paper: a Red with regulatory, financial or availability impact triggers a
    5x5 reassessment of impact and likelihood."""

    def test_a_regulatory_impact_requires_reassessment(self):
        required, reason = breach.reassessment_required(
            {"name": "Regulatory reportable breaches",
             "definition": "Breaches reportable to the regulator."}, None)
        self.assertTrue(required)
        self.assertIn("regulatory", reason.lower())

    def test_a_financial_impact_requires_reassessment(self):
        required, reason = breach.reassessment_required(
            {"name": "Confirmed fraud losses", "definition": "Monetary loss from fraud."},
            None)
        self.assertTrue(required)
        self.assertIn("financial", reason.lower())

    def test_an_availability_impact_requires_reassessment(self):
        required, _ = breach.reassessment_required(
            {"name": "Service outage minutes", "definition": "Unplanned downtime."}, None)
        self.assertTrue(required)

    def test_the_linked_risk_can_supply_the_impact(self):
        required, _ = breach.reassessment_required(
            {"name": "Access reviews overdue", "definition": "Reviews not completed."},
            {"title": "Regulatory censure", "statement": "A regulatory breach occurs.",
             "risk_category": "Compliance"})
        self.assertTrue(required, "the risk's own category counts, not only the indicator's")

    def test_an_operational_indicator_does_not_automatically_require_one(self):
        required, reason = breach.reassessment_required(
            {"name": "Dormant accounts enabled",
             "definition": "Accounts not disabled after inactivity."},
            {"title": "Stale access", "statement": "Unused accounts remain enabled.",
             "risk_category": "Access Management"})
        self.assertFalse(required)
        self.assertIn("still needs acting on", reason)

    def test_an_undeterminable_impact_assumes_reassessment_is_required(self):
        # the cost of an unnecessary reassessment is an hour; the cost of a missed one is
        # a regulatory finding, so silence resolves towards doing it
        required, reason = breach.reassessment_required({}, None)
        self.assertTrue(required)
        self.assertIn("could not be determined", reason)


class BreachClosureRules(unittest.TestCase):
    """A breach must not be closable while its obligation is outstanding."""

    def test_a_breach_needing_no_reassessment_can_be_closed(self):
        allowed, reason = breach.can_close(
            {"status": "open", "requires_reassessment": 0})
        self.assertTrue(allowed)
        self.assertIsNone(reason)

    def test_a_breach_awaiting_a_reassessment_cannot_be_closed(self):
        allowed, reason = breach.can_close(
            {"status": "open", "requires_reassessment": 1})
        self.assertFalse(allowed)
        self.assertIn("5x5", reason)

    def test_confirming_the_reassessment_permits_closure(self):
        allowed, _ = breach.can_close(
            {"status": "open", "requires_reassessment": 1}, reassessment_done=True)
        self.assertTrue(allowed)

    def test_an_already_closed_breach_is_not_closed_twice(self):
        allowed, reason = breach.can_close(
            {"status": "closed", "requires_reassessment": 0})
        self.assertFalse(allowed)
        self.assertIn("already closed", reason)

    def test_a_missing_event_is_reported_rather_than_crashing(self):
        allowed, reason = breach.can_close(None)
        self.assertFalse(allowed)
        self.assertIn("no such", reason)


class BreachTriggerClassification(unittest.TestCase):
    """A single Red and a run of ambers are different events."""

    def test_a_red_period_is_a_single_red(self):
        self.assertEqual(breach.classify_trigger("red", False), "single_red")

    def test_an_escalated_amber_run_is_persistence(self):
        self.assertEqual(breach.classify_trigger("amber", True), "persistent_amber")

    def test_a_red_that_also_ends_an_amber_run_is_reported_as_the_red(self):
        # the Red is the stronger and more immediate fact; the run is context
        self.assertEqual(breach.classify_trigger("red", True), "single_red")


class PersistenceFeedsTheBreachRegister(unittest.TestCase):
    """Three consecutive ambers must raise a breach, not just colour a cell."""

    def _conditions(self):
        return [
            {"band": "green", "operator": "<=", "value_low": 5, "value_high": None,
             "unit": "count", "metric_label": "x", "needs_human": 0},
            {"band": "amber", "operator": "between", "value_low": 5, "value_high": 10,
             "unit": "count", "metric_label": "x", "needs_human": 0},
            {"band": "red", "operator": ">", "value_low": 10, "value_high": None,
             "unit": "count", "metric_label": "x", "needs_human": 0},
        ]

    def test_three_ambers_produce_an_escalated_red_verdict(self):
        from stage6_tracking import evaluate as ev

        obs = [{"period_end": "2026-0%d" % i, "value": 7, "unit": "count"}
               for i in (1, 2, 3)]
        result = ev.evaluate_history(self._conditions(), obs)
        self.assertEqual(result["latest_band"], "amber")
        self.assertEqual(result["effective_band"], "red")
        self.assertTrue(result["escalated"])
        self.assertEqual(result["amber_run"], 3)

    def test_a_single_red_is_a_different_trigger_from_persistence(self):
        from stage6_tracking import evaluate as ev

        obs = [{"period_end": "2026-01", "value": 2, "unit": "count"},
               {"period_end": "2026-02", "value": 20, "unit": "count"}]
        result = ev.evaluate_history(self._conditions(), obs)
        self.assertEqual(result["latest_band"], "red")
        self.assertFalse(result["escalated"],
                         "a single Red is a breach on its own, not a persistence escalation")

    def test_a_recovered_series_raises_nothing(self):
        from stage6_tracking import evaluate as ev

        obs = [{"period_end": "2026-0%d" % i, "value": v, "unit": "count"}
               for i, v in enumerate([7, 7, 2], start=1)]
        result = ev.evaluate_history(self._conditions(), obs)
        self.assertEqual(result["effective_band"], "green")
        self.assertFalse(result["escalated"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
