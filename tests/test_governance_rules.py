"""The concept paper's non-negotiable rules, asserted rather than asserted-in-prose.

Every test here corresponds to a finding from the results evaluation. They are grouped
together because they share a property: each one is a rule the paper states, which the
system was either not enforcing or enforcing in a way that could not fire. A comment in a
docstring saying "one confirmed event must be Red" is worth nothing if the guard that
implements it is structurally unable to trigger - which is exactly what was happening.

The paper's three MANDATORY NEGATIVE TESTS are the last three classes:
  * a zero-tolerance metric offered a moving average must be rejected
  * three consecutive Amber periods must convert to Red
  * a material denominator change must block the recommendation
"""
import unittest

from stage4_thresholds import binding, calculator, methods, record, validate
from stage6_tracking import evaluate as ev


def _c(band, operator=None, low=None, high=None, unit="count", label=None, human=0):
    return {"band": band, "condition_seq": 1, "metric_label": label, "operator": operator,
            "value_low": low, "value_high": high, "unit": unit, "join_to_next": None,
            "carried_from_rule_id": None, "qualitative_note": None, "needs_human": human}


def _rule(band, low=None, high=None, unit="count", label=None, confidence="high"):
    return {"band": band, "condition_seq": 1, "metric_label": label, "operator": "=",
            "value_low": low, "value_high": high, "unit": unit,
            "parse_confidence": confidence, "raw_fragment": "raw", "rule_id": 1}


_INDICATOR = {"indicator_id": "TST-KRI-001", "unit": "Count",
              "threshold_basis_confirmed": 1}


# =====================================================================================
class ZeroToleranceClassificationIsOwnerLed(unittest.TestCase):
    """A keyword match nominates; only an owner confirms.

    The detector was reading `example_risk_scenario` - a HYPOTHETICAL - and classifying 55
    of 80 indicators as zero-tolerance because almost every scenario mentions fraud or
    privileged access somewhere. An indicator that merely escalates to the fraud team does
    not measure confirmed fraud.
    """

    def setUp(self):
        self._saved = dict(binding.OWNER_VALIDATED_ZERO_TOLERANCE)

    def tearDown(self):
        binding.OWNER_VALIDATED_ZERO_TOLERANCE.clear()
        binding.OWNER_VALIDATED_ZERO_TOLERANCE.update(self._saved)

    def test_a_hypothetical_scenario_does_not_classify_an_indicator(self):
        indicator = {
            "indicator_id": "TST-KRI-002",
            "name": "Mover access accumulation after transfer",
            "definition": "Transferred users retaining old-role entitlements.",
            "example_risk_scenario": "A mover retains finance access and commits fraud, "
                                     "causing a regulatory breach.",
            "escalation_route": "Escalate confirmed fraud to the Financial Crime team.",
        }
        is_zt, evidence, _ = binding.detect_zero_tolerance(indicator, [_rule("green", 0)])
        self.assertFalse(is_zt,
                         "a scenario describing what COULD happen must not classify the "
                         "indicator as measuring it")
        self.assertNotIn("fraud", evidence.lower().split("subject:")[0])

    def test_measuring_confirmed_fraud_is_nominated(self):
        indicator = {"indicator_id": "TST-KRI-003",
                     "name": "Confirmed fraud events",
                     "definition": "Count of confirmed fraud cases in the period.",
                     "threshold_raw": "Green: 0 | Red: any confirmed fraud"}
        is_zt, evidence, _ = binding.detect_zero_tolerance(indicator, [_rule("green", 0)])
        self.assertFalse(is_zt, "a nomination is not a confirmation")
        self.assertTrue(binding.zero_tolerance_candidate(evidence))
        self.assertIn("owner must add it", evidence.lower())

    def test_only_the_owner_catalogue_confirms(self):
        binding.OWNER_VALIDATED_ZERO_TOLERANCE["TST-KRI-003"] = {
            "scope": ["confirmed fraud"], "confirmed_by": "A. Owner",
            "confirmed_on": "2026-08-24", "basis": "STRM policy 4.2"}
        is_zt, evidence, scope = binding.detect_zero_tolerance(
            {"indicator_id": "TST-KRI-003", "name": "anything at all"}, [])
        self.assertTrue(is_zt)
        self.assertEqual(scope, ["confirmed fraud"])
        self.assertIn("OWNER-CONFIRMED", evidence)
        self.assertIn("A. Owner", evidence, "the record must name who decided")

    def test_a_candidate_is_distinguishable_from_a_flat_no(self):
        _, no_evidence, _ = binding.detect_zero_tolerance(
            {"indicator_id": "X", "name": "Backup restore success rate"}, [_rule("green", 95)])
        self.assertFalse(binding.zero_tolerance_candidate(no_evidence))


class DilutionGuardCanActuallyFire(unittest.TestCase):
    """The guard compared the inferred scope against the band labels and never matched.

    Scope came from prose keywords ('fraud'), band labels came from the threshold text
    ('high-risk movers'), so `condition_in_zero_tolerance_scope` returned False for every
    band on 32 of the 55 indicators it had classified. The dilution check was inert, which
    is how a threshold scoring one confirmed event as Amber passed validation and became the
    showcased result.
    """

    def test_scope_is_taken_from_the_green_band_at_zero(self):
        indicator = {"indicator_id": "Z", "name": "Confirmed data breach events",
                     "definition": "Confirmed data breach count."}
        rules = [_rule("green", 0, label="confirmed data breaches"),
                 _rule("red", 1, label="confirmed data breaches")]
        _, _, scope = binding.detect_zero_tolerance(indicator, rules)
        self.assertIn("confirmed data breaches", scope,
                      "the scope must be able to reach the bands it has to police")

    def test_the_singular_amber_label_is_recognised_as_the_same_subject(self):
        # green "high-risk movers" vs amber "high-risk mover" - the real case that slipped
        self.assertTrue(binding.condition_in_zero_tolerance_scope(
            _c("amber", "=", 1, label="high-risk mover"), ["high-risk movers"]))

    def test_a_genuinely_different_population_is_still_a_carve_out(self):
        self.assertFalse(binding.condition_in_zero_tolerance_scope(
            _c("amber", "=", 1, label="standard movers"), ["high-risk movers"]))
        self.assertFalse(binding.condition_in_zero_tolerance_scope(
            _c("amber", "=", 1, label="non-privileged accounts"), ["privileged accounts"]))

    def test_amber_at_one_fails_on_a_confirmed_zero_tolerance_indicator(self):
        """The exact defect from the results evaluation."""
        conditions = [_c("green", "=", 0, label="high-risk movers"),
                      _c("amber", "=", 1, label="high-risk mover"),
                      _c("red", ">", 1, label="high-risk mover")]
        proposal = {"route": "zero_tolerance", "direction": "lower_is_better",
                    "method_code": "zero_tolerance", "zero_tolerance": True,
                    "zero_tolerance_scope": ["high-risk movers"],
                    "zero_tolerance_evidence": "OWNER-CONFIRMED"}
        status, findings = validate.check(proposal, conditions, _INDICATOR)
        text = " ".join(m for _, m in findings)
        self.assertEqual(status, "failed",
                         "scoring one confirmed event as Amber must not pass validation")
        self.assertIn("ZERO-TOLERANCE DILUTION", text)

    def test_an_unresolved_nomination_is_reported_on_the_proposal(self):
        proposal = {"route": "statistical", "direction": "lower_is_better",
                    "method_code": "mean_3m", "data_points_used": 12,
                    "zero_tolerance": False, "zero_tolerance_candidate": 1,
                    "zero_tolerance_evidence": "CANDIDATE for zero tolerance, NOT CONFIRMED"}
        status, findings = validate.check(
            proposal,
            [_c("green", "<=", 5), _c("amber", "between", 5, 10), _c("red", ">", 10)],
            _INDICATOR)
        text = " ".join(m for _, m in findings)
        self.assertIn("ZERO-TOLERANCE CLASSIFICATION UNRESOLVED", text,
                      "an open classification question must travel with the proposal")


class MinimumRecommendationRecord(unittest.TestCase):
    """NG-03: complete enough to challenge, test and audit."""

    def test_the_library_supplies_breach_action_and_escalation_route(self):
        proposal = {"route": "binding", "conditions": [], "record_frequency": "monthly"}
        indicator = {"trigger_action": "Remove legacy access and perform an SoD check.",
                     "escalation_route": "IAM Forum; STRM dashboard.",
                     "data_owner": "IAM Operations Lead",
                     "threshold_basis": "SLA", "threshold_basis_confirmed": 0,
                     "threshold_raw": "Green: 0 | Red: >1"}
        record.populate(proposal, indicator)
        self.assertIn("Remove legacy access", proposal["breach_action"])
        self.assertIn("IAM Forum", proposal["escalation_route"])
        self.assertTrue(proposal["source_provenance"])
        self.assertIsNotNone(proposal["next_review_date"])

    def test_an_unconfirmed_owner_is_marked_as_a_placeholder(self):
        # every data owner in the source workbook is an AI-suggested placeholder; carrying
        # one unmarked would present a guess as an accountable person
        proposal = {"route": "binding", "conditions": []}
        record.populate(proposal, {"data_owner": "IAM Operations Lead"})
        self.assertIn("UNCONFIRMED placeholder", proposal["breach_owner"])

    def test_missing_fields_are_named_not_silently_omitted(self):
        proposal = {"route": "binding", "conditions": []}
        record.populate(proposal, {})
        gaps = proposal["record_gaps"]
        self.assertIn("INCOMPLETE", gaps)
        self.assertIn("Residual-risk consequence", gaps)
        self.assertIn("Second-line reviewer", gaps)

    def test_a_complete_record_reports_complete(self):
        proposal = {"route": "manual", "conditions": [], "record_frequency": "monthly",
                    "residual_risk_consequence": "Residual rating moves to High.",
                    "second_line_reviewer": "Second Line Risk"}
        record.populate(proposal, {"trigger_action": "act", "escalation_route": "route",
                                   "data_owner": "owner"})
        self.assertTrue(record.is_complete(proposal), proposal.get("record_gaps"))
        self.assertIsNone(proposal["record_gaps"])

    def test_the_validator_reports_record_completeness(self):
        proposal = {"route": "binding", "direction": "lower_is_better", "conditions": []}
        record.populate(proposal, {})
        _, findings = validate.check(
            proposal, [_c("green", "<=", 5), _c("red", ">", 10)], _INDICATOR)
        self.assertIn("MINIMUM RECORD INCOMPLETE", " ".join(m for _, m in findings))

    def test_provenance_names_where_each_route_got_its_number(self):
        for route, expect in (("binding", "ADOPTED VERBATIM"),
                              ("statistical", "COMPUTED"),
                              ("manual", "ENTERED BY HAND"),
                              ("zero_tolerance", "Zero-tolerance classification"),
                              ("blocked", "NO THRESHOLD PRODUCED")):
            proposal = {"route": route, "conditions": [], "method_code": "mean_3m",
                        "blocked_reason": "not enough data"}
            record.populate(proposal, {"threshold_basis": "SLA", "threshold_raw": "x"})
            self.assertIn(expect, proposal["source_provenance"], route)


# =====================================================================================
# The paper's three MANDATORY NEGATIVE TESTS
# =====================================================================================
class MandatoryTestAveragingAZeroToleranceMetric(unittest.TestCase):
    """A zero-tolerance metric offered a moving average must be rejected."""

    def test_every_averaging_method_is_refused(self):
        for method in ("mean_3m", "mean_sd_12m", "percentile_12m", "best_observed"):
            proposal = {"route": "statistical", "direction": "lower_is_better",
                        "method_code": method, "data_points_used": 12,
                        "zero_tolerance": True,
                        "zero_tolerance_scope": ["confirmed fraud"],
                        "zero_tolerance_evidence": "OWNER-CONFIRMED"}
            status, findings = validate.check(
                proposal,
                [_c("green", "=", 0, label="confirmed fraud"),
                 _c("red", ">=", 1, label="confirmed fraud")],
                _INDICATOR)
            text = " ".join(m for _, m in findings)
            self.assertEqual(status, "failed", method)
            self.assertIn("AVERAGING A ZERO-TOLERANCE METRIC", text, method)

    def test_the_zero_tolerance_method_itself_is_accepted(self):
        proposal = {"route": "zero_tolerance", "direction": "lower_is_better",
                    "method_code": "zero_tolerance", "zero_tolerance": True,
                    "zero_tolerance_scope": ["confirmed fraud"],
                    "zero_tolerance_evidence": "OWNER-CONFIRMED"}
        _, findings = validate.check(
            proposal,
            [_c("green", "=", 0, label="confirmed fraud"),
             _c("red", ">=", 1, label="confirmed fraud")],
            _INDICATOR)
        self.assertNotIn("AVERAGING", " ".join(m for _, m in findings))


class MandatoryTestThreeConsecutiveAmbers(unittest.TestCase):
    """Three consecutive Amber periods must convert to Red."""

    def test_three_in_a_row_escalates(self):
        escalated, run, note = ev.escalate_persistent_amber(["amber", "amber", "amber"])
        self.assertTrue(escalated)
        self.assertEqual(run, 3)
        self.assertIn("ESCALATED TO RED", note)

    def test_two_in_a_row_does_not(self):
        escalated, run, _ = ev.escalate_persistent_amber(["green", "amber", "amber"])
        self.assertFalse(escalated)
        self.assertEqual(run, 2)

    def test_the_run_must_be_current(self):
        # a run that ended two periods ago is history, not a live breach
        escalated, run, _ = ev.escalate_persistent_amber(
            ["amber", "amber", "amber", "green", "green"])
        self.assertFalse(escalated)
        self.assertEqual(run, 0)

    def test_a_red_before_the_run_does_not_break_it(self):
        escalated, _, _ = ev.escalate_persistent_amber(
            ["red", "amber", "amber", "amber"])
        self.assertTrue(escalated)

    def test_no_history_does_not_escalate(self):
        self.assertFalse(ev.escalate_persistent_amber([])[0])
        self.assertFalse(ev.escalate_persistent_amber(None)[0])

    def test_the_recorded_band_per_period_is_not_rewritten(self):
        """History must stay what it was; escalation is a separate verdict."""
        conditions = [_c("green", "<=", 5), _c("amber", "between", 5, 10),
                      _c("red", ">", 10)]
        obs = [{"period_end": "2026-0%d" % i, "value": 7, "unit": "count"}
               for i in (1, 2, 3)]
        result = ev.evaluate_history(conditions, obs)
        self.assertEqual([p["band"] for p in result["periods"]],
                         ["amber", "amber", "amber"],
                         "each period keeps the band its own value earned")
        self.assertEqual(result["latest_band"], "amber")
        self.assertEqual(result["effective_band"], "red")
        self.assertTrue(result["escalated"])

    def test_a_healthy_series_is_not_escalated(self):
        conditions = [_c("green", "<=", 5), _c("amber", "between", 5, 10),
                      _c("red", ">", 10)]
        obs = [{"period_end": "2026-0%d" % i, "value": v, "unit": "count"}
               for i, v in enumerate([2, 7, 3], start=1)]
        result = ev.evaluate_history(conditions, obs)
        self.assertFalse(result["escalated"])
        self.assertEqual(result["effective_band"], "green")


class MandatoryTestDenominatorChange(unittest.TestCase):
    """A material denominator change must block the recommendation."""

    def _series(self, populations):
        return [{"period_end": "2026-%02d" % (i + 1), "value": 5, "population": p,
                 "is_estimate": False}
                for i, p in enumerate(populations)]

    def test_a_doubled_population_blocks(self):
        with self.assertRaises(calculator.DenominatorChanged) as caught:
            calculator.check_denominator(self._series([1000, 1050, 2100, 2150]))
        self.assertIn("changed by", str(caught.exception))
        self.assertEqual(len(caught.exception.changes), 1)

    def test_a_stable_population_does_not_block(self):
        calculator.check_denominator(self._series([1000, 1020, 990, 1010]))

    def test_a_swing_below_the_tolerance_does_not_block(self):
        calculator.check_denominator(self._series([1000, 1100]))      # 10%

    def test_the_swing_is_reported_with_both_periods(self):
        changes = calculator.denominator_changes(self._series([100, 400]))
        self.assertEqual(changes[0]["change_pct"], 300.0)
        self.assertEqual(changes[0]["from_population"], 100)
        self.assertEqual(changes[0]["to_population"], 400)

    def test_an_unrecorded_population_cannot_block_and_says_so(self):
        # the honest state today: no indicator records its denominator
        obs = [{"period_end": "2026-01", "value": 5}, {"period_end": "2026-02", "value": 6}]
        calculator.check_denominator(obs)                    # must not raise
        known, total, note = calculator.denominator_confidence(obs)
        self.assertEqual((known, total), (0, 2))
        self.assertIn("NOT recorded", note)

    def test_a_partially_recorded_population_is_reported(self):
        obs = [{"period_end": "2026-01", "value": 5, "population": 100},
               {"period_end": "2026-02", "value": 6}]
        known, total, note = calculator.denominator_confidence(obs)
        self.assertEqual((known, total), (1, 2))
        self.assertIn("only 1 of 2", note)


class DirectionConflictDetection(unittest.TestCase):
    """The name and the bands must describe the same metric in the same direction."""

    def test_bands_and_wording_are_reported_separately(self):
        indicator = {"name": "Access reviews overdue or incomplete", "formula": ""}
        rules = [_rule("green", 98, unit="percent", label="decisions complete"),
                 _rule("red", 95, unit="percent", label="decisions complete")]
        self.assertEqual(binding.direction_from_bands(rules), methods.HIGHER_IS_BETTER)
        self.assertEqual(binding.direction_from_wording(indicator),
                         methods.LOWER_IS_BETTER)

    def test_bands_win_because_they_are_what_gets_evaluated(self):
        indicator = {"name": "Access reviews overdue or incomplete"}
        rules = [_rule("green", 98, unit="percent", label="decisions complete"),
                 _rule("red", 95, unit="percent", label="decisions complete")]
        self.assertEqual(binding.infer_direction(indicator, rules),
                         methods.HIGHER_IS_BETTER)

    def test_bands_that_do_not_say_return_none(self):
        self.assertIsNone(binding.direction_from_bands([]))
        self.assertIsNone(binding.direction_from_bands([_rule("amber", 5)]))

    def test_an_agreeing_indicator_is_not_a_conflict(self):
        indicator = {"name": "Orphan account backlog"}
        rules = [_rule("green", 0), _rule("red", 5)]
        self.assertEqual(binding.direction_from_bands(rules), methods.LOWER_IS_BETTER)
        self.assertEqual(binding.direction_from_wording(indicator),
                         methods.LOWER_IS_BETTER)


if __name__ == "__main__":
    unittest.main(verbosity=2)
